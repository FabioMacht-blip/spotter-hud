import CoreGraphics
import Foundation

/// Notices when the scene jumps to another one from one picture to the next: a cut in a film the phone looks at, or the phone was covered and
/// points somewhere else afterwards. Everything remembered from before (boxes, masks, places on the plan) would then lie on the wrong things.
/// The picture is compared in 72 parts. A part that has moved is found again nearby; after a cut nearly all parts next to each other are gone at
/// once, on a screen in the picture only the parts of that screen.
/// A camera often catches one picture in which both scenes are mixed; so it is compared with the last picture and the one before that.
/// Measured with 160 joined film scenes (tools/street/cuts.py): all cuts in the whole picture and nine of ten on a screen in the picture
/// are noticed, every second with a mixed picture in between; by mistake 18 times in 4160 pictures, when the camera moves fast. In the second
/// after a cut 6 instead of 15 boxes lie on nothing, as many as before the cut; on a screen 7 instead of 12, before the cut 5.
struct SceneCut {
    static let cols = 6, rows = 12
    private static let bw = CameraMotion.w / cols, bh = CameraMotion.h / rows
    /// Where a part may have gone (in points of the small picture), nearest first: what stands still is found at once.
    private static let nearby: [(x: Int, y: Int)] = {
        var all: [(x: Int, y: Int)] = []
        for y in [-4, -2, 0, 2, 4] { for x in [-4, -2, 0, 2, 4] { all.append((x: x, y: y)) } }
        func far(_ p: (x: Int, y: Int)) -> Int { p.x * p.x + p.y * p.y }
        return all.sorted { far($0) < far($1) }
    }()
    /// The last two pictures with the shift that led to them, the newest first, and which parts had no likeness in the picture
    /// one or two before them (nil = nothing to see in them, like clear sky).
    private var past: [(gray: [Float], dx: Double, dy: Double, lost: [[Bool?]])] = []

    /// `gray` as in CameraMotion, `pan` = the shift it measured. Returns the area with a new scene (0…1), nil = the same scene goes on.
    mutating func update(_ gray: [Float], pan: (dx: Double, dy: Double)) -> CGRect? {
        guard gray.count == CameraMotion.w * CameraMotion.h else { return nil }
        var lost: [[Bool?]] = [], found: CGRect?
        var dx = pan.dx, dy = pan.dy
        for (i, p) in past.enumerated() {
            let gone = Self.compare(p.gray, gray, sx: Int((dx * Double(CameraMotion.w)).rounded()), sy: Int((dy * Double(CameraMotion.h)).rounded()))
            lost.append(gone)
            // The same comparison just before: who shakes the phone loses the parts picture after picture.
            let before = p.lost.indices.contains(i) ? p.lost[i] : []
            if let a = Self.area(gone, before: before) { found = found.map { $0.union(a) } ?? a }
            dx += p.dx; dy += p.dy
        }
        past.insert((gray, pan.dx, pan.dy, lost), at: 0)
        if past.count > 2 { past.removeLast() }
        return found
    }

    /// Per part: true = nothing nearby in the old picture looks like it.
    static func compare(_ old: [Float], _ new: [Float], sx: Int, sy: Int) -> [Bool?] {
        let w = CameraMotion.w, h = CameraMotion.h, n = Float(bw * bh)
        var out = [Bool?](repeating: nil, count: cols * rows)
        old.withUnsafeBufferPointer { p in
            new.withUnsafeBufferPointer { c in
                /// Mean and spread of a part whose top left corner is at (x, y); nil when it is not all in the picture.
                func stats(_ g: UnsafeBufferPointer<Float>, _ x: Int, _ y: Int) -> (mean: Float, dev: Float)? {
                    guard x >= 0, y >= 0, x + bw <= w, y + bh <= h else { return nil }
                    var s: Float = 0, q: Float = 0
                    for j in 0..<bh { for i in 0..<bw { let v = g[(y + j) * w + x + i]; s += v; q += v * v } }
                    let m = s / n
                    return (m, max(0, q / n - m * m).squareRoot())
                }
                for r in 0..<rows {
                    for k in 0..<cols {
                        let x = k * bw, y = r * bh
                        guard let b = stats(c, x, y) else { continue }
                        let same = stats(p, x - sx, y - sy)
                        // Nothing in it to recognise: no opinion, unless the one before was full of things.
                        if b.dev < 0.02 {
                            if let a = same, a.dev > 0.05 { out[r * cols + k] = true }
                            continue
                        }
                        if let a = same, a.dev < 0.02 {
                            if b.dev > 0.05 { out[r * cols + k] = true }
                            continue
                        }
                        // Stays nil when it came in from outside of the old picture.
                        for d in nearby {
                            let ox = x - sx + d.x, oy = y - sy + d.y
                            guard let a = stats(p, ox, oy) else { continue }
                            var s: Float = 0
                            for j in 0..<bh { for i in 0..<bw { s += c[(y + j) * w + x + i] * p[(oy + j) * w + ox + i] } }
                            out[r * cols + k] = s / n - a.mean * b.mean < 0.5 * a.dev * b.dev
                            if out[r * cols + k] == false { break }
                        }
                    }
                }
            }
        }
        return out
    }

