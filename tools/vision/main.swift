// What Apple's detectors say about the test pictures (raw numbers, the rules are judged afterwards).
import Foundation
import ImageIO
import Vision

let dir = URL(fileURLWithPath: CommandLine.arguments[1])
var rows = try! JSONSerialization.jsonObject(with: Data(contentsOf: dir.appendingPathComponent("rows.json"))) as! [[String: Any]]
func flip(_ r: CGRect) -> [Double] { [r.minX, 1 - r.maxY, r.width, r.height].map { (Double($0) * 10000).rounded() / 10000 } }
for i in rows.indices {
    guard let src = CGImageSourceCreateWithURL(dir.appendingPathComponent(rows[i]["file"] as! String) as CFURL, nil),
          let img = CGImageSourceCreateImageAtIndex(src, 0, nil) else { continue }
    let h = VNImageRequestHandler(cgImage: img, options: [:])
    let face = VNDetectFaceRectanglesRequest(), upper = VNDetectHumanRectanglesRequest(), pose = VNDetectHumanBodyPoseRequest()
    do { try h.perform([face]) } catch { rows[i]["error"] = "\(error)" }
    try? h.perform([upper]); try? h.perform([pose])
    rows[i]["w"] = img.width; rows[i]["h"] = img.height
    rows[i]["aFaces"] = (face.results ?? []).map { flip($0.boundingBox) + [Double($0.confidence)] }
    rows[i]["aUpper"] = (upper.results ?? []).map { flip($0.boundingBox) + [Double($0.confidence)] }
    rows[i]["aPose"] = (pose.results ?? []).map { o in (try? o.recognizedPoints(.all))?.values.filter { $0.confidence > 0.3 }.count ?? 0 }
    // Hand search inside every large box, like the app would do with a "person" that fills much of the picture.
    var hands: [[String: Any]] = []
    let boxes = (rows[i]["hands"] as! [[Double]]).map { ("hand", $0) } + (rows[i]["people"] as! [[Double]]).map { ("person", $0) }
    for (k, b) in boxes where b[2] * b[3] > 0.15 {
        let roi = CGRect(x: b[0], y: 1 - b[1] - b[3], width: b[2], height: b[3]).insetBy(dx: -b[2] * 0.08, dy: -b[3] * 0.08)
            .intersection(CGRect(x: 0, y: 0, width: 1, height: 1))
        let q = VNDetectHumanHandPoseRequest()
        q.maximumHandCount = 1
        q.regionOfInterest = roi
        do { try h.perform([q]) } catch { rows[i]["error"] = "\(error)"; continue }
        let pts = q.results?.first.flatMap { try? $0.recognizedPoints(.all) }?.values.filter { $0.confidence > 0.4 }.map { $0.location } ?? []
        let xs = pts.map { Double($0.x) }, ys = pts.map { Double($0.y) }
        hands.append(["kind": k, "box": b, "n": pts.count, "minX": xs.min() ?? 0, "maxX": xs.max() ?? 0, "minY": ys.min() ?? 0, "maxY": ys.max() ?? 0,
                      "roi": [roi.minX, roi.minY, roi.width, roi.height].map { Double($0) }])
    }
    rows[i]["aHands"] = hands
}
try! JSONSerialization.data(withJSONObject: rows).write(to: dir.appendingPathComponent("vision.json"))
print("done", rows.count, "errors", rows.filter { $0["error"] != nil }.count, rows.first { $0["error"] != nil }?["error"] ?? "")
