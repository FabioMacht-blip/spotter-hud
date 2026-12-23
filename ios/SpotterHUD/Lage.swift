import CoreGraphics
import Foundation

/// Map grid and time in the notations of the open NATO standards (MGRS, date-time group).
enum Grid {
    /// Military grid reference with 10 m steps, for example "32U PU 9160 3480". nil near the poles.
    static func mgrs(lat: Double, lon: Double) -> String? {
        guard lat >= -80, lat < 84, lon >= -180, lon <= 180 else { return nil }
        let bands = Array("CDEFGHJKLMNPQRSTUVWXX"), band = bands[min(20, Int((lat + 80) / 8))]
        var zone = min(60, Int((lon + 180) / 6) + 1)
        if lat >= 56, lat < 64, lon >= 3, lon < 12 { zone = 32 }
        if lat >= 72, lon >= 0, lon < 42 { zone = lon < 9 ? 31 : lon < 21 ? 33 : lon < 33 ? 35 : 37 }
        // Transverse Mercator on WGS 84 (Snyder 1987).
        let a = 6378137.0, e2 = 0.00669437999014, ep = e2 / (1 - e2), k = 0.9996
        let p = lat * .pi / 180, l0 = Double(zone * 6 - 183)
        let s = sin(p), c = cos(p), t = pow(tan(p), 2), cc = ep * c * c, q = (lon - l0) * .pi / 180 * c
        let n = a / (1 - e2 * s * s).squareRoot(), e4 = e2 * e2, e6 = e4 * e2
        let m0 = (1 - e2 / 4 - 3 * e4 / 64 - 5 * e6 / 256) * p
        let m1 = (3 * e2 / 8 + 3 * e4 / 32 + 45 * e6 / 1024) * sin(2 * p)
        let m2 = (15 * e4 / 256 + 45 * e6 / 1024) * sin(4 * p)
        let m = a * (m0 - m1 + m2 - (35 * e6 / 3072) * sin(6 * p))
        let x5 = (5 - 18 * t + t * t + 72 * cc - 58 * ep) * pow(q, 5) / 120
        let east = k * n * (q + (1 - t + cc) * pow(q, 3) / 6 + x5) + 500_000
        let y6 = (61 - 58 * t + t * t + 600 * cc - 330 * ep) * pow(q, 6) / 720
        let y4 = (5 - t + 9 * cc + 4 * cc * cc) * pow(q, 4) / 24
        var north = k * (m + n * tan(p) * (q * q / 2 + y4 + y6))
        if lat < 0 { north += 10_000_000 }
        let cols = [Array("STUVWXYZ"), Array("ABCDEFGH"), Array("JKLMNPQR")][zone % 3]
        let rows = Array("ABCDEFGHJKLMNPQRSTUV")
        let col = Int(east / 100_000) - 1
        guard cols.indices.contains(col) else { return nil }
        let row = (Int(north / 100_000) + (zone % 2 == 0 ? 5 : 0)) % 20
        let ee = Int(east) % 100_000 / 10, nn = Int(north) % 100_000 / 10
        return String(format: "%02d", zone) + "\(band) \(cols[col])\(rows[row]) " + String(format: "%04d %04d", ee, nn)
    }

    private static let dtgFormat: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(identifier: "UTC")
        f.dateFormat = "ddHHmm'Z'MMMyy"
        return f
    }()
    /// Date-time group: day, hour, minute in UTC, month, year.
    static func dtg(_ d: Date) -> String { dtgFormat.string(from: d).uppercased() }

    /// Bearing in 0..<360.
    static func wrap(_ deg: Double) -> Double {
        let r = deg.truncatingRemainder(dividingBy: 360)
        return r < 0 ? r + 360 : r
    }
    /// Signed difference in -180..<180.
    static func diff(_ a: Double, _ b: Double) -> Double { wrap(a - b + 180) - 180 }
}

/// One object of the plan view, at a fixed place in the world (metres north and east of where the app was started).
struct LageEntity: Identifiable, Equatable {
    let id: Int
    var code: String
    var kind: ObjectKind
    var label: String
    var north: Double, east: Double
    /// Speed over ground in m/s.
    var vn = 0.0, ve = 0.0
    /// Uncertainty of the distance in metres.
    var sd: Double
    var quality: Int
    var confirmed: Bool
    var alarm: Bool
    var inView = true
    var born: Double, seen: Double
    /// Where it was during the last seconds (x = east, y = north).
    var trail: [CGPoint] = []

    var speed: Double { (vn * vn + ve * ve).squareRoot() }
}

/// The situation around the phone as a plan: everything in the picture, and for ten seconds what was in it before.
/// Kept in memory only.
struct LagePicture: Equatable {
    /// An object that is not seen any more is dropped after this time, like an entity without updates in professional systems.
    static let expiry = 10.0
    static let scales = [10.0, 20, 50, 100, 200, 400]

