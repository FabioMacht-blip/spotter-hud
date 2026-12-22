// Would the app find more faces with a second look at the area where people are, and which finds are false?
// Every picture is put into an upright 1080 x 1920 frame first, as wide as the frame, like a scene seen by the phone.
import CoreGraphics
import Foundation
import ImageIO
import Vision

let dir = URL(fileURLWithPath: CommandLine.arguments[1]), W = 1080.0, H = 1920.0
let rows = try! JSONSerialization.jsonObject(with: Data(contentsOf: dir.appendingPathComponent("rows.json"))) as! [[String: Any]]
var out: [[String: Any]] = []
func find(_ h: VNImageRequestHandler, _ r: CGRect?) -> [[Double]] {     // top-left coordinates of the frame + confidence
    let q = VNDetectFaceRectanglesRequest()
    let a = (r ?? CGRect(x: 0, y: 0, width: 1, height: 1)).intersection(CGRect(x: 0, y: 0, width: 1, height: 1))
    if r != nil { q.regionOfInterest = CGRect(x: a.minX, y: 1 - a.maxY, width: a.width, height: a.height) }
    do { try h.perform([q]) } catch { print("error", error); return [] }
    return (q.results ?? []).map { o in
        let b = o.boundingBox
        return [a.minX + b.minX * a.width, a.minY + (1 - b.maxY) * a.height, b.width * a.width, b.height * a.height].map { Double($0) } + [Double(o.confidence)]
    }
}
for row in rows {
    guard let src = CGImageSourceCreateWithURL(dir.appendingPathComponent(row["file"] as! String) as CFURL, nil), let img = CGImageSourceCreateImageAtIndex(src, 0, nil),
          let ctx = CGContext(data: nil, width: Int(W), height: Int(H), bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                              bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { continue }
    ctx.setFillColor(CGColor(red: 0.15, green: 0.15, blue: 0.16, alpha: 1)); ctx.fill(CGRect(x: 0, y: 0, width: W, height: H))
    let k = min(W / Double(img.width), H / Double(img.height)), w = Double(img.width) * k, h = Double(img.height) * k, x0 = (W - w) / 2, y0 = (H - h) / 2
    ctx.interpolationQuality = .high; ctx.draw(img, in: CGRect(x: x0, y: y0, width: w, height: h))
    func place(_ key: String) -> [[Double]] { (row[key] as! [[Double]]).map { [(x0 + $0[0] * w) / W, (y0 + $0[1] * h) / H, $0[2] * w / W, $0[3] * h / H] } }
    let faces = place("faces"), people = place("people"), handler = VNImageRequestHandler(cgImage: ctx.makeImage()!, options: [:])
    var r: [String: Any] = ["file": row["file"]!, "kind": row["kind"]!, "split": row["split"]!, "faces": faces, "people": people]
    let full = find(handler, nil); r["full"] = full
    if !people.isEmpty {
        let u = people.map { CGRect(x: $0[0], y: $0[1], width: $0[2], height: $0[3]) }.reduce(CGRect.null) { $0.union($1) }
        r["zoom"] = find(handler, u.insetBy(dx: -0.03, dy: -0.03)); r["area"] = [u.width, u.height].map { Double($0) }
    }
    // Second opinion on every find: is there still a face when looking closely?
    r["again"] = full.map { f -> Double in
        let q = CGRect(x: f[0], y: f[1], width: f[2], height: f[3])
        return find(handler, q.insetBy(dx: -q.width * 1.2, dy: -q.height * 1.2)).filter { g in
            let c = CGRect(x: g[0], y: g[1], width: g[2], height: g[3]), i = c.intersection(q)
            return !i.isNull && i.width * i.height > 0.3 * max(c.width * c.height, q.width * q.height) }.map { $0[4] }.max() ?? 0
    }
    out.append(r)
}
try! JSONSerialization.data(withJSONObject: out).write(to: dir.appendingPathComponent("faces.json"))
print("done", out.count)
