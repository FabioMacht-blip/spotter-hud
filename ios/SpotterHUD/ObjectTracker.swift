import CoreGraphics
import Foundation

struct Detection {
    let rect: CGRect   // normalized, origin top-left
    let label: String
    let conf: Float
}

/// Small SORT-style tracker: constant-velocity prediction + greedy IoU matching.
/// Tracks must pass a confidence bar and (for vehicles, objects and people) an independent
/// on-device check before they are shown; failed tracks stay alive internally but hidden,
/// so the same false detection does not pop up again as a new track.
final class ObjectTracker {
    final class Track {
        let id: Int
        let kind: ObjectKind
        var code = ""
        var label: String
        var rect: CGRect
        var vel = CGVector.zero          // normalized units per second
        var conf: Float
        var confSum: Float
        var hits = 1
        var misses = 0
        let born: Double
        var lastSeen: Double
        var motionEMA: Double = 0
        var dist: Double?
        var closing: Double?
        var cropCount = 0
        var cropArea: CGFloat = 0

        /// nil = not checked yet, true = confirmed, false = rejected (hidden).
        var verified: Bool?
        var verifyArea: CGFloat = 0
        var rejected = false
        var published = false
        var humanMisses = 0
        var lidarDist: Double?
        var lidarTime: Double = 0

        // People only (computed on the phone, never stored or sent)
        var upperColor: String?
        var lowerColor: String?
        var shoeColor: String?
        var carrying: [String: Double] = [:]   // item -> last seen time
        var pose: [String: CGPoint] = [:]
        var poseTime: Double = 0
        var raisedWristX: [CGFloat] = []         // for wave detection

        /// Image motion relative to the median motion of all tracks (camera pan removed).
        var relVel = CGVector.zero

        init(id: Int, kind: ObjectKind, det: Detection, time: Double) {
            self.id = id
            self.kind = kind
            self.label = det.label
            self.rect = det.rect
            self.conf = det.conf
            self.confSum = det.conf
            self.born = time
            self.lastSeen = time
        }

        var area: CGFloat { rect.width * rect.height }
        var meanConf: Float { confSum / Float(hits) }
    }

    static let vehicleLabels: Set<String> = ["car", "truck", "bus", "motorcycle", "bicycle", "train"]
    static let objectLabels: Set<String> = ["traffic light", "stop sign", "fire hydrant", "parking meter",
                                            "bench", "dog", "cat", "bird", "horse", "airplane", "kite"]
    /// Things people carry; they are attached to a person instead of getting their own track.
    static let accessoryLabels: Set<String> = ["backpack", "handbag", "umbrella", "suitcase", "tie",
                                               "cell phone", "skateboard", "sports ball"]

    /// Minimum detector confidence to start a track. Rare or easily confused classes need more.
    static let startConf: [String: Float] = [
        "car": 0.5, "truck": 0.6, "bus": 0.65, "motorcycle": 0.55, "bicycle": 0.5, "train": 0.8,
        "person": 0.55, "bench": 0.7, "dog": 0.6, "cat": 0.6, "bird": 0.6, "horse": 0.7,
        "airplane": 0.45, "kite": 0.55,
    ]
    /// Minimum average confidence over the track's life before it is shown.
    static let showConf: [String: Float] = [
        "car": 0.5, "truck": 0.55, "bus": 0.6, "motorcycle": 0.5, "bicycle": 0.45, "train": 0.75,
        "person": 0.5, "bench": 0.65, "airplane": 0.45,
    ]

    /// The 80 classes of the main detector (COCO). Anything else comes from the hand-held model.
    static let cocoLabels: Set<String> = [
        "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat", "traffic light",
        "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat", "dog", "horse", "sheep", "cow",
        "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee",
        "skis", "snowboard", "sports ball", "kite", "baseball bat", "baseball glove", "skateboard", "surfboard",
        "tennis racket", "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple",
        "sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
        "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse", "remote", "keyboard",
        "cell phone", "microwave", "oven", "toaster", "sink", "refrigerator", "book", "clock", "vase",
        "scissors", "teddy bear", "hair drier", "toothbrush",
    ]
    static func isCocoLabel(_ l: String) -> Bool { cocoLabels.contains(l) }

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
    private var focalPx: Double = 1000
    private var frameWidthPx: Double = 720

