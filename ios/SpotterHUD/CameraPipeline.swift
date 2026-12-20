import AVFoundation
import CoreImage
import CoreML
import UIKit
import Vision

/// Supplies the thresholds the Ultralytics Core ML NMS pipeline expects as inputs.
final class ThresholdProvider: MLFeatureProvider {
    private let values: [String: MLFeatureValue]
    init(iou: Double = 0.45, confidence: Double = 0.25) {
        values = ["iouThreshold": MLFeatureValue(double: iou),
                  "confidenceThreshold": MLFeatureValue(double: confidence)]
    }
    var featureNames: Set<String> { Set(values.keys) }
    func featureValue(for featureName: String) -> MLFeatureValue? { values[featureName] }
}

/// Camera → object detection → tracking → privacy masking → display.
/// Everything except the final hand-off runs on one serial queue.
final class CameraPipeline: NSObject, AVCaptureVideoDataOutputSampleBufferDelegate {
    let session = AVCaptureSession()
    let flags: SharedFlags

    /// Layer that shows the (already masked) camera image.
    weak var displayLayer: CALayer?

    var onFrame: ((FrameOutput) -> Void)?
    var onScene: (([String]) -> Void)?
    var onCrop: ((TrackSnapshot, Data, UIImage) -> Void)?
    var onHostFrame: ((Data) -> Void)?
    var onStatus: ((String) -> Void)?

    private let queue = DispatchQueue(label: "spotter.pipeline", qos: .userInitiated)
    private let output = AVCaptureVideoDataOutput()
    private let ciContext = CIContext(options: [.cacheIntermediates: false])
    private var detectRequest: VNCoreMLRequest?
    private let faceRequest = VNDetectFaceRectanglesRequest()
    private let textRequest: VNDetectTextRectanglesRequest = {
        let r = VNDetectTextRectanglesRequest()
        r.reportCharacterBoxes = false
        return r
    }()
    private let sceneRequest = VNClassifyImageRequest()
    private let tracker = ObjectTracker()

    private var configured = false
    private var frameIndex = 0
    private var lastTS: Double = 0
    private var fpsEMA: Double = 0
    private var focalPx: Double = 1000
    private var lastSceneTS: Double = 0
    private var lastHostTS: Double = 0
    /// Face / plate masks from the last two detection rounds (normalized, top-left origin).
    private var maskHistory: [[CGRect]] = []
    private var platesMasked = 0
    private var facesMasked = 0

    init(flags: SharedFlags) {
        self.flags = flags
        super.init()
    }

    // MARK: setup

    func start() {
        AVCaptureDevice.requestAccess(for: .video) { [weak self] granted in
            guard let self else { return }
            guard granted else {
                self.onStatus?("KAMERA-ZUGRIFF VERWEIGERT")
                return
            }
            self.queue.async {
                if !self.configured {
                    self.loadModel()
                    self.configure()
                    self.configured = true
                }
                if !self.session.isRunning { self.session.startRunning() }
            }
        }
    }

    func stop() {
        queue.async { if self.session.isRunning { self.session.stopRunning() } }
    }

    private func loadModel() {
        guard let url = Bundle.main.url(forResource: "yolo11n", withExtension: "mlmodelc") else {
            onStatus?("MODELL FEHLT (yolo11n.mlmodelc)")
            return
        }
        do {
            let cfg = MLModelConfiguration()
            cfg.computeUnits = .all
            let ml = try MLModel(contentsOf: url, configuration: cfg)
            let vn = try VNCoreMLModel(for: ml)
            vn.featureProvider = ThresholdProvider()
            let req = VNCoreMLRequest(model: vn)
            req.imageCropAndScaleOption = .scaleFill
            detectRequest = req
        } catch {
            onStatus?("MODELL-FEHLER: \(error.localizedDescription)")
        }
    }

