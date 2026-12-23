import AVFoundation
import CoreImage
import CoreML
import UIKit
import Vision

/// Supplies the thresholds the Ultralytics Core ML NMS pipeline expects as inputs.
final class ThresholdProvider: MLFeatureProvider {
    private let values: [String: MLFeatureValue]
    init(iou: Double = 0.45, confidence: Double = 0.3) {
        values = ["iouThreshold": MLFeatureValue(double: iou),
                  "confidenceThreshold": MLFeatureValue(double: confidence)]
    }
    var featureNames: Set<String> { Set(values.keys) }
    func featureValue(for featureName: String) -> MLFeatureValue? { values[featureName] }
}

/// Camera → object detection → tracking → verification → privacy masking → display.
/// Everything except the final hand-off runs on one serial queue.
final class CameraPipeline: NSObject, AVCaptureVideoDataOutputSampleBufferDelegate,
    AVCaptureDepthDataOutputDelegate {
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
    // No colour management: the frame is only passed through, pixelated and scaled (much cheaper).
    private let ciContext = CIContext(options: [.cacheIntermediates: false, .workingColorSpace: NSNull()])
    /// Accurate (YOLO26l) and fast (YOLO26s) detector, each as full-frame and zoom-tile request.
    private var accurate: (full: VNCoreMLRequest, tile: VNCoreMLRequest)?
    private var fast: (full: VNCoreMLRequest, tile: VNCoreMLRequest)?
    private var detectRequest: VNCoreMLRequest?
    private var tileRequest: VNCoreMLRequest?
    /// Zoom tile (normalized, top-left origin, 9:16 like the frame): far objects near the horizon
    /// are seen about 1.7 times larger here.
    static let tile = CGRect(x: 0.2, y: 0.22, width: 0.6, height: 0.6)
    /// In every eighth frame the tile looks at the centre, the left, the centre, the right. Until December 2026 it stayed in the centre
    /// and took every fourth frame. Of 13 orders tried on the same videos (tools/mot/score.py, mode "beats") this one found more people
    /// with fewer wrong boxes and was the best that lost nobody far away in the videos only checked; it costs no extra computing.
    static let tiles = [tile, CGRect(x: 0, y: 0.22, width: 0.6, height: 0.6), tile, CGRect(x: 0.4, y: 0.22, width: 0.6, height: 0.6)]
    private var detMsEMA: Double = 0
    /// Whole frame processing time (ms) – drives the automatic load control.
    private var frameMsEMA: Double = 0
    private var zoomCount = 0
    private var slotCount = 0
    private var sceneCount = 0
    private var heavy = false
    /// Requested energy level (set from AppState) and the one applied to the camera.
    private var power = PowerLevel.balanced
    private var appliedPower: PowerLevel?
    private var lean: Bool { heavy || power.saving }
    private var usingFast = false
    private var autoFast = false
    private var fovDeg: Double = 0
    private let faceRequest = VNDetectFaceRectanglesRequest()
    /// Second look at a part of the picture: small faces, and faces without a person.
    private let faceZoomRequest = VNDetectFaceRectanglesRequest()
    private var faceTurn = 0
    /// Upper-body detector (default mode): finds people even when only head and torso are visible.
    private let humanRequest = VNDetectHumanRectanglesRequest()
    /// Full-body detector: finds whole people further away.
    private let humanFullRequest: VNDetectHumanRectanglesRequest = {
        let r = VNDetectHumanRectanglesRequest()
        r.upperBodyOnly = false
        return r
    }()
    private let textRequest: VNDetectTextRectanglesRequest = {
        let r = VNDetectTextRectanglesRequest()
        r.reportCharacterBoxes = false
        return r
    }()
    private let sceneRequest = VNClassifyImageRequest()
    private let poseRequest = VNDetectHumanBodyPoseRequest()
    private let verifyRequest = VNClassifyImageRequest()
    /// Is a "person" that fills much of the picture only the user's own hand?
    private let handPoseRequest: VNDetectHumanHandPoseRequest = {
        let r = VNDetectHumanHandPoseRequest()
        r.maximumHandCount = 1
        return r
    }()
    private var handChecks: [Int: (time: Double, votes: Int)] = [:]
    /// Large faces without a person around them, with the number of rounds they were seen in a row.
    private var doubtfulFaces: [(rect: CGRect, real: Bool, time: Double)] = []
    private let tracker = ObjectTracker()
    private let security = SecurityEngine()
    /// Optional open-vocabulary model for objects in hands (weapons, headphones, ...), built by CI if possible.
    private var handRequest: VNCoreMLRequest?
    private var lastHandDets: [Detection] = []
    /// Detections from the zoom on each person, per person and model, with time.
    private var personDets: [String: (time: Double, dets: [Detection])] = [:]
    /// Fast COCO model on a person crop (knife, scissors, bat, phone, bottle ...).
    private var cropRequest: VNCoreMLRequest?
    /// Own weapon finder (tools/weapons/train_pc.py), the second opinion next to `handRequest`. The app works without it.
    private var weaponRequest: VNCoreMLRequest?
    /// Own small plate finder (tools/models/plates.pt), run on the vehicle boxes in turn.
    private var plateRequest: VNCoreMLRequest?
    /// Own face finder (tools/faces): only says where a face is, so that it can be covered. The app works without it.
    private var faceFinder: VNCoreMLRequest?
    /// Plates per vehicle track, relative to the vehicle box, so they move with it between checks.
    private struct PlateState {
        var rels: [CGRect] = []
        var seen: Double = -10
        var checked: Double = -10
        var checks = 0
    }
    private var plates: [Int: PlateState] = [:]
    // Night mode
    private var night = false
    private var darkRun = 0
    private var brightRun = 0
    /// Average brightness of the raw picture (smoothed) and the brightening made for it.
    private var meanEMA = 0.2
    private var cubeGain = 0.0
    private var cubeData = Data()
    private var exposure = ExposureControl()
    private var limitedExposure = false
    private var lastExposureTS: Double = 0
    private weak var captureDevice: AVCaptureDevice?
    private var lastZones: [Zone] = []
    // LiDAR (Pro models, opt-in)
    private let depthOutput = AVCaptureDepthDataOutput()
    private var latestDepth: CVPixelBuffer?
    private var depthRotated = false
    private var lidarActive = false
    private lazy var ironbow: CIImage = CameraPipeline.gradient([
        (0.0, (0.0, 0.0, 0.05)), (0.25, (0.35, 0.0, 0.55)), (0.5, (0.85, 0.1, 0.25)),
        (0.7, (1.0, 0.5, 0.0)), (0.9, (1.0, 0.9, 0.2)), (1.0, (1.0, 1.0, 1.0)),
    ])
    private lazy var depthRamp: CIImage = CameraPipeline.gradient([
        (0.0, (1.0, 0.1, 0.1)), (0.25, (1.0, 0.8, 0.0)), (0.5, (0.2, 1.0, 0.3)),
        (0.75, (0.0, 0.6, 1.0)), (1.0, (0.2, 0.0, 0.6)),
    ])

    private var configured = false
    private var frameIndex = 0
    private var lastTS: Double = 0
    private var fpsEMA: Double = 0
    private var focalPx: Double = 1000
    private var lastSceneTS: Double = 0
    private var lastHostTS: Double = 0
    private var lastLiveTS: Double = 0
    private let liveQueue = DispatchQueue(label: "spotter.live", qos: .utility)
    /// Masked picture for the control room on the PC (small JPEG).
    /// Masked picture, and what was marked in it at that moment (for the control room and its watchdog).
    var onLivePicture: ((Data, [TrackSnapshot], [HeldItem], ViewMode) -> Void)?
    /// Face / plate masks from the last two detection rounds (normalized, top-left origin).
    private var maskHistory: [[PrivacyMask]] = []
    private var cameraMotion = CameraMotion()
    private var sceneCut = SceneCut()
    private var cutTime = -10.0
    private var small = SmallFrame()
    private var platesMasked = 0
    private var facesMasked = 0
    private var crowd = CrowdInfo()
    /// Share of strong-blue pixels per frame (for blue-light flashing), newest last.
    private var blueSeries: [Double] = []
    private var blueFlash = false

    private let frameLock = NSLock()
    private var latestFrame: CGImage?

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
                    self.watchSession()
                    self.applyPower()
                }
                self.wanted = true
                if !self.session.isRunning { self.session.startRunning() }
            }
        }
    }

    func stop() {
        queue.async {
            self.wanted = false
            if self.session.isRunning { self.session.stopRunning() }
        }
    }

    /// The camera should be running (to start it again after an error of the camera service or an interruption).
    private var wanted = false

    private func watchSession() {
        let c = NotificationCenter.default
        c.addObserver(forName: .AVCaptureSessionRuntimeError, object: session, queue: nil) { [weak self] _ in
            self?.onStatus?("KAMERA STARTET NEU")
            self?.resume(after: 0.7)
        }
        c.addObserver(forName: .AVCaptureSessionInterruptionEnded, object: session, queue: nil) { [weak self] _ in self?.resume(after: 0.2) }
    }

    private func resume(after s: Double) {
        queue.asyncAfter(deadline: .now() + s) {
            guard self.wanted else { return }
            if !self.session.isRunning { self.session.startRunning() }
            if self.session.isRunning { self.onStatus?("") }
        }
    }

    func setPower(_ p: PowerLevel) {
        queue.async { self.power = p; self.applyPower() }
    }

    /// Energy saving: 720p instead of 1080p and a frame-rate cap (fewer frames = less of everything).
    private func applyPower() {
        guard configured, appliedPower != power, let d = captureDevice else { return }
        appliedPower = power
        if !lidarActive {
            let preset: AVCaptureSession.Preset = power.saving ? .hd1280x720 : .hd1920x1080
            if session.sessionPreset != preset, session.canSetSessionPreset(preset) {
                session.beginConfiguration()
                session.sessionPreset = preset
                session.commitConfiguration()
            }
        }
        let fps = Double(power.fps)
        if (try? d.lockForConfiguration()) != nil {
            if d.activeFormat.videoSupportedFrameRateRanges.contains(where: { $0.minFrameRate <= fps && fps <= $0.maxFrameRate }) {
                d.activeVideoMinFrameDuration = CMTime(value: 1, timescale: CMTimeScale(power.fps))
            }
            d.unlockForConfiguration()
        }
        if usingFast != (!flags.detectMax || autoFast || power.saving) { selectModel() }
    }

    /// Hide a track for good (e.g. the server says the crop is not a vehicle).
    func reject(trackId: Int) {
        queue.async { self.tracker.track(id: trackId)?.rejected = true }
    }

    #if DEBUG
    /// Still picture for the UI test in the simulator.
    func showDemo(_ cg: CGImage) {
        frameLock.lock()
        latestFrame = cg
        frameLock.unlock()
        show(cg)
    }
    #endif

    /// Main thread: puts a masked picture on the screen.
    func show(_ cg: CGImage) {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        displayLayer?.contents = cg
        CATransaction.commit()
    }

    /// Crop of the newest masked frame (for the dossier / search).
    func cropLatest(_ rect: CGRect) -> UIImage? {
        frameLock.lock()
        let frame = latestFrame
        frameLock.unlock()
        guard let cg = frame else { return nil }
        let box = rect.insetBy(dx: -rect.width * 0.08, dy: -rect.height * 0.08)
        let px = CGRect(x: box.minX * CGFloat(cg.width), y: box.minY * CGFloat(cg.height),
                        width: box.width * CGFloat(cg.width), height: box.height * CGFloat(cg.height))
            .integral
            .intersection(CGRect(x: 0, y: 0, width: cg.width, height: cg.height))
        guard !px.isEmpty, let crop = cg.cropping(to: px) else { return nil }
        return Self.detached(crop)
    }

    /// Small copy with its own memory. A crop alone keeps the whole camera picture (3.7 MB) alive.
    private static func detached(_ cg: CGImage, longest: CGFloat = 480) -> UIImage {
        let k = min(1, longest / CGFloat(max(cg.width, cg.height)))
        let size = CGSize(width: max(1, (CGFloat(cg.width) * k).rounded()), height: max(1, (CGFloat(cg.height) * k).rounded()))
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        format.opaque = true
        return UIGraphicsImageRenderer(size: size, format: format).image { _ in UIImage(cgImage: cg).draw(in: CGRect(origin: .zero, size: size)) }
    }

    private static func requests(_ name: String) -> (full: VNCoreMLRequest, tile: VNCoreMLRequest)? {
        guard let url = Bundle.main.url(forResource: name, withExtension: "mlmodelc") else { return nil }
        let cfg = MLModelConfiguration()
        cfg.computeUnits = .all
        guard let ml = try? MLModel(contentsOf: url, configuration: cfg),
              let vn = try? VNCoreMLModel(for: ml) else { return nil }
        // Low bar here on purpose: the tracker collects evidence over several frames.
        vn.featureProvider = ThresholdProvider(iou: 0.5, confidence: 0.22)
        let full = VNCoreMLRequest(model: vn)
        full.imageCropAndScaleOption = .scaleFill
        let tile = VNCoreMLRequest(model: vn)
        tile.imageCropAndScaleOption = .scaleFill
        // Vision's region of interest has its origin bottom-left.
        tile.regionOfInterest = CGRect(x: CameraPipeline.tile.minX, y: 1 - CameraPipeline.tile.maxY,
                                       width: CameraPipeline.tile.width, height: CameraPipeline.tile.height)
        return (full, tile)
    }

    private func loadModel() {
        accurate = Self.requests("detector")
        fast = Self.requests("detector_fast")
        if let url = Bundle.main.url(forResource: "detector_fast", withExtension: "mlmodelc")
            ?? Bundle.main.url(forResource: "detector", withExtension: "mlmodelc"),
           let ml = try? MLModel(contentsOf: url), let vn = try? VNCoreMLModel(for: ml) {
            // Low, because "nobody there" must be a safe answer; things in hands need 0.35 anyway (SecurityEngine).
            vn.featureProvider = ThresholdProvider(iou: 0.5, confidence: 0.15)
            let r = VNCoreMLRequest(model: vn)
            r.imageCropAndScaleOption = .scaleFill
            cropRequest = r
        }
        if accurate == nil && fast == nil {
            onStatus?("MODELL FEHLT (detector.mlmodelc)")
            return
        }
        selectModel()
        if let url = Bundle.main.url(forResource: "weapons", withExtension: "mlmodelc", subdirectory: "Extra"),
           let ml = try? MLModel(contentsOf: url), let vn = try? VNCoreMLModel(for: ml) {
            vn.featureProvider = ThresholdProvider(iou: 0.45, confidence: 0.05)      // weak finds count a little, see WeaponEvidence
            let r = VNCoreMLRequest(model: vn)
            r.imageCropAndScaleOption = .scaleFill
            weaponRequest = r
        }
        if let url = Bundle.main.url(forResource: "plates", withExtension: "mlmodelc", subdirectory: "Extra"),
           let ml = try? MLModel(contentsOf: url), let vn = try? VNCoreMLModel(for: ml) {
            vn.featureProvider = ThresholdProvider(iou: 0.45, confidence: Self.plateConf)
            let r = VNCoreMLRequest(model: vn)
            r.imageCropAndScaleOption = .scaleFill
            plateRequest = r
        }
        if let url = Bundle.main.url(forResource: "faces", withExtension: "mlmodelc", subdirectory: "Extra"),
           let ml = try? MLModel(contentsOf: url), let vn = try? VNCoreMLModel(for: ml) {
            vn.featureProvider = ThresholdProvider(iou: 0.45, confidence: Self.faceConf)
            let r = VNCoreMLRequest(model: vn)
            r.imageCropAndScaleOption = .scaleFill
            faceFinder = r
        }
        // Optional second model; the app works without it (then only COCO classes are recognised in hands).
        if let url = Bundle.main.url(forResource: "handheld", withExtension: "mlmodelc", subdirectory: "Extra"),
           let ml = try? MLModel(contentsOf: url),
           let vn = try? VNCoreMLModel(for: ml) {
            // Weak finds count too, but only a little (WeaponEvidence); harmless things need 0.35 (SecurityEngine).
            vn.featureProvider = ThresholdProvider(iou: 0.45, confidence: 0.05)
            let req = VNCoreMLRequest(model: vn)
            req.imageCropAndScaleOption = .scaleFill
            handRequest = req
        }
    }

    /// Accurate model unless switched off in the settings or the phone is too slow for it.
    private func selectModel() {
        let wantFast = !flags.detectMax || autoFast || power.saving
        let pick = (wantFast ? fast : accurate) ?? accurate ?? fast
        usingFast = pick.map { p in fast.map { $0.full === p.full } ?? false } ?? false
        detectRequest = pick?.full
        tileRequest = pick?.tile
        ObjectTracker.tuning = usingFast ? ObjectTracker.fast : ObjectTracker.accurate
    }

    /// LiDAR camera with a ~720p video format that also delivers depth, if this iPhone has one.
    private func setUpLidar() -> AVCaptureDevice? {
        guard let d = AVCaptureDevice.default(.builtInLiDARDepthCamera, for: .video, position: .back) else { return nil }
        let candidates = d.formats.filter { !$0.supportedDepthDataFormats.isEmpty }
        func dims(_ f: AVCaptureDevice.Format) -> CMVideoDimensions {
            CMVideoFormatDescriptionGetDimensions(f.formatDescription)
        }
        guard let fmt = candidates.min(by: { a, b in
            let da = dims(a), db = dims(b)
            let sa = abs(Int(da.width) - 1280) + (da.width * 9 == da.height * 16 ? 0 : 200)
            let sb = abs(Int(db.width) - 1280) + (db.width * 9 == db.height * 16 ? 0 : 200)
            return sa < sb
        }) else { return nil }
        let depthFormats = fmt.supportedDepthDataFormats.filter {
            let t = CMFormatDescriptionGetMediaSubType($0.formatDescription)
            return t == kCVPixelFormatType_DepthFloat32 || t == kCVPixelFormatType_DepthFloat16
        }
        guard let dfmt = depthFormats.max(by: { dims($0).width < dims($1).width }) else { return nil }
        do {
            try d.lockForConfiguration()
            d.activeFormat = fmt
            d.activeDepthDataFormat = dfmt
            d.unlockForConfiguration()
        } catch {
            return nil
        }
        fovDeg = Double(fmt.videoFieldOfView)
        return d
    }

    private func configure() {
        session.beginConfiguration()
        defer { session.commitConfiguration() }
        var chosen: AVCaptureDevice?
        if flags.useLidar, let d = setUpLidar() {
            session.sessionPreset = .inputPriority
            chosen = d
            lidarActive = true
        } else {
            // 1080p gives the zoom tile real detail; the display is scaled down to 720p.
            session.sessionPreset = session.canSetSessionPreset(.hd1920x1080) ? .hd1920x1080 : .hd1280x720
            chosen = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .back)
        }
        guard let device = chosen, let input = try? AVCaptureDeviceInput(device: device),
              session.canAddInput(input) else {
            onStatus?("KEINE KAMERA")
            return
        }
        session.addInput(input)
        captureDevice = device
        if device.isLowLightBoostSupported, (try? device.lockForConfiguration()) != nil {
            device.automaticallyEnablesLowLightBoostWhenAvailable = true
            device.unlockForConfiguration()
        }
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
        if lidarActive {
            depthOutput.isFilteringEnabled = true
            depthOutput.alwaysDiscardsLateDepthData = true
            if session.canAddOutput(depthOutput) {
                session.addOutput(depthOutput)
                depthOutput.setDelegate(self, callbackQueue: queue)
                if #available(iOS 17.0, *), let c = depthOutput.connection(with: .depthData),
                   c.isVideoRotationAngleSupported(90) {
                    c.videoRotationAngle = 90
                    depthRotated = true
                }
            } else {
                lidarActive = false
            }
        } else {
            // Horizontal FOV of the sensor = vertical FOV of the portrait image.
            fovDeg = Double(device.activeFormat.videoFieldOfView)
        }
    }

    func depthDataOutput(_ output: AVCaptureDepthDataOutput, didOutput depthData: AVDepthData,
                         timestamp: CMTime, connection: AVCaptureConnection) {
        let d = depthData.depthDataType == kCVPixelFormatType_DepthFloat32
            ? depthData : depthData.converting(toDepthDataType: kCVPixelFormatType_DepthFloat32)
        latestDepth = d.depthDataMap
    }

    // MARK: per frame

    func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer,
                       from connection: AVCaptureConnection) {
        guard let pb = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        let frameStart = CACurrentMediaTime()
        defer {
            let ms = (CACurrentMediaTime() - frameStart) * 1000
            frameMsEMA = frameMsEMA == 0 ? ms : frameMsEMA * 0.95 + ms * 0.05
            // Load control with hysteresis: above ~24 fps worth of work, skip the extras.
            if !heavy && frameMsEMA > 42 { heavy = true }
            if heavy && frameMsEMA < 30 { heavy = false }
        }
        let ts = CMTimeGetSeconds(CMSampleBufferGetPresentationTimeStamp(sampleBuffer))
        let dt = lastTS > 0 ? max(0.005, min(0.5, ts - lastTS)) : 1.0 / 30.0
        lastTS = ts
        fpsEMA = fpsEMA == 0 ? 1 / dt : fpsEMA * 0.9 + (1 / dt) * 0.1
        frameIndex += 1

        let width = CVPixelBufferGetWidth(pb)
        let height = CVPixelBufferGetHeight(pb)
        let size = CGSize(width: width, height: height)
        // Focal length in pixels of this buffer (the long side spans the sensor's horizontal FOV).
        if fovDeg > 1 { focalPx = Double(max(width, height)) / 2 / tan(fovDeg * .pi / 360.0) }
        // Display and masking run at ≤ 1280 px on the long side (same look and cost as before).
        let ds = min(1.0, 1280.0 / Double(max(width, height)))
        let dispSize = CGSize(width: (Double(width) * ds).rounded(), height: (Double(height) * ds).rounded())
        let wantFast = !flags.detectMax || autoFast || power.saving
        if wantFast != usingFast && (wantFast ? fast : accurate) != nil { selectModel() }

        let raw = CIImage(cvPixelBuffer: pb)
        // Camera pan since the last frame: boxes, joints and masks move along before anything else happens.
        takeSmall(raw, size: size)
        let grey = small.gray()
        let pan = cameraMotion.update(grey)
        tracker.moveScene(dx: pan.dx, dy: pan.dy)
        security.moveScene(dx: pan.dx, dy: pan.dy)
        if pan.dx != 0 || pan.dy != 0 {
            maskHistory = maskHistory.map { $0.map { PrivacyMask(rect: $0.rect.offsetBy(dx: pan.dx, dy: pan.dy), round: $0.round) } }
            personDets = personDets.mapValues { old in
                (old.time, old.dets.map { Detection(rect: $0.rect.offsetBy(dx: pan.dx, dy: pan.dy), label: $0.label, conf: $0.conf) })
            }
        }
        // Another scene from one picture to the next (a film on a screen). While the phone itself turns fast, everything changes anyway.
        var cut = sceneCut.update(grey, pan: pan)
        if flags.turnRate > 1.2 { cut = nil }
        if let area = cut { forgetScene(area) }

        // 1. Exactly one big model run per frame, in turn: the zoom on a person in every fourth frame, the zoom tile in every
        // eighth, otherwise the full frame. The Kalman filter carries the boxes in between.
        let people = Array(tracker.tracks
            .filter { $0.kind == .person && $0.published && !$0.rejected && !$0.noPerson && !$0.duplicate && $0.misses <= 2 }
            .sorted { $0.area > $1.area }
            .prefix(3))
        let odd = frameIndex % 2 == 1
        let zoomTurn = (frameIndex / 2) % 2 == 1
        // After a cut the whole picture comes first, and everything that finds faces.
        let zoomSlot = odd && (zoomTurn || tileRequest == nil) && cut == nil
        // Some of the close looks go to the scene: a firearm without a person. More often at a first sign.
        // The own weapon finder learned from close looks at people; on whole scenes it is wrong more often.
        let sceneReq = handRequest ?? weaponRequest
        if zoomSlot { slotCount += 1 }
        let hint = security.looseSuspect != nil
        let doSceneLook = zoomSlot && sceneReq != nil && slotCount % (people.isEmpty ? (hint ? 1 : 2) : (hint ? 2 : 4)) == 0
        let doHand = zoomSlot && !doSceneLook && !people.isEmpty
        // Also when saving energy: it takes the place of a full-frame run, so it costs nothing extra.
        let doTile = frameIndex % 8 == 1 && cut == nil && !doHand && !doSceneLook && tileRequest != nil
        let tile = Self.tiles[(frameIndex / 8) % 4]
        if doTile { tileRequest?.regionOfInterest = CGRect(x: tile.minX, y: 1 - tile.maxY, width: tile.width, height: tile.height) }
        let doFull = !odd || (!doHand && !doTile && !doSceneLook)

        // Apple's checks only when there is something for them to do.
        var requests: [VNRequest] = []
        let anyPerson = tracker.tracks.contains { $0.kind == .person && !$0.rejected }
        let unconfirmedPerson = tracker.tracks.contains { $0.kind == .person && $0.verified != true && $0.hits >= 2 }
        let anyVehicle = tracker.tracks.contains { $0.kind == .vehicle && !$0.rejected }
        let doMask = frameIndex % 3 == 0 || cut != nil
        if doMask {
            requests.append(faceRequest)                          // faces: always (privacy)
            if anyVehicle { requests.append(textRequest) }        // plates
            if anyPerson || cut != nil { requests.append(humanRequest) } // confirmation and crowd
            if unconfirmedPerson { requests.append(humanFullRequest) }
        }
        let doScene = ts - lastSceneTS > 2.0
        if doScene { requests.append(sceneRequest); lastSceneTS = ts }
        let poseEvery = lean ? 4 : 3
        let doPose = frameIndex % poseEvery == 1 && tracker.tracks.contains { $0.kind == .person && $0.hits >= 3 }
        if doPose { requests.append(poseRequest) }
        tracker.range.gravity = flags.gravity
        if let g = flags.gravity {
            let f = focalPx
            tracker.horizon = { Plausibility.horizon(gx: g.x, gy: g.y, gz: g.z, x: $0, focalPx: f,
                                                     width: Double(width), height: Double(height)) }
        } else {
            tracker.horizon = nil
        }
        let handler = VNImageRequestHandler(cvPixelBuffer: pb, orientation: .up, options: [:])
        let t0 = CACurrentMediaTime()
        let fullReq = doFull ? detectRequest : nil, tileReq = doTile ? tileRequest : nil
        var detReqs: [VNRequest] = []
        if let d = fullReq { detReqs.append(d) }
        if let t = tileReq { detReqs.append(t) }
        try? handler.perform(detReqs)
        let ms = (CACurrentMediaTime() - t0) * 1000 / Double(max(1, detReqs.count))
        if !detReqs.isEmpty {
            detMsEMA = detMsEMA == 0 ? ms : detMsEMA * 0.95 + ms * 0.05
        }
        if !usingFast && fast != nil && frameIndex > 150 && (detMsEMA > 45 || (heavy && detMsEMA > 32)) {
            autoFast = true      // phone too slow for the accurate model
            selectModel()
        }
        try? handler.perform(requests)

        let fullDets: [Detection] = Self.detections(fullReq?.results, calibrated: true)
        let tileDets: [Detection] = doTile ? Self.detections(tileReq?.results, calibrated: true).compactMap { d in
            // Tile result → full-frame coordinates; boxes cut by the tile edge are left to the full frame, unless the frame ends there, too.
            let r = CGRect(x: tile.minX + d.rect.minX * tile.width, y: tile.minY + d.rect.minY * tile.height,
                           width: d.rect.width * tile.width, height: d.rect.height * tile.height)
            let e: CGFloat = 0.008
            if (d.rect.minX < e && tile.minX > 0) || d.rect.minY < e || (d.rect.maxX > 1 - e && tile.maxX < 0.999) || d.rect.maxY > 1 - e { return nil }
            return Detection(rect: r, label: d.label, conf: d.conf)
        } : []
        let all = ObjectTracker.merge(fullDets + tileDets).map { d -> Detection in
            guard ObjectTracker.kind(for: d.label) != nil else { return d }
            var c = d
            c.look = small.look(d.rect)
            return c
        }

        var looks: [HandLook] = []
        if doHand {
            zoomCount += 1
            // In turn: own weapon finder, finder that searches by words (both see different things), normal detector.
            var models: [(String, VNCoreMLRequest, Double)] = []
            if let r = weaponRequest ?? handRequest { models.append((weaponRequest != nil ? "w" : "h", r, 448.0 / 800.0)) }
            if let r = handRequest { models.append(("h", r, 448.0 / 800.0)) }
            if let r = cropRequest { models.append(("c", r, 576.0 / 1024.0)) }
            if !models.isEmpty {
                let (tag, req, aspect) = models[zoomCount % models.count]
                // Every second look goes to somebody with first signs of a weapon, so the answer comes fast.
                let suspects = people.filter { security.suspects.contains($0.id) }
                var p = zoomCount % 2 == 0 && !suspects.isEmpty ? suspects[(zoomCount / 2) % suspects.count]
                                                                : people[(zoomCount / models.count) % people.count]
                // The normal detector also answers whether there is anybody at all.
                if tag == "c", let q = unprovenPerson(time: ts) { p = q }
                let roi = Self.personROI(p.rect, aspect: aspect, size: size)
                req.regionOfInterest = CGRect(x: roi.minX, y: 1 - roi.maxY, width: roi.width, height: roi.height)
                try? handler.perform([req])
                let found = Self.detections(req.results).map { d in
                    Detection(rect: CGRect(x: roi.minX + d.rect.minX * roi.width, y: roi.minY + d.rect.minY * roi.height,
                                           width: d.rect.width * roi.width, height: d.rect.height * roi.height),
                              label: d.label, conf: d.conf)
                }
                if tag == "c" { proveBody(p, looks: found, time: ts) }
                let dets = found.filter { $0.label != "person" }
                personDets["\(p.id)-\(tag)"] = (ts, dets)
                looks.append(HandLook(person: p.id, model: tag, dets: dets))
            }
        }
        if doSceneLook, let req = sceneReq {
            // At a first sign both finders look at it in turn; an alarm without a person needs both.
            let own = handRequest != nil && hint && sceneCount % 2 == 0 ? weaponRequest : nil
            looks.append(sceneLook(own ?? req, model: own != nil || handRequest == nil ? "w" : "h", handler: handler))
        }
        personDets = personDets.filter { ts - $0.value.time < 1.5 }
        lastHandDets = personDets.values.flatMap { $0.dets }

        // 2. Tracking (accessories are attached to people afterwards)
        // Tracks outside the area that was searched this frame are only predicted, not counted as missed.
        let coverage = doFull ? CGRect(x: 0, y: 0, width: 1, height: 1) : (doTile ? tile : .zero)
        var snaps = tracker.update(all, time: ts, dt: dt, focalPx: focalPx,
                                   frameHeightPx: Double(height), frameWidthPx: Double(width),
                                   egoSpeed: flags.egoSpeed, coverage: coverage)

        // 3. Independent checks against false detections
        var changed = false
        if doMask || doPose { changed = verifyPeople(useHumans: doMask, usePose: doPose) || changed }
        if doMask { changed = findOwnHands(handler: handler, time: ts) || changed }
        changed = verifyObjects(handler: handler, size: size) || changed
        let original = night && flags.autoNight ? brightened(raw) : raw
        if frameIndex % 10 == 0 { describePeople() }
        attachAccessories(all, time: ts)
        if doPose { assignPoses(time: ts) }
        if doMask { updateCrowd() }
        var luma: (mean: Double, edge: Double)?
        if frameIndex % 2 == 0 {
            // Measured on the raw image, so the brightening does not switch night mode off again.
            let l = small.light()
            updateBlueLight(l.blue)
            luma = (l.mean, l.edge)
            updateNight(l.mean, glare: l.glare, time: ts)
        }
        if lidarActive { measureLidar(time: ts) }
        if changed || doPose || lidarActive || frameIndex % 10 == 0 {
            snaps = tracker.snapshots(time: ts, egoSpeed: flags.egoSpeed)
        }

        // 3b. Security rules (zones, loitering, bags, falls, objects in hands, tamper)
        let zones = flags.zones
        if zones != lastZones {
            lastZones = zones
            security.resetZones()
        }
        let (secFrame, perTrack) = security.process(
            tracks: tracker.tracks, detections: all, handDetections: lastHandDets, looks: looks, time: ts,
            armed: flags.armed, zones: zones, strict: flags.strict, luma: luma, bothFinders: weaponRequest != nil && handRequest != nil)
        for i in snaps.indices {
            if let sec = perTrack[snaps[i].id] { snaps[i].sec = sec }
        }

        // 4. Privacy masks: plates (own finder, plus text on vehicles), faces, heads of people
        if let req = plateRequest { findPlates(req, handler: handler, time: ts, frame: size) }
        if doMask { updateMasks(snaps, people: all.filter { $0.label == "person" }.map { $0.rect }, frame: size, handler: handler) }
        var masks = maskHistory.flatMap { $0 } + plateMasks(time: ts)
        let faceMasks = masks.filter { $0.round }.map { $0.rect }
        // Shown people first; then hidden second boxes, but only where no head is masked yet
        // (two people close together are often taken for one, and the second head stayed open).
        // Nobody has been seen twice right after a cut: for that moment one find is enough.
        if cut != nil { cutTime = ts }
        let fresh = ts - cutTime < 0.4
        let maskPeople = tracker.tracks.filter { $0.kind == .person && $0.hits >= (fresh ? 1 : 2) && !$0.group && !$0.noPerson && stillThere($0, time: ts) }
        let shownPeople = maskPeople.filter { !$0.duplicate }
        func px(_ r: CGRect) -> CGRect { CGRect(x: r.minX * size.width, y: r.minY * size.height, width: r.width * size.width, height: r.height * size.height) }
        let own = HeadRules.ownFace(faces: faceMasks.map(px), people: shownPeople.map { px($0.rect) })
        for (i, t) in shownPeople.enumerated() where !own.contains(i) {
            if let m = Self.headMask(t, size: size, time: ts, fresh: fresh) { masks.append(PrivacyMask(rect: m)) }
        }
        for t in maskPeople where t.duplicate {
            guard let m = Self.headMask(t, size: size, time: ts, hidden: true) else { continue }
            let c = CGPoint(x: m.midX, y: m.midY)
            if !masks.contains(where: { $0.round && $0.rect.contains(c) }) { masks.append(PrivacyMask(rect: m)) }
        }

        // 5. Render the masked frame (at display size)
        let base = ds < 1 ? original.transformed(by: CGAffineTransform(scaleX: dispSize.width / size.width,
                                                                       y: dispSize.height / size.height))
                          : original
        var image = PrivacyMask.apply(masks, to: base, size: dispSize)
        image = applyViewMode(image, gray: base, size: dispSize)
        guard let cg = ciContext.createCGImage(image, from: CGRect(origin: .zero, size: dispSize)) else { return }
        frameLock.lock()
        latestFrame = cg
        frameLock.unlock()
        // 6. Live view and crops for the server (taken from the masked image only)
        if flags.liveToPC, ts - lastLiveTS > (power.saving ? 0.5 : 0.2) {
            lastLiveTS = ts
            let mode = flags.viewMode
            let weapons = snaps.flatMap { $0.sec.holding.filter { $0.threat >= 2 } } + secFrame.loose
            liveQueue.async { [weak self] in
                if let jpeg = Self.livePicture(cg) { self?.onLivePicture?(jpeg, snaps, weapons, mode) }
            }
        }
        if flags.sendCrops { sendCrops(snaps, from: cg) }
        if flags.hostScan, ts - lastHostTS > 3.0 {
            lastHostTS = ts
            if let jpeg = UIImage(cgImage: cg).jpegData(compressionQuality: 0.75) { onHostFrame?(jpeg) }
        }

        if doScene, let results = sceneRequest.results {
            let ignore: Set<String> = ["outdoor", "structure", "material", "interior_room", "people", "adult"]
            let labels = results
                .filter { $0.confidence > 0.3 && !ignore.contains($0.identifier) }
                .prefix(5)
                .map { "\($0.identifier.replacingOccurrences(of: "_", with: " ").uppercased()) \(String(format: "%.2f", $0.confidence))" }
            onScene?(Array(labels))
        }

        onFrame?(FrameOutput(tracks: snaps, platesMasked: platesMasked, facesMasked: facesMasked,
                             fps: fpsEMA, imageSize: dispSize, image: cg, focalPx: focalPx * ds, crowd: crowd,
                             blueFlash: blueFlash, security: secFrame, lidarActive: lidarActive,
                             detMs: detMsEMA, model: usingFast ? "26S" : "26L", night: night && flags.autoNight,
                             debug: flags.debug ? tracker.debugBoxes(time: ts) : [],
                             weaponModel: weaponRequest != nil, gone: tracker.gone))
    }

    /// Unseen for half a second, and the colours at that place are quite different ones: nobody is there whose head needs a mask.
    /// Measured on the test videos: of people who are still there 95 % stay masked by this rule alone (their faces are masked by the
    /// face finders anyway), of places with something else three of four get free at once instead of after one to two seconds.
    private func stillThere(_ t: ObjectTracker.Track, time: Double) -> Bool {
        guard time - t.lastSeen > 0.5, let a = t.appearance, let b = small.look(t.rect) else { return true }
        return a.similarity(b) >= 0.5
    }

    /// Everything remembered from the scene that was there before. Tracks are judged by the next look at the whole picture.
    private func forgetScene(_ area: CGRect) {
        tracker.sceneChanged(in: area)
        security.sceneChanged(in: area)
        maskHistory = maskHistory.map { $0.filter { !SceneCut.hits(area, $0.rect) } }
        personDets = personDets.mapValues { old in (old.time, old.dets.filter { !SceneCut.hits(area, $0.rect) }) }
        doubtfulFaces.removeAll { SceneCut.hits(area, $0.rect) }
    }

    /// Picture for the control room: at most 960 px on the long side.
    private static func livePicture(_ cg: CGImage) -> Data? {
        let k = min(1, 960 / CGFloat(max(cg.width, cg.height)))
        let size = CGSize(width: (CGFloat(cg.width) * k).rounded(), height: (CGFloat(cg.height) * k).rounded())
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        format.opaque = true
        let small = UIGraphicsImageRenderer(size: size, format: format).image { _ in
            UIImage(cgImage: cg).draw(in: CGRect(origin: .zero, size: size))
        }
        return small.jpegData(compressionQuality: 0.55)
    }

    // MARK: verification

    /// Words in Apple's image classifier that count as evidence for a label.
    private static let evidence: [String: Set<String>] = {
        let vehicle: Set<String> = ["car", "cars", "vehicle", "truck", "bus", "automobile", "suv", "van", "minivan",
                                    "jeep", "taxi", "convertible", "sedan", "limousine", "sportscar", "pickup",
                                    "tire", "wheel", "motorsport", "racecar", "motorhome", "rv", "trailer",
                                    "ambulance", "firetruck", "tractor", "motorcycle", "motorbike", "scooter",
                                    "bicycle", "bike", "cycling", "train", "tram", "locomotive", "railway",
                                    "railroad", "streetcar", "parking", "traffic"]
        return [
            "car": vehicle, "truck": vehicle, "bus": vehicle, "motorcycle": vehicle, "bicycle": vehicle,
            "train": ["train", "tram", "locomotive", "railway", "railroad", "streetcar", "subway", "station"],
            "bench": ["bench"],  // chairs, tables and raised beds are no benches
            "dog": ["dog", "canine", "puppy", "animal", "pet"],
            "cat": ["cat", "feline", "kitten", "animal", "pet"],
            "bird": ["bird", "animal", "pigeon", "crow"],
            "horse": ["horse", "equine", "animal", "equestrian"],
            "airplane": ["aircraft", "airplane", "airliner", "jet", "aviation", "airport", "sky", "plane",
                         "helicopter", "glider", "blue_sky", "cloudy", "cloud", "contrail"],
            "kite": ["kite", "sky", "cloud", "paraglider", "parachute", "drone"],
            "traffic light": ["traffic", "signal", "semaphore"],  // street or lamp alone fits every night scene
            "stop sign": ["sign", "signage", "traffic", "street", "road"],
            "fire hydrant": ["hydrant", "street", "sidewalk"],
            "parking meter": ["meter", "parking", "street"],
        ]
    }()

    /// Runs Apple's scene classifier on the box of one unverified vehicle/object per frame.
    /// Only boxes with enough pixels go to the classifier (it is unreliable on tiny crops;
    /// small, far objects are confirmed by the tracker over time instead). Up to two per frame.
    private func verifyObjects(handler: VNImageRequestHandler, size: CGSize) -> Bool {
        let list = lean && frameIndex % 2 == 1 ? [] : tracker.needsVerification(time: lastTS, minWidthPx: 64, minHeightPx: 48,
                                             frameWidthPx: Double(size.width), frameHeightPx: Double(size.height))
        var changed = false
        for t in list.prefix(1) {
            let r = t.rect.insetBy(dx: -t.rect.width * 0.1, dy: -t.rect.height * 0.1)
                .intersection(CGRect(x: 0, y: 0, width: 1, height: 1))
            guard r.width > 0.01, r.height > 0.01 else { continue }
            verifyRequest.regionOfInterest = CGRect(x: r.minX, y: 1 - r.maxY, width: r.width, height: r.height)
            do { try handler.perform([verifyRequest]) } catch { continue }
            if t.label == "train", let other = usingFast ? accurate?.tile ?? cropRequest : cropRequest {
                t.trainSeen = secondOpinion(t, by: other, handler: handler, size: size)
                t.verified = t.trainSeen
                t.verifyArea = t.area
                t.verifyTime = lastTS
                changed = true
                continue
            }
            let words = Self.evidence[t.label] ?? []
            var score: Float = 0
            for obs in verifyRequest.results ?? [] where obs.confidence > 0.02 {
                let tokens = obs.identifier.lowercased().split(separator: "_").map(String.init)
                if tokens.contains(where: { words.contains($0) }) { score = max(score, obs.confidence) }
            }
            // A confident detector result wins over a weak classifier result.
            let ok = score >= 0.08 || (t.meanConf >= 0.75 && score >= 0.02) || t.meanConf >= 0.88
            t.verified = ok
            t.trainSeen = ok
            t.verifyArea = t.area
            t.verifyTime = lastTS
            changed = true
        }
        return changed
    }

    /// The other object finder looks at the place from close up. Measured on 594 pictures of houses, churches, desks and landscapes and
    /// on 76 with real trains (tools/opinions/look.py): it agrees with 96 to 100 % of the real ones and with none of the false ones (four).
    private func secondOpinion(_ t: ObjectTracker.Track, by req: VNCoreMLRequest, handler: VNImageRequestHandler, size: CGSize) -> Bool {
        let w = min(1, max(t.rect.width, t.rect.height) * 1.3)             // same share of width and height: the shape of the model's picture
        let a = CGRect(x: min(1 - w, max(0, t.rect.midX - w / 2)), y: min(1 - w, max(0, t.rect.midY - w / 2)), width: w, height: w)
        req.regionOfInterest = CGRect(x: a.minX, y: 1 - a.maxY, width: a.width, height: a.height)
        guard (try? handler.perform([req])) != nil else { return false }
        return Self.detections(req.results).contains { d in
            let r = CGRect(x: a.minX + d.rect.minX * a.width, y: a.minY + d.rect.minY * a.height, width: d.rect.width * a.width, height: d.rect.height * a.height)
            return d.label == t.label && d.conf >= 0.2 && ObjectTracker.iou(r, t.rect) > 0.4
        }
    }

    /// People count only when Apple's human detector agrees (a hand is not a person).
    /// A person counts as confirmed when Apple's human detector (upper or full body) or the body-pose
    /// detector agrees. Small, far people are also accepted by the tracker after a stable track.
    private func verifyPeople(useHumans: Bool, usePose: Bool) -> Bool {
        var humans: [CGRect] = []
        if useHumans {
            humans = ((humanRequest.results ?? []) + (humanFullRequest.results ?? [])).map { Self.topLeft($0.boundingBox) }
        }
        if useHumans {
            // A face proves a person, also when the close looks were unsure.
            for f in (faceRequest.results ?? []) where f.confidence >= 0.65 {
                let c = CGPoint(x: f.boundingBox.midX, y: 1 - f.boundingBox.midY)
                for t in tracker.tracks where t.kind == .person && t.rect.contains(c) { t.bodyTime = lastTS; t.emptyLooks = 0 }
            }
        }
        var skeletons: [[CGPoint]] = []
        if usePose {
            for obs in poseRequest.results ?? [] {
                guard let pts = try? obs.recognizedPoints(.all) else { continue }
                let good = pts.values.filter { $0.confidence > 0.3 }.map { CGPoint(x: $0.location.x, y: 1 - $0.location.y) }
                if good.count >= 6 { skeletons.append(good) }
            }
        }
        var changed = false
        for t in tracker.tracks where t.kind == .person {
            if skeletons.contains(where: { pts in Double(pts.filter { t.rect.contains($0) }.count) >= Double(pts.count) * 0.7 }) {
                t.bodyTime = lastTS
                t.emptyLooks = 0
            }
        }
        for t in tracker.tracks where t.kind == .person && t.verified != true {
            let byHuman = humans.contains { h in
                ObjectTracker.iou(h, t.rect) >= 0.25 ||
                    (t.rect.contains(CGPoint(x: h.midX, y: h.midY)) && h.width * h.height >= t.area * 0.3)
            }
            let zone = t.rect.insetBy(dx: -t.rect.width * 0.1, dy: -t.rect.height * 0.05)
            let byPose = skeletons.contains { pts in
                Double(pts.filter { zone.contains($0) }.count) >= Double(pts.count) * 0.7
            }
            if byHuman || byPose {
                // One lucky hit is not enough; in the dark the detectors see more ghosts.
                t.humanHits += 1
                if t.humanHits >= (night ? 4 : 2) {
                    t.verified = true
                    changed = true
                }
            } else if useHumans {
                t.humanMisses += 1
            }
        }
        return changed
    }

    // MARK: night mode and appearance

    /// Night mode with hysteresis (about 0.5 s dark to switch on, 0.5 s bright to switch off).
    private func updateNight(_ mean: Double, glare: Double, time: Double) {
        meanEMA = meanEMA * 0.9 + mean * 0.1
        if mean < 0.15 { darkRun += 1; brightRun = 0 } else if mean > 0.23 { brightRun += 1; darkRun = 0 }
        if !night && darkRun > 8 { night = true }
        if night && brightRun > 8 { night = false }
        tracker.night = night && flags.autoNight
        guard time - lastExposureTS > 0.5, let d = captureDevice else { return }
        lastExposureTS = time
        let dark = night && flags.autoNight
        let bias = min(d.maxExposureTargetBias, max(d.minExposureTargetBias, Float(exposure.update(night: dark, glare: glare))))
        // .invalid = the camera's own limit
        var longest = CMTime.invalid
        if let s = ExposureControl.longest(night: dark, speed: flags.egoSpeed) {
            let t = CMTime(seconds: s, preferredTimescale: 1_000_000)
            longest = CMTimeMinimum(CMTimeMaximum(t, d.activeFormat.minExposureDuration), d.activeFormat.maxExposureDuration)
        }
        let newLimit = longest.isValid ? CMTimeCompare(d.activeMaxExposureDuration, longest) != 0 : limitedExposure
        guard abs(d.exposureTargetBias - bias) > 0.05 || newLimit, (try? d.lockForConfiguration()) != nil else { return }
        d.setExposureTargetBias(bias, completionHandler: nil)
        if newLimit {
            d.activeMaxExposureDuration = longest
            limitedExposure = longest.isValid
        }
        d.unlockForConfiguration()
    }

    /// Brightened and denoised picture for the screen. The detector works on the raw picture:
    /// measured with tools/night_benchmark.py, brightening does not help it.
    private func brightened(_ image: CIImage) -> CIImage {
        let gain = NightCurve.gain(mean: meanEMA)
        if gain != cubeGain {
            cubeGain = gain
            cubeData = NightCurve.cube(gain: gain)
        }
        return image
            .applyingFilter("CINoiseReduction", parameters: ["inputNoiseLevel": 0.03, "inputSharpness": 0.5])
            .applyingFilter("CIColorCube", parameters: ["inputCubeDimension": 32, "inputCubeData": cubeData])
            .cropped(to: image.extent)
    }

    /// Region around a person for the zoom pass: wider than the body (arms), in the model's aspect ratio.
    static func personROI(_ r: CGRect, aspect: Double, size: CGSize) -> CGRect {
        var box = r.insetBy(dx: -r.width * 0.35, dy: -r.height * 0.08)
        let wPx = Double(box.width * size.width), hPx = Double(box.height * size.height)
        if wPx / hPx < aspect {
            let newW = CGFloat(hPx * aspect) / size.width
            box = box.insetBy(dx: -(newW - box.width) / 2, dy: 0)
        } else {
            let newH = CGFloat(wPx / aspect) / size.height
            box = box.insetBy(dx: 0, dy: -(newH - box.height) / 2)
        }
        if box.height < 0.15 { box = box.insetBy(dx: -box.width * (0.15 / box.height - 1) / 2, dy: -(0.15 - box.height) / 2) }
        // Same shape as the model's picture, so it is moved or shrunk into the frame, never cut: a cut one would be squashed.
        let k = min(1, 1 / box.width, 1 / box.height)
        let w = box.width * k, h = box.height * k
        return CGRect(x: min(1 - w, max(0, box.midX - w / 2)), y: min(1 - h, max(0, box.midY - h / 2)), width: w, height: h)
    }

    static func detections(_ results: [VNObservation]?, calibrated: Bool = false) -> [Detection] {
        (results as? [VNRecognizedObjectObservation] ?? []).compactMap { obs in
            guard let top = obs.labels.first else { return nil }
            return Detection(rect: topLeft(obs.boundingBox), label: top.identifier,
                             conf: calibrated ? ObjectTracker.calibrated(top.confidence) : top.confidence)
        }
    }

    // MARK: people (on-device only)

    private static let jointMap: [(VNHumanBodyPoseObservation.JointName, String)] = [
        (.nose, "nose"), (.neck, "neck"), (.root, "root"),
        (.leftShoulder, "lShoulder"), (.rightShoulder, "rShoulder"),
        (.leftElbow, "lElbow"), (.rightElbow, "rElbow"), (.leftWrist, "lWrist"), (.rightWrist, "rWrist"),
        (.leftHip, "lHip"), (.rightHip, "rHip"), (.leftKnee, "lKnee"), (.rightKnee, "rKnee"),
        (.leftAnkle, "lAnkle"), (.rightAnkle, "rAnkle"),
    ]

    /// Gives every confirmed person the body skeleton that lies inside its box.
    private func assignPoses(time: Double) {
        let people = tracker.tracks.filter { $0.kind == .person && $0.published && !$0.rejected && !$0.duplicate }
        var taken = Set<Int>()
        for obs in poseRequest.results ?? [] {
            guard let pts = try? obs.recognizedPoints(.all) else { continue }
            var pose: [String: CGPoint] = [:]
            for (name, key) in Self.jointMap {
                if let p = pts[name], p.confidence > 0.25 {
                    pose[key] = CGPoint(x: p.location.x, y: 1 - p.location.y)
                }
            }
            guard pose.count >= 4 else { continue }
            var best: ObjectTracker.Track?
            var bestHits = 0
            for t in people where !taken.contains(t.id) {
                let zone = t.rect.insetBy(dx: -t.rect.width * 0.1, dy: -t.rect.height * 0.05)
                let hits = pose.values.filter { zone.contains($0) }.count
                if hits > bestHits { best = t; bestHits = hits }
            }
            if let t = best, Double(bestHits) >= Double(pose.count) * 0.7 {
                taken.insert(t.id)
                t.pose = pose
                t.poseTime = time
            }
        }
    }

    /// Head count (Apple human detector), main walking direction and a decaying heat map of foot points.
    private func updateCrowd() {
        let humans = humanRequest.results ?? []
        crowd.count = humans.count
        for i in crowd.heat.indices { crowd.heat[i] *= 0.96 }
        for h in humans {
            let r = Self.topLeft(h.boundingBox)
            let cx = min(CrowdInfo.cols - 1, max(0, Int(r.midX * CGFloat(CrowdInfo.cols))))
            let cy = min(CrowdInfo.rows - 1, max(0, Int(r.maxY * CGFloat(CrowdInfo.rows))))
            crowd.heat[cy * CrowdInfo.cols + cx] = min(1, crowd.heat[cy * CrowdInfo.cols + cx] + 0.25)
        }
        let movers = tracker.tracks.filter { $0.kind == .person && $0.published && !$0.rejected && $0.misses == 0 }
        guard movers.count >= 2 else { crowd.flow = "--"; return }
        let dx = movers.map { Double($0.relVel.dx) }.reduce(0, +) / Double(movers.count)
        let closing = movers.compactMap { $0.closing }.reduce(0, +) / Double(movers.count)
        if abs(dx) < 0.015 && abs(closing) < 0.4 {
            crowd.flow = "STATIC"
        } else if abs(dx) * 20 > abs(closing) {
            crowd.flow = dx < 0 ? "← LEFT" : "→ RIGHT"
        } else {
            crowd.flow = closing > 0 ? "↓ TOWARDS" : "↑ AWAY"
        }
    }

    // MARK: emergency blue light

    /// Share of saturated bright blue points. Flashing blue lights make it jump up and down several times a second;
    /// blue sky or a blue car stays steady.
    private func updateBlueLight(_ share: Double) {
        blueSeries.append(share)
        if blueSeries.count > 30 { blueSeries.removeFirst() }   // ~2 s at 15 samples/s
        guard blueSeries.count >= 20, let hi = blueSeries.max(), let lo = blueSeries.min(), hi > 0.004,
              hi - lo > 0.003 else {
            blueFlash = false
            return
        }
        let mid = (hi + lo) / 2
        var rises = 0
        for i in 1..<blueSeries.count where blueSeries[i - 1] < mid && blueSeries[i] >= mid { rises += 1 }
        // A real light goes almost dark between two flashes; blue on a screen or a sign only flickers.
        blueFlash = rises >= 3 && lo < hi * 0.35
    }

    // MARK: LiDAR

    /// Median LiDAR depth in the middle of every box (Pro models only).
    private func measureLidar(time: Double) {
        guard let buf = latestDepth else { return }
        CVPixelBufferLockBaseAddress(buf, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(buf, .readOnly) }
        guard let base = CVPixelBufferGetBaseAddress(buf) else { return }
        let bw = CVPixelBufferGetWidth(buf), bh = CVPixelBufferGetHeight(buf)
        let row = CVPixelBufferGetBytesPerRow(buf)
        func depth(_ x: CGFloat, _ y: CGFloat) -> Float? {
            // Portrait image point → depth map point (the map is landscape unless the connection rotated it).
            let u = depthRotated ? x : y
            let v = depthRotated ? y : 1 - x
            let px = min(bw - 1, max(0, Int(u * CGFloat(bw))))
            let py = min(bh - 1, max(0, Int(v * CGFloat(bh))))
            let val = base.advanced(by: py * row).assumingMemoryBound(to: Float32.self)[px]
            return val.isFinite && val > 0.2 && val < 15 ? val : nil
        }
        for t in tracker.tracks where t.misses == 0 {
            let inner = t.rect.insetBy(dx: t.rect.width * 0.3, dy: t.rect.height * 0.3)
            var vals: [Float] = []
            for i in 0..<5 {
                for j in 0..<5 {
                    let x = inner.minX + inner.width * CGFloat(i) / 4
                    let y = inner.minY + inner.height * CGFloat(j) / 4
                    if let d = depth(x, y) { vals.append(d) }
                }
            }
            guard vals.count >= 8 else { continue }
            let m = Double(vals.sorted()[vals.count / 2])
            t.lidarDist = t.lidarDist.map { $0 * 0.7 + m * 0.3 } ?? m
            t.lidarTime = time
        }
    }

    // MARK: view modes

    private func applyViewMode(_ image: CIImage, gray original: CIImage, size: CGSize) -> CIImage {
        let extent = image.extent
        switch flags.viewMode {
        case .normal:
            return image
        case .thermal:
            // Not a real thermal camera: brightness mapped to an "ironbow" palette.
            return image
                .applyingFilter("CIColorControls", parameters: [kCIInputSaturationKey: 0, kCIInputContrastKey: 1.35])
                .applyingFilter("CIColorMap", parameters: ["inputGradientImage": ironbow])
                .cropped(to: extent)
        case .edge:
            let edges = image.applyingFilter("CIEdges", parameters: [kCIInputIntensityKey: 6.0])
                .applyingFilter("CIColorMatrix", parameters: [
                    "inputRVector": CIVector(x: 0.1, y: 0.1, z: 0.1, w: 0),
                    "inputGVector": CIVector(x: 0.4, y: 0.9, z: 0.4, w: 0),
                    "inputBVector": CIVector(x: 0.1, y: 0.2, z: 0.1, w: 0),
                ])
            let dark = image.applyingFilter("CIExposureAdjust", parameters: [kCIInputEVKey: -2.8])
            return edges.applyingFilter("CIAdditionCompositing", parameters: [kCIInputBackgroundImageKey: dark])
                .cropped(to: extent)
        case .night:
            let green = image
                .applyingFilter("CIColorControls", parameters: [kCIInputSaturationKey: 0, kCIInputContrastKey: 1.25])
                .applyingFilter("CIExposureAdjust", parameters: [kCIInputEVKey: 1.2])
                .applyingFilter("CIColorMatrix", parameters: [
                    "inputRVector": CIVector(x: 0.15, y: 0.15, z: 0.15, w: 0),
                    "inputGVector": CIVector(x: 0.35, y: 0.55, z: 0.1, w: 0),
                    "inputBVector": CIVector(x: 0.1, y: 0.15, z: 0.05, w: 0),
                ])
            let noise = CIFilter(name: "CIRandomGenerator")?.outputImage?
                .transformed(by: CGAffineTransform(translationX: CGFloat.random(in: 0...500),
                                                   y: CGFloat.random(in: 0...500)))
                .applyingFilter("CIColorMatrix", parameters: [
                    "inputRVector": CIVector(x: 0, y: 0, z: 0, w: 0),
                    "inputGVector": CIVector(x: 0.12, y: 0, z: 0, w: 0),
                    "inputBVector": CIVector(x: 0, y: 0, z: 0, w: 0),
                    "inputAVector": CIVector(x: 0, y: 0, z: 0, w: 0),
                ])
            var out = green
            if let n = noise {
                out = n.applyingFilter("CIAdditionCompositing", parameters: [kCIInputBackgroundImageKey: green])
            }
            return out.applyingFilter("CIVignette", parameters: [kCIInputIntensityKey: 1.4, kCIInputRadiusKey: 2.0])
                .cropped(to: extent)
        case .depth:
            guard let buf = latestDepth else { return image }
            var d = CIImage(cvPixelBuffer: buf)
            if !depthRotated { d = d.oriented(.right) }
            d = d.transformed(by: CGAffineTransform(scaleX: size.width / d.extent.width,
                                                    y: size.height / d.extent.height))
            let s: CGFloat = 1.0 / 8.0   // 0 … 8 m across the colour ramp
            let colored = d
                .applyingFilter("CIColorMatrix", parameters: [
                    "inputRVector": CIVector(x: s, y: 0, z: 0, w: 0),
                    "inputGVector": CIVector(x: s, y: 0, z: 0, w: 0),
                    "inputBVector": CIVector(x: s, y: 0, z: 0, w: 0),
                    "inputAVector": CIVector(x: 0, y: 0, z: 0, w: 1),
                ])
                .applyingFilter("CIColorClamp")
                .applyingFilter("CIColorMap", parameters: ["inputGradientImage": depthRamp])
                .applyingFilter("CIColorMatrix", parameters: ["inputAVector": CIVector(x: 0, y: 0, z: 0, w: 0.7)])
            let base = image.applyingFilter("CIColorControls", parameters: [kCIInputSaturationKey: 0])
            return colored.applyingFilter("CISourceOverCompositing", parameters: [kCIInputBackgroundImageKey: base])
                .cropped(to: extent)
        }
    }

    /// 256×1 colour ramp for CIColorMap.
    static func gradient(_ stops: [(Double, (Double, Double, Double))]) -> CIImage {
        var px = [UInt8](repeating: 255, count: 256 * 4)
        for i in 0..<256 {
            let t = Double(i) / 255
            var a = stops[0], b = stops[stops.count - 1]
            for k in 0..<(stops.count - 1) where stops[k].0 <= t && t <= stops[k + 1].0 {
                a = stops[k]; b = stops[k + 1]
            }
            let (ta, ca) = a, (tb, cb) = b
            let (ra, ga, ba) = ca, (rb, gb, bb) = cb
            let f = tb > ta ? (t - ta) / (tb - ta) : 0
            px[i * 4] = UInt8(max(0, min(255, 255 * (ra + (rb - ra) * f))))
            px[i * 4 + 1] = UInt8(max(0, min(255, 255 * (ga + (gb - ga) * f))))
            px[i * 4 + 2] = UInt8(max(0, min(255, 255 * (ba + (bb - ba) * f))))
        }
        let data = Data(px)
        return CIImage(bitmapData: data, bytesPerRow: 256 * 4, size: CGSize(width: 256, height: 1),
                       format: .RGBA8, colorSpace: CGColorSpaceCreateDeviceRGB())
    }

    private func describePeople() {
        let gain = night && flags.autoNight ? NightCurve.gain(mean: meanEMA) : 1
        func name(_ r: CGRect) -> String? {
            small.color(r).map { Self.colorName(r: NightCurve.value($0.r, gain: gain), g: NightCurve.value($0.g, gain: gain), b: NightCurve.value($0.b, gain: gain)) }
        }
        for t in tracker.tracks where t.kind == .person && t.published && !t.rejected && t.misses == 0 {
            let r = t.rect
            func region(_ y0: CGFloat, _ y1: CGFloat, _ x0: CGFloat, _ x1: CGFloat) -> CGRect {
                CGRect(x: r.minX + r.width * x0, y: r.minY + r.height * y0,
                       width: r.width * (x1 - x0), height: r.height * (y1 - y0))
            }
            t.upperColor = name(region(0.22, 0.5, 0.25, 0.75))
            t.lowerColor = name(region(0.55, 0.85, 0.3, 0.7))
            if r.maxY < 0.985 {
                t.shoeColor = name(region(0.92, 1.0, 0.2, 0.8))
            }
        }
    }

    private func attachAccessories(_ detections: [Detection], time: Double) {
        let items = detections.filter { ObjectTracker.accessoryLabels.contains($0.label) && $0.conf >= 0.35 }
        guard !items.isEmpty else { return }
        for t in tracker.tracks where t.kind == .person {
            let zone = t.rect.insetBy(dx: -t.rect.width * 0.2, dy: -t.rect.height * 0.05)
            for d in items where zone.contains(CGPoint(x: d.rect.midX, y: d.rect.midY)) {
                t.carrying[d.label] = time
            }
        }
    }

    static func colorName(r: Double, g: Double, b: Double) -> String {
        let maxV = max(r, g, b)
        let minV = min(r, g, b)
        let delta = maxV - minV
        let s = maxV == 0 ? 0 : delta / maxV
        if maxV < 0.18 { return "BLACK" }
        if s < 0.18 { return maxV > 0.8 ? "WHITE" : (maxV > 0.45 ? "GRAY" : "DARK GRAY") }
        var h: Double
        if maxV == r {
            h = 60 * ((g - b) / delta).truncatingRemainder(dividingBy: 6)
        } else if maxV == g {
            h = 60 * ((b - r) / delta + 2)
        } else {
            h = 60 * ((r - g) / delta + 4)
        }
        if h < 0 { h += 360 }
        switch h {
        case ..<15, 345...: return maxV < 0.45 ? "DARK RED" : "RED"
        case ..<40: return maxV < 0.55 ? "BROWN" : (s < 0.5 ? "BEIGE" : "ORANGE")
        case ..<65: return s < 0.45 ? "BEIGE" : "YELLOW"
        case ..<90: return "OLIVE"
        case ..<165: return maxV < 0.4 ? "DARK GREEN" : "GREEN"
        case ..<200: return "TEAL"
        case ..<255: return maxV < 0.45 ? "NAVY" : "BLUE"
        case ..<290: return "PURPLE"
        default: return "PINK"
        }
    }

    // MARK: masks and crops

    /// Head of a person without a detected face (a face already has its own, exact mask): from the body
    /// pose when it is fresh, otherwise estimated from the box of a confirmed person.
    static func headMask(_ t: ObjectTracker.Track, size: CGSize, time: Double,
                         hidden: Bool = false, fresh: Bool = false) -> CGRect? {
        let r = t.rect
        let W = size.width, H = size.height
        if time - t.poseTime < 1, let nose = t.pose["nose"] {
            // A head is about as wide as 1.4 × nose-to-neck or 0.64 × the shoulders.
            var half: CGFloat = 5
            if let n = t.pose["neck"] { half = max(half, hypot((nose.x - n.x) * W, (nose.y - n.y) * H) * 0.7) }
            if let a = t.pose["lShoulder"], let b = t.pose["rShoulder"] {
                half = max(half, hypot((a.x - b.x) * W, (a.y - b.y) * H) * 0.32)
            }
            if half == 5 { half = max(half, r.width * W * 0.2) }
            half = min(half, HeadRules.maxHeadWidth(boxWidth: r.width * W, boxHeight: r.height * H) / 2)
            let w = half * 2 / W, h = half * 2.4 / H
            return CGRect(x: nose.x - w / 2, y: nose.y - h * 0.55, width: w, height: h)
        }
        guard t.verified == true || t.published || fresh || (hidden && t.hits >= 4) else { return nil }
        // Upper-body boxes (no legs visible) have the head in a larger share of the box.
        let h = r.height * HeadRules.headShare(widthToHeight: r.width * W / max(r.height * H, 1))
        let w = min(r.width * 0.75, h * H * 1.1 / W)
        return CGRect(x: r.midX - w / 2, y: r.minY - h * 0.08, width: w, height: h)
    }

    /// Whole picture and its middle in turn; at a first sign of a firearm the area around it.
    private func sceneLook(_ req: VNCoreMLRequest, model: String, handler: VNImageRequestHandler) -> HandLook {
        sceneCount += 1
        var area = sceneCount % 2 == 0 ? CGRect(x: 0, y: 0, width: 1, height: 1) : CGRect(x: 0.15, y: 0.2, width: 0.6, height: 0.6)
        if let r = security.looseSuspect, model == "w" || sceneCount % 3 != 0 {
            let side = min(1, max(0.35, max(r.width, r.height) * 1.8))
            area = CGRect(x: min(1 - side, max(0, r.midX - side / 2)), y: min(1 - side, max(0, r.midY - side / 2)), width: side, height: side)
        }
        req.regionOfInterest = CGRect(x: area.minX, y: 1 - area.maxY, width: area.width, height: area.height)
        try? handler.perform([req])
        let dets = Self.detections(req.results).map { d in
            Detection(rect: CGRect(x: area.minX + d.rect.minX * area.width, y: area.minY + d.rect.minY * area.height,
                                   width: d.rect.width * area.width, height: d.rect.height * area.height),
                      label: d.label, conf: d.conf)
        }
        return HandLook(person: HandLook.scene, model: model, dets: dets, area: area)
    }

    /// Somebody without a face, skeleton or good close look in the last seconds; the one waiting longest first.
    private func unprovenPerson(time: Double) -> ObjectTracker.Track? {
        tracker.tracks.filter {
            $0.kind == .person && !$0.rejected && !$0.isHand && $0.hits >= 5 && $0.misses <= 1 && $0.area > 0.03
                && time - $0.bodyTime > 3 && time - $0.bodyCheck > 0.5
        }.min { $0.bodyCheck < $1.bodyCheck }
    }

    /// Four close looks in a row without anybody there: a plush toy or a coat, not a person.
    private func proveBody(_ t: ObjectTracker.Track, looks: [Detection], time: Double) {
        t.bodyCheck = time
        let seen = looks.contains { d in
            guard d.label == "person" else { return false }
            let i = d.rect.intersection(t.rect)
            return !i.isNull && i.width * i.height > min(t.area, d.rect.width * d.rect.height) * 0.5
        }
        if seen {
            t.bodyTime = time
            t.emptyLooks = 0
        } else if time - t.bodyTime > 2 && t.area > 0.03 {
            t.emptyLooks += 1
        }
    }

    /// The only picture that is read back from the graphics chip besides the one for the screen.
    private func takeSmall(_ image: CIImage, size: CGSize) {
        let w = SmallFrame.w, h = SmallFrame.h
        let copy = image.transformed(by: CGAffineTransform(scaleX: CGFloat(w) / size.width, y: CGFloat(h) / size.height), highQualityDownsample: true)
        ciContext.render(copy, toBitmap: &small.px, rowBytes: w * 4, bounds: CGRect(x: 0, y: 0, width: w, height: h),
                         format: .RGBA8, colorSpace: CGColorSpaceCreateDeviceRGB())
    }

    /// A hand held in front of the camera looks like a person to the detectors. Checked twice a second, and
    /// only boxes that fill much of the picture; two of three checks must agree, a face in the box ends it.
    private func findOwnHands(handler: VNImageRequestHandler, time: Double) -> Bool {
        let near = tracker.tracks.filter { $0.kind == .person && $0.misses == 0 && HeadRules.maybeHand($0.rect) }
        handChecks = handChecks.filter { id, _ in near.contains { $0.id == id } }
        guard let t = near.filter({ time - (handChecks[$0.id]?.time ?? -10) > 0.4 })
            .min(by: { (handChecks[$0.id]?.time ?? -10) < (handChecks[$1.id]?.time ?? -10) }) else { return false }
        let roi = t.rect.insetBy(dx: -t.rect.width * 0.08, dy: -t.rect.height * 0.08)
            .intersection(CGRect(x: 0, y: 0, width: 1, height: 1))
        guard roi.width > 0.05, roi.height > 0.05 else { return false }
        handPoseRequest.regionOfInterest = CGRect(x: roi.minX, y: 1 - roi.maxY, width: roi.width, height: roi.height)
        do { try handler.perform([handPoseRequest]) } catch { return false }
        let joints = handPoseRequest.results?.first.flatMap { try? $0.recognizedPoints(.all) } ?? [:]
        // Joints come relative to the searched area.
        let points = joints.values.filter { $0.confidence > 0.4 }.map {
            CGPoint(x: roi.minX + $0.location.x * roi.width, y: roi.minY + (1 - $0.location.y) * roi.height)
        }
        let faces = (faceRequest.results ?? []).map { Self.topLeft($0.boundingBox) }
        let hand = HeadRules.isHand(box: t.rect, points: points, faces: faces)
        let votes = min(3, max(0, (handChecks[t.id]?.votes ?? 0) + (hand ? 1 : -1)))
        handChecks[t.id] = (time, votes)
        let was = t.isHand
        if votes >= 2 { t.isHand = true } else if votes == 0 { t.isHand = false }
        return was != t.isHand
    }

    private func lookForFaces(in area: CGRect, handler: VNImageRequestHandler) -> [CGRect] {
        let a = area.intersection(CGRect(x: 0, y: 0, width: 1, height: 1))
        guard !a.isNull, a.width > 0.01, a.height > 0.01 else { return [] }
        faceZoomRequest.regionOfInterest = CGRect(x: a.minX, y: 1 - a.maxY, width: a.width, height: a.height)
        do { try handler.perform([faceZoomRequest]) } catch { return [] }
        return (faceZoomRequest.results ?? []).map { o in
            // Coordinates come relative to the searched area.
            let b = Self.topLeft(o.boundingBox)
            return CGRect(x: a.minX + b.minX * a.width, y: a.minY + b.minY * a.height, width: b.width * a.width, height: b.height * a.height)
        }
    }

    private func updateMasks(_ snaps: [TrackSnapshot], people: [CGRect], frame: CGSize, handler: VNImageRequestHandler) {
        var rects: [PrivacyMask] = []
        // Every candidate counts as a person here, shown or not: a real face must never lose its mask.
        let near = people + tracker.tracks.filter { $0.kind == .person }.map { $0.rect }
        var found = (faceRequest.results ?? []).map { Self.topLeft($0.boundingBox) }
        faceTurn += 1
        if let area = HeadRules.faceArea(people: near, turn: faceTurn) {
            for f in lookForFaces(in: area, handler: handler) where !found.contains(where: { ObjectTracker.iou($0, f) > 0.3 }) { found.append(f) }
        }
        // A second, independent pair of eyes, above all for small faces in a crowd.
        var sure: [CGRect] = []
        if let req = faceFinder {
            try? handler.perform([req])
            for d in Self.detections(req.results) where !found.contains(where: { ObjectTracker.iou($0, d.rect) > 0.3 }) {
                found.append(d.rect)
                if d.conf >= 0.5 { sure.append(d.rect) }
            }
        }
        doubtfulFaces.removeAll { lastTS - $0.time > 2 }
        var looks = 0
        let faces = found.filter { r in
            if HeadRules.supported(face: r, people: near) || sure.contains(r) { return true }
            if let known = doubtfulFaces.first(where: { ObjectTracker.iou($0.rect, r) > 0.4 }) { return known.real }
            // Not judged yet (at most two per round): better one mask too many for a moment.
            guard looks < 2 else { return true }
            looks += 1
            let real = lookForFaces(in: r.insetBy(dx: -r.width * 1.2, dy: -r.height * 1.2), handler: handler)
                .contains { ObjectTracker.iou($0, r) > 0.3 }
            doubtfulFaces.append((r, real, lastTS))
            return real
        }
        for r in faces {
            rects.append(PrivacyMask(rect: r.insetBy(dx: -r.width * 0.25, dy: -r.height * 0.3)))
        }
        // Text on any vehicle-like box (also unconfirmed ones) counts as a plate; with the own plate finder only text that
        // has the size, shape and place of a plate, not the writing on a van.
        let vehicles = tracker.tracks.filter { $0.kind == .vehicle }.map { $0.rect.insetBy(dx: -0.02, dy: -0.02) }
        var plateCount = 0
        for t in textRequest.results ?? [] {
            let r = Self.topLeft(t.boundingBox)
            let c = CGPoint(x: r.midX, y: r.midY)
            let shape = r.width * frame.width / max(r.height * frame.height, 1)
            if vehicles.contains(where: { v in
                v.contains(c) && (plateRequest == nil || (r.width < v.width * 0.4 && shape > 1.6 && shape < 8 && c.y > v.minY + v.height * 0.35))
            }) {
                rects.append(PrivacyMask(rect: r.insetBy(dx: -r.width * 0.25, dy: -r.height * 0.4), round: false))
                plateCount += 1
            }
        }
        platesMasked = plateCount + self.plates.values.filter { lastTS - $0.seen < 1.5 }.count
        facesMasked = faces.count
        maskHistory.append(rects)
        if maskHistory.count > 3 { maskHistory.removeFirst() }
    }

    /// Minimum confidence of the plate finder, chosen on 700 pictures it never saw (tools/plates/check.py): 77 of 100 plates in a
    /// single look (each vehicle is looked at again and again), 11 needless small patches per 100 vehicles. The finder before the
    /// night training needed 0.2 and had 75 and 12; at 0.15 the new one has 75 and 7.
    static let plateConf = 0.1
    /// Minimum confidence of the own face finder.
    static let faceConf = 0.3

    /// The vehicle with a little room, widened to the shape of the model's input: a squashed picture costs finds.
    static func plateArea(_ v: CGRect, frame: CGSize) -> CGRect {
        var w = v.width * 1.12, h = v.height * 1.12
        let shape = 640.0 / 384 * frame.height / frame.width       // width : height in shares of the picture
        if w / h < shape { w = min(1, h * shape) } else { h = min(1, w / shape) }
        w = min(1, w); h = min(1, h)
        return CGRect(x: min(1 - w, max(0, v.midX - w / 2)), y: min(1 - h, max(0, v.midY - h / 2)), width: w, height: h)
    }

    /// Looks for plates on one or two vehicles per frame, the one checked longest ago first.
    private func findPlates(_ req: VNCoreMLRequest, handler: VNImageRequestHandler, time: Double, frame: CGSize) {
        let alive = Set(tracker.tracks.map { $0.id })
        plates = plates.filter { alive.contains($0.key) }
        // A plate is unreadable on cars narrower than ~40 px; there is nothing to mask.
        let cars = tracker.tracks
            .filter { $0.kind == .vehicle && !$0.rejected && $0.hits >= (time - cutTime < 0.4 ? 1 : 2) && $0.misses <= 2
                && $0.rect.width * frame.width >= 40 }
            .sorted { (plates[$0.id]?.checked ?? -10, -$0.area) < (plates[$1.id]?.checked ?? -10, -$1.area) }
        for v in cars.prefix(heavy ? 1 : 2) {
            let roi = Self.plateArea(v.rect, frame: frame)
            guard roi.width > 0.01, roi.height > 0.01 else { continue }
            req.regionOfInterest = CGRect(x: roi.minX, y: 1 - roi.maxY, width: roi.width, height: roi.height)
            try? handler.perform([req])
            let found = Self.detections(req.results).compactMap { d -> CGRect? in
                let r = CGRect(x: roi.minX + d.rect.minX * roi.width, y: roi.minY + d.rect.minY * roi.height,
                               width: d.rect.width * roi.width, height: d.rect.height * roi.height)
                // A plate is small compared with its vehicle, and on it: the area may show parts of the next one.
                guard v.rect.insetBy(dx: -v.rect.width * 0.06, dy: -v.rect.height * 0.06).contains(CGPoint(x: r.midX, y: r.midY)), r.width < v.rect.width * 0.6, r.height < v.rect.height * 0.5 else { return nil }
                return CGRect(x: (r.minX - v.rect.minX) / v.rect.width, y: (r.minY - v.rect.minY) / v.rect.height,
                              width: r.width / v.rect.width, height: r.height / v.rect.height)
            }
            var p = plates[v.id] ?? PlateState()
            p.checked = time
            p.checks += 1
            if !found.isEmpty {
                p.rels = found
                p.seen = time
            }
            plates[v.id] = p
        }
    }

    /// Masks for the plates found in the last 1.5 s, at the vehicle's current position.
    private func plateMasks(time: Double) -> [PrivacyMask] {
        var out: [PrivacyMask] = []
        for (id, p) in plates where time - p.seen < 1.5 {
            guard let v = tracker.track(id: id)?.rect else { continue }
            for r in p.rels {
                let a = CGRect(x: v.minX + r.minX * v.width, y: v.minY + r.minY * v.height,
                               width: r.width * v.width, height: r.height * v.height)
                out.append(PrivacyMask(rect: a.insetBy(dx: -a.width * 0.15, dy: -a.height * 0.35), round: false))
            }
        }
        return out
    }

    private func sendCrops(_ snaps: [TrackSnapshot], from cg: CGImage) {
        for s in snaps where s.kind == .vehicle && s.age > 0.3 {
            guard let t = tracker.track(id: s.id), t.verified == true || t.meanConf >= 0.8,
                  t.hits >= 6, t.cropCount < 2 else { continue }
            // With the plate finder: only after two checks, and only while a plate seen on it is masked.
            if plateRequest != nil {
                guard let p = plates[s.id], p.checks >= 2, p.seen < 0 || lastTS - p.seen < 0.5
                else { continue }
            }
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
            guard let jpeg = UIImage(cgImage: crop).jpegData(compressionQuality: 0.85) else { continue }
            t.cropCount += 1
            t.cropArea = area
            onCrop?(s, jpeg, Self.detached(crop))
        }
    }

    // MARK: geometry helpers

    /// Vision (origin bottom-left) → normalized top-left rect.
    static func topLeft(_ r: CGRect) -> CGRect {
        CGRect(x: r.minX, y: 1 - r.maxY, width: r.width, height: r.height)
    }

}
