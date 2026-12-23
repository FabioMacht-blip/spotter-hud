// Only the outside of the parts of UIKit, AVFoundation, Core Image, Core ML, Vision, Core Location, Core Motion and Sound Analysis that
// the app uses, written after Apple's public documentation: names, arguments and types, no contents. For tools/build/typecheck.sh.
import Foundation

// MARK: Core Graphics, which Foundation on Linux has only in part
struct CGVector: Equatable { var dx: CGFloat, dy: CGFloat; init() { dx = 0; dy = 0 }; init(dx: CGFloat, dy: CGFloat) { self.dx = dx; self.dy = dy }; init(dx: Double, dy: Double) { self.dx = CGFloat(dx); self.dy = CGFloat(dy) }; static let zero = CGVector() }
struct CGAffineTransform { init(scaleX: CGFloat, y: CGFloat) {}; init(translationX: CGFloat, y: CGFloat) {}; init(rotationAngle: CGFloat) {}; func scaledBy(x: CGFloat, y: CGFloat) -> CGAffineTransform { self }; func translatedBy(x: CGFloat, y: CGFloat) -> CGAffineTransform { self }; static let identity = CGAffineTransform(rotationAngle: 0) }
class CGColor {}
class CGColorSpace {}
func CGColorSpaceCreateDeviceRGB() -> CGColorSpace { CGColorSpace() }
class CGImage { var width: Int { 0 }; var height: Int { 0 }; func cropping(to: CGRect) -> CGImage? { nil } }

// MARK: UIKit
class UIColor { static let black = UIColor(), darkGray = UIColor(), white = UIColor(); func setFill() {}; var cgColor: CGColor { CGColor() } }
class UIImage: Equatable { init(cgImage: CGImage) {}; init?(data: Data) {}; var cgImage: CGImage? { nil }; var size: CGSize { .zero }; func jpegData(compressionQuality: CGFloat) -> Data? { nil }; func draw(in: CGRect) {}; static func == (a: UIImage, b: UIImage) -> Bool { a === b } }
class UIFont { struct Weight { static let regular = Weight(), semibold = Weight(), bold = Weight() }; static func monospacedDigitSystemFont(ofSize: CGFloat, weight: Weight) -> UIFont { UIFont() }; static func systemFont(ofSize: CGFloat, weight: Weight) -> UIFont { UIFont() } }
extension NSAttributedString.Key { static let font = NSAttributedString.Key(rawValue: "NSFont") }
extension NSString { func size(withAttributes: [NSAttributedString.Key: Any]? = nil) -> CGSize { .zero } }
class CALayer { struct Gravity { static let resizeAspectFill = Gravity(), resizeAspect = Gravity() }; var contents: Any?; var contentsGravity = Gravity(); var masksToBounds = false }
class CATransaction { static func begin() {}; static func commit() {}; static func setDisableActions(_ b: Bool) {} }
func CACurrentMediaTime() -> Double { 0 }
class UIView: NSObject { init(frame: CGRect) {}; override convenience init() { self.init(frame: .zero) }; required init?(coder: NSCoder) {}; var backgroundColor: UIColor?; var layer: CALayer { CALayer() } }
class UIApplication { static let shared = UIApplication(); var isIdleTimerDisabled = false }
class UIDevice { enum BatteryState { case unknown, unplugged, charging, full }; static let current = UIDevice(); var isBatteryMonitoringEnabled = false; var batteryLevel: Float { 0 }; var batteryState: BatteryState { .unknown }; var systemVersion: String { "" }; var model: String { "" } }
class UIPasteboard { static let general = UIPasteboard(); var string: String? }
class UINotificationFeedbackGenerator { enum FeedbackType { case success, warning, error }; func notificationOccurred(_ t: FeedbackType) {} }
enum UIKeyboardType { case `default`, URL, numberPad }
class UIGraphicsImageRendererFormat { var scale: CGFloat = 1; var opaque = false }
class UIGraphicsImageRendererContext { func fill(_ r: CGRect) {} }
class UIGraphicsImageRenderer { init(size: CGSize) {}; init(size: CGSize, format: UIGraphicsImageRendererFormat) {}; func image(actions: (UIGraphicsImageRendererContext) -> Void) -> UIImage { fatalError() } }
extension ProcessInfo { enum ThermalState: Int { case nominal, fair, serious, critical }; var thermalState: ThermalState { .nominal }; var isLowPowerModeEnabled: Bool { false } }

