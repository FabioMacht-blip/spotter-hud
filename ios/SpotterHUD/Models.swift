import CoreGraphics
import Foundation
import UIKit

enum ObjectKind: String {
    case vehicle, person, object
}

/// Live appearance of a person, computed on the phone only (never stored or sent).
struct PersonAttributes: Equatable {
    var upper: String?
    var lower: String?
    var shoes: String?
    var carrying: [String]
    var posture: String
    /// Body joints (normalized, top-left origin), keyed by `Skeleton.joints` names. No face points.
    var pose: [String: CGPoint] = [:]
}

/// Stick-figure layout.
enum Skeleton {
    static let bones: [(String, String)] = [
        ("neck", "nose"), ("neck", "lShoulder"), ("neck", "rShoulder"),
        ("lShoulder", "lElbow"), ("lElbow", "lWrist"), ("rShoulder", "rElbow"), ("rElbow", "rWrist"),
        ("neck", "root"), ("root", "lHip"), ("root", "rHip"),
        ("lHip", "lKnee"), ("lKnee", "lAnkle"), ("rHip", "rKnee"), ("rKnee", "rAnkle"),
    ]
}

/// Security annotations for one track.
struct TrackSecurity: Equatable {
    var dwell: Double?            // seconds inside a watch zone
    var holding: [HeldItem] = []  // objects in the hands, with danger level
    var fallen = false
    var zone: String?             // zone the object is in
}

struct HeldItem: Equatable, Identifiable {
    let label: String
    let threat: Int               // 0 none, 1 low, 2 medium, 3 high
    let conf: Float
    var rect: CGRect = .zero      // where the object was seen last (normalized)
    var id: String { label }

    /// One name per kind of object (the hand-held model knows several names for each weapon).
    static func canonical(_ label: String) -> String {
        let l = label.lowercased()
        let map: [(String, [String])] = [
            ("handgun", ["handgun", "pistol", "revolver"]),
            ("shotgun", ["shotgun"]),
            ("rifle", ["rifle"]),
            ("knife", ["knife"]),
            ("phone", ["smartphone", "mobile phone", "cell phone"]),
            ("headphones", ["headphones", "earbuds"]),
            ("remote", ["remote"]),
        ]
        for (name, keys) in map where keys.contains(where: { l.contains($0) }) { return name }
        return l
    }

    static let threatNames = ["NONE", "LOW", "MEDIUM", "HIGH"]
    var threatName: String { HeldItem.threatNames[min(3, max(0, threat))] }

    /// Danger level per object class (COCO names and the open-vocabulary hand-held model).
    static func threat(for label: String) -> Int {
        // Whole words only: "can" is not in "candle", "bat" not in "battery", "gun" not in "gungdo".
        let l = " " + label.lowercased().replacingOccurrences(of: "_", with: " ").replacingOccurrences(of: "-", with: " ") + " "
        func has(_ words: [String]) -> Bool { words.contains { l.contains(" \($0) ") } }
        let high = ["handgun", "pistol", "revolver", "gun", "rifle", "shotgun", "knife", "machete", "axe", "sword",
                    "dagger"]
        let medium = ["baseball bat", "bat", "crowbar", "hammer", "scissors", "club", "pepper spray"]
        let low = ["bottle", "wine glass", "beer", "can", "cigarette", "lighter", "glass bottle"]
        return has(high) ? 3 : has(medium) ? 2 : has(low) ? 1 : 0
    }
}

/// Tripwire line or watch area drawn by the user (normalized image coordinates).
struct Zone: Codable, Equatable, Identifiable {
    enum Shape: String, Codable { case line, area }
    var id: String
    var shape: Shape
    var ax: Double, ay: Double, bx: Double, by: Double

    var a: CGPoint { CGPoint(x: ax, y: ay) }
    var b: CGPoint { CGPoint(x: bx, y: by) }
    var rect: CGRect {
        CGRect(x: min(ax, bx), y: min(ay, by), width: abs(ax - bx), height: abs(ay - by))
    }
}

struct ZoneStat: Equatable {
    var inCount = 0
    var outCount = 0
    var inside = 0
}

/// Bag or suitcase left without a person nearby.
struct UnattendedItem: Equatable, Identifiable {
    let id: Int
    let label: String
    let rect: CGRect
    let seconds: Double
}

