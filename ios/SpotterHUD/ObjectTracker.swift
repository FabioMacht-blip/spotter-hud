import CoreGraphics
import Foundation

struct Detection {
    let rect: CGRect   // normalized, origin top-left
    let label: String
    let conf: Float
}

/// 1-D constant-velocity Kalman filter (position and velocity).
struct Kalman1D {
    var x: Double
    var v: Double = 0
    var p00: Double, p01: Double = 0, p11: Double
    let q: Double      // how much the velocity may change (process noise)

    init(_ x: Double, q: Double, posVar: Double = 1e-4, velVar: Double = 0.25) {
        self.x = x
        self.q = q
        p00 = posVar
        p11 = velVar
    }

    mutating func predict(_ dt: Double) {
        x += v * dt
        let dt2 = dt * dt
        p00 += dt * (2 * p01 + dt * p11) + q * dt2 * dt2 / 4
        p01 += dt * p11 + q * dt2 * dt / 2
        p11 += q * dt2
    }

    mutating func update(_ z: Double, r: Double) {
        let s = p00 + r
        guard s > 0 else { return }
        let k0 = p00 / s, k1 = p01 / s
        let y = z - x
        x += k0 * y
        v += k1 * y
        let n00 = (1 - k0) * p00, n01 = (1 - k0) * p01, n11 = p11 - k1 * p01
        p00 = n00; p01 = n01; p11 = n11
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

    mutating func blend(_ o: Appearance) {
        guard cells.count == o.cells.count else { self = o; return }
        for i in cells.indices { cells[i] = cells[i] * 0.7 + o.cells[i] * 0.3 }
    }
}

/// Box drawn in debug mode for a candidate that is not shown (yet).
struct DebugBox: Identifiable, Equatable {
    let id: Int
    let rect: CGRect
    let text: String
    let state: String      // WAIT, CHECK, FAILED, LOWCONF, LOST
}

/// SORT-style tracker: constant-velocity prediction, matching by overlap or (for small and fast
/// objects) by distance, label voting, and coasting through short occlusions.
/// A track is shown when it is confirmed either by an independent on-device check (big boxes)
/// or by being stable over many frames (small, far objects, where those checks are unreliable).
/// Rejected tracks stay alive internally but hidden, so the same false detection does not pop up again.
final class ObjectTracker {
    /// Settings measured with the street test (tools/street/tune.py).
    struct Tuning {
        var keepShown = 2.0       // searched frames without a find before a shown box disappears
        var keepStill = 3.0       // the same for well-known objects that stand still
        var sizeCoast = 0.5       // how much an unseen box goes on growing or shrinking
        var slowdown = 0.8        // how fast an unseen box stops moving
        var agility = 0.4         // how quickly the box follows a change of speed
        var posNoise = 0.06       // how much the detector's position jitters (share of the box size)
        var sizeNoise = 0.1
        var minHits = 4.0         // finds before a box is shown
        var showScale = 1.0       // on the confidence needed to be shown
        var recent = 0.0          // current confidence needed to stay on screen
        // People the detector is unsure about (far, half hidden): shown once they were found again and again.
        var personStart = 0.22    // confidence to start following a person
        var steadyShow = 0.28     // average confidence that is enough for a steady person
        var steadyHits = 10.0     // finds that make a person steady
        var steadyRatio = 0.4     // share of the searched frames with a find
    }
    static var tuning = Tuning()

