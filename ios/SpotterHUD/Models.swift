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
}

struct FrameOutput {
    let tracks: [TrackSnapshot]
    let platesMasked: Int
    let facesMasked: Int
    let fps: Double
    let imageSize: CGSize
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
final class SharedFlags {
    private let lock = NSLock()
    private var _ego: Double?
    private var _hostScan = false
    private var _sendCrops = true

    var egoSpeed: Double? {
        get { lock.lock(); defer { lock.unlock() }; return _ego }
        set { lock.lock(); _ego = newValue; lock.unlock() }
    }
    var hostScan: Bool {
        get { lock.lock(); defer { lock.unlock() }; return _hostScan }
        set { lock.lock(); _hostScan = newValue; lock.unlock() }
    }
    var sendCrops: Bool {
        get { lock.lock(); defer { lock.unlock() }; return _sendCrops }
        set { lock.lock(); _sendCrops = newValue; lock.unlock() }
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
    static let short: DateFormatter = {
        let f = DateFormatter()
        f.dateFormat = "HH:mm:ss"
        return f
    }()
}