/// Security results of one frame.
struct SecurityFrame: Equatable {
    var armed = false
    var zoneStats: [String: ZoneStat] = [:]
    var unattended: [UnattendedItem] = []
    /// Possible firearms that belong to no person.
    var loose: [HeldItem] = []
    var tamper: String?
    var alerts: [SecAlert] = []
}

struct SecAlert: Equatable {
    let key: String
    let text: String
    let critical: Bool
}

/// Short-lived banner in the HUD (tail, crossing person, emergency vehicle).
struct HUDAlert: Identifiable, Equatable {
    let id = UUID()
    let key: String
    let text: String
    let time: Date
    var critical: Bool = true
}

/// People statistics for the crowd panel and heat map.
struct CrowdInfo: Equatable {
    static let cols = 8
    static let rows = 14
    var count = 0
    var flow = "--"
    var heat: [Float] = Array(repeating: 0, count: cols * rows)
}

/// Aircraft from public ADS-B data (sent by the server).
struct Aircraft: Codable, Equatable, Identifiable {
    var hex: String
    var callsign: String?
    var reg: String?
    var type: String?
    var desc: String?
    var altM: Double?
    var gsKmh: Double?
    var track: Double?
    var lat: Double
    var lon: Double
    var route: String?
    var id: String { hex }
}

/// Satellite position samples seen from the phone: [seconds from now, azimuth°, elevation°, range km].
struct Satellite: Codable, Equatable, Identifiable {
    var name: String
    var norad: Int
    var group: String
    var samples: [[Double]]
    var id: Int { norad }
}

/// One tracked object as the UI sees it. `rect` is normalized (0...1), origin top-left.
struct TrackSnapshot: Identifiable, Equatable {
    let id: Int
    let code: String
    let kind: ObjectKind
    let label: String
    let rect: CGRect
    let conf: Float
    let distM: Double?
    let closingMS: Double?
    let motion: String
    let age: Double
    var person: PersonAttributes?
    /// Sideways speed in m/s relative to the camera (from box motion and distance).
    var lateralMS: Double?
    /// Where the object's foot point will be in 2 s (normalized), if it moves.
    var predicted: CGPoint?
    /// Person or bike heading into the area straight ahead.
    var crossing = false
    /// Security annotations (see SecurityEngine).
    var sec = TrackSecurity()
    /// Distance measured by LiDAR (Pro models) instead of estimated from the box size.
    var lidar = false
    /// Uncertainty of the distance in metres (one standard deviation).
    var distSD: Double = 0
    /// Track quality 0…15.
    var quality = 0
    /// A second, independent check agreed.
    var confirmed = false
    /// Foot points of the last seconds (normalized), oldest first.
    var trail: [CGPoint] = []

    /// Speed over ground. `view` is Claude's view of the vehicle (front = oncoming).
    func groundSpeedKmh(ego: Double?, view: String?) -> Double? {
        guard let c = closingMS, distM != nil, age > 1.5 else { return nil }
        let lat = lateralMS ?? 0
        let e = ego ?? 0
        let v: Double
        if e < 1.5 {
            v = (c * c + lat * lat).squareRoot()
        } else if let view, view.hasPrefix("front") {
            v = (max(0, c - e) * max(0, c - e) + lat * lat).squareRoot()
        } else {
            v = (abs(e - c) * abs(e - c) + lat * lat).squareRoot()
        }
        return v.isFinite && v < 90 ? v * 3.6 : nil
    }
}

struct FrameOutput {
    let tracks: [TrackSnapshot]
    let platesMasked: Int
    let facesMasked: Int
    let fps: Double
    let imageSize: CGSize
    /// The masked picture these tracks belong to; shown together with them, so the boxes fit.
    var image: CGImage?
    var focalPx: Double = 1000
    var crowd = CrowdInfo()
    var blueFlash = false
    var security = SecurityFrame()
    var lidarActive = false
    var detMs: Double = 0
    var model = ""
    var night = false
    var debug: [DebugBox] = []
    var weaponModel = false
    /// Numbers of what belongs to a scene that is over (SceneCut): the plan forgets them at once.
    var gone: Set<Int> = []
}

