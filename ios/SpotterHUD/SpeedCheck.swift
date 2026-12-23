import Foundation

/// Is the phone really moving? Indoors GPS reports 4 to 8 km/h for somebody sitting at a desk, with places that jump by some metres.
/// A speed counts only when it is clearly more than its own uncertainty, and when the places of the last seconds agree with it.
struct SpeedCheck {
    static let window = 12.0
    /// Without a new place for this long nobody walks any more (when saving energy, places only come after some metres of way).
    static let stale = 6.0
    /// What is left of a speed after that time: a walker stands, a car may be in a tunnel, so nobody knows.
    static func old(_ speed: Double?) -> Double? { (speed ?? 0) > 6 ? nil : 0 }
    private var fixes: [(time: Double, lat: Double, lon: Double, speed: Double)] = []

    /// `speed` and `speedError` in m/s as the phone reports them (negative = unknown), `placeError` in metres.
    /// Returns the speed to use: 0 = stands or cannot be told from standing, nil = not known.
    mutating func update(time: Double, lat: Double, lon: Double, speed: Double, speedError: Double, placeError: Double) -> Double? {
        guard speed >= 0 else { fixes = []; return nil }
        if let l = fixes.last, time - l.time > Self.window { fixes = [] }
        fixes.append((time, lat, lon, speed))
        fixes.removeAll { time - $0.time > Self.window }
        // Slower than a stroll, or within its own uncertainty.
        guard speed > 0.5, speedError < 0 || speed > 1.5 * speedError else { return 0 }
        guard let first = fixes.first, time - first.time >= 3 else {
            // Too early to compare places: only what a poor signal hardly ever makes up.
            return speed > 6 && placeError >= 0 && placeError < 30 ? speed : 0
        }
        let north = (lat - first.lat) * 111_320, east = (lon - first.lon) * 111_320 * cos(lat * .pi / 180)
        let moved = (north * north + east * east).squareRoot()
        var way = 0.0
        for (a, b) in zip(fixes, fixes.dropFirst()) { way += (a.speed + b.speed) / 2 * (b.time - a.time) }
        // 40 %: also somebody going around a corner. More than the places jump about by themselves, and no single big jump.
        return moved > 0.4 * way && moved > 0.7 * max(0, placeError) && moved < 2.5 * way + 5 ? speed : 0
    }
}
