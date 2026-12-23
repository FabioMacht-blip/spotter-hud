// Checks of the pan measurement and the privacy masks, run on the build Mac:
// swiftc -O SpotterHUD/CameraMotion.swift SpotterHUD/SceneCut.swift SpotterHUD/PrivacyMask.swift SpotterHUD/NightVision.swift SpotterHUD/Plausibility.swift SpotterHUD/HeadRules.swift SpotterHUD/SmallFrame.swift Checks/main.swift -o check && ./check
import CoreImage
import Foundation

struct Rng { // reproducible noise
    var s: UInt64 = 42
    mutating func next() -> Float {
        s = s &* 6364136223846793005 &+ 1442695040888963407
        return Float(s >> 40) / Float(1 << 24)
    }
}

let W = CameraMotion.w, H = CameraMotion.h
var rng = Rng()
/// Made-up scene: rectangles of different brightness; `ox`, `oy` = camera offset in small-picture pixels.
let rects = (0..<60).map { _ in
    (x: rng.next() * 260 - 80, y: rng.next() * 360 - 80, w: 6 + rng.next() * 50, h: 6 + rng.next() * 60, v: rng.next())
}
func scene(_ ox: Float, _ oy: Float, exposure: Float = 1, person: Float? = nil) -> [Float] {
    var g = [Float](repeating: 0.3, count: W * H)
    for y in 0..<H {
        for x in 0..<W {
            let sx = Float(x) - ox, sy = Float(y) - oy
            for r in rects {
                // soft edges: gives sub-pixel information like a real camera
                let cx = max(0, min(1, min(sx - r.x, r.x + r.w - sx) + 0.5)), cy = max(0, min(1, min(sy - r.y, r.y + r.h - sy) + 0.5))
                let a = cx * cy
                if a > 0 { g[y * W + x] += (r.v - g[y * W + x]) * a }
            }
            if let p = person, abs(Float(x) - p) < 12, y > 60, y < 150 { g[y * W + x] = 0.9 }
            g[y * W + x] = g[y * W + x] * exposure + (rng.next() - 0.5) * 0.04
        }
    }
    return g
}

var failed = false
func check(_ name: String, _ a: [Float], _ b: [Float], _ ex: Float, _ ey: Float, tol: Float = 0.5) {
    var m = CameraMotion()
    _ = m.update(a)
    let t = Date()
    let r = m.update(b)
    let ms = Date().timeIntervalSince(t) * 1000
    let gx = Float(r.dx) * Float(W), gy = Float(r.dy) * Float(H)
    let ok = abs(gx - ex) <= tol && abs(gy - ey) <= tol
    if !ok { failed = true }
    print("\(ok ? "ok  " : "FAIL") \(name): expected \(ex), \(ey)  measured \(gx), \(gy)  (\(String(format: "%.2f", ms)) ms)")
}

check("still", scene(0, 0), scene(0, 0), 0, 0, tol: 0.01)
check("small pan", scene(0, 0), scene(1.5, -0.7), 1.5, -0.7)
check("pan right", scene(0, 0), scene(6, 0), 6, 0)
check("fast pan", scene(0, 0), scene(-19, 4), -19, 4)
check("very fast pan", scene(0, 0), scene(27, -12), 27, -12)
check("tilt", scene(0, 0), scene(0, 17), 0, 17)
check("exposure change", scene(0, 0), scene(5, 3, exposure: 0.8), 5, 3, tol: 0.7)
check("person walks, camera still", scene(0, 0, person: 40), scene(0, 0, person: 46), 0, 0, tol: 0.01)
check("person walks, camera pans", scene(0, 0, person: 40), scene(8, 0, person: 46), 8, 0)

// ---- privacy masks: fine black/white stripes must be gone inside and untouched outside
func expect(_ name: String, _ ok: Bool) { print("\(ok ? "ok  " : "FAIL") \(name)"); if !ok { failed = true } }
let ctx = CIContext()
let size = CGSize(width: 720, height: 1280)
func bitmap(_ img: CIImage) -> [UInt8] {
    var px = [UInt8](repeating: 0, count: 720 * 1280 * 4)
    ctx.render(img, toBitmap: &px, rowBytes: 720 * 4, bounds: CGRect(origin: .zero, size: size), format: .RGBA8,
               colorSpace: CGColorSpaceCreateDeviceRGB())
    return px
}
let stripes = CIFilter(name: "CIStripesGenerator", parameters: ["inputWidth": 3.0, "inputSharpness": 1.0])!.outputImage!
    .cropped(to: CGRect(origin: .zero, size: size))