    private static func compatible(_ a: String, _ b: String) -> Bool {
        if a == b { return true }
        let cars: Set<String> = ["car", "truck", "bus"]
        return cars.contains(a) && cars.contains(b)
    }

    static func iou(_ a: CGRect, _ b: CGRect) -> CGFloat {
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

    /// Tracks that still need the on-device check (largest first).
    func needsVerification() -> [Track] {
        tracks.filter { t in
            !t.rejected && t.kind != .person && t.hits >= 4 && t.misses == 0 &&
                (t.verified == nil || (t.verified == false && t.area > t.verifyArea * 2.5))
        }
        .sorted { $0.area > $1.area }
    }

    func update(_ detections: [Detection], time: Double, dt: Double, focalPx: Double,
                frameHeightPx: Double, frameWidthPx: Double, egoSpeed: Double?) -> [TrackSnapshot] {
        self.focalPx = focalPx
        self.frameWidthPx = frameWidthPx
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
            t.confSum += d.conf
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
            let rv = useMedian ? CGVector(dx: v.dx - medX, dy: v.dy - medY) : v
            t.relVel = CGVector(dx: t.relVel.dx * 0.8 + rv.dx * 0.2, dy: t.relVel.dy * 0.8 + rv.dy * 0.2)
        }

        // Unmatched tracks coast along their velocity and expire.
        for (ti, t) in tracks.enumerated() where !usedT.contains(ti) {
            t.misses += 1
            t.rect = predicted[ti]
        }
        tracks.removeAll { time - $0.lastSeen > (($0.rejected) ? 2.0 : 1.0) }

        // New tracks (need a class-specific confidence; IDs are only assigned once shown).
        for (di, d) in dets.enumerated() where !usedD.contains(di) {
            guard let kind = ObjectTracker.kind(for: d.label),
                  d.conf >= ObjectTracker.startConf[d.label, default: 0.55] else { continue }
            let t = Track(id: ObjectTracker.nextId(), kind: kind, det: d, time: time)
            updateDistance(t, dt: dt, focalPx: focalPx, frameHeightPx: frameHeightPx)
            tracks.append(t)
        }

        return snapshots(time: time, egoSpeed: egoSpeed)
    }

    /// Visible tracks right now (also used after verification changed something).
    func snapshots(time: Double, egoSpeed: Double?) -> [TrackSnapshot] {
        let egoMoving = (egoSpeed ?? 0) > 1.5
        var out: [TrackSnapshot] = []
        for t in tracks where isVisible(t) {
            if !t.published {
                t.published = true
                let n = (counters[t.kind] ?? 0) + 1
                counters[t.kind] = n
                let prefix = t.kind == .vehicle ? "VEH" : (t.kind == .person ? "PED" : "OBJ")
                t.code = String(format: "%@ %03d", prefix, n)
            }
            out.append(snapshot(t, time: time, egoMoving: egoMoving))
        }
        return out
    }

    private func isVisible(_ t: Track) -> Bool {
        guard !t.rejected, t.hits >= 5, t.misses <= 5,
              t.meanConf >= ObjectTracker.showConf[t.label, default: 0.6] else { return false }
        switch t.kind {
        case .person:
            // Only when Apple's human detector agrees (stops hands, arms, mannequins and posters).
            return t.verified == true
        case .vehicle, .object:
            return t.verified == true || (t.verified == nil && t.meanConf >= 0.8)
        }
    }