// MARK: Core Media, Core Video, AVFoundation
typealias CMTimeScale = Int32
struct CMTime { init(value: Int64, timescale: Int32) {}; init(seconds: Double, preferredTimescale: Int32) {}; static let invalid = CMTime(value: 0, timescale: 0), zero = CMTime(value: 0, timescale: 1); var isValid: Bool { true }; var seconds: Double { 0 } }
func CMTimeGetSeconds(_ t: CMTime) -> Double { 0 }
func CMTimeMinimum(_ a: CMTime, _ b: CMTime) -> CMTime { a }
func CMTimeMaximum(_ a: CMTime, _ b: CMTime) -> CMTime { a }
func CMTimeCompare(_ a: CMTime, _ b: CMTime) -> Int32 { 0 }
class CVBuffer {}
typealias CVPixelBuffer = CVBuffer
typealias CVImageBuffer = CVBuffer
struct CVPixelBufferLockFlags: OptionSet { let rawValue: UInt64; static let readOnly = CVPixelBufferLockFlags(rawValue: 1) }
@discardableResult func CVPixelBufferLockBaseAddress(_ b: CVPixelBuffer, _ f: CVPixelBufferLockFlags) -> Int32 { 0 }
@discardableResult func CVPixelBufferUnlockBaseAddress(_ b: CVPixelBuffer, _ f: CVPixelBufferLockFlags) -> Int32 { 0 }
func CVPixelBufferGetBaseAddress(_ b: CVPixelBuffer) -> UnsafeMutableRawPointer? { nil }
func CVPixelBufferGetWidth(_ b: CVPixelBuffer) -> Int { 0 }
func CVPixelBufferGetHeight(_ b: CVPixelBuffer) -> Int { 0 }
func CVPixelBufferGetBytesPerRow(_ b: CVPixelBuffer) -> Int { 0 }
let kCVPixelFormatType_DepthFloat32: UInt32 = 0, kCVPixelFormatType_DepthFloat16: UInt32 = 0, kCVPixelFormatType_32BGRA: UInt32 = 0
let kCVPixelBufferPixelFormatTypeKey = ""
class CMSampleBuffer {}
func CMSampleBufferGetImageBuffer(_ b: CMSampleBuffer) -> CVImageBuffer? { nil }
func CMSampleBufferGetPresentationTimeStamp(_ b: CMSampleBuffer) -> CMTime { .zero }
class CMFormatDescription {}
struct CMVideoDimensions { var width: Int32, height: Int32 }
func CMVideoFormatDescriptionGetDimensions(_ f: CMFormatDescription) -> CMVideoDimensions { fatalError() }
func CMFormatDescriptionGetMediaSubType(_ f: CMFormatDescription) -> UInt32 { 0 }

