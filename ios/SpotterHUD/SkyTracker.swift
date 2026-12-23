import Combine
import CoreGraphics
import CoreMotion
import Foundation

/// One aircraft or satellite projected into the camera image.
struct SkyMarker: Identifiable, Equatable {
    enum Kind { case aircraft, iss, satellite }
    let id: String
    let kind: Kind
    let point: CGPoint          // normalized image position, top-left origin
    let title: String
    let lines: [String]
}

/// Places aircraft (public ADS-B data) and satellites in the camera view using the phone's
/// orientation (CoreMotion, true north) and GPS position. Runs at ~15 Hz on the main thread.
/// Also tells whether the phone is held still (guard mode for the security rules) – the app has only
/// one CoreMotion manager, as Apple recommends.
final class SkyTracker: ObservableObject {
    @Published private(set) var markers: [SkyMarker] = []
    @Published private(set) var aircraftCount = 0
    @Published private(set) var satelliteCount = 0
    @Published private(set) var available = false

    private let motion = CMMotionManager()
    private var timer: Timer?
    private var aircraft: [Aircraft] = []
    private var aircraftAt = Date.distantPast
    private var satellites: [Satellite] = []
    private var satellitesAt = Date.distantPast
    /// true: device = R · ref, false: device = Rᵀ · ref (decided from gravity, see `deviceVector`).
    private var useR = true

    // What to show (set by AppState from the settings / HUD buttons)
    var enabled = true
    var showAircraft = true
    var showSatellites = true
    var showStarlink = false

    /// Projected aircraft (also when hidden) for matching against aircraft the camera sees.
    private(set) var aircraftPoints: [(name: String, point: CGPoint)] = []
    private(set) var aircraftFresh = false

    // Guard mode
    var egoSpeed: Double?
    var onArmed: ((Bool) -> Void)?
    var onMoved: (() -> Void)?
    /// Direction of gravity in phone coordinates, about 10 times a second.
    var onGravity: ((_ x: Double, _ y: Double, _ z: Double) -> Void)?
    /// How fast the phone turns, in radians per second, ten times a second.
    var onTurn: ((_ rate: Double) -> Void)?
    private var rotEMA = 1.0
    private var accEMA = 1.0
    private var stillSince: Date?
    private var armedSince: Date?
    private(set) var armed = false
    /// Direction the camera looks in (degrees from true north); nil without a compass.
    private(set) var azimuth: Double?

    // Inputs set by AppState
    var observer: (lat: Double, lon: Double, alt: Double)?
    var focalPx: Double = 1000
    var imageSize = CGSize(width: 720, height: 1280)

    func start() {
        guard timer == nil, motion.isDeviceMotionAvailable,
              CMMotionManager.availableAttitudeReferenceFrames().contains(.xTrueNorthZVertical) else { return }
        available = true
        motion.deviceMotionUpdateInterval = 1.0 / 15.0
        motion.startDeviceMotionUpdates(using: .xTrueNorthZVertical)
        timer = Timer.scheduledTimer(withTimeInterval: 1.0 / 10.0, repeats: true) { [weak self] _ in self?.tick() }
    }

    func stop() {
        motion.stopDeviceMotionUpdates()
        timer?.invalidate()
        timer = nil
        markers = []
    }