    final class Track {
        var id: Int
        let kind: ObjectKind
        var code = ""
        var label: String
        var rect: CGRect
        var vel = CGVector.zero          // normalized units per second
        var conf: Float
        var confSum: Float
        var hits = 1
        var misses = 0
        /// Frames since the track started (for the hit ratio).
        var frames = 1
        var labelVotes: [String: Float] = [:]
        var verifyTime: Double = 0
        var kx: Kalman1D, ky: Kalman1D, kw: Kalman1D, kh: Kalman1D
        var kd: Kalman1D?
        var kdTime: Double = 0
        var appearance: Appearance?
        var appearanceTime: Double = 0
        var born: Double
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
        /// Only a hand in front of the camera, no person (CameraPipeline.findOwnHands).
        var isHand = false
        /// Close looks in a row that found nobody here (large boxes only: far people are often missed) (plush toy, coat on a hook), and when a face, a
        /// skeleton or a close look last proved a person.
        var emptyLooks = 0
        var bodyTime: Double = -100
        var bodyCheck: Double = -100
        var noPerson: Bool { isHand || emptyLooks >= 4 }
        var published = false
        var humanMisses = 0
        /// How often Apple's human or pose detector agreed.
        var humanHits = 0
        /// Second box on the same person (or a car seen through or behind a much bigger car box): not shown.
        var duplicate = false
        /// Box around several separate people (no person itself, so no head of its own).
        var group = false
        /// How often shape and place did not fit the label lately (0…1); from 0.5 on the box is not shown.
        var oddness: Double = 0
        /// Person shown only because of many weak finds, not confirmed by Apple's check: no red alarm.
        var unsure: Bool { kind == .person && verified != true && meanConf < ObjectTracker.showConf["person"]! }
        var odd: Bool { oddness > 0.5 }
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
            self.labelVotes = [det.label: det.conf]
            kx = Kalman1D(Double(det.rect.midX), q: ObjectTracker.tuning.agility)
            ky = Kalman1D(Double(det.rect.midY), q: ObjectTracker.tuning.agility)
            kw = Kalman1D(Double(det.rect.width), q: 0.05, velVar: 0.01)
            kh = Kalman1D(Double(det.rect.height), q: 0.05, velVar: 0.01)
        }

        /// Box from the filter state.
        func syncRect() {
            let w = max(0.002, kw.x), h = max(0.002, kh.x)
            rect = CGRect(x: kx.x - w / 2, y: ky.x - h / 2, width: w, height: h)
            vel = CGVector(dx: kx.v, dy: ky.v)
        }

        /// Measurement noise grows with the box size (big boxes jitter more in absolute terms).
        func correct(_ r: CGRect) {
            let s = Double(max(r.width, r.height))
            let rp = pow(0.002 + ObjectTracker.tuning.posNoise * s, 2), rs = pow(0.003 + ObjectTracker.tuning.sizeNoise * s, 2)
            kx.update(Double(r.midX), r: rp)
            ky.update(Double(r.midY), r: rp)
            kw.update(Double(r.width), r: rs)
            kh.update(Double(r.height), r: rs)
            syncRect()
        }

        var area: CGFloat { rect.width * rect.height }
        var meanConf: Float { confSum / Float(hits) }
        var hitRatio: Double { Double(hits) / Double(max(1, frames)) }
    }

    static let vehicleLabels: Set<String> = ["car", "truck", "bus", "motorcycle", "bicycle", "train"]
    static let objectLabels: Set<String> = ["traffic light", "stop sign", "fire hydrant", "parking meter",
                                            "bench", "dog", "cat", "bird", "horse", "airplane", "kite"]
    /// Things people carry; they are attached to a person instead of getting their own track.
    static let accessoryLabels: Set<String> = ["backpack", "handbag", "umbrella", "suitcase", "tie",
                                               "cell phone", "skateboard", "sports ball"]

    /// Minimum detector confidence to start a track. Rare or easily confused classes need more.
    /// Kept low so far objects are picked up; they still have to be confirmed before they are shown.
    static let startConf: [String: Float] = [
        "car": 0.3, "truck": 0.38, "bus": 0.42, "motorcycle": 0.33, "bicycle": 0.33, "train": 0.7,
        "person": 0.3, "bench": 0.6, "dog": 0.45, "cat": 0.45, "bird": 0.5, "horse": 0.55,
        "airplane": 0.35, "kite": 0.45,
    ]
    /// Minimum average confidence over the track's life before it is shown.
    static let showConf: [String: Float] = [
        "car": 0.42, "truck": 0.47, "bus": 0.5, "motorcycle": 0.43, "bicycle": 0.42, "train": 0.7,
        "person": 0.42, "bench": 0.6, "airplane": 0.4, "dog": 0.5, "cat": 0.5,
    ]
    /// Average confidence this track needs. Many finds in the same place make up for low confidence.
    private func neededConf(_ t: Track) -> Double {
        let k = ObjectTracker.tuning
        let base = Double(ObjectTracker.showConf[t.label, default: 0.6]) * k.showScale * (night ? 0.9 : 1)
        let steady = t.kind == .person && Double(t.hits) >= k.steadyHits && t.hitRatio >= k.steadyRatio
        return steady ? min(base, k.steadyShow) : base
    }