/// Camera look (applied after the privacy masking).
enum ViewMode: Int, CaseIterable {
    case normal, thermal, edge, night, depth
    var title: String {
        switch self {
        case .normal: return "NORMAL"
        case .thermal: return "THERMAL (SIM)"
        case .edge: return "EDGE"
        case .night: return "NIGHT VISION"
        case .depth: return "LIDAR DEPTH"
        }
    }
}

struct Telemetry: Equatable {
    var lat: Double?
    var lon: Double?
    var acc: Double?
    var speed: Double?
    var course: Double?
    var alt: Double?
    var heading: Double?
    var battery: Float?
    var thermal: String = "NOMINAL"
}

struct VehicleInfo: Codable, Equatable {
    var status: String?
    var make: String?
    var model: String?
    var generation: String?
    var years: String?
    var color: String?
    var bodyStyle: String?
    var vehicleClass: String?
    var statusGuess: String?
    var fuelType: String?
    var condition: String?
    var view: String?
    var features: [String]?
    var idConfidence: String?
    var confidence: Double?
    var valueEurMin: Double?
    var valueEurMax: Double?

    var valueText: String? {
        guard let lo = valueEurMin, let hi = valueEurMax, hi > 0 else { return nil }
        func k(_ v: Double) -> String { v >= 1000 ? "\(Int((v / 1000).rounded()))K" : "\(Int(v))" }
        return lo > 0 && lo < hi ? "~\(k(lo))-\(k(hi)) €" : "~\(k(hi)) €"
    }

    var title: String? {
        guard status == "done", let make, let model, make.lowercased() != "unknown" else { return nil }
        return model.lowercased() == "unknown" ? make.uppercased() : "\(make) \(model)".uppercased()
    }
}

struct EnvironmentInfo: Codable, Equatable {
    var tempC: Double?
    var apparentC: Double?
    var humidity: Double?
    var weather: String?
    var cloudCover: Double?
    var windKmh: Double?
    var windDir: String?
    var rainProbToday: Double?
    var sunElev: Double?
    var sunAz: Double?
    var sunCardinal: String?
    var sunsetEpoch: Double?
    var sunsetLocal: String?
    var road: String?
    var place: String?
    var maxspeed: String?
    var highway: String?
}

struct HostEvidence: Codable, Equatable, Identifiable {
    var label: String
    var detail: String
    var t: Double?
    var id: String { label }
}

struct HostInfo: Codable, Equatable {
    var status: String?
    var make: String?
    var model: String?
    var generation: String?
    var confidence: Double?
    var locked: Bool?
    var evidence: [HostEvidence]?

    var matchText: String? {
        guard let make, make.lowercased() != "unknown" else { return nil }
        let m = [make, model, generation].compactMap { $0 }.filter { $0.lowercased() != "unknown" }
        return m.joined(separator: " ").uppercased()
    }
}

struct SearchSource: Codable, Equatable, Identifiable {
    var title: String?
    var url: String
    var id: String { url }
}

struct SearchResult: Codable, Equatable {
    var status: String?
    var subject: String?
    var text: String?
    var sources: [SearchSource]?
}

/// What the dossier sheet shows.
struct DossierTarget: Identifiable, Equatable {
    let id: Int
    let code: String
    let kind: ObjectKind
    let label: String
}

struct RecentRead: Identifiable {
    let id: Int
    let code: String
    let image: UIImage
    let time: Date
}

/// Values shared between the main thread and the camera queue.
/// Energy level of the camera pipeline.
enum PowerLevel: Int {
    case eco, balanced, max, hot
    /// Camera frame-rate cap.
    var fps: Int {
        switch self {
        case .eco: return 15
        case .balanced: return 20
        case .max: return 30
        case .hot: return 10
        }
    }
    var saving: Bool { self == .eco || self == .hot }
}

final class SharedFlags {
    private let lock = NSLock()
    private var _ego: Double?
    private var _gravity: (x: Double, y: Double, z: Double)?
    private var _turnRate = 0.0
    private var _hostScan = false
    private var _sendCrops = true
    private var _sirenUntil: Double = 0
    private var _armed = false
    private var _zones: [Zone] = []
    private var _strict = true
    private var _viewMode = ViewMode.normal
    private var _useLidar = false
    private var _detectMax = true
    private var _debug = false
    private var _autoNight = true
    private var _liveToPC = false