struct AVMediaType { static let video = Self(), audio = Self(), depthData = Self() }
class AVFrameRateRange { var minFrameRate: Double { 0 }; var maxFrameRate: Double { 0 } }
class AVCaptureInput {}
class AVCaptureOutput { func connection(with: AVMediaType) -> AVCaptureConnection? { nil } }
class AVCaptureDevice {
    class Format { var formatDescription: CMFormatDescription { fatalError() }; var supportedDepthDataFormats: [Format] { [] }; var videoFieldOfView: Float { 0 }; var videoSupportedFrameRateRanges: [AVFrameRateRange] { [] }; var minExposureDuration: CMTime { .zero }; var maxExposureDuration: CMTime { .zero } }
    struct DeviceType { static let builtInLiDARDepthCamera = Self(), builtInWideAngleCamera = Self() }
    enum Position { case unspecified, back, front }
    static func requestAccess(for: AVMediaType, completionHandler: @escaping (Bool) -> Void) {}
    static func `default`(_ t: DeviceType, for: AVMediaType?, position: Position) -> AVCaptureDevice? { nil }
    var formats: [Format] { [] }
    var activeFormat: Format { get { fatalError() } set {} }
    var activeDepthDataFormat: Format?
    var activeVideoMinFrameDuration: CMTime = .zero
    var activeMaxExposureDuration: CMTime = .zero
    var exposureTargetBias: Float { 0 }
    var minExposureTargetBias: Float { 0 }
    var maxExposureTargetBias: Float { 0 }
    func setExposureTargetBias(_ b: Float, completionHandler: ((CMTime) -> Void)? = nil) {}
    var isLowLightBoostSupported: Bool { false }
    var automaticallyEnablesLowLightBoostWhenAvailable = false
    func lockForConfiguration() throws {}
    func unlockForConfiguration() {}
}
class AVCaptureDeviceInput: AVCaptureInput { init(device: AVCaptureDevice) throws {} }
enum AVCaptureVideoOrientation { case portrait, landscapeRight }
enum AVCaptureVideoStabilizationMode { case off, standard, auto }
class AVCaptureConnection { func isVideoRotationAngleSupported(_ a: CGFloat) -> Bool { false }; var videoRotationAngle: CGFloat = 0; var isVideoOrientationSupported: Bool { false }; var videoOrientation = AVCaptureVideoOrientation.portrait; var isVideoStabilizationSupported: Bool { false }; var preferredVideoStabilizationMode = AVCaptureVideoStabilizationMode.off }
class AVCaptureSession {
    struct Preset: Equatable { let n: Int; static let hd1280x720 = Preset(n: 0), hd1920x1080 = Preset(n: 1), inputPriority = Preset(n: 2) }
    var sessionPreset: Preset = .hd1280x720
    var isRunning: Bool { false }
    func startRunning() {}
    func stopRunning() {}
    func canSetSessionPreset(_ p: Preset) -> Bool { false }
    func beginConfiguration() {}
    func commitConfiguration() {}
    func canAddInput(_ i: AVCaptureInput) -> Bool { false }
    func addInput(_ i: AVCaptureInput) {}
    func canAddOutput(_ o: AVCaptureOutput) -> Bool { false }
    func addOutput(_ o: AVCaptureOutput) {}
}
extension Notification.Name { static let AVCaptureSessionRuntimeError = Notification.Name("a"), AVCaptureSessionInterruptionEnded = Notification.Name("b"), AVAudioEngineConfigurationChange = Notification.Name("c") }
// The app has both of these methods; here they are required, so that a wrong name or argument is found.
protocol AVCaptureVideoDataOutputSampleBufferDelegate: NSObject { func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer, from connection: AVCaptureConnection) }
protocol AVCaptureDepthDataOutputDelegate: NSObject { func depthDataOutput(_ output: AVCaptureDepthDataOutput, didOutput depthData: AVDepthData, timestamp: CMTime, connection: AVCaptureConnection) }
class AVCaptureVideoDataOutput: AVCaptureOutput { var videoSettings: [String: Any]!; var alwaysDiscardsLateVideoFrames = true; func setSampleBufferDelegate(_ d: AVCaptureVideoDataOutputSampleBufferDelegate?, queue: DispatchQueue?) {} }
class AVCaptureDepthDataOutput: AVCaptureOutput { var isFilteringEnabled = true; var alwaysDiscardsLateDepthData = true; func setDelegate(_ d: AVCaptureDepthDataOutputDelegate?, callbackQueue: DispatchQueue?) {} }
class AVDepthData { var depthDataType: UInt32 { 0 }; func converting(toDepthDataType: UInt32) -> AVDepthData { self }; var depthDataMap: CVPixelBuffer { fatalError() } }
let AVAudioSessionInterruptionTypeKey = ""
class AVAudioSession {
    enum Category { case record, playAndRecord, playback }
    enum Mode { case measurement, `default` }
    struct CategoryOptions: OptionSet { let rawValue: UInt; static let mixWithOthers = CategoryOptions(rawValue: 1) }
    struct SetActiveOptions: OptionSet { let rawValue: UInt }
    enum InterruptionType: UInt { case ended = 0, began = 1 }
    static let interruptionNotification = Notification.Name("d")
    static func sharedInstance() -> AVAudioSession { AVAudioSession() }
    func requestRecordPermission(_ f: @escaping (Bool) -> Void) {}
    func setCategory(_ c: Category, mode: Mode, options: CategoryOptions = []) throws {}
    func setActive(_ b: Bool, options: SetActiveOptions = []) throws {}
}
class AVAudioFormat { var sampleRate: Double { 0 } }
class AVAudioPCMBuffer {}
class AVAudioTime { var sampleTime: Int64 { 0 } }
class AVAudioNode { func outputFormat(forBus: Int) -> AVAudioFormat { AVAudioFormat() }; func removeTap(onBus: Int) {}; func installTap(onBus: Int, bufferSize: UInt32, format: AVAudioFormat?, block: @escaping (AVAudioPCMBuffer, AVAudioTime) -> Void) {} }
class AVAudioEngine { var inputNode: AVAudioNode { AVAudioNode() }; func prepare() {}; func start() throws {}; func stop() {} }

