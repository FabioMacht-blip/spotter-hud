import CoreGraphics
import Foundation

struct Detection {
    let rect: CGRect   // normalized, origin top-left
    let label: String
    let conf: Float
    /// Colours of the box, to tell people and cars apart for a few seconds.
    var look: Appearance? = nil
}

/// 1-D constant-velocity Kalman filter (position and velocity).
struct Kalman1D {
    var x: Double
    var v: Double = 0
    var p00: Double, p01: Double = 0, p11: Double
    var q: Double      // how much the velocity may change (process noise)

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

    /// `keep`: share of the old picture. Unsure finds (somebody half hidden) change it only a little.
    mutating func blend(_ o: Appearance, keep: Float = 0.7) {
        guard cells.count == o.cells.count else { self = o; return }
        for i in cells.indices { cells[i] = cells[i] * keep + o.cells[i] * (1 - keep) }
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
        // Matching and motion, measured against people drawn in by hand (tools/mot). Ideas from public research:
        // ByteTrack (sure finds first), BoT-SORT (noise in relation to the box size), OC-SORT (direction, re-update
        // after a gap, last place seen), Deep OC-SORT (colours weighted by confidence).
        var wholeInTile = 1.0     // only boxes completely inside the zoom tile count as missed there
        var scaled = 1.0          // noise in relation to the box size
        var firstConf = 0.0       // finds from this confidence are matched first (0 = all at once)
        var direction = 0.0       // weight of the walking direction when matching
        var colours = 0.0         // weight of the colours when matching
        var reupdate = 3.0        // gap in frames from which the way in between is filled in afterwards (0 = never)
        var recover = 1.0         // look again at the last place seen
        var optimal = 0.0         // best assignment of all pairs together instead of best pair first
        var confNoise = 0.0       // unsure finds move the box less
        var keepLost = 2.0        // seconds a hidden track lives on unseen
        var sameLook = 0.8        // likeness needed to get the old number back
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

        /// Uncertainty of the distance in metres (one standard deviation).
        var distSD = 0.0
        /// Where it stood during the last seconds, four points a second (moves along with the camera).
        private(set) var trail: [CGPoint] = []
        private var trailTime = -1.0

        /// How well the track is supported, 0…15 like the track quality of military data links.
        var quality: Int {
            let q = 0.35 * min(1, Double(hits) / 20) + 0.35 * hitRatio + 0.3 * min(1, Double(meanConf) / 0.75)
            return Int((min(verified == true ? 15 : 9, 15 * q) * pow(0.8, Double(min(misses, 9)))).rounded())
        }

        /// Last places where it was really found (they move along with the camera), newest last.
        var seen: [(time: Double, rect: CGRect)] = []
        /// Filters right after the last find: after a gap the way in between is worked out again from here.
        private var atFind: (kx: Kalman1D, ky: Kalman1D, kw: Kalman1D, kh: Kalman1D)?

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
            appearance = det.look
            seen = [(time, det.rect)]
            atFind = (kx, ky, kw, kh)
        }

        func predict(_ dt: Double) {
            if ObjectTracker.tuning.scaled > 0 {
                // A far person moves a few pixels, a close one half the picture: noise grows with the box.
                let w = max(0.01, kw.x) / 0.2, h = max(0.01, kh.x) / 0.2
                kx.q = ObjectTracker.tuning.agility * w * w; ky.q = ObjectTracker.tuning.agility * h * h
                kw.q = 0.05 * w * w; kh.q = 0.05 * h * h
            }
            kx.predict(dt); ky.predict(dt); kw.predict(dt); kh.predict(dt)
        }

        /// The camera moved: everything remembered in picture coordinates moves along.
        func shift(_ dx: Double, _ dy: Double) {
            kx.x += dx; ky.x += dy
            atFind?.kx.x += dx; atFind?.ky.x += dy
            rect = rect.offsetBy(dx: dx, dy: dy)
            for i in trail.indices { trail[i].x += dx; trail[i].y += dy }
            for i in seen.indices { seen[i].rect = seen[i].rect.offsetBy(dx: dx, dy: dy) }
            pose = pose.mapValues { CGPoint(x: $0.x + dx, y: $0.y + dy) }
            raisedWristX = raisedWristX.map { $0 + CGFloat(dx) }
        }