    private func updateGuard(_ m: CMDeviceMotion) {
        let rot = (m.rotationRate.x * m.rotationRate.x + m.rotationRate.y * m.rotationRate.y
                   + m.rotationRate.z * m.rotationRate.z).squareRoot()
        let acc = (m.userAcceleration.x * m.userAcceleration.x + m.userAcceleration.y * m.userAcceleration.y
                   + m.userAcceleration.z * m.userAcceleration.z).squareRoot()
        rotEMA = rotEMA * 0.8 + rot * 0.2
        accEMA = accEMA * 0.8 + acc * 0.2
        let now = Date()
        if armed, let a = armedSince, now.timeIntervalSince(a) > 20, rot > 0.6 {
            onMoved?()
        }
        let moving = rotEMA > 0.12 || accEMA > 0.05 || (egoSpeed ?? 0) > 0.8
        let still = rotEMA < 0.04 && accEMA < 0.015 && (egoSpeed ?? 0) < 0.5
        if moving {
            stillSince = nil
        } else if still {
            stillSince = stillSince ?? now
        }
        let shouldArm = stillSince.map { now.timeIntervalSince($0) > 8 } ?? false
        if shouldArm != armed && (shouldArm || moving) {
            armed = shouldArm
            armedSince = armed ? now : nil
            onArmed?(armed)
        }
    }

    func setAircraft(_ list: [Aircraft]) {
        aircraft = list
        aircraftAt = Date()
        aircraftCount = list.count
    }

    func setSatellites(_ list: [Satellite]) {
        satellites = list
        satellitesAt = Date()
        satelliteCount = list.count
    }

    // MARK: projection

    private func tick() {
        guard let m = motion.deviceMotion else { return }
        updateGuard(m)
        onGravity?(m.gravity.x, m.gravity.y, m.gravity.z)
        onTurn?((m.rotationRate.x * m.rotationRate.x + m.rotationRate.y * m.rotationRate.y + m.rotationRate.z * m.rotationRate.z).squareRoot())
        let r = m.attitude.rotationMatrix
        // Which way CoreMotion's matrix maps reference → device is checked against gravity:
        // "down" in the reference frame (0,0,-1) must come out as the measured gravity vector.
        let g = (m.gravity.x, m.gravity.y, m.gravity.z)
        let a = (-r.m13, -r.m23, -r.m33)
        let b = (-r.m31, -r.m32, -r.m33)
        let da = pow(a.0 - g.0, 2) + pow(a.1 - g.1, 2) + pow(a.2 - g.2, 2)
        let db = pow(b.0 - g.0, 2) + pow(b.1 - g.1, 2) + pow(b.2 - g.2, 2)
        if abs(da - db) > 0.05 { useR = da < db }
        // The camera looks along -Z of the phone; reference X = north, Y = west.
        let look = useR ? (-r.m31, -r.m32) : (-r.m13, -r.m23)
        if hypot(look.0, look.1) > 0.3 { azimuth = Grid.wrap(atan2(-look.1, look.0) * 180 / .pi) }
        guard enabled, let obs = observer else {
            if !markers.isEmpty { markers = [] }
            aircraftPoints = []
            aircraftFresh = false
            return
        }

        var out: [SkyMarker] = []
        let now = Date()
        let dtA = now.timeIntervalSince(aircraftAt)
        aircraftFresh = dtA < 30
        var points: [(name: String, point: CGPoint)] = []
        defer { aircraftPoints = points }
        if dtA < 60 {
            for ac in aircraft {
                // Move the aircraft along its track since the data arrived.
                var lat = ac.lat, lon = ac.lon
                if let gs = ac.gsKmh, let tr = ac.track {
                    let d = gs / 3.6 * dtA
                    lat += d * cos(tr * .pi / 180) / 111_320
                    lon += d * sin(tr * .pi / 180) / (111_320 * cos(lat * .pi / 180))
                }
                let n = (lat - obs.lat) * 111_320
                let e = (lon - obs.lon) * 111_320 * cos(obs.lat * .pi / 180)
                let ground = (n * n + e * e).squareRoot()
                let u = (ac.altM ?? 0) - obs.alt - ground * ground / (2 * 6_371_000)   // earth curvature
                guard let p = project(north: n, east: e, up: u, r: r) else { continue }
                points.append(((ac.callsign ?? ac.hex).uppercased(), p))
                guard showAircraft else { continue }
                var lines: [String] = []
                lines.append([ac.type, ac.reg].compactMap { $0 }.joined(separator: " // "))
                var l2: [String] = []
                if let alt = ac.altM { l2.append("FL\(String(format: "%03d", Int(alt / 0.3048 / 100)))") }
                if let gs = ac.gsKmh { l2.append("\(Int(gs)) KM/H") }
                l2.append(String(format: "%.0f KM", (ground * ground + u * u).squareRoot() / 1000))
                lines.append(l2.joined(separator: " // "))
                if let route = ac.route { lines.append(route) }
                if let d = ac.desc { lines.append(d.uppercased()) }
                out.append(SkyMarker(id: "ac-\(ac.hex)", kind: .aircraft, point: p,
                                     title: (ac.callsign ?? ac.hex).uppercased(), lines: lines.filter { !$0.isEmpty }))
            }
        }
        let dtS = now.timeIntervalSince(satellitesAt)
        if dtS < 60 && showSatellites {
            for s in satellites where showStarlink || s.group != "starlink" {
                guard let pos = Self.interpolate(s.samples, at: dtS) else { continue }
                let (az, el, range) = pos
                // Direction only; scale is irrelevant for the projection.
                let n = cos(el * .pi / 180) * cos(az * .pi / 180)
                let e = cos(el * .pi / 180) * sin(az * .pi / 180)
                let u = sin(el * .pi / 180)
                guard let p = project(north: n, east: e, up: u, r: r) else { continue }
                let iss = s.norad == 25544
                out.append(SkyMarker(id: "sat-\(s.norad)", kind: iss ? .iss : .satellite, point: p,
                                     title: iss ? "ISS // ZARYA" : s.name.uppercased(),
                                     lines: [String(format: "EL %.0f° // AZ %.0f° // %.0f KM", el, az, range),
                                             s.group.uppercased()]))
            }
        }
        markers = out
    }