/// Share of strong brightness steps between neighbours around a point (normalized, top-left origin).
func detail(_ px: [UInt8], _ x: Double, _ y: Double) -> Double {
    let cx = Int(x * 720), cy = Int(y * 1280)
    var n = 0
    for yy in (cy - 6)...(cy + 6) { for xx in (cx - 6)...(cx + 6) {
        if abs(Int(px[(yy * 720 + xx) * 4]) - Int(px[(yy * 720 + xx + 1) * 4])) > 120 { n += 1 }
    } }
    return Double(n) / 169
}
let face = PrivacyMask(rect: CGRect(x: 0.3, y: 0.1, width: 0.3, height: 0.2))
let plate = PrivacyMask(rect: CGRect(x: 0.6, y: 0.8, width: 0.2, height: 0.05), round: false)
let edge = PrivacyMask(rect: CGRect(x: -0.1, y: 0.5, width: 0.2, height: 0.12))
let out = bitmap(PrivacyMask.apply([face, plate, edge], to: stripes, size: size))
expect("stripes visible without mask", detail(out, 0.8, 0.5) > 0.2)
// One edge between two blocks may cross the measured window: 13 of 169 points = 0.077.
print("     detail at the face centre: \(detail(out, 0.45, 0.2)), unmasked: \(detail(out, 0.8, 0.5))")
expect("face: centre hidden", detail(out, 0.45, 0.2) < 0.08)
expect("face: left part hidden", detail(out, 0.35, 0.2) < 0.08)
expect("face: upper part hidden", detail(out, 0.45, 0.125) < 0.08)
expect("face: corner stays visible", detail(out, 0.315, 0.11) > 0.2)
expect("same place at the bottom stays visible", detail(out, 0.45, 0.8) > 0.2)
expect("plate: hidden up to the corner", detail(out, 0.615, 0.81) < 0.08)
expect("face at the picture edge hidden", detail(out, 0.02, 0.56) < 0.08)

// The pan measurement expects the top row of the picture first.
let topWhite = CIImage(color: CIColor(red: 1, green: 1, blue: 1)).cropped(to: CGRect(x: 0, y: 640, width: 720, height: 640))
    .composited(over: CIImage(color: CIColor(red: 0, green: 0, blue: 0)).cropped(to: CGRect(origin: .zero, size: size)))
expect("bitmap starts with the top row", bitmap(topWhite)[0] > 200)

// ---- night picture
let grayRamp = CIFilter(name: "CILinearGradient", parameters: [
    "inputPoint0": CIVector(x: 0, y: 0), "inputPoint1": CIVector(x: 720, y: 0),
    "inputColor0": CIColor(red: 0, green: 0, blue: 0), "inputColor1": CIColor(red: 1, green: 1, blue: 1)])!.outputImage!
    .cropped(to: CGRect(origin: .zero, size: size))
let plain = CIContext(options: [.workingColorSpace: NSNull()])
func row(_ img: CIImage) -> [UInt8] {
    var px = [UInt8](repeating: 0, count: 720 * 4)
    plain.render(img, toBitmap: &px, rowBytes: 720 * 4, bounds: CGRect(x: 0, y: 0, width: 720, height: 1), format: .RGBA8,
                 colorSpace: CGColorSpaceCreateDeviceRGB())
    return stride(from: 0, to: px.count, by: 4).map { px[$0] }
}
let before = row(grayRamp)
let gain = NightCurve.gain(mean: 0.1)
let after = row(grayRamp.applyingFilter("CIColorCube", parameters: ["inputCubeDimension": 32, "inputCubeData": NightCurve.cube(gain: gain)]))
print("     night: gain \(gain), input \(before[72]) → \(after[72]), \(before[360]) → \(after[360]), \(before[640]) → \(after[640])")
expect("night: shadows at least twice as bright", Int(after[72]) >= 2 * Int(before[72]))
expect("night: bright parts do not turn white", after[640] < 253 && after[360] < 230)
expect("night: order of brightness is kept", zip(after, after.dropFirst()).allSatisfy { $0 <= $1 })
expect("night: a bright picture stays as it is", NightCurve.gain(mean: 0.5) == 1)
var ex = ExposureControl()
for _ in 0..<20 { _ = ex.update(night: true, glare: 0.2) }
expect("exposure: goes down when lamps glare", ex.bias == -2)
for _ in 0..<40 { _ = ex.update(night: true, glare: 0) }
expect("exposure: comes back, but not too far", abs(ex.bias - 0.7) < 0.01)
expect("exposure: neutral by day", ex.update(night: false, glare: 0.2) == 0)
expect("exposure: short while driving at night", ExposureControl.longest(night: true, speed: 10)! < 0.02)

