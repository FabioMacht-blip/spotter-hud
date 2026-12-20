/// Measures how far the whole picture moved since the last frame (camera pan), so boxes and masks
/// can move along at once instead of trailing behind. Works on a tiny grey copy of the frame.
struct CameraMotion {
    static let w = 108, h = 192
    private var prev: [Float] = []

    mutating func reset() { prev = [] }

    /// `gray`: w × h brightness values, top row first. Returns the shift as a share of the picture size
    /// (positive = the scene moved right / down), or zero when there is no clear common movement.
    mutating func update(_ gray: [Float]) -> (dx: Double, dy: Double) {
        let w = Self.w, h = Self.h
        guard gray.count == w * h else { return (0, 0) }
        // Without the mean, so a change of exposure does not look like movement.
        let mean = gray.reduce(0, +) / Float(gray.count)
        let cur = gray.map { $0 - mean }
        defer { prev = cur }
        guard prev.count == cur.count else { return (0, 0) }

        let old = prev
        return cur.withUnsafeBufferPointer { c in
            old.withUnsafeBufferPointer { p in
                // 1. Rough shift from the brightness profiles of columns and rows.
                let gx = Self.profileShift(Self.columns(p), Self.columns(c), limit: w * 3 / 10)
                let gy = Self.profileShift(Self.rows(p), Self.rows(c), limit: h * 2 / 10)

                // 2. Exact shift: walk downhill on the mean difference, from the rough shift and from "no shift".
                var cache: [Int: Float] = [:]
                func cost(_ x: Int, _ y: Int) -> Float {
                    let key = (y + 500) * 1000 + x + 500
                    if let v = cache[key] { return v }
                    let v = Self.difference(p, c, x, y)
                    cache[key] = v
                    return v
                }
                func descend(_ x0: Int, _ y0: Int) -> (x: Int, y: Int, v: Float) {
                    var x = x0, y = y0, v = cost(x0, y0)
                    for _ in 0..<12 {
                        var best = (x, y, v)
                        for j in -1...1 {
                            for i in -1...1 where cost(x + i, y + j) < best.2 { best = (x + i, y + j, cost(x + i, y + j)) }
                        }
                        if best.0 == x && best.1 == y { break }
                        (x, y, v) = best
                    }
                    return (x, y, v)
                }
                let still = cost(0, 0)
                let starts = [(0, 0), (gx, gy), (gx, 0), (0, gy)]
                var best = descend(0, 0)
                for s in starts.dropFirst() {
                    let d = descend(s.0, s.1)
                    if d.v < best.v { best = d }
                }
                // A real pan explains most of the change between the two pictures.
                if best.x != 0 || best.y != 0, best.v > still * 0.8 { return (0, 0) }
                func sub(_ a: Float, _ b: Float, _ c: Float) -> Float {
                    let d = a - 2 * b + c
                    return d > 1e-6 ? max(-0.5, min(0.5, (a - c) / (2 * d))) : 0
                }
                let fx = Float(best.x) + sub(cost(best.x - 1, best.y), best.v, cost(best.x + 1, best.y))
                let fy = Float(best.y) + sub(cost(best.x, best.y - 1), best.v, cost(best.x, best.y + 1))
                // Less than a third of a pixel of this tiny picture is noise.
                return (abs(fx) < 0.3 ? 0 : Double(fx) / Double(w), abs(fy) < 0.3 ? 0 : Double(fy) / Double(h))
            }
        }
    }

    private static func columns(_ g: UnsafeBufferPointer<Float>) -> [Float] {
        var out = [Float](repeating: 0, count: w)
        for y in 0..<h { for x in 0..<w { out[x] += g[y * w + x] } }
        return gradient(out, Float(h))
    }

    private static func rows(_ g: UnsafeBufferPointer<Float>) -> [Float] {
        var out = [Float](repeating: 0, count: h)
        for y in 0..<h { for x in 0..<w { out[y] += g[y * w + x] } }
        return gradient(out, Float(w))
    }

    private static func gradient(_ a: [Float], _ n: Float) -> [Float] {
        (0..<(a.count - 1)).map { (a[$0 + 1] - a[$0]) / n }
    }

    private static func profileShift(_ a: [Float], _ b: [Float], limit: Int) -> Int {
        var best = 0
        var bestCost = Float.infinity
        for s in -limit...limit {
            var sum: Float = 0
            let lo = max(0, -s), hi = min(a.count, a.count - s)
            for i in lo..<hi { let d = b[i + s] - a[i]; sum += d * d }
            let c = sum / Float(hi - lo)
            if c < bestCost { bestCost = c; best = s }
        }
        return best
    }

    /// Mean absolute difference when the old picture is moved by (sx, sy); every second pixel is enough.
    private static func difference(_ p: UnsafeBufferPointer<Float>, _ c: UnsafeBufferPointer<Float>,
                                   _ sx: Int, _ sy: Int) -> Float {
        guard abs(sx) < w / 2, abs(sy) < h / 2 else { return .infinity }
        var sum: Float = 0
        var n = 0
        for y in stride(from: max(0, -sy), to: min(h, h - sy), by: 2) {
            for x in stride(from: max(0, -sx), to: min(w, w - sx), by: 2) {
                sum += abs(c[(y + sy) * w + x + sx] - p[y * w + x])
                n += 1
            }
        }
        return n > 0 ? sum / Float(n) : .infinity
    }
}