    /// Groups whose labels the detector often swaps for the same object.
    static let labelGroups: [Set<String>] = [["car", "truck", "bus"], ["motorcycle", "bicycle"]]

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
    /// Shown tracks that were lost recently (for re-identification), with the time they were lost.
    private var lost: [(track: Track, time: Double)] = []
    /// Dark scene: the detector is less sure, so thresholds are a little lower (and more frames needed).
    var night = false
    /// Row of the horizon at a column of the picture (0…1), if the phone knows its tilt.
    var horizon: ((Double) -> Double?)?
    private var counters: [ObjectKind: Int] = [:]
    private var focalPx: Double = 1000
    private var frameWidthPx: Double = 720
    private var frameHeightPx: Double = 1280

    static func compatible(_ a: String, _ b: String) -> Bool {
        if a == b { return true }
        return labelGroups.contains { $0.contains(a) && $0.contains(b) }
    }

    /// Removes duplicate boxes (same object found by the full frame and the zoom tile, or as both
    /// "car" and "truck"); the more confident one wins.
    static func merge(_ dets: [Detection]) -> [Detection] {
        var out: [Detection] = []
        for d in dets.sorted(by: { $0.conf > $1.conf }) {
            let dup = out.contains { o in
                compatible(o.label, d.label) && (iou(o.rect, d.rect) > 0.55 ||
                    (iou(o.rect, d.rect) > 0.3 && o.rect.intersection(d.rect).width * o.rect.intersection(d.rect).height
                        > 0.8 * min(o.rect.width * o.rect.height, d.rect.width * d.rect.height)))
            }
            if !dup { out.append(d) }
        }
        return out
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

    /// Tracks that still need the on-device check (largest first). Only boxes with enough pixels;
    /// a failed check is repeated when the object got clearly bigger or after 2.5 s.
    func needsVerification(time: Double, minWidthPx: Double, minHeightPx: Double,
                           frameWidthPx: Double, frameHeightPx: Double) -> [Track] {
        tracks.filter { t in
            guard !t.rejected, t.kind != .person, t.hits >= 3, t.misses == 0,
                  Double(t.rect.width) * frameWidthPx >= minWidthPx,
                  Double(t.rect.height) * frameHeightPx >= minHeightPx else { return false }
            if t.verified == nil { return true }
            return t.verified == false && (t.area > t.verifyArea * 1.8 || time - t.verifyTime > 2.5)
        }
        .sorted { $0.area > $1.area }
    }

    /// Confirmation over time: small boxes (where Apple's checks don't work) that were found in most
    /// frames with good confidence. Big boxes always need the independent check.
    private func stableSmall(_ t: Track) -> Bool {
        let hPx = Double(t.rect.height) * frameHeightPx
        let wPx = Double(t.rect.width) * frameWidthPx
        let show = Float(neededConf(t))
        let extra = night ? 4 : 0
        switch t.kind {
        case .person:
            // Hands and arms close to the camera are big boxes; far people are small and upright.
            let upright = t.rect.height / max(t.rect.width, 0.001) * 16 / 9 >= 1.2
            return hPx < 0.28 * frameHeightPx && upright && t.hits >= 10 + extra && t.hitRatio >= 0.45
                && t.meanConf >= show + 0.03
        case .vehicle, .object:
            return (wPx < 64 || hPx < 48) && t.hits >= 8 + extra && t.hitRatio >= 0.45 && t.meanConf >= show + 0.05
        }
    }

    /// Smoothed camera movement per frame (share of the picture).
    private var panning: Double = 0

    /// The camera moved: everything that belongs to the scene moves along at once. The filters then only
    /// have to follow the objects themselves.
    func moveScene(dx: Double, dy: Double) {
        panning = panning * 0.6 + (dx * dx + dy * dy).squareRoot() * 0.4
        guard dx != 0 || dy != 0 else { return }
        for t in tracks + lost.map({ $0.track }) {
            t.kx.x += dx
            t.ky.x += dy
            t.rect = t.rect.offsetBy(dx: dx, dy: dy)
            t.pose = t.pose.mapValues { CGPoint(x: $0.x + dx, y: $0.y + dy) }
            t.raisedWristX = t.raisedWristX.map { $0 + CGFloat(dx) }
        }
    }

    func update(_ detections: [Detection], time: Double, dt: Double, focalPx: Double,
                frameHeightPx: Double, frameWidthPx: Double, egoSpeed: Double?,
                coverage: CGRect = CGRect(x: 0, y: 0, width: 1, height: 1)) -> [TrackSnapshot] {
        self.focalPx = focalPx
        self.frameWidthPx = frameWidthPx
        self.frameHeightPx = frameHeightPx
        let dets = detections.filter { ObjectTracker.kind(for: $0.label) != nil && $0.conf >= 0.22 }
        // Kalman prediction for every track; matching uses the predicted boxes.
        func covered(_ t: Track) -> Bool { coverage.contains(CGPoint(x: t.rect.midX, y: t.rect.midY)) }
        for t in tracks {
            t.kx.predict(dt); t.ky.predict(dt); t.kw.predict(dt); t.kh.predict(dt)
            t.syncRect()
            if covered(t) { t.frames += 1 }
        }
        let predicted = tracks.map { $0.rect }

        // Candidate pairs, best first: overlap, or for small/fast objects closeness relative to the box size.
        var pairs: [(Int, Int, CGFloat)] = []
        for (ti, t) in tracks.enumerated() {
            let p = predicted[ti]
            let size = max(p.width, p.height * 16 / 9)     // in units of the frame width
            let gate = max(0.035, size * 0.6) + CGFloat(t.misses) * 0.004
            for (di, d) in dets.enumerated() where ObjectTracker.compatible(t.label, d.label) {
                let overlap = ObjectTracker.iou(p, d.rect)
                let bonus: CGFloat = t.published ? 0.02 : 0
                if overlap >= 0.15 {
                    pairs.append((ti, di, overlap + bonus))
                } else {
                    let dc = hypot(p.midX - d.rect.midX, (p.midY - d.rect.midY) * 16 / 9)
                    let ratio = (d.rect.width * d.rect.height) / max(p.width * p.height, 0.000001)
                    if dc < gate, ratio > 0.4, ratio < 2.5 { pairs.append((ti, di, 0.14 * (1 - dc / gate) + bonus)) }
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
            t.correct(d.rect)
            rawVel[ti] = t.vel
            t.conf = t.conf * 0.7 + d.conf * 0.3
            t.confSum += d.conf
            // Label by vote over the track's life (stops car/truck flicker).
            t.labelVotes[d.label, default: 0] += d.conf
            if let best = t.labelVotes.max(by: { $0.value < $1.value })?.key { t.label = best }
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

        // Unmatched tracks coast along their (slowing) velocity; shown tracks survive short occlusions.
        for (ti, t) in tracks.enumerated() where !usedT.contains(ti) && covered(t) {
            t.misses += 1
            t.kx.v *= ObjectTracker.tuning.slowdown; t.ky.v *= ObjectTracker.tuning.slowdown; t.kw.v *= ObjectTracker.tuning.sizeCoast; t.kh.v *= ObjectTracker.tuning.sizeCoast
            t.syncRect()
        }
        let expired = tracks.filter { t in
            let keep: Double = t.rejected ? 2.0 : (t.published ? 2.0 : 0.7)
            return time - t.lastSeen > keep || t.rect.maxX < 0 || t.rect.minX > 1 || t.rect.maxY < 0 || t.rect.minY > 1
        }
        if !expired.isEmpty {
            let gone = Set(expired.map { $0.id })
            for t in expired where t.published && !t.rejected && t.appearance != nil { lost.append((t, time)) }
            tracks.removeAll { gone.contains($0.id) }
        }
        lost.removeAll { time - $0.time > 10 }
        // Two tracks on the same object: keep the older one.
        var drop = Set<Int>()
        for i in tracks.indices {
            for j in tracks.indices where j > i && !drop.contains(tracks[i].id) && !drop.contains(tracks[j].id) {
                let a = tracks[i], b = tracks[j]
                guard a.kind == b.kind, ObjectTracker.iou(a.rect, b.rect) > 0.6 else { continue }
                let loser = (a.published && !b.published) || (a.published == b.published && a.born <= b.born) ? b : a
                drop.insert(loser.id)
            }
        }
        if !drop.isEmpty { tracks.removeAll { drop.contains($0.id) } }

        markDuplicates()
        checkPlausibility(speed: egoSpeed)

        // New tracks (need a class-specific confidence; IDs are only assigned once shown).
        for (di, d) in dets.enumerated() where !usedD.contains(di) {
            guard let kind = ObjectTracker.kind(for: d.label),
                  d.conf >= (kind == .person ? Float(ObjectTracker.tuning.personStart) : ObjectTracker.startConf[d.label, default: 0.55]) else { continue }
            let t = Track(id: ObjectTracker.nextId(), kind: kind, det: d, time: time)
            updateDistance(t, dt: dt, focalPx: focalPx, frameHeightPx: frameHeightPx)
            t.oddness = isOdd(t, speed: egoSpeed) ? 1 : 0
            tracks.append(t)
        }

        return snapshots(time: time, egoSpeed: egoSpeed)
    }

    private func isOdd(_ t: Track, speed: Double?) -> Bool {
        Plausibility.implausible(label: t.label, rect: t.rect, conf: Double(t.meanConf),
                                 frame: CGSize(width: frameWidthPx, height: frameHeightPx), speed: speed,
                                 horizon: horizon?(Double(t.rect.midX)))
    }

    /// Odd boxes are only hidden, not deleted: plates and heads inside them still get masked.
    private func checkPlausibility(speed: Double?) {
        for t in tracks where t.misses == 0 {
            t.oddness = t.oddness * 0.8 + (isOdd(t, speed: speed) ? 0.2 : 0)
        }
    }

    /// Several boxes on one person (head only, upper body, whole body) and boxes around a whole group:
    /// only one per person stays visible. The limits are lower for boxes that are already hidden (no flicker).
    private func markDuplicates() {
        func inside(_ a: CGRect, _ b: CGRect) -> CGFloat {
            let i = a.intersection(b)
            return i.isNull || a.isEmpty ? 0 : i.width * i.height / (a.width * a.height)
        }
        // Small car boxes lying almost completely inside a much bigger car box: mostly reflections or a car
        // seen through the windows. A car behind usually sticks out of the bigger box and stays.
        let cars = tracks.filter { $0.kind == .vehicle && !$0.rejected && ["car", "truck", "bus"].contains($0.label) }
        for c in cars {
            let limit: CGFloat = c.duplicate ? 0.75 : 0.85
            c.duplicate = cars.contains { big in
                big !== c && big.published && !big.duplicate && !big.odd && big.area >= c.area * 3 && inside(c.rect, big.rect) > limit
            }
        }

        let people = tracks.filter { $0.kind == .person && !$0.rejected }
        let was = Set(people.filter { $0.duplicate }.map { $0.id })
        for t in people { t.duplicate = false; t.group = false }
        // A box around two or more separate people is no person. They must be about as tall as the box:
        // small people inside a tall box are standing behind somebody close to the camera.
        for g in people {
            let limit: CGFloat = was.contains(g.id) ? 0.65 : 0.8
            // Not only shown people: otherwise the big box comes first and keeps the others hidden for good.
            let parts = people.filter { $0 !== g && ($0.published || $0.hits >= 3) && $0.area < g.area * 0.75
                && $0.rect.height > g.rect.height * 0.55 && inside($0.rect, g.rect) > limit }
            let separate = parts.contains { a in parts.contains { b in a !== b && ObjectTracker.iou(a.rect, b.rect) < 0.1 } }
            if separate { g.duplicate = true; g.group = true }
        }
        for (i, a) in people.enumerated() where !a.duplicate {
            for b in people[(i + 1)...] where !a.duplicate && !b.duplicate {
                let known = was.contains(a.id) || was.contains(b.id)
                let overlap = ObjectTracker.iou(a.rect, b.rect)
                let contained = max(inside(a.rect, b.rect), inside(b.rect, a.rect))
                guard overlap > (known ? 0.35 : 0.45) || (contained > (known ? 0.65 : 0.8) && overlap > (known ? 0.18 : 0.25))
                else { continue }
                // The one that is already on screen stays; otherwise the older one.
                let keepA = a.published != b.published ? a.published : a.born <= b.born
                if keepA { b.duplicate = true } else { a.duplicate = true }
            }
        }
    }

    /// Visible tracks right now (also used after verification changed something).
    func snapshots(time: Double, egoSpeed: Double?) -> [TrackSnapshot] {
        let egoMoving = (egoSpeed ?? 0) > 1.5
        var out: [TrackSnapshot] = []
        for t in tracks where isVisible(t) {
            if !t.published, let old = reidentify(t, time: time) {
                // Same object as one lost a few seconds ago: it gets its old ID and code back.
                t.id = old.id
                t.code = old.code
                t.published = true
                t.born = old.born
                if t.verified == nil { t.verified = old.verified }
            }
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

    /// Looks for a recently lost track that matches in kind, look, size and plausible position.
    private func reidentify(_ t: Track, time: Double) -> Track? {
        guard let look = t.appearance else { return nil }
        var best: (Int, Float)?
        for (i, l) in lost.enumerated() {
            let o = l.track
            guard o.kind == t.kind, ObjectTracker.compatible(o.label, t.label), let ol = o.appearance else { continue }
            let ratio = t.area / max(o.area, 0.000001)
            guard ratio > 0.35, ratio < 2.8 else { continue }
            let gap = time - l.time + 2      // it was coasting for ~2 s before it was dropped
            let dc = hypot(t.rect.midX - o.rect.midX, (t.rect.midY - o.rect.midY) * 16 / 9)
            guard Double(dc) < 0.12 + 0.06 * gap else { continue }
            let sim = look.similarity(ol)
            if sim >= 0.8, sim > best?.1 ?? 0 { best = (i, sim) }
        }
        guard let b = best else { return nil }
        return lost.remove(at: b.0).track
    }

    /// Candidates that are not shown, with the reason (debug mode).
    func debugBoxes(time: Double) -> [DebugBox] {
        var out: [DebugBox] = []
        for t in tracks where !t.duplicate && !(t.published && isVisible(t)) {
            let show = Float(neededConf(t))
            let state: String
            if t.rejected || t.verified == false { state = "FAILED" }
            else if t.odd { state = "SHAPE" }
            else if t.meanConf < show { state = "LOWCONF" }
            else if t.misses > 0 { state = "LOST" }
            else if t.hits < 4 { state = "WAIT" }
            else { state = "CHECK" }
            let text = String(format: "%@ %.2f H%d R%.1f %@", t.label.uppercased(), t.meanConf, t.hits,
                              t.hitRatio, state)
            out.append(DebugBox(id: t.id, rect: t.rect, text: text, state: state))
        }
        return out
    }

    private func isVisible(_ t: Track) -> Bool {
        // Once shown, a track stays visible through short gaps (up to ~8 frames).
        let k = ObjectTracker.tuning
        let still = t.hits >= 15 && hypot(t.kx.v, t.ky.v) < 0.03
        let keep = Int(still ? max(k.keepStill, k.keepShown) : k.keepShown)
        guard !t.rejected, !t.noPerson, !t.duplicate, !t.odd, t.hits >= Int(k.minHits) + (night ? 2 : 0),
              t.misses <= (t.published ? (panning > 0.015 ? min(4, keep) : keep) : min(3, keep)),
              Double(t.conf) >= k.recent,
              Double(t.meanConf) >= neededConf(t) else { return false }
        if t.published { return t.verified != false || t.meanConf >= 0.88 }
        switch t.kind {
        case .person:
            // Apple's human or pose detector agrees (stops hands, arms, posters), or a small, stable track.
            return t.verified == true || (t.verified == nil && stableSmall(t))
        case .vehicle, .object:
            return t.verified == true || (t.verified == nil && (t.meanConf >= 0.75 || stableSmall(t)))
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
                // Driving aid: only while the phone moves (in a vehicle) and for well-established tracks.
                crossing = egoMoving && t.hits >= 8 && !(person?.posture.hasPrefix("SITTING") ?? false)
                    && !corridor.contains(foot.x) && corridor.contains(p.x) && abs(t.relVel.dx) > 0.04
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
        // The estimate assumes a whole standing person: a portrait or upper body would give a wrong distance.
        if t.kind == .person, hpx < 1.6 * Double(t.rect.width) * frameWidthPx {
            if t.lastSeen - t.kdTime > 2 { t.kd = nil; t.dist = nil; t.closing = nil }
            return
        }
        // Boxes cut off by the frame edge give wrong distances.
        guard hpx > 6, t.rect.minY > 0.005, t.rect.maxY < 0.995 else { return }
        let d = h * focalPx / hpx
        guard d.isFinite, d < 500 else { return }
        // Kalman filter on distance: smoother distance and a much steadier approach speed.
        let now = t.lastSeen
        if var k = t.kd {
            k.predict(max(now - t.kdTime, 0.001))
            k.update(d, r: pow(0.08 * d + 0.2, 2))
            t.kd = k
        } else {
            t.kd = Kalman1D(d, q: 9, posVar: pow(0.1 * d, 2), velVar: 25)
        }
        t.kdTime = now
        if let k = t.kd {
            t.dist = max(0.5, k.x)
            t.closing = t.hits > 3 ? -k.v : nil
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