    /// The largest area of parts next to each other that are nearly all gone, while outside of it nearly everything stayed.
    static func area(_ gone: [Bool?], before: [Bool?]) -> CGRect? {
        /// Sums over all parts above and left of a corner: any area is then four look-ups.
        func sums(_ f: (Int) -> Bool) -> [Int] {
            var s = [Int](repeating: 0, count: (cols + 1) * (rows + 1))
            for r in 0..<rows {
                for k in 0..<cols {
                    s[(r + 1) * (cols + 1) + k + 1] = s[r * (cols + 1) + k + 1] + s[(r + 1) * (cols + 1) + k] - s[r * (cols + 1) + k] + (f(r * cols + k) ? 1 : 0)
                }
            }
            return s
        }
        func count(_ s: [Int], _ a: Int, _ b: Int, _ l: Int, _ r: Int) -> Int {
            s[b * (cols + 1) + r] - s[a * (cols + 1) + r] - s[b * (cols + 1) + l] + s[a * (cols + 1) + l]
        }
        let lost = sums { gone[$0] == true }, known = sums { gone[$0] != nil }
        let allLost = lost[lost.count - 1], allKnown = known[known.count - 1]
        let last = before.isEmpty ? [] : before
        let wasLost = sums { last.isEmpty ? false : last[$0] == true }, wasKnown = sums { last.isEmpty ? false : last[$0] != nil }
        let restless = { (a: Int, b: Int, l: Int, r: Int, most: Double) -> Bool in
            Double(count(wasLost, a, b, l, r)) >= most * Double(max(1, count(wasKnown, a, b, l, r)))
        }
        // More than any movement does: everything is new. (Not picture after picture: that is a phone being shaken.)
        if allKnown >= 24, Double(allLost) > 0.65 * Double(allKnown), !restless(0, rows, 0, cols, 0.5) { return CGRect(x: 0, y: 0, width: 1, height: 1) }
        var best = 7, found: (a: Int, b: Int, l: Int, r: Int)?
        for a in 0..<(rows - 1) {
            for b in (a + 2)...rows {
                for l in 0..<(cols - 1) {
                    for r in (l + 2)...cols {
                        let n = (b - a) * (r - l)
                        if n < 10 { continue }
                        let k = count(known, a, b, l, r), q = count(lost, a, b, l, r)
                        guard k >= 6, k * 2 >= n, q * 4 >= k * 3 else { continue }
                        let points = q - 2 * (allLost - q)
                        if points > best { best = points; found = (a, b, l, r) }
                    }
                }
            }
        }
        guard let f = found, !restless(f.a, f.b, f.l, f.r, 0.35) else { return nil }
        return CGRect(x: Double(f.l) / Double(cols), y: Double(f.a) / Double(rows), width: Double(f.r - f.l) / Double(cols), height: Double(f.b - f.a) / Double(rows))
    }

    /// Does something at `r` belong to the scene that is gone? Its middle lies in the area, or most of it.
    static func hits(_ area: CGRect, _ r: CGRect) -> Bool {
        let a = area.insetBy(dx: -0.02, dy: -0.02)
        if a.contains(CGPoint(x: r.midX, y: r.midY)) { return true }
        let i = a.intersection(r)
        return !i.isNull && i.width * i.height > r.width * r.height * 0.5
    }
}