        /// Found again. After a gap the filters go back to the last find and follow a straight line to the new one
        /// (OC-SORT): otherwise the errors of the blind prediction stay in the speed.
        func found(_ d: Detection, time: Double, dt: Double) {
            let from = ObjectTracker.tuning.reupdate
            if from > 0, let old = atFind, let last = seen.last {
                let n = Int(((time - last.time) / max(dt, 0.001)).rounded())
                if Double(n) >= from, n <= 60 {
                    (kx, ky, kw, kh) = old
                    for i in 1...n {
                        predict((time - last.time) / Double(n))
                        if i < n { correct(ObjectTracker.lerp(last.rect, d.rect, CGFloat(i) / CGFloat(n)), conf: d.conf) }
                    }
                }
            }
            correct(d.rect, conf: d.conf)
            atFind = (kx, ky, kw, kh)
            if time - trailTime >= 0.25 {
                trailTime = time
                trail.append(CGPoint(x: rect.midX, y: rect.maxY))
                if trail.count > 16 { trail.removeFirst() }
            }
            seen.append((time, d.rect))
            if seen.count > 8 { seen.removeFirst() }
            if let l = d.look {
                // Deep OC-SORT: the surer the find, the more it counts.
                let sure = max(0, min(1, (d.conf - 0.22) / 0.78))
                if appearance == nil { appearance = l } else { appearance?.blend(l, keep: 0.95 + 0.05 * (1 - sure)) }
            }
        }

        /// Does this find lie where the object was heading? 0.5 = exactly, -0.5 = opposite direction.
        func heading(to r: CGRect) -> CGFloat {
            guard let last = seen.last, let old = seen.last(where: { last.time - $0.time >= 0.18 }) else { return 0 }
            func v(_ a: CGRect, _ b: CGRect) -> (CGFloat, CGFloat) { (b.midX - a.midX, (b.midY - a.midY) * 16 / 9) }
            let a = v(old.rect, last.rect), b = v(old.rect, r)
            let la = hypot(a.0, a.1), lb = hypot(b.0, b.1)
            guard la > 0.0001, lb > 0.0001 else { return 0 }
            let angle = acos(max(-1, min(1, (a.0 * b.0 + a.1 * b.1) / (la * lb))))
            // Somebody who hardly moves has no direction, only jitter.
            return (0.5 - angle / .pi) * min(1, la / max(0.25 * last.rect.width, 0.001))
        }

        /// Box from the filter state.
        func syncRect() {
            let w = max(0.002, kw.x), h = max(0.002, kh.x)
            rect = CGRect(x: kx.x - w / 2, y: ky.x - h / 2, width: w, height: h)
            vel = CGVector(dx: kx.v, dy: ky.v)
        }

