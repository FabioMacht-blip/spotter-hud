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
p.forget([4])
check(p.bearings.isEmpty, "forgotten when its scene is over")

// Is the phone moving? Made-up GPS: places wander by `wander` metres (slowly, as indoors), the speed is reported with an error.
var seed: UInt64 = 9
func rnd() -> Double { seed = seed &* 6364136223846793005 &+ 1442695040888963407; return Double(seed >> 33) / Double(UInt64(1) << 31) }
func gauss() -> Double { (-2 * log(max(1e-12, rnd()))).squareRoot() * cos(2 * .pi * rnd()) }
/// Share of the time (after the first 15 s) in which a speed is shown.
func share(real: Double, wander: Double, reported: () -> Double, speedError: Double, placeError: Double) -> Double {
    var n = 0, moving = 0
    for _ in 0..<40 {
        var c = SpeedCheck(), east = wander * gauss(), north = wander * gauss()
        for t in 0..<90 {
            let keep = exp(-1.0 / 20), fresh = wander * (1 - keep * keep).squareRoot()
            east = east * keep + fresh * gauss(); north = north * keep + fresh * gauss()
            let v = c.update(time: Double(t), lat: 50 + (north + real * Double(t)) / 111_320, lon: 10 + east / (111_320 * cos(50 * .pi / 180)),
                             speed: reported(), speedError: speedError, placeError: placeError)
            if t >= 15 { n += 1; moving += (v ?? 0) > 0 ? 1 : 0 }
        }
    }
    return Double(moving) / Double(n)
}
let desk = share(real: 0, wander: 6, reported: { 0.8 + 1.4 * rnd() }, speedError: 0.9, placeError: 15)
let desk2 = share(real: 0, wander: 3, reported: { 0.8 + 1.4 * rnd() }, speedError: -1, placeError: 8)
let walk = share(real: 1.4, wander: 2.5, reported: { max(0, 1.4 + 0.25 * gauss()) }, speedError: 0.4, placeError: 5)
let town = share(real: 1.4, wander: 6, reported: { max(0, 1.4 + 0.4 * gauss()) }, speedError: 0.6, placeError: 12)
let car = share(real: 13, wander: 3, reported: { 13 + 0.5 * gauss() }, speedError: 0.6, placeError: 6)
print(String(format: "speed shown: at a desk %.0f %% and %.0f %% of the time, walking %.0f %%, walking between houses %.0f %%, in a car %.0f %%", 100 * desk, 100 * desk2, 100 * walk, 100 * town, 100 * car))
check(desk < 0.1 && desk2 < 0.15, "sitting is not driving")
check(walk > 0.9 && town > 0.6 && car > 0.99, "walking and driving are seen")
var first = SpeedCheck()
check(first.update(time: 0, lat: 50, lon: 10, speed: 14, speedError: 0.6, placeError: 8) == 14, "a car's speed is there at once")
check(first.update(time: 1, lat: 50, lon: 10, speed: -1, speedError: -1, placeError: 8) == nil, "unknown stays unknown")
check(SpeedCheck.old(14) == nil && SpeedCheck.old(1.4) == 0, "no news: a car may be in a tunnel, a walker stands")
exit(bad == 0 ? 0 : 1)