// ---- shape rules: the boxes from the night drive must go, ordinary ones must stay
let phone = CGSize(width: 720, height: 1280)
func odd(_ l: String, _ x: Double, _ y: Double, _ w: Double, _ h: Double, conf: Double = 0.5, speed: Double? = nil, horizon: Double? = nil) -> Bool {
    Plausibility.implausible(label: l, rect: CGRect(x: x, y: y, width: w, height: h), conf: conf, frame: phone, speed: speed, horizon: horizon)
}
expect("dashboard as car is dropped", odd("car", 0, 0.15, 1, 0.55, speed: 0.8))
expect("dashboard as airplane is dropped", odd("airplane", 0, 0.48, 1, 0.23))
expect("yellow sign as traffic light is dropped", odd("traffic light", 0.61, 0.39, 0.17, 0.087))
expect("own bonnet while driving is dropped", odd("car", 0.1, 0.7, 0.8, 0.29, speed: 12))
expect("airplane on the ground is dropped", odd("airplane", 0.3, 0.6, 0.2, 0.05, horizon: 0.45))
expect("airplane in the sky stays", !odd("airplane", 0.3, 0.1, 0.2, 0.05, horizon: 0.45))
expect("far traffic light seen from the side stays", !odd("traffic light", 0.6, 0.3, 0.03, 0.018))
expect("traffic light stays", !odd("traffic light", 0.6, 0.3, 0.05, 0.07))
expect("car stays", !odd("car", 0.4, 0.5, 0.3, 0.12, speed: 12))
expect("near car cut by one side stays", !odd("car", 0, 0.4, 0.7, 0.35))
expect("car half hidden behind a post stays", !odd("car", 0.9, 0.4, 0.04, 0.07))
expect("close person stays", !odd("person", 0, 0, 1, 1))
func hz(_ x: Double, _ y: Double, _ z: Double, _ col: Double = 0.5) -> Double? {
    Plausibility.horizon(gx: x, gy: y, gz: z, x: col, focalPx: 1000, width: 720, height: 1280)
}
expect("horizon: upright phone → middle", abs(hz(0, -1, 0)! - 0.5) < 0.001)
expect("horizon: camera looks down → higher in the picture", hz(0, -0.95, -0.3)! < 0.3)
expect("horizon: camera looks up → lower in the picture", hz(0, -0.95, 0.3)! > 0.7)
expect("horizon: unknown when the phone lies flat", hz(0, -0.1, -0.99) == nil)

