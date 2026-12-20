import CoreGraphics
import Foundation

struct Detection {
    let rect: CGRect   // normalized, origin top-left
    let label: String
    let conf: Float
}

/// Small SORT-style tracker: constant-velocity prediction + greedy IoU matching.
final class ObjectTracker {
    final class Track {
        let id: Int
        let kind: ObjectKind
        let code: String
        var label: String
        var rect: CGRect
        var vel = CGVector.zero          // normalized units per second
        var conf: Float
        var hits = 1
        var misses = 0
        let born: Double
        var lastSeen: Double
        var motionEMA: Double = 0
        var dist: Double?
        var closing: Double?
        var cropCount = 0
        var cropArea: CGFloat = 0

        init(id: Int, kind: ObjectKind, code: String, det: Detection, time: Double) {
            self.id = id
            self.kind = kind
            self.code = code
            self.label = det.label
            self.rect = det.rect
            self.conf = det.conf
            self.born = time
            self.lastSeen = time
        }

        var area: CGFloat { rect.width * rect.height }
    }

    static let vehicleLabels: Set<String> = ["car", "truck", "bus", "motorcycle", "bicycle", "train"]
    static let objectLabels: Set<String> = ["traffic light", "stop sign", "fire hydrant", "parking meter",
                                            "bench", "dog", "cat", "bird", "horse"]
    /// Typical real-world heights in metres, used for the distance estimate.
    static let realHeight: [String: Double] = [
        "car": 1.5, "truck": 3.0, "bus": 3.1, "motorcycle": 1.2, "bicycle": 1.1, "train": 3.8,
        "person": 1.7, "traffic light": 0.9, "stop sign": 0.75, "fire hydrant": 0.7, "dog": 0.6,
    ]

    static func kind(for label: String) -> ObjectKind? {
        if vehicleLabels.contains(label) { return .vehicle }
        if label == "person" { return .person }
        if objectLabels.contains(label) { return .object }
        return nil
    }

    private(set) var tracks: [Track] = []
    private var counters: [ObjectKind: Int] = [:]
    private(set) var vehiclesSeen = 0

    private static func compatible(_ a: String, _ b: String) -> Bool {
        if a == b { return true }
        let cars: Set<String> = ["car", "truck", "bus"]
        return cars.contains(a) && cars.contains(b)
    }

    private static func iou(_ a: CGRect, _ b: CGRect) -> CGFloat {
        let i = a.intersection(b)
        if i.isNull || i.isEmpty { return 0 }
        let inter = i.width * i.height
        return inter / (a.width * a.height + b.width * b.height - inter)
    }

    private static func lerp(_ a: CGRect, _ b: CGRect, _ t: CGFloat) -> CGRect {
        CGRect(x: a.minX + (b.minX - a.minX) * t, y: a.minY + (b.minY - a.minY) * t,
               width: a.width + (b.width - a.width) * t, height: a.height + (b.height - a.height) * t)
    }

    func track(id: Int) -> Track? { tracks.first { $0.id == id } }