// MARK: Sound Analysis
class SNRequest {}
class SNResult {}
class SNClassification { var identifier: String { "" }; var confidence: Double { 0 } }
class SNClassificationResult: SNResult { var classifications: [SNClassification] { [] } }
struct SNClassifierIdentifier { static let version1 = Self() }
class SNClassifySoundRequest: SNRequest { init(classifierIdentifier: SNClassifierIdentifier) throws {}; var windowDuration: CMTime = .zero; var overlapFactor = 0.5 }
protocol SNResultsObserving: NSObject { func request(_ request: SNRequest, didProduce result: SNResult); func request(_ request: SNRequest, didFailWithError error: Error) }
class SNAudioStreamAnalyzer { init(format: AVAudioFormat) {}; func add(_ r: SNRequest, withObserver: SNResultsObserving) throws {}; func analyze(_ b: AVAudioPCMBuffer, atAudioFramePosition: Int64) {} }

// MARK: Core Image
class CIVector { init(x: CGFloat, y: CGFloat) {}; init(x: CGFloat, y: CGFloat, z: CGFloat, w: CGFloat) {} }
class CIColor { init(red: CGFloat, green: CGFloat, blue: CGFloat, alpha: CGFloat) {}; init(red: CGFloat, green: CGFloat, blue: CGFloat) {} }
struct CIFormat { static let RGBA8 = CIFormat(), BGRA8 = CIFormat() }
enum CGImagePropertyOrientation { case up, right, down, left }
class CIImage {
    init(cvPixelBuffer: CVPixelBuffer) {}
    init(cgImage: CGImage) {}
    init(color: CIColor) {}
    init(bitmapData: Data, bytesPerRow: Int, size: CGSize, format: CIFormat, colorSpace: CGColorSpace?) {}
    var extent: CGRect { .zero }
    func transformed(by: CGAffineTransform) -> CIImage { self }
    func transformed(by: CGAffineTransform, highQualityDownsample: Bool) -> CIImage { self }
    func cropped(to: CGRect) -> CIImage { self }
    func clampedToExtent() -> CIImage { self }
    func composited(over: CIImage) -> CIImage { self }
    func oriented(_ o: CGImagePropertyOrientation) -> CIImage { self }
    func applyingFilter(_ n: String, parameters: [String: Any]) -> CIImage { self }
    func applyingFilter(_ n: String) -> CIImage { self }
}
class CIFilter { init?(name: String) {}; init?(name: String, parameters: [String: Any]?) {}; var outputImage: CIImage? { nil } }
struct CIContextOption: Hashable { let n: Int; static let cacheIntermediates = Self(n: 0), workingColorSpace = Self(n: 1) }
class CIContext { init(options: [CIContextOption: Any]? = nil) {}; func createCGImage(_ i: CIImage, from: CGRect) -> CGImage? { nil }; func render(_ i: CIImage, toBitmap: UnsafeMutableRawPointer, rowBytes: Int, bounds: CGRect, format: CIFormat, colorSpace: CGColorSpace?) {} }
let kCIInputSaturationKey = "", kCIInputContrastKey = "", kCIInputIntensityKey = "", kCIInputEVKey = "", kCIInputBackgroundImageKey = "", kCIInputRadiusKey = "", kCIInputScaleKey = "", kCIInputCenterKey = "", kCIInputMaskImageKey = "", kCIInputBrightnessKey = ""