// ---- faces, heads and hands
func box(_ x: Double, _ y: Double, _ w: Double, _ h: Double) -> CGRect { CGRect(x: x, y: y, width: w, height: h) }
expect("huge face over small people is dropped", !HeadRules.supported(face: box(0.25, 0.17, 0.35, 0.17), people: [box(0.2, 0.3, 0.12, 0.14), box(0.41, 0.28, 0.13, 0.18)]))
expect("huge face without anybody is dropped", !HeadRules.supported(face: box(0.25, 0.17, 0.35, 0.17), people: []))
expect("close face of a person stays", HeadRules.supported(face: box(0.33, 0.23, 0.35, 0.17), people: [box(0, 0.19, 0.74, 0.34)]))
expect("small face without anybody near needs a second look", !HeadRules.supported(face: box(0.5, 0.3, 0.06, 0.035), people: [box(0.1, 0.7, 0.1, 0.2)]))
expect("small face next to somebody stays", HeadRules.supported(face: box(0.35, 0.5, 0.06, 0.035), people: [box(0.2, 0.45, 0.12, 0.25)]))
expect("face search covers all people", HeadRules.faceArea(people: [box(0.1, 0.3, 0.1, 0.2), box(0.6, 0.35, 0.2, 0.25)], turn: 0)!.contains(box(0.1, 0.3, 0.7, 0.3)))
expect("tall face search goes in two parts", HeadRules.faceArea(people: [box(0, 0, 1, 1)], turn: 0)!.minY == 0 && HeadRules.faceArea(people: [box(0, 0, 1, 1)], turn: 1)!.maxY > 0.99)
expect("no people, no face search", HeadRules.faceArea(people: [], turn: 0) == nil)
expect("head: whole body a fifth, close-up half", HeadRules.headShare(widthToHeight: 0.4) < 0.22 && HeadRules.headShare(widthToHeight: 1) > 0.47)
expect("head: wider than high is mostly head", HeadRules.headShare(widthToHeight: 1.25) > 0.8)
let man = box(100, 100, 200, 400), beside = box(320, 100, 200, 400)
expect("own face counts", HeadRules.ownFace(faces: [box(160, 110, 80, 90)], people: [man]) == [0])
expect("one face counts for one person only", HeadRules.ownFace(faces: [box(380, 110, 80, 90)], people: [box(250, 100, 200, 400), beside]) == [1])
expect("tiny face far behind is not the own one", HeadRules.ownFace(faces: [box(190, 130, 20, 22)], people: [man]).isEmpty)
expect("face at the belly is not the own one", HeadRules.ownFace(faces: [box(160, 380, 80, 90)], people: [man]).isEmpty)
expect("head: legs apart is still a whole body", HeadRules.headShare(widthToHeight: 0.56) < 0.27)
let grid = (0..<21).map { CGPoint(x: 0.3 + Double($0 % 5) * 0.1, y: 0.3 + Double($0 / 5) * 0.08) }
let small = grid.map { CGPoint(x: 0.4 + ($0.x - 0.3) * 0.2, y: 0.5 + ($0.y - 0.3) * 0.2) }
expect("hand that fills the box is a hand", HeadRules.isHand(box: box(0.2, 0.2, 0.7, 0.5), points: grid, faces: []))
expect("person with a hand is a person", !HeadRules.isHand(box: box(0.2, 0.2, 0.7, 0.5), points: small, faces: []))
expect("hand next to a face is a person", !HeadRules.isHand(box: box(0.2, 0.2, 0.7, 0.5), points: grid, faces: [box(0.4, 0.25, 0.2, 0.12)]))
expect("far people are never checked for hands", !HeadRules.isHand(box: box(0.2, 0.2, 0.2, 0.5), points: grid, faces: []))

// ---- the small picture everything is measured on: red at the top left, green at the top right, blue below, fetched like in the app
let big = CGContext(data: nil, width: 720, height: 1280, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                    bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
for (r, c) in [(CGRect(x: 0, y: 640, width: 360, height: 640), CGColor(red: 1, green: 0, blue: 0, alpha: 1)),
               (CGRect(x: 360, y: 640, width: 360, height: 640), CGColor(red: 0, green: 1, blue: 0, alpha: 1)),
               (CGRect(x: 0, y: 0, width: 720, height: 640), CGColor(red: 0, green: 0, blue: 1, alpha: 1))] { big.setFillColor(c); big.fill(r) }
var sf = SmallFrame()
let tiny = CIImage(cgImage: big.makeImage()!).transformed(by: CGAffineTransform(scaleX: CGFloat(SmallFrame.w) / 720, y: CGFloat(SmallFrame.h) / 1280), highQualityDownsample: true)
CIContext().render(tiny, toBitmap: &sf.px, rowBytes: SmallFrame.w * 4, bounds: CGRect(x: 0, y: 0, width: SmallFrame.w, height: SmallFrame.h),
                   format: .RGBA8, colorSpace: CGColorSpaceCreateDeviceRGB())
let tl = sf.color(box(0.05, 0.05, 0.3, 0.3))!, tr = sf.color(box(0.65, 0.05, 0.3, 0.3))!, low = sf.color(box(0.1, 0.65, 0.8, 0.3))!
expect("small picture: top left red \(tl)", tl.r > 0.8 && tl.b < 0.3)
expect("small picture: top right green \(tr)", tr.g > 0.8 && tr.r < 0.5)
expect("small picture: bottom blue \(low)", low.b > 0.8 && low.g < 0.3)
let sg = sf.gray()
expect("small picture: brightness has the right size and way up", sg.count == CameraMotion.w * CameraMotion.h && sg[CameraMotion.w - 5] > 0.8 && sg[4] < 0.3)
expect("look of the same box twice is the same", sf.look(box(0.1, 0.1, 0.5, 0.6))!.similarity(sf.look(box(0.1, 0.1, 0.5, 0.6))!) == 1)
expect("look of different colours differs", sf.look(box(0.05, 0.05, 0.3, 0.3))!.similarity(sf.look(box(0.65, 0.05, 0.3, 0.3))!) < 0.5)
expect("no look for a tiny box", sf.look(box(0.5, 0.5, 0.01, 0.01)) == nil)
exit(failed ? 1 : 0)