    func update(_ detections: [Detection], time: Double, dt: Double, focalPx: Double,
                frameHeightPx: Double, egoSpeed: Double?) -> [TrackSnapshot] {
        let dets = detections.filter { ObjectTracker.kind(for: $0.label) != nil && $0.conf >= 0.3 }
        let cdt = CGFloat(dt)
        let predicted = tracks.map { $0.rect.offsetBy(dx: $0.vel.dx * cdt, dy: $0.vel.dy * cdt) }

        // Candidate pairs, best first.
        var pairs: [(Int, Int, CGFloat)] = []
        for (ti, t) in tracks.enumerated() {
            for (di, d) in dets.enumerated() where ObjectTracker.compatible(t.label, d.label) {
                let overlap = ObjectTracker.iou(predicted[ti], d.rect)
                if overlap >= 0.2 {
                    pairs.append((ti, di, overlap))
                } else {
                    let dc = hypot(predicted[ti].midX - d.rect.midX, predicted[ti].midY - d.rect.midY)
                    if dc < 0.06 { pairs.append((ti, di, 0.19 - dc)) }
                }
            }
        }
        pairs.sort { $0.2 > $1.2 }

        var usedT = Set<Int>()
        var usedD = Set<Int>()
        var rawVel: [Int: CGVector] = [:]
        for (ti, di, _) in pairs where !usedT.contains(ti) && !usedD.contains(di) {
            usedT.insert(ti)
            usedD.insert(di)
            let t = tracks[ti]
            let d = dets[di]
            let v = CGVector(dx: (d.rect.midX - t.rect.midX) / cdt, dy: (d.rect.midY - t.rect.midY) / cdt)
            rawVel[ti] = v
            t.vel = CGVector(dx: t.vel.dx * 0.7 + v.dx * 0.3, dy: t.vel.dy * 0.7 + v.dy * 0.3)
            t.rect = ObjectTracker.lerp(t.rect, d.rect, 0.65)
            t.conf = t.conf * 0.7 + d.conf * 0.3
            if d.conf > 0.6 { t.label = d.label }
            t.hits += 1
            t.misses = 0
            t.lastSeen = time
            updateDistance(t, dt: dt, focalPx: focalPx, frameHeightPx: frameHeightPx)
        }

        // Motion relative to the median image motion (cancels out camera panning).
        let vs = rawVel.values
        let medX = ObjectTracker.median(vs.map { $0.dx })
        let medY = ObjectTracker.median(vs.map { $0.dy })
        let useMedian = vs.count >= 3
        for (ti, v) in rawVel {
            let rel = useMedian ? hypot(v.dx - medX, v.dy - medY) : hypot(v.dx, v.dy)
            let t = tracks[ti]
            t.motionEMA = t.motionEMA * 0.85 + Double(rel) * 0.15
        }

        // Unmatched tracks coast along their velocity and expire.
        for (ti, t) in tracks.enumerated() where !usedT.contains(ti) {
            t.misses += 1
            t.rect = predicted[ti]
        }
        tracks.removeAll { time - $0.lastSeen > 1.0 }

        // New tracks.
        for (di, d) in dets.enumerated() where !usedD.contains(di) && d.conf >= 0.45 {
            guard let kind = ObjectTracker.kind(for: d.label) else { continue }
            let n = (counters[kind] ?? 0) + 1
            counters[kind] = n
            if kind == .vehicle { vehiclesSeen = n }
            let prefix = kind == .vehicle ? "VEH" : (kind == .person ? "PED" : "OBJ")
            let t = Track(id: ObjectTracker.nextId(), kind: kind, code: String(format: "%@ %03d", prefix, n),
                          det: d, time: time)
            updateDistance(t, dt: dt, focalPx: focalPx, frameHeightPx: frameHeightPx)
            tracks.append(t)
        }

        let egoMoving = (egoSpeed ?? 0) > 1.5
        return tracks.filter { $0.hits >= 3 && $0.misses <= 5 }.map { t in
            let motion: String
            if t.kind == .object {
                motion = "STATIC"
            } else if egoMoving {
                motion = "EGO-MOTION"
            } else if time - t.born < 0.6 {
                motion = "UNKNOWN"
            } else {
                motion = t.motionEMA > 0.045 ? "MOVING" : "STATIONARY"
            }
            return TrackSnapshot(id: t.id, code: t.code, kind: t.kind, label: t.label,
                                 rect: t.rect, conf: t.conf, distM: t.dist, closingMS: t.closing,
                                 motion: motion, age: time - t.born)
        }
    }

    private func updateDistance(_ t: Track, dt: Double, focalPx: Double, frameHeightPx: Double) {
        guard let h = ObjectTracker.realHeight[t.label] else { return }
        let hpx = Double(t.rect.height) * frameHeightPx
        // Boxes cut off by the frame edge give wrong distances.
        guard hpx > 6, t.rect.minY > 0.005, t.rect.maxY < 0.995 else { return }
        let d = h * focalPx / hpx
        guard d.isFinite, d < 500 else { return }
        if let old = t.dist {
            let c = (old - d) / max(dt, 0.001)
            if c.isFinite { t.closing = (t.closing ?? c) * 0.9 + c * 0.1 }
            t.dist = old * 0.8 + d * 0.2
        } else {
            t.dist = d
        }
    }

    private static var idCounter = 0
    private static func nextId() -> Int {
        idCounter += 1
        return idCounter
    }

    private static func median(_ xs: [CGFloat]) -> CGFloat {
        guard !xs.isEmpty else { return 0 }
        let s = xs.sorted()
        return s[s.count / 2]
    }
}
