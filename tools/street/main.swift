// Street test, step 2: feeds recorded detections through the app's own tracker (real source files).
// Apple's extra checks need the phone; here they count as passed, so the app itself shows fewer boxes than this.
import Foundation

let dir = URL(fileURLWithPath: CommandLine.arguments[1])
let root = try! JSONSerialization.jsonObject(with: Data(contentsOf: dir.appendingPathComponent("in.json"))) as! [String: Any]
let gray = [UInt8](try! Data(contentsOf: dir.appendingPathComponent("gray.bin")))
let env = ProcessInfo.processInfo.environment
if env["model"] == "fast" { ObjectTracker.tuning = ObjectTracker.fast }
func set(_ key: String, _ path: WritableKeyPath<ObjectTracker.Tuning, Double>) {
    if let v = env[key].flatMap(Double.init) { ObjectTracker.tuning[keyPath: path] = v }
}
set("keepShown", \.keepShown); set("keepStill", \.keepStill); set("sizeCoast", \.sizeCoast); set("slowdown", \.slowdown); set("agility", \.agility); set("posNoise", \.posNoise)
set("sizeNoise", \.sizeNoise); set("minHits", \.minHits); set("showScale", \.showScale); set("recent", \.recent)
set("personStart", \.personStart); set("steadyShow", \.steadyShow); set("steadyHits", \.steadyHits); set("steadyRatio", \.steadyRatio)
set("scaled", \.scaled); set("firstConf", \.firstConf); set("colours", \.colours)
set("confNoise", \.confNoise); set("keepLost", \.keepLost); set("sameLook", \.sameLook); set("cutLook", \.cutLook); set("cutOverlap", \.cutOverlap); set("confPower", \.confPower)
// In which order the phone looks at the whole picture (f), an enlarged part (l, c, r) or at something else (-), if all were recorded.
// This is the order of the app (CameraPipeline.tiles) while people are in the picture.
let beat = Array(env["beat"] ?? "fcf-fff-flf-fff-fcf-fff-frf-fff-")
let parts: [Character: CGRect] = ["f": CGRect(x: 0, y: 0, width: 1, height: 1), "l": CGRect(x: 0, y: 0.22, width: 0.6, height: 0.6),
                                  "c": CGRect(x: 0.2, y: 0.22, width: 0.6, height: 0.6), "r": CGRect(x: 0.4, y: 0.22, width: 0.6, height: 0.6), "-": .zero]
var before = 0.0
let tracker = ObjectTracker()
// Trial scenes only: a watch zone, and people that Apple's check has not confirmed.
let security = SecurityEngine(), confirmed = root["unconfirmed"] == nil
let zones = (root["zone"] as? [NSNumber]).map { [Zone(id: "A", shape: .area, ax: $0[0].doubleValue, ay: $0[1].doubleValue, bx: $0[2].doubleValue, by: $0[3].doubleValue)] } ?? []
var motion = CameraMotion(), sceneCut = SceneCut()
let n = CameraMotion.w * CameraMotion.h
var out: [[String: Any]] = []
if let g = (root["gravity"] as? [NSNumber])?.map({ $0.doubleValue }) { tracker.range.gravity = (g[0], g[1], g[2]) }

func json(_ r: CGRect) -> [Double] { [Double(r.minX), Double(r.minY), Double(r.width), Double(r.height)] }

for (i, f) in (root["frames"] as! [[String: Any]]).enumerated() {
    let grey = gray[(i * n)..<((i + 1) * n)].map { Float($0) / 255 }
    let pan = motion.update(grey)
    tracker.moveScene(dx: Double(pan.dx), dy: Double(pan.dy))
    // Another scene from one picture to the next: like in the app, the whole picture is looked at at once.
    let cut = env["cut"] == "0" ? nil : sceneCut.update(grey, pan: pan)
    if let a = cut { tracker.sceneChanged(in: a); security.sceneChanged(in: a) }
    let views = f["views"] as? [String: [[String: Any]]], now = cut != nil ? "f" : beat[i % beat.count]
    let dets = (views.map { $0[String(now)] ?? [] } ?? f["dets"] as! [[String: Any]]).map { d -> Detection in
        let r = (d["rect"] as! [NSNumber]).map { CGFloat($0.doubleValue) }
        return Detection(rect: CGRect(x: r[0], y: r[1], width: r[2], height: r[3]), label: d["label"] as! String,
                         conf: ObjectTracker.calibrated((d["conf"] as! NSNumber).floatValue), look: (d["look"] as? [NSNumber]).map { Appearance(cells: $0.map { $0.floatValue / 255 }) })
    }
    let t = (f["t"] as! NSNumber).doubleValue + 1
    let dt = before > 0 ? t - before : 1.0 / 15
    before = t
    let coverage = views != nil || cut != nil ? parts[now]! : parts[(f["full"] as! Bool) ? "f" : "c"]!
    for x in tracker.tracks where confirmed && x.hits >= 3 { x.verified = true; x.trainSeen = true }
    let shown = tracker.update(ObjectTracker.merge(dets), time: t, dt: dt, focalPx: 1000, frameHeightPx: 1280, frameWidthPx: 720,
                               egoSpeed: nil, coverage: coverage)
    // Made-up close looks at a person (number in order of appearance), for the weapon rules.
    let ids = tracker.tracks.filter { $0.kind == .person }.sorted { $0.rect.minX < $1.rect.minX }.map { $0.id }
    let looks = (f["looks"] as? [[String: Any]] ?? []).compactMap { l -> HandLook? in
        let k = (l["person"] as! NSNumber).intValue
        guard k == HandLook.scene || ids.indices.contains(k) else { return nil }
        return HandLook(person: k == HandLook.scene ? k : ids[k], model: l["model"] as! String, dets: (l["dets"] as! [[String: Any]]).map { d in
            let r = (d["rect"] as! [NSNumber]).map { CGFloat($0.doubleValue) }
            return Detection(rect: CGRect(x: r[0], y: r[1], width: r[2], height: r[3]), label: d["label"] as! String, conf: (d["conf"] as! NSNumber).floatValue)
        })
    }
    let sec = security.process(tracks: tracker.tracks, detections: [], handDetections: [], looks: looks, time: t, armed: !zones.isEmpty, zones: zones,
                               strict: false, luma: nil).0
    out.append(["cut": cut.map(json) ?? [], "texts": sec.alerts.map { $0.text }, "loose": sec.loose.map { $0.label }, "alerts": sec.alerts.map { $0.critical ? "red" : "yellow" }, "shown": shown.map { ["id": $0.id, "label": $0.label, "rect": json($0.rect), "conf": Double($0.conf)] as [String: Any] },
                // Confident boxes that only the shape rules keep off the screen.
                "odd": tracker.tracks.filter { $0.odd && $0.hits >= 4 && $0.misses == 0 && $0.meanConf >= ObjectTracker.showConf[$0.label, default: 0.6] }
                    .map { ["label": $0.label, "rect": json($0.rect)] as [String: Any] }])
}
try! JSONSerialization.data(withJSONObject: out).write(to: dir.appendingPathComponent(CommandLine.arguments.count > 2 ? CommandLine.arguments[2] : "out.json"))