    var egoSpeed: Double? {
        get { lock.lock(); defer { lock.unlock() }; return _ego }
        set { lock.lock(); _ego = newValue; lock.unlock() }
    }
    /// Direction of gravity in phone coordinates (for the horizon in the picture).
    var gravity: (x: Double, y: Double, z: Double)? {
        get { lock.lock(); defer { lock.unlock() }; return _gravity }
        set { lock.lock(); _gravity = newValue; lock.unlock() }
    }
    /// How fast the phone itself turns, in radians per second.
    var turnRate: Double {
        get { lock.lock(); defer { lock.unlock() }; return _turnRate }
        set { lock.lock(); _turnRate = newValue; lock.unlock() }
    }
    var hostScan: Bool {
        get { lock.lock(); defer { lock.unlock() }; return _hostScan }
        set { lock.lock(); _hostScan = newValue; lock.unlock() }
    }
    var sendCrops: Bool {
        get { lock.lock(); defer { lock.unlock() }; return _sendCrops }
        set { lock.lock(); _sendCrops = newValue; lock.unlock() }
    }
    /// Phone has been still long enough: security alarms are armed.
    var armed: Bool {
        get { lock.lock(); defer { lock.unlock() }; return _armed }
        set { lock.lock(); _armed = newValue; lock.unlock() }
    }
    var zones: [Zone] {
        get { lock.lock(); defer { lock.unlock() }; return _zones }
        set { lock.lock(); _zones = newValue; lock.unlock() }
    }
    /// Stricter confirmation before an alarm (fewer false alarms).
    var strict: Bool {
        get { lock.lock(); defer { lock.unlock() }; return _strict }
        set { lock.lock(); _strict = newValue; lock.unlock() }
    }
    var viewMode: ViewMode {
        get { lock.lock(); defer { lock.unlock() }; return _viewMode }
        set { lock.lock(); _viewMode = newValue; lock.unlock() }
    }
    /// Accurate detector model (YOLO26l) instead of the fast one.
    var detectMax: Bool {
        get { lock.lock(); defer { lock.unlock() }; return _detectMax }
        set { lock.lock(); _detectMax = newValue; lock.unlock() }
    }
    /// Show candidates that are not confirmed yet (for tuning).
    var debug: Bool {
        get { lock.lock(); defer { lock.unlock() }; return _debug }
        set { lock.lock(); _debug = newValue; lock.unlock() }
    }
    /// Masked live picture for the control room: allowed in the settings AND somebody is watching.
    var liveToPC: Bool {
        get { lock.lock(); defer { lock.unlock() }; return _liveToPC }
        set { lock.lock(); _liveToPC = newValue; lock.unlock() }
    }
    var autoNight: Bool {
        get { lock.lock(); defer { lock.unlock() }; return _autoNight }
        set { lock.lock(); _autoNight = newValue; lock.unlock() }
    }
    var useLidar: Bool {
        get { lock.lock(); defer { lock.unlock() }; return _useLidar }
        set { lock.lock(); _useLidar = newValue; lock.unlock() }
    }

    /// Uptime (seconds) until which a siren counts as heard.
    var sirenUntil: Double {
        get { lock.lock(); defer { lock.unlock() }; return _sirenUntil }
        set { lock.lock(); _sirenUntil = newValue; lock.unlock() }
    }
}

enum Fmt {
    static let cardinals = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
                            "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
    static func cardinal(_ deg: Double?) -> String {
        guard let d = deg, d.isFinite else { return "-" }
        let i = Int((d.truncatingRemainder(dividingBy: 360) + 360).truncatingRemainder(dividingBy: 360) / 22.5 + 0.5) % 16
        return cardinals[i]
    }
    static func n(_ v: Double?, _ digits: Int = 0, _ none: String = "--") -> String {
        guard let v, v.isFinite else { return none }
        return String(format: "%.\(digits)f", v)
    }
    static func hms(_ seconds: Double) -> String {
        let s = max(0, Int(seconds))
        return String(format: "%d:%02d:%02d", s / 3600, (s % 3600) / 60, s % 60)
    }
    static let clock: DateFormatter = {
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd  HH:mm:ss.SS zzz"
        return f
    }()
    static let clockCalm: DateFormatter = {
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd  HH:mm:ss"
        return f
    }()
    static let short: DateFormatter = {
        let f = DateFormatter()
        f.dateFormat = "HH:mm:ss"
        return f
    }()
}