    var entities: [LageEntity] = []
    /// Bearings of objects whose distance is not known (true north, degrees).
    var bearings: [(id: Int, deg: Double, kind: ObjectKind)] = []
    var north = 0.0, east = 0.0
    /// Direction the camera looks in; `trueNorth` = false: the compass is not available and 0 is the start direction.
    var heading = 0.0
    var trueNorth = false
    /// Horizontal field of view in degrees.
    var fov = 40.0
    var range = 20.0
    private var time = -1.0

    static func == (a: LagePicture, b: LagePicture) -> Bool {
        a.entities == b.entities && a.heading == b.heading && a.north == b.north && a.east == b.east && a.range == b.range
            && a.fov == b.fov && a.bearings.elementsEqual(b.bearings) { $0.id == $1.id && $0.deg == $1.deg }
    }

    /// Bearing of a column of the picture (0…1) for a camera looking in direction `heading`.
    static func bearing(x: Double, heading: Double, width: Double, focalPx: Double) -> Double {
        Grid.wrap(heading + atan((x - 0.5) * width / max(focalPx, 1)) * 180 / .pi)
    }

    mutating func update(_ tracks: [TrackSnapshot], heading h: Double?, speed: Double?, course: Double?, focalPx: Double,
                         width: Double, time now: Double) {
        let dt = time < 0 ? 0 : min(max(now - time, 0), 1)
        time = now
        trueNorth = h != nil
        if let h { heading = h }
        fov = 2 * atan(width / 2 / max(focalPx, 1)) * 180 / .pi
        // The phone itself moves: speed and course are steadier than single positions.
        if let v = speed, v > 1, let c = course {
            north += v * dt * cos(c * .pi / 180)
            east += v * dt * sin(c * .pi / 180)
        }
        bearings = []
        for i in entities.indices { entities[i].inView = false }
        for t in tracks {
            let b = Self.bearing(x: Double(t.rect.midX), heading: heading, width: width, focalPx: focalPx)
            guard let d = t.distM, d.isFinite, d < 400 else { bearings.append((t.id, b, t.kind)); continue }
            let n = north + d * cos(b * .pi / 180), e = east + d * sin(b * .pi / 180)
            let alarm = t.sec.fallen || (t.sec.holding.first?.threat ?? 0) >= 2
            guard let i = entities.firstIndex(where: { $0.id == t.id }) else {
                entities.append(LageEntity(id: t.id, code: t.code, kind: t.kind, label: t.label, north: n, east: e, sd: t.distSD,
                                           quality: t.quality, confirmed: t.confirmed, alarm: alarm, born: now, seen: now,
                                           trail: [CGPoint(x: e, y: n)]))
                continue
            }
            var x = entities[i]
            let gap = max(now - x.seen, 0.001)
            if gap > 1.5 {
                // Seen again after a pause: start from the new place.
                x.north = n; x.east = e; x.vn = 0; x.ve = 0
            } else {
                // Alpha-beta filter: place and speed from noisy measurements.
                let pn = x.north + x.vn * gap, pe = x.east + x.ve * gap, a = 0.35, g = 0.06
                x.north = pn + a * (n - pn); x.east = pe + a * (e - pe)
                x.vn += g / gap * (n - pn); x.ve += g / gap * (e - pe)
                let v = x.speed, most = t.kind == .person ? 9.0 : 70.0
                if v > most { x.vn *= most / v; x.ve *= most / v }
            }
            x.code = t.code; x.kind = t.kind; x.label = t.label; x.sd = t.distSD; x.quality = t.quality
            x.confirmed = t.confirmed; x.alarm = alarm; x.inView = true; x.seen = now
            if let l = x.trail.last, hypot(l.x - x.east, l.y - x.north) > max(0.4, 0.5 * x.sd) {
                x.trail.append(CGPoint(x: x.east, y: x.north))
                if x.trail.count > 14 { x.trail.removeFirst() }
            }
            entities[i] = x
        }
        entities.removeAll { now - $0.seen > Self.expiry }
        // The scale follows the furthest object, and does not jump back and forth.
        let far = entities.filter { $0.inView }.map { distance($0) }.max() ?? 0
        let need = Self.scales.first { $0 >= far * 1.1 } ?? Self.scales.last!
        if need > range || far * 1.5 < (Self.scales.last { $0 < range } ?? 0) { range = need }
    }

    /// The scene is another one: what was remembered from the old one is not around the phone.
    mutating func forget(_ ids: Set<Int>) {
        entities.removeAll { ids.contains($0.id) }
        bearings.removeAll { ids.contains($0.id) }
    }

    func distance(_ e: LageEntity) -> Double { hypot(e.north - north, e.east - east) }
    func bearing(_ e: LageEntity) -> Double { Grid.wrap(atan2(e.east - east, e.north - north) * 180 / .pi) }

    /// Alarms first, then what is in the picture, then the nearest.
    var sorted: [LageEntity] {
        entities.sorted { a, b in
            if a.alarm != b.alarm { return a.alarm }
            if a.inView != b.inView { return a.inView }
            return distance(a) < distance(b)
        }
    }
}

/// One line of the event list in the plan view.
struct LageEvent: Identifiable, Equatable {
    let id = UUID()
    let time: Date
    let text: String
    let critical: Bool
}
