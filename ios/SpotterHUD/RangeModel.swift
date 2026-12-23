import CoreGraphics
import Foundation

/// Distance of an object from two independent clues, weighted by how sure each is:
/// 1. its size in the picture (a person is about 1.7 m tall),
/// 2. the point where it stands on the ground: the tilt of the phone gives the angle below the horizon, and with the height
///    of the camera above the ground that angle is a distance.
/// The camera height is learned on the way from everybody whose size is known; nothing has to be entered.
struct RangeModel {
    /// Usual height in metres and how much it varies (share).
    static let size: [String: (height: Double, spread: Double)] = [
        "car": (1.53, 0.10), "truck": (3.0, 0.25), "bus": (3.1, 0.12), "motorcycle": (1.2, 0.18), "bicycle": (1.1, 0.18), "train": (3.8, 0.12),
        "person": (1.72, 0.09), "traffic light": (0.9, 0.25), "stop sign": (0.75, 0.15), "fire hydrant": (0.7, 0.15), "dog": (0.6, 0.35),
    ]
    /// Things that stand on the ground.
    static let grounded: Set<String> = ["car", "truck", "bus", "motorcycle", "bicycle", "person", "dog", "fire hydrant"]

    /// Uncertainty of the angle below the horizon (tilt sensor, ground that is not flat) in radians, and of the lower edge of a
    /// box as a share of its height. Measured on 22,294 objects with laser distances (tools/range/kitti.py): with these values
    /// 95 % of the real distances lie within two standard deviations, and the ground clue helps instead of pulling far cars off.
    static var angleError = 0.014, edgeError = 0.03

    /// Direction of gravity in phone coordinates (x right, y up, z towards the user), nil = not known.
    var gravity: (x: Double, y: Double, z: Double)?
    var focalPx = 1000.0
    var frame = CGSize(width: 720, height: 1280)
    private var samples: [(time: Double, height: Double)] = []
    private var lastSample: [Int: Double] = [:]

    /// Learned height of the camera above the ground in metres, with its uncertainty; nil until enough people or cars agree.
    private(set) var camera: (height: Double, sd: Double)?

    /// How far a point of the picture lies below the horizon (metres down per metre forward). Negative = above it.
    func drop(_ p: CGPoint) -> Double? {
        guard let g = gravity, g.y < -0.35, focalPx > 1 else { return nil }
        let n = (g.x * g.x + g.y * g.y + g.z * g.z).squareRoot()
        let u = Double(p.x - 0.5) * Double(frame.width) / focalPx, v = Double(p.y - 0.5) * Double(frame.height) / focalPx
        return (u * g.x - v * g.y - g.z) / n
    }

    /// How high above the ground the phone would be if this thing had its usual size: 1 to 2 m on the street, 30 m for a
    /// bottle cap on the desk that is taken for a car. nil = cannot be told.
    func impliedHeight(label: String, rect r: CGRect) -> Double? {
        let hpx = Double(r.height * frame.height)
        guard Self.grounded.contains(label), let s = Self.size[label], hpx > 6, r.minY > 0.015, r.maxY < 0.985,
              let down = drop(CGPoint(x: r.midX, y: r.maxY)), down > 0.03 else { return nil }
        return s.height * focalPx / hpx * down
    }
    /// Higher than a window on the fourth floor. A tilt sensor that is off by 1° makes at most 4 m for the smallest box.
    static let highest = 15.0

    /// Distance and its standard deviation in metres for a box (normalized, top-left origin). `id` = track number.
    /// `whole`: the box shows all of it from top to bottom (not a portrait, not cut off by the edge).
    mutating func measure(id: Int, label: String, rect r: CGRect, whole: Bool, time: Double) -> (d: Double, sd: Double)? {
        let hpx = Double(r.height * frame.height)
        var bySize: (d: Double, sd: Double)?
        if let s = Self.size[label], whole, hpx > 6 {
            let d = s.height * focalPx / hpx
            // Two pixels of box error matter for far, small things.
            bySize = (d, d * (s.spread * s.spread + pow(2 / hpx, 2)).squareRoot())
        }
        let foot = CGPoint(x: r.midX, y: r.maxY)
        // The lower edge has to be in the picture, otherwise it is not where the object stands.
        guard Self.grounded.contains(label), r.maxY < 0.985, let down = drop(foot), down > 0.012 else { return bySize }

        if let s = bySize, s.d < 40, label == "person" || label == "car", time - (lastSample[id] ?? -10) > 0.5 {
            lastSample[id] = time
            let h = s.d * down
            if h > 0.3, h < 4 { learn(h, time: time) }
        }
        guard let cam = camera else { return bySize }
        let d = cam.height / down
        guard d < 150 else { return bySize }
        let angle = (Self.angleError * Self.angleError + pow(Self.edgeError * hpx / focalPx, 2)).squareRoot()
        let sd = d * (pow(angle / down, 2) + pow(cam.sd / cam.height, 2)).squareRoot()
        guard let s = bySize else { return sd < d * 0.35 ? (d, sd) : nil }
        let gap = d - s.d, both = (sd * sd + s.sd * s.sd).squareRoot()
        // Much further on the ground than by its size: it does not stand on this ground, or the feet are hidden.
        if gap > 2.5 * both { return s }
        // Much closer: smaller than usual (a child, somebody sitting).
        if gap < -2.5 * both { return (d, sd) }
        let a = 1 / (sd * sd), b = 1 / (s.sd * s.sd)
        return ((d * a + s.d * b) / (a + b), (1 / (a + b)).squareRoot())
    }

    private mutating func learn(_ h: Double, time: Double) {
        samples.append((time, h))
        // Only the last minute: the phone may be in the hand first and on a dashboard later.
        samples.removeAll { time - $0.time > 60 }
        if samples.count > 80 { samples.removeFirst(samples.count - 80) }
        if lastSample.count > 200 { lastSample = lastSample.filter { time - $0.value < 5 } }
        guard samples.count >= 8 else { camera = nil; return }
        let v = samples.map { $0.height }.sorted(), mid = v[v.count / 2]
        let off = v.map { abs($0 - mid) }.sorted()[v.count / 2] * 1.48
        // They have to agree, otherwise the ground is not flat or the sizes are wrong.
        camera = off < mid * 0.25 ? (mid, max(0.04 * mid, off / Double(v.count).squareRoot() * 1.5)) : nil
    }
}
