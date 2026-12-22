import Foundation

/// Brightening for dark pictures: lifts the shadows but never turns anything white that was not white before
/// (lamps, signs and headlights keep their shape). Works on the stored (gamma-coded) values 0…1.
enum NightCurve {
    /// Brightness the average of a dark picture is lifted to (measured with tools/night_benchmark.py).
    static let target = 0.32
    static let maxGain = 4.0

    static func value(_ v: Double, gain: Double) -> Double { v * gain / (1 + (gain - 1) * v) }

    /// Gain that moves the average brightness to the target, in steps so the picture does not pump.
    static func gain(mean: Double) -> Double {
        let m = min(0.9, max(0.02, mean))
        let g = target * (1 - m) / (m * (1 - target))
        return (min(maxGain, max(1, g)) * 4).rounded() / 4
    }

    /// Lookup table for CIColorCube (red changes fastest).
    static func cube(gain: Double, dimension n: Int = 32) -> Data {
        let line = (0..<n).map { Float(value(Double($0) / Double(n - 1), gain: gain)) }
        var out = [Float]()
        out.reserveCapacity(n * n * n * 4)
        for b in 0..<n { for g in 0..<n { for r in 0..<n { out += [line[r], line[g], line[b], 1] } } }
        return out.withUnsafeBufferPointer { Data(buffer: $0) }
    }
}

/// Camera exposure at night: brighter while nothing glares, darker when headlights or signs burn out.
struct ExposureControl {
    private(set) var bias: Double = 0

    /// Called about twice a second. `glare` = share of the picture that is completely white.
    mutating func update(night: Bool, glare: Double) -> Double {
        if !night {
            bias = 0
        } else if glare > 0.03 {
            bias = max(-2, bias - (glare > 0.1 ? 0.5 : 0.25))
        } else if glare < 0.01 {
            bias = min(0.7, bias + 0.1)
        }
        return bias
    }

    /// Longest exposure in seconds: long ones smear everything while driving.
    static func longest(night: Bool, speed: Double?) -> Double? {
        guard night else { return nil }
        return (speed ?? 0) > 3 ? 1.0 / 60 : 1.0 / 30
    }
}
