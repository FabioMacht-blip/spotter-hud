import CoreGraphics
import Foundation

/// Checks whether a box can be what the detector says, from its shape and place alone.
/// The professional systems call this size, aspect-ratio and perspective filters.
/// Shape limits are measured with tools/night_benchmark.py (keep both in step).
enum Plausibility {
    static func implausible(label: String, rect r: CGRect, conf: Double, frame: CGSize, speed: Double?,
                            horizon: Double?) -> Bool {
        let w = Double(r.width * frame.width), h = Double(r.height * frame.height)
        guard w > 0, h > 0 else { return true }
        let left = r.minX < 0.01, right = r.maxX > 0.99, top = r.minY < 0.01, bottom = r.maxY > 0.99
        let cut = left || right || top || bottom
        let vehicle = ["car", "truck", "bus"].contains(label)

        // From edge to edge: the own dashboard or bonnet, a window frame, a table. Nothing to track there.
        if label != "person", r.minX < 0.02, r.maxX > 0.98 { return true }
        // While driving: a wide box at the lower edge is the own car.
        if vehicle, (speed ?? 0) > 3, r.maxY > 0.96, r.width > 0.6 { return true }

        switch label {
        case "traffic light":
            // A big square, glowing thing is a sign. Small ones may look square (far away, seen from the side).
            return (!cut && h / w < 1.35 && r.width > 0.08) || r.height > 0.5
        case "car", "truck", "bus":
            // Only the flat side: a car half hidden behind something may look as narrow as a door.
            return !cut && w / h > 5
        case "airplane", "kite":
            // Things in the sky are above the horizon (known from the phone's tilt), unless the detector is sure.
            guard let y = horizon, conf < 0.7 else { return false }
            return Double(r.midY) > y + 0.03
        default:
            return false
        }
    }

    /// Height of the horizon in the picture (0 = top, 1 = bottom) at column `x`, from the gravity vector of the
    /// upright phone. nil when the phone lies flat or is turned sideways.
    static func horizon(gx: Double, gy: Double, gz: Double, x: Double, focalPx: Double, width: Double, height: Double) -> Double? {
        guard gy < -0.35, focalPx > 1, height > 1 else { return nil }
        let u = (gz - (x - 0.5) * width / focalPx * gx) / gy
        return 0.5 - u * focalPx / height
    }
}