    private func snapshot(_ t: Track, time: Double, egoMoving: Bool) -> TrackSnapshot {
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
        // Sideways speed in m/s from the box motion and the distance.
        var lateral: Double?
        if let d = t.dist, focalPx > 0 {
            let l = Double(t.relVel.dx) * frameWidthPx * d / focalPx
            if l.isFinite { lateral = abs(l) }
        }

        var person: PersonAttributes?
        if t.kind == .person {
            let carrying = t.carrying.filter { time - $0.value < 2.0 }.keys.sorted()
            let pose = time - t.poseTime < 1.0 ? t.pose : [:]
            let speed = ((t.closing ?? 0) * (t.closing ?? 0) + (lateral ?? 0) * (lateral ?? 0)).squareRoot()
            let posture = ObjectTracker.action(t, pose: pose, motion: motion, speed: speed,
                                               carrying: carrying, egoMoving: egoMoving)
            person = PersonAttributes(upper: t.upperColor, lower: t.lowerColor, shoes: t.shoeColor,
                                      carrying: carrying.map { $0.uppercased() }, posture: posture, pose: pose)
        }

        // Foot point in 2 s, and whether a person/bike is heading into the area straight ahead.
        var predicted: CGPoint?
        var crossing = false
        if t.kind != .object, motion == "MOVING" || (egoMoving && t.kind == .person) {
            let foot = CGPoint(x: t.rect.midX, y: t.rect.maxY)
            let p = CGPoint(x: foot.x + t.relVel.dx * 2, y: foot.y + t.relVel.dy * 2)
            if hypot(p.x - foot.x, p.y - foot.y) > 0.02 { predicted = p }
            if let p = predicted, t.kind == .person || t.label == "bicycle" || t.label == "motorcycle",
               let d = t.dist, d < 30 {
                let corridor: ClosedRange<CGFloat> = 0.36...0.64
                crossing = !corridor.contains(foot.x) && corridor.contains(p.x) && abs(t.relVel.dx) > 0.04
            }
        }

        let useLidar = t.lidarDist != nil && time - t.lidarTime < 0.5
        return TrackSnapshot(id: t.id, code: t.code, kind: t.kind, label: t.label,
                             rect: t.rect, conf: t.conf, distM: useLidar ? t.lidarDist : t.dist,
                             closingMS: t.closing,
                             motion: motion, age: time - t.born, person: person,
                             lateralMS: lateral, predicted: predicted, crossing: crossing, lidar: useLidar)
    }

    /// Simple activity guess from body joints and motion.
    private static func action(_ t: Track, pose: [String: CGPoint], motion: String, speed: Double,
                               carrying: [String], egoMoving: Bool) -> String {
        let h = max(t.rect.height, 0.001)
        let head = pose["nose"] ?? pose["neck"]
        func above(_ w: CGPoint?) -> Bool {
            guard let w, let head else { return false }
            return w.y < head.y - h * 0.02
        }
        let lw = pose["lWrist"], rw = pose["rWrist"]
        let raised = [lw, rw].compactMap { $0 }.filter { above($0) }
        if raised.count == 1 {
            t.raisedWristX.append(raised[0].x)
            if t.raisedWristX.count > 12 { t.raisedWristX.removeFirst() }
        } else {
            t.raisedWristX.removeAll()
        }
        if raised.count == 2 { return "ARMS RAISED" }
        if raised.count == 1 {
            let xs = t.raisedWristX
            if let lo = xs.min(), let hi = xs.max(), xs.count >= 4, hi - lo > t.rect.width * 0.15 { return "WAVING" }
            return "HAND RAISED"
        }
        // Wrist next to the head, elbow below it: phone call.
        if let head {
            for (w, e) in [(lw, pose["lElbow"]), (rw, pose["rElbow"])] {
                if let w, let e, hypot(w.x - head.x, w.y - head.y) < h * 0.12, e.y > w.y { return "ON PHONE" }
            }
        }
        if carrying.contains("cell phone") { return "USING PHONE" }
        if let hip = pose["lHip"] ?? pose["rHip"], let knee = pose["lKnee"] ?? pose["rKnee"],
           abs(knee.y - hip.y) < h * 0.1 {
            return "SITTING"
        }
        if motion == "MOVING" && !egoMoving {
            return speed > 2.6 ? "RUNNING" : "WALKING"
        }
        let aspect = t.rect.width / h
        if aspect > 0.8 && t.rect.maxY < 0.98 { return "SITTING / CROUCHING" }
        return "STANDING"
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
