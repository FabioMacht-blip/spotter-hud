// Checks of the plan view: grid references (compared with the "mgrs" package by check.py) and the picture of the situation.
import Foundation

if CommandLine.arguments.count > 1 {
    while let l = readLine() {
        let p = l.split(separator: " ").compactMap { Double($0) }
        print(Grid.mgrs(lat: p[0], lon: p[1]) ?? "-")
    }
    exit(0)
}
var bad = 0
func check(_ ok: Bool, _ what: String) { print((ok ? "ok    " : "WRONG ") + what); if !ok { bad += 1 } }
func track(_ id: Int, x: Double, d: Double?) -> TrackSnapshot {
    TrackSnapshot(id: id, code: "PED \(id)", kind: .person, label: "person", rect: CGRect(x: x - 0.05, y: 0.3, width: 0.1, height: 0.3), conf: 0.8,
                  distM: d, closingMS: 0, motion: "MOVING", age: 3, distSD: 0.5, quality: 12, confirmed: true)
}
check(Grid.dtg(Date(timeIntervalSince1970: 1_798_039_800)) == "231530ZDEC26", "date-time group " + Grid.dtg(Date(timeIntervalSince1970: 1_798_039_800)))
var p = LagePicture()
func step(_ list: [TrackSnapshot], _ h: Double, _ t: Double, speed: Double? = nil, course: Double? = nil) {
    p.update(list, heading: h, speed: speed, course: course, focalPx: 1000, width: 720, time: t)
}
// Looking east at somebody 10 m away: 10 m east of the phone.
for i in 0..<10 { step([track(1, x: 0.5, d: 10)], 90, Double(i) * 0.15) }
check(abs(p.entities[0].east - 10) < 0.1 && abs(p.entities[0].north) < 0.1, "place in front of the camera")
check(p.entities[0].speed < 0.1, "stands still")
// The camera turns, the person stays where it is: it moves to the edge of the picture.
for i in 10..<30 {
    let h = 90 + Double(i - 10)
    let x = 0.5 + tan((90 - h) * .pi / 180) * 1000 / 720
    step([track(1, x: x, d: 10)], h, Double(i) * 0.15)
}
check(abs(p.entities[0].east - 10) < 0.3 && abs(p.entities[0].north) < 0.3 && p.entities[0].speed < 0.2, "turning the camera does not move it")
// Out of the picture: kept for ten seconds as last known place, then gone.
step([], 180, 9)
check(p.entities.count == 1 && !p.entities[0].inView, "last known place is kept")
step([], 180, 15)
check(p.entities.isEmpty, "gone after ten seconds")
// Walks away with 1.5 m/s.
p = LagePicture()
for i in 0..<60 { let t = Double(i) * 0.15; step([track(2, x: 0.5, d: 5 + 1.5 * t)], 0, t) }
check(abs(p.entities[0].speed - 1.5) < 0.2, String(format: "walking speed %.2f m/s", p.entities[0].speed))
check(p.range == 50, "scale \(p.range) for somebody 18 m away with a tenth of room")
// Driving past something that stands: it stays where it is.
p = LagePicture()
for i in 0..<20 { let t = Double(i) * 0.15; step([track(3, x: 0.5, d: 60 - 10 * t)], 0, t, speed: 10, course: 0) }
check(p.entities[0].speed < 1 && abs(p.entities[0].north - 60) < 1.5, String(format: "own movement taken out: %.1f m, %.1f m/s", p.entities[0].north, p.entities[0].speed))
step([track(4, x: 0.5, d: nil)], 0, 4)
check(p.bearings.count == 1, "bearing only without a distance")
exit(bad == 0 ? 0 : 1)
