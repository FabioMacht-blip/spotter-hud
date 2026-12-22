// Range test: feeds labelled boxes through the app's own distance model. Input lines: time id label x y w h whole
// (normalized boxes); output: distance by size alone and by the app, one line each.
import Foundation

let a = CommandLine.arguments
var m = RangeModel()
m.frame = CGSize(width: Double(a[1])!, height: Double(a[2])!)
m.focalPx = Double(a[3])!
if a.count > 6 { RangeModel.angleError = Double(a[5])!; RangeModel.edgeError = Double(a[6])! }
let tilt = Double(a[4])!            // radians, positive = camera looks down
m.gravity = (0, -cos(tilt), -sin(tilt))
while let line = readLine() {
    let p = line.split(separator: " ").map(String.init)
    let r = CGRect(x: Double(p[3])!, y: Double(p[4])!, width: Double(p[5])!, height: Double(p[6])!)
    let hpx = Double(r.height) * Double(m.frame.height)
    let size = RangeModel.size[p[2]].map { $0.height * m.focalPx / hpx } ?? -1
    let d = m.measure(id: Int(p[1])!, label: p[2], rect: r, whole: p[7] == "1", time: Double(p[0])!)
    print(String(format: "%.3f %.3f %.3f %.3f", size, d?.d ?? -1, d?.sd ?? -1, m.camera?.height ?? -1))
}