// MARK: Core ML, Vision
class MLFeatureValue { init(double: Double) {} }
protocol MLFeatureProvider: AnyObject { var featureNames: Set<String> { get }; func featureValue(for featureName: String) -> MLFeatureValue? }
class MLModelConfiguration { enum Units { case all, cpuOnly, cpuAndGPU, cpuAndNeuralEngine }; var computeUnits = Units.all }
class MLModel { init(contentsOf: URL) throws {}; init(contentsOf: URL, configuration: MLModelConfiguration) throws {} }
class VNCoreMLModel { init(for: MLModel) throws {}; var featureProvider: MLFeatureProvider? }
class VNObservation { var confidence: Float { 0 } }
class VNDetectedObjectObservation: VNObservation { var boundingBox: CGRect { .zero } }
class VNRectangleObservation: VNDetectedObjectObservation {}
class VNTextObservation: VNRectangleObservation {}
class VNFaceObservation: VNDetectedObjectObservation {}
class VNHumanObservation: VNDetectedObjectObservation {}
class VNClassificationObservation: VNObservation { var identifier: String { "" }; func hasMinimumPrecision(_ p: Float, forRecall: Float) -> Bool { false } }
class VNRecognizedObjectObservation: VNDetectedObjectObservation { var labels: [VNClassificationObservation] { [] } }
class VNRecognizedPoint { var location: CGPoint { .zero }; var confidence: Float { 0 } }
class VNHumanBodyPoseObservation: VNObservation {
    struct JointName: Hashable { let n: Int; static let nose = Self(n: 0), neck = Self(n: 1), root = Self(n: 2), leftShoulder = Self(n: 3), rightShoulder = Self(n: 4), leftElbow = Self(n: 5), rightElbow = Self(n: 6), leftWrist = Self(n: 7), rightWrist = Self(n: 8), leftHip = Self(n: 9), rightHip = Self(n: 10), leftKnee = Self(n: 11), rightKnee = Self(n: 12), leftAnkle = Self(n: 13), rightAnkle = Self(n: 14), leftEye = Self(n: 15), rightEye = Self(n: 16), leftEar = Self(n: 17), rightEar = Self(n: 18) }
    struct JointsGroupName { static let all = Self() }
    func recognizedPoints(_ g: JointsGroupName) throws -> [JointName: VNRecognizedPoint] { [:] }
}
class VNHumanHandPoseObservation: VNObservation { struct JointName: Hashable {}; struct JointsGroupName { static let all = Self() }; func recognizedPoints(_ g: JointsGroupName) throws -> [JointName: VNRecognizedPoint] { [:] } }
class VNRequest { init() {} }
class VNImageBasedRequest: VNRequest { var regionOfInterest: CGRect = .zero }
class VNCoreMLRequest: VNImageBasedRequest { enum Crop { case scaleFill, scaleFit, centerCrop }; init(model: VNCoreMLModel) {}; var imageCropAndScaleOption = Crop.scaleFill; var results: [VNObservation]? { nil } }
class VNDetectFaceRectanglesRequest: VNImageBasedRequest { var results: [VNFaceObservation]? { nil } }
class VNDetectHumanRectanglesRequest: VNImageBasedRequest { var upperBodyOnly = true; var results: [VNHumanObservation]? { nil } }
class VNDetectTextRectanglesRequest: VNImageBasedRequest { var reportCharacterBoxes = false; var results: [VNTextObservation]? { nil } }
class VNClassifyImageRequest: VNImageBasedRequest { var results: [VNClassificationObservation]? { nil } }
class VNDetectHumanBodyPoseRequest: VNImageBasedRequest { var results: [VNHumanBodyPoseObservation]? { nil } }
class VNDetectHumanHandPoseRequest: VNImageBasedRequest { var maximumHandCount = 2; var results: [VNHumanHandPoseObservation]? { nil } }
struct VNImageOption: Hashable {}
class VNImageRequestHandler { init(cvPixelBuffer: CVPixelBuffer, orientation: CGImagePropertyOrientation, options: [VNImageOption: Any] = [:]) {}; init(cgImage: CGImage, options: [VNImageOption: Any] = [:]) {}; func perform(_ r: [VNRequest]) throws {} }