    /// Reference frame of CoreMotion: X = true north, Y = west, Z = up.
    /// Back camera looks along −Z of the device; image right = +X, image up = +Y (portrait).
    private func project(north: Double, east: Double, up: Double, r: CMRotationMatrix) -> CGPoint? {
        let v = (north, -east, up)
        let d: (Double, Double, Double)
        if useR {
            d = (r.m11 * v.0 + r.m12 * v.1 + r.m13 * v.2,
                 r.m21 * v.0 + r.m22 * v.1 + r.m23 * v.2,
                 r.m31 * v.0 + r.m32 * v.1 + r.m33 * v.2)
        } else {
            d = (r.m11 * v.0 + r.m21 * v.1 + r.m31 * v.2,
                 r.m12 * v.0 + r.m22 * v.1 + r.m32 * v.2,
                 r.m13 * v.0 + r.m23 * v.1 + r.m33 * v.2)
        }
        let depth = -d.2
        guard depth > 0 else { return nil }
        let x = 0.5 + focalPx * d.0 / depth / Double(imageSize.width)
        let y = 0.5 - focalPx * d.1 / depth / Double(imageSize.height)
        guard (-0.05...1.05).contains(x), (-0.05...1.05).contains(y) else { return nil }
        return CGPoint(x: x, y: y)
    }

    private static func interpolate(_ samples: [[Double]], at t: Double) -> (Double, Double, Double)? {
        let s = samples.filter { $0.count >= 4 }
        guard let first = s.first else { return nil }
        var a = first, b = first
        for (i, x) in s.enumerated() {
            if x[0] <= t { a = x; b = i + 1 < s.count ? s[i + 1] : x }
        }
        let span = b[0] - a[0]
        let f = span > 0 ? min(1, max(0, (t - a[0]) / span)) : 0
        var daz = b[1] - a[1]
        if daz > 180 { daz -= 360 }
        if daz < -180 { daz += 360 }
        let az = (a[1] + daz * f + 360).truncatingRemainder(dividingBy: 360)
        let el = a[2] + (b[2] - a[2]) * f
        let range = a[3] + (b[3] - a[3]) * f
        return el > 0 ? (az, el, range) : nil
    }
}