        /// Measurement noise grows with the box size (big boxes jitter more in absolute terms).
        func correct(_ r: CGRect, conf: Float = 0.6) {
            let k = ObjectTracker.tuning, big = Double(max(r.width, r.height))
            let sx = k.scaled > 0 ? Double(r.width) : big, sy = k.scaled > 0 ? Double(r.height) : big
            let c = max(0.3, min(2, 1 + k.confNoise * (0.6 - Double(conf))))
            func n(_ base: Double, _ share: Double, _ s: Double) -> Double { let v = (base + share * s) * c; return v * v }
            kx.update(Double(r.midX), r: n(0.002, k.posNoise, sx))
            ky.update(Double(r.midY), r: n(0.002, k.posNoise, sy))
            kw.update(Double(r.width), r: n(0.003, k.sizeNoise, sx))
            kh.update(Double(r.height), r: n(0.003, k.sizeNoise, sy))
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
    static func kind(for label: String) -> ObjectKind? {
        if vehicleLabels.contains(label) { return .vehicle }
        if label == "person" { return .person }
        if objectLabels.contains(label) { return .object }
        return nil
    }

    private(set) var tracks: [Track] = []
    /// Distances from size and ground; the pipeline sets the direction of gravity.
    var range = RangeModel()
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

    fileprivate static func lerp(_ a: CGRect, _ b: CGRect, _ t: CGFloat) -> CGRect {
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
        for t in tracks + lost.map({ $0.track }) { t.shift(dx, dy) }
    }

    func update(_ detections: [Detection], time: Double, dt: Double, focalPx: Double,
                frameHeightPx: Double, frameWidthPx: Double, egoSpeed: Double?,
                coverage: CGRect = CGRect(x: 0, y: 0, width: 1, height: 1)) -> [TrackSnapshot] {
        self.focalPx = focalPx
        self.frameWidthPx = frameWidthPx
        self.frameHeightPx = frameHeightPx
        range.focalPx = focalPx
        range.frame = CGSize(width: frameWidthPx, height: frameHeightPx)
        let dets = detections.filter { ObjectTracker.kind(for: $0.label) != nil && $0.conf >= 0.22 }
        let k = ObjectTracker.tuning
        let everywhere = coverage.width > 0.99 && coverage.height > 0.99
        // Boxes cut off by the edge of the zoom tile are never reported there, so somebody who sticks out was not missed.
        func covered(_ t: Track) -> Bool {
            everywhere || k.wholeInTile == 0 ? coverage.contains(CGPoint(x: t.rect.midX, y: t.rect.midY))
                : coverage.insetBy(dx: 0.01, dy: 0.01).contains(t.rect)
        }
        // Kalman prediction for every track; matching uses the predicted boxes.
        for t in tracks {
            t.predict(dt)
            t.syncRect()
            if covered(t) { t.frames += 1 }
        }

        // Candidate pairs: overlap, or for small/fast objects closeness relative to the box size.
        func score(_ t: Track, _ d: Detection) -> CGFloat? {
            guard ObjectTracker.compatible(t.label, d.label) else { return nil }
            let p = t.rect
            var bonus: CGFloat = t.published ? 0.02 : 0
            if k.direction > 0 { bonus += CGFloat(k.direction) * t.heading(to: d.rect) * CGFloat(d.conf) }
            if k.colours > 0, let a = t.appearance, let b = d.look { bonus += CGFloat(k.colours) * CGFloat(a.similarity(b) - 0.8) }
            let overlap = ObjectTracker.iou(p, d.rect)
            if overlap >= 0.15 { return overlap + bonus }
            let size = max(p.width, p.height * 16 / 9)     // in units of the frame width
            let gate = max(0.035, size * 0.6) + CGFloat(t.misses) * 0.004
            let dc = hypot(p.midX - d.rect.midX, (p.midY - d.rect.midY) * 16 / 9)
            let ratio = (d.rect.width * d.rect.height) / max(p.width * p.height, 0.000001)
            return dc < gate && ratio > 0.4 && ratio < 2.5 ? 0.14 * (1 - dc / gate) + bonus : nil
        }

        var usedT = Set<Int>()
        var usedD = Set<Int>()
        var rawVel: [Int: CGVector] = [:]
        func take(_ ti: Int, _ di: Int) {
            usedT.insert(ti)
            usedD.insert(di)
            let t = tracks[ti]
            let d = dets[di]
            t.found(d, time: time, dt: dt)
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
        func match(_ which: (Int) -> Bool, _ score: (Track, Detection) -> CGFloat?) {
            var pairs: [(t: Int, d: Int, s: CGFloat)] = []
            for (ti, t) in tracks.enumerated() where !usedT.contains(ti) {
                for (di, d) in dets.enumerated() where !usedD.contains(di) && which(di) {
                    if let s = score(t, d) { pairs.append((ti, di, s)) }
                }
            }
            if k.optimal > 0 {
                for (t, d) in ObjectTracker.assign(pairs) { take(t, d) }
            } else {
                for p in pairs.sorted(by: { $0.s > $1.s }) where !usedT.contains(p.t) && !usedD.contains(p.d) { take(p.t, p.d) }
            }
        }
        if k.firstConf > 0 { match({ Double(dets[$0].conf) >= k.firstConf }, score) }
        match({ _ in true }, score)
        // Whoever stopped or turned while hidden is not where the prediction says, but often still where they were.
        if k.recover > 0 {
            match({ _ in true }) { t, d in
                guard t.misses > 0, ObjectTracker.compatible(t.label, d.label), let last = t.seen.last else { return nil }
                let o = ObjectTracker.iou(last.rect, d.rect)
                return o >= 0.3 ? o : nil
            }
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
            let keep: Double = t.rejected ? 2.0 : (t.published ? ObjectTracker.tuning.keepLost : 0.7)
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
            let gap = time - o.lastSeen
            let dc = hypot(t.rect.midX - o.rect.midX, (t.rect.midY - o.rect.midY) * 16 / 9)
            guard Double(dc) < 0.12 + 0.06 * gap else { continue }
            let sim = look.similarity(ol)
            if Double(sim) >= ObjectTracker.tuning.sameLook, sim > best?.1 ?? 0 { best = (i, sim) }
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
                             lateralMS: lateral, predicted: predicted, crossing: crossing, lidar: useLidar,
                             distSD: useLidar ? 0.05 * (t.lidarDist ?? 1) : t.distSD, quality: t.quality, confirmed: !t.unsure && t.verified == true,
                             trail: t.trail)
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
        // The estimate by size assumes a whole standing person: a portrait or upper body would give a wrong distance.
        let upright = t.kind != .person || t.rect.height * frameHeightPx >= 1.6 * t.rect.width * frameWidthPx
        let whole = upright && t.rect.minY > 0.005 && t.rect.maxY < 0.995
        guard let m = range.measure(id: t.id, label: t.label, rect: t.rect, whole: whole, time: t.lastSeen), m.d.isFinite, m.d < 500 else {
            if t.lastSeen - t.kdTime > 2 { t.kd = nil; t.dist = nil; t.closing = nil }
            return
        }
        // Kalman filter on distance: smoother distance and a much steadier approach speed.
        let now = t.lastSeen
        if var k = t.kd {
            k.predict(max(now - t.kdTime, 0.001))
            k.update(m.d, r: pow(m.sd + 0.1, 2))
            t.kd = k
            t.distSD = t.distSD * 0.8 + m.sd * 0.2
        } else {
            t.kd = Kalman1D(m.d, q: 9, posVar: m.sd * m.sd, velVar: 25)
            t.distSD = m.sd
        }
        t.kdTime = now
        if let k = t.kd {
            t.dist = max(0.5, k.x)
            t.closing = t.hits > 3 ? -k.v : nil
        }
    }

    /// Best assignment of tracks to finds: the largest sum of scores (Hungarian method, Kuhn 1955).
    static func assign(_ pairs: [(t: Int, d: Int, s: CGFloat)]) -> [(Int, Int)] {
        let ts = Array(Set(pairs.map { $0.t })).sorted(), ds = Array(Set(pairs.map { $0.d })).sorted()
        guard !ts.isEmpty else { return [] }
        let row = Dictionary(uniqueKeysWithValues: ts.enumerated().map { ($1, $0) })
        let col = Dictionary(uniqueKeysWithValues: ds.enumerated().map { ($1, $0) })
        // Every track also has a column "not found", so a bad pair is never forced.
        let n = ts.count, m = ds.count + n
        var cost = [[Double]](repeating: [Double](repeating: 1000, count: m), count: n)
        for i in 0..<n { cost[i][ds.count + i] = 0 }
        for p in pairs { cost[row[p.t]!][col[p.d]!] = -Double(p.s) - 1 }
        var u = [Double](repeating: 0, count: n + 1), v = [Double](repeating: 0, count: m + 1)
        var p = [Int](repeating: 0, count: m + 1), way = [Int](repeating: 0, count: m + 1)
        for i in 1...n {
            p[0] = i
            var j0 = 0
            var minv = [Double](repeating: .infinity, count: m + 1), used = [Bool](repeating: false, count: m + 1)
            repeat {
                used[j0] = true
                let i0 = p[j0]
                var delta = Double.infinity, j1 = 0
                for j in 1...m where !used[j] {
                    let cur = cost[i0 - 1][j - 1] - u[i0] - v[j]
                    if cur < minv[j] { minv[j] = cur; way[j] = j0 }
                    if minv[j] < delta { delta = minv[j]; j1 = j }
                }
                for j in 0...m {
                    if used[j] { u[p[j]] += delta; v[j] -= delta } else { minv[j] -= delta }
                }
                j0 = j1
            } while p[j0] != 0
            repeat { let j1 = way[j0]; p[j0] = p[j1]; j0 = j1 } while j0 != 0
        }
        return (1...m).compactMap { j in p[j] > 0 && j <= ds.count && cost[p[j] - 1][j - 1] < 0 ? (ts[p[j] - 1], ds[j - 1]) : nil }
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