// MARK: Core Location, Core Motion
struct CLLocationCoordinate2D { var latitude: Double, longitude: Double }
class CLLocation { var timestamp: Date { Date() }; var speedAccuracy: Double { 0 }; var coordinate: CLLocationCoordinate2D { fatalError() }; var horizontalAccuracy: Double { 0 }; var verticalAccuracy: Double { 0 }; var speed: Double { 0 }; var course: Double { 0 }; var altitude: Double { 0 } }
class CLHeading { var headingAccuracy: Double { 0 }; var trueHeading: Double { 0 }; var magneticHeading: Double { 0 } }
let kCLLocationAccuracyBest = 0.0, kCLLocationAccuracyNearestTenMeters = 10.0, kCLDistanceFilterNone = 0.0
enum CLAuthorizationStatus { case notDetermined, restricted, denied, authorizedAlways, authorizedWhenInUse }
protocol CLLocationManagerDelegate: NSObject { func locationManagerDidChangeAuthorization(_ manager: CLLocationManager); func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]); func locationManager(_ manager: CLLocationManager, didUpdateHeading newHeading: CLHeading); func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) }
class CLLocationManager { enum Activity { case automotiveNavigation, other }; enum Orientation { case portrait }; weak var delegate: CLLocationManagerDelegate?; var desiredAccuracy = 0.0; var activityType = Activity.other; var distanceFilter = 0.0; var headingFilter = 0.0; var headingOrientation = Orientation.portrait; var authorizationStatus: CLAuthorizationStatus { .denied }; func requestWhenInUseAuthorization() {}; func startUpdatingLocation() {}; func startUpdatingHeading() {}; static func headingAvailable() -> Bool { false } }
struct CMRotationRate { var x: Double, y: Double, z: Double }
struct CMAcceleration { var x: Double, y: Double, z: Double }
struct CMRotationMatrix { var m11: Double, m12: Double, m13: Double, m21: Double, m22: Double, m23: Double, m31: Double, m32: Double, m33: Double }
class CMAttitude { var rotationMatrix: CMRotationMatrix { fatalError() } }
class CMDeviceMotion { var rotationRate: CMRotationRate { fatalError() }; var userAcceleration: CMAcceleration { fatalError() }; var gravity: CMAcceleration { fatalError() }; var attitude: CMAttitude { fatalError() } }
struct CMAttitudeReferenceFrame: OptionSet { let rawValue: UInt; static let xTrueNorthZVertical = Self(rawValue: 8), xArbitraryZVertical = Self(rawValue: 1) }
class CMMotionManager { var isDeviceMotionAvailable: Bool { false }; static func availableAttitudeReferenceFrames() -> CMAttitudeReferenceFrame { [] }; var deviceMotionUpdateInterval = 0.0; func startDeviceMotionUpdates(using: CMAttitudeReferenceFrame) {}; func stopDeviceMotionUpdates() {}; var deviceMotion: CMDeviceMotion? { nil } }
