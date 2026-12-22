import CoreGraphics
import Foundation

/// One small copy of the camera picture per frame. Everything that needs only colours or brightness is worked out from
/// it: camera movement, colours of people, signatures against mix-ups, blue light, exposure. Fetching each of these from
/// the graphics chip one by one cost more than the work itself.
struct SmallFrame {
    static let w = 216, h = 384
    /// RGBA, top row first.
    var px = [UInt8](repeating: 0, count: SmallFrame.w * SmallFrame.h * 4)

    /// Brightness at half the size (108 × 192) for the camera movement: average of 2 × 2 points, green is close to brightness.
    func gray() -> [Float] {
        let w = Self.w, h = Self.h
        var out = [Float](repeating: 0, count: w * h / 4)
        px.withUnsafeBufferPointer { p in
            out.withUnsafeMutableBufferPointer { o in
                for y in 0..<(h / 2) {
                    for x in 0..<(w / 2) {
                        let i = (y * 2 * w + x * 2) * 4 + 1
                        o[y * w / 2 + x] = Float(Int(p[i]) + Int(p[i + 4]) + Int(p[i + w * 4]) + Int(p[i + w * 4 + 4])) / 1020
                    }
                }
            }
        }
        return out
    }

    /// Average colour of an area (normalized, top-left origin), 0…1. Big areas are sampled at up to 12 × 12 points.
    func color(_ r: CGRect, points: Int = 12) -> (r: Double, g: Double, b: Double)? {
        let a = r.intersection(CGRect(x: 0, y: 0, width: 1, height: 1))
        guard !a.isNull, a.width > 0, a.height > 0 else { return nil }
        let x0 = min(Self.w - 1, Int(a.minX * CGFloat(Self.w))), x1 = min(Self.w - 1, max(x0, Int((a.maxX * CGFloat(Self.w)).rounded(.up)) - 1))
        let y0 = min(Self.h - 1, Int(a.minY * CGFloat(Self.h))), y1 = min(Self.h - 1, max(y0, Int((a.maxY * CGFloat(Self.h)).rounded(.up)) - 1))
        let sx = max(1, (x1 - x0 + 1) / points), sy = max(1, (y1 - y0 + 1) / points)
        var s = (0, 0, 0), n = 0
        px.withUnsafeBufferPointer { p in
            var y = y0
            while y <= y1 {
                var x = x0
                while x <= x1 {
                    let i = (y * Self.w + x) * 4
                    s.0 += Int(p[i]); s.1 += Int(p[i + 1]); s.2 += Int(p[i + 2]); n += 1
                    x += sx
                }
                y += sy
            }
        }
        let k = Double(n) * 255
        return (Double(s.0) / k, Double(s.1) / k, Double(s.2) / k)
    }

    /// 4 × 4 average colours of the middle of a box. Too small boxes say nothing.
    func look(_ box: CGRect) -> Appearance? {
        let r = box.insetBy(dx: box.width * 0.1, dy: box.height * 0.1)
        guard r.width * CGFloat(Self.w) >= 4, r.height * CGFloat(Self.h) >= 4 else { return nil }
        var cells: [Float] = []
        cells.reserveCapacity(48)
        for y in 0..<4 {
            for x in 0..<4 {
                let c = CGRect(x: r.minX + r.width * CGFloat(x) / 4, y: r.minY + r.height * CGFloat(y) / 4, width: r.width / 4, height: r.height / 4)
                // Outside of the picture: the nearest cell inside would be a guess, so the whole look is left out.
                guard let m = color(c, points: 6) else { return nil }
                cells += [Float(m.r), Float(m.g), Float(m.b)]
            }
        }
        return Appearance(cells: cells)
    }

    /// Brightness, sharpness (edges) and glare on a coarse grid; share of strong blue points (emergency lights).
    func light() -> (mean: Double, edge: Double, glare: Double, blue: Double) {
        let w = 48, h = 86
        var lum = [Double](repeating: 0, count: w * h)
        var blue = 0
        px.withUnsafeBufferPointer { p in
            for i in stride(from: 0, to: p.count, by: 4) {
                let r = Int(p[i]), g = Int(p[i + 1]), b = Int(p[i + 2])
                if b > 170 && b > r * 3 / 2 + 20 && b > g + 25 { blue += 1 }
            }
            for y in 0..<h {
                for x in 0..<w {
                    let i = ((y * 2 + 1) * Self.h / (2 * h) * Self.w + (x * 2 + 1) * Self.w / (2 * w)) * 4
                    lum[y * w + x] = (0.299 * Double(p[i]) + 0.587 * Double(p[i + 1]) + 0.114 * Double(p[i + 2])) / 255
                }
            }
        }
        var edge = 0.0
        for y in 0..<(h - 1) {
            for x in 0..<(w - 1) {
                let i = y * w + x
                edge += abs(lum[i + 1] - lum[i]) + abs(lum[i + w] - lum[i])
            }
        }
        let n = Double(lum.count)
        return (lum.reduce(0, +) / n, edge / Double((w - 1) * (h - 1)), Double(lum.filter { $0 > 0.97 }.count) / n,
                Double(blue) / Double(Self.w * Self.h))
    }
}

/// Short-lived appearance signature (4×4 grid of average colours) used to give an object its old ID
/// back after it was hidden for a few seconds. Kept only in memory, for at most 10 s.
struct Appearance {
    var cells: [Float]     // 48 values 0…1

    func similarity(_ o: Appearance) -> Float {
        guard cells.count == o.cells.count, !cells.isEmpty else { return 0 }
        var d: Float = 0
        for i in cells.indices { d += abs(cells[i] - o.cells[i]) }
        return 1 - d / Float(cells.count) * 3   // mean difference of 0.1 per channel → 0.7
    }

    /// `keep`: share of the old picture. Unsure finds (somebody half hidden) change it only a little.
    mutating func blend(_ o: Appearance, keep: Float = 0.7) {
        guard cells.count == o.cells.count else { self = o; return }
        for i in cells.indices { cells[i] = cells[i] * keep + o.cells[i] * (1 - keep) }
    }
}