    private func configure() {
        session.beginConfiguration()
        defer { session.commitConfiguration() }
        session.sessionPreset = .hd1280x720
        guard let device = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .back),
              let input = try? AVCaptureDeviceInput(device: device),
              session.canAddInput(input) else {
            onStatus?("KEINE KAMERA")
            return
        }
        session.addInput(input)
        output.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
        output.alwaysDiscardsLateVideoFrames = true
        output.setSampleBufferDelegate(self, queue: queue)
        guard session.canAddOutput(output) else { return }
        session.addOutput(output)
        if let conn = output.connection(with: .video) {
            if #available(iOS 17.0, *) {
                if conn.isVideoRotationAngleSupported(90) { conn.videoRotationAngle = 90 }
            } else if conn.isVideoOrientationSupported {
                conn.videoOrientation = .portrait
            }
            if conn.isVideoStabilizationSupported { conn.preferredVideoStabilizationMode = .standard }
        }
        // Horizontal FOV of the sensor = vertical FOV of the portrait image (1280 px long side).
        let fov = Double(device.activeFormat.videoFieldOfView)
        if fov > 1 { focalPx = 640.0 / tan(fov * .pi / 360.0) }
    }

    // MARK: per frame

    func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer,
                       from connection: AVCaptureConnection) {
        guard let pb = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        let ts = CMTimeGetSeconds(CMSampleBufferGetPresentationTimeStamp(sampleBuffer))
        let dt = lastTS > 0 ? max(0.005, min(0.5, ts - lastTS)) : 1.0 / 30.0
        lastTS = ts
        fpsEMA = fpsEMA == 0 ? 1 / dt : fpsEMA * 0.9 + (1 / dt) * 0.1
        frameIndex += 1

        let width = CVPixelBufferGetWidth(pb)
        let height = CVPixelBufferGetHeight(pb)
        let size = CGSize(width: width, height: height)

        // 1. Vision requests
        var requests: [VNRequest] = []
        if let d = detectRequest { requests.append(d) }
        let doMask = frameIndex % 3 == 0
        if doMask { requests.append(faceRequest); requests.append(textRequest) }
        let doScene = ts - lastSceneTS > 1.0
        if doScene { requests.append(sceneRequest); lastSceneTS = ts }
        let handler = VNImageRequestHandler(cvPixelBuffer: pb, orientation: .up, options: [:])
        try? handler.perform(requests)

        let detections: [Detection] = (detectRequest?.results as? [VNRecognizedObjectObservation] ?? [])
            .compactMap { obs in
                guard let top = obs.labels.first else { return nil }
                return Detection(rect: Self.topLeft(obs.boundingBox), label: top.identifier, conf: top.confidence)
            }

        // 2. Tracking
        let snaps = tracker.update(detections, time: ts, dt: dt, focalPx: focalPx,
                                   frameHeightPx: Double(height), egoSpeed: flags.egoSpeed)

        // 3. Privacy masks: faces, text (= plates) on vehicles, heads of people
        if doMask { updateMasks(snaps) }
        var masks = maskHistory.flatMap { $0 }
        for s in snaps where s.kind == .person {
            let head = CGRect(x: s.rect.minX, y: s.rect.minY, width: s.rect.width, height: s.rect.height * 0.3)
            masks.append(head.insetBy(dx: -head.width * 0.15, dy: -head.height * 0.15))
        }

        // 4. Render the masked frame
        var image = CIImage(cvPixelBuffer: pb)
        if !masks.isEmpty {
            let scale = max(14.0, Double(width) / 40.0)
            let pixellated = image.clampedToExtent()
                .applyingFilter("CIPixellate", parameters: [kCIInputScaleKey: scale])
            for m in masks {
                let r = Self.ciRect(m, size: size).intersection(image.extent)
                if r.isNull || r.isEmpty { continue }
                image = pixellated.cropped(to: r).composited(over: image)
            }
        }
        guard let cg = ciContext.createCGImage(image, from: CGRect(origin: .zero, size: size)) else { return }
        DispatchQueue.main.async { [weak self] in
            CATransaction.begin()
            CATransaction.setDisableActions(true)
            self?.displayLayer?.contents = cg
            CATransaction.commit()
        }

        // 5. Crops for the server (taken from the masked image only)
        if flags.sendCrops { sendCrops(snaps, from: cg) }
        if flags.hostScan, ts - lastHostTS > 3.0 {
            lastHostTS = ts
            if let jpeg = UIImage(cgImage: cg).jpegData(compressionQuality: 0.75) { onHostFrame?(jpeg) }
        }

        if doScene, let results = sceneRequest.results as? [VNClassificationObservation] {
            let ignore: Set<String> = ["outdoor", "structure", "material", "interior_room", "people", "adult"]
            let labels = results
                .filter { $0.confidence > 0.3 && !ignore.contains($0.identifier) }
                .prefix(5)
                .map { "\($0.identifier.replacingOccurrences(of: "_", with: " ").uppercased()) \(String(format: "%.2f", $0.confidence))" }
            onScene?(Array(labels))
        }

        onFrame?(FrameOutput(tracks: snaps, platesMasked: platesMasked, facesMasked: facesMasked,
                             fps: fpsEMA, imageSize: size))
    }

    private func updateMasks(_ snaps: [TrackSnapshot]) {
        var rects: [CGRect] = []
        let faces = (faceRequest.results as? [VNFaceObservation]) ?? []
        for f in faces {
            let r = Self.topLeft(f.boundingBox)
            rects.append(r.insetBy(dx: -r.width * 0.4, dy: -r.height * 0.4))
        }
        let vehicles = snaps.filter { $0.kind == .vehicle }.map { $0.rect.insetBy(dx: -0.02, dy: -0.02) }
        var plates = 0
        for t in (textRequest.results as? [VNTextObservation]) ?? [] {
            let r = Self.topLeft(t.boundingBox)
            let c = CGPoint(x: r.midX, y: r.midY)
            if vehicles.contains(where: { $0.contains(c) }) {
                rects.append(r.insetBy(dx: -r.width * 0.35, dy: -r.height * 0.6))
                plates += 1
            }
        }
        platesMasked = plates
        facesMasked = faces.count
        maskHistory.append(rects)
        if maskHistory.count > 2 { maskHistory.removeFirst() }
    }

    private func sendCrops(_ snaps: [TrackSnapshot], from cg: CGImage) {
        for s in snaps where s.kind == .vehicle && s.age > 0.3 {
            guard let t = tracker.track(id: s.id), t.hits >= 6, t.cropCount < 2 else { continue }
            let area = s.rect.width * s.rect.height
            let inside = s.rect.minX > 0.01 && s.rect.maxX < 0.99 && s.rect.minY > 0.01 && s.rect.maxY < 0.99
            let firstShot = t.cropCount == 0 && area > 0.012 && inside
            let betterShot = t.cropCount == 1 && area > t.cropArea * 2.5 && inside
            guard firstShot || betterShot else { continue }
            let box = s.rect.insetBy(dx: -s.rect.width * 0.08, dy: -s.rect.height * 0.08)
            let px = CGRect(x: box.minX * CGFloat(cg.width), y: box.minY * CGFloat(cg.height),
                            width: box.width * CGFloat(cg.width), height: box.height * CGFloat(cg.height))
                .integral
                .intersection(CGRect(x: 0, y: 0, width: cg.width, height: cg.height))
            guard let crop = cg.cropping(to: px) else { continue }
            let img = UIImage(cgImage: crop)
            guard let jpeg = img.jpegData(compressionQuality: 0.85) else { continue }
            t.cropCount += 1
            t.cropArea = area
            onCrop?(s, jpeg, img)
        }
    }

    // MARK: geometry helpers

    /// Vision (origin bottom-left) → normalized top-left rect.
    static func topLeft(_ r: CGRect) -> CGRect {
        CGRect(x: r.minX, y: 1 - r.maxY, width: r.width, height: r.height)
    }

    /// Normalized top-left rect → Core Image pixel rect (origin bottom-left).
    static func ciRect(_ r: CGRect, size: CGSize) -> CGRect {
        CGRect(x: r.minX * size.width, y: (1 - r.maxY) * size.height,
               width: r.width * size.width, height: r.height * size.height)
    }
}
