import CoreGraphics
import Foundation

/// Video-analytics rules like those of professional security cameras: tripwires, watch zones,
/// loitering, unattended bags, falls, objects in hands with a danger level, camera tampering.
///
/// Built for few false alarms (beta):
/// - Zone, loitering, bag and tamper rules only run while the phone is still ("armed").
/// - Every rule needs the condition to hold for some time; `strict` makes those times longer.
/// - Weapon-like objects are only ever reported as "POSSIBLE" and never trigger anything else.
/// Runs on the camera queue. Nothing here identifies people.
final class SecurityEngine {
    struct Held { var ring: [Bool] = []; var conf: Float = 0; var rect: CGRect = .zero }
    struct Fall { var hist: [(t: Double, angle: Double)] = []; var downSince: Double?; var alerted = false }
    struct Bag {
        let id: Int
        var label: String
        var rect: CGRect
        let firstRect: CGRect
        let firstSeen: Double
        var lastSeen: Double
        var aloneSince: Double?
        var checks = 0
        var seen = 0
        var alerted = false
    }

    private var footPrev: [Int: CGPoint] = [:]
    private var inside: [Int: Set<String>] = [:]
    private var zoneAlerted = Set<String>()
    private var dwellStart: [Int: Double] = [:]
    private var loiterAlerted = Set<Int>()
    private var stats: [String: ZoneStat] = [:]
    private var held: [Int: [String: Held]] = [:]
    private var weapons: [Int: WeaponEvidence] = [:]
    /// People with some evidence, but not enough yet: the camera looks at them again first.
    var suspects: Set<Int> { Set(weapons.filter { $0.value.pending }.keys) }
    private var loose: [LooseWeapon] = []
    private var looseCounter = 0
    /// Something lying around could be a firearm: where to look again.
    var looseSuspect: CGRect? { loose.first { $0.evidence.pending }?.rect }
    /// Alarm per person and kind of danger, with the last time it was still marked: gone for a while = a new alarm next time.
    private var heldAlerted: [String: Double] = [:]
    static let alarmAgain = 20.0

    /// True when this is news: never raised, or the mark had been gone for `alarmAgain` seconds.
    private func news(_ key: String, _ time: Double) -> Bool {
        defer { heldAlerted[key] = time }
        return heldAlerted[key].map { time - $0 > Self.alarmAgain } ?? true
    }
    private var heldList: [Int: [HeldItem]] = [:]
    private var lastHeldT: Double = 0
    private var falls: [Int: Fall] = [:]
    private var bags: [Bag] = []
    private var bagCounter = 0
    // tamper
    private var baseMean: Double?
    private var baseEdge: Double?
    private var coveredRun = 0
    private var blurRun = 0
    private var tamper: String?
    private var armedSince: Double?

    static let bagLabels: Set<String> = ["backpack", "handbag", "suitcase"]
    /// Hand-held classes from the main detector (COCO); the optional open-vocabulary model adds more.
    static let handLabels: Set<String> = ["knife", "scissors", "baseball bat", "cell phone", "bottle", "cup",
                                          "wine glass", "umbrella", "book", "laptop", "remote", "tennis racket",
                                          "skateboard", "frisbee", "sports ball", "toothbrush", "hair drier",
                                          "teddy bear", "mouse", "keyboard", "fork", "spoon"]

    func resetZones() {
        stats = [:]
        inside = [:]
        zoneAlerted = []
        dwellStart = [:]
        loiterAlerted = []
        footPrev = [:]
    }

    /// The camera turned: things without a track of their own move along.
    func moveScene(dx: CGFloat, dy: CGFloat) {
        for i in loose.indices { loose[i].rect = loose[i].rect.offsetBy(dx: dx, dy: dy) }
    }

    /// Another scene begins there: things of the old one without a track of their own are forgotten.
    func sceneChanged(in area: CGRect) {
        loose.removeAll { SceneCut.hits(area, $0.rect) }
        bags.removeAll { SceneCut.hits(area, $0.rect) }
    }

    func process(tracks: [ObjectTracker.Track], detections: [Detection], handDetections: [Detection],
                 looks: [HandLook] = [], time: Double, armed: Bool, zones: [Zone], strict: Bool,
                 luma: (mean: Double, edge: Double)?, bothFinders: Bool = true) -> (SecurityFrame, [Int: TrackSecurity]) {
        var out = SecurityFrame()
        var per: [Int: TrackSecurity] = [:]
        let k = strict ? 1.5 : 1.0
        if armed { armedSince = armedSince ?? time } else { armedSince = nil }
        out.armed = armed

        let visible = tracks.filter { $0.published && !$0.rejected && !$0.noPerson && !$0.duplicate && !$0.odd && $0.misses <= 5 }
        let people = visible.filter { $0.kind == .person }
        // Whoever is hidden for a moment keeps everything; only objects that are really gone are forgotten.
        let alive = Set(tracks.map { $0.id })
        footPrev = footPrev.filter { alive.contains($0.key) }
        inside = inside.filter { alive.contains($0.key) }
        dwellStart = dwellStart.filter { alive.contains($0.key) }
        weapons = weapons.filter { alive.contains($0.key) }
        falls = falls.filter { alive.contains($0.key) }
        held = held.filter { alive.contains($0.key) }
        heldList = heldList.filter { alive.contains($0.key) }

        // 1. Tripwires and watch areas (phone must be still, otherwise the lines move with the image)
        if armed && !zones.isEmpty {
            for t in visible where t.kind != .object {
                let foot = CGPoint(x: t.rect.midX, y: t.rect.maxY)
                defer { footPrev[t.id] = foot }
                var now = Set<String>()
                for z in zones {
                    switch z.shape {
                    case .line:
                        if let p = footPrev[t.id], Self.intersects(p, foot, z.a, z.b) {
                            let s0 = Self.side(z.a, z.b, p), s1 = Self.side(z.a, z.b, foot)
                            var st = stats[z.id] ?? ZoneStat()
                            if s0 > 0 && s1 <= 0 { st.inCount += 1 } else { st.outCount += 1 }
                            stats[z.id] = st
                            out.alerts.append(SecAlert(key: "ZONE:\(z.id):\(t.id)",
                                                       text: "TRIPWIRE \(z.id) // \(t.code) CROSSED \(s0 > 0 ? "IN" : "OUT")",
                                                       critical: false))
                        }
                    case .area:
                        // Also for objects that show up in the middle of the zone (out of a door, from behind a car).
                        let key = "ZONE:\(z.id):\(t.id)", weak = key + ":?"
                        if z.rect.contains(foot) {
                            now.insert(z.id)
                            guard t.hits > 8, !zoneAlerted.contains(key) else { break }
                            if !t.unsure {
                                zoneAlerted.insert(key)
                                out.alerts.append(SecAlert(key: key, text: "ZONE \(z.id) BREACH // \(t.code)", critical: true))
                            } else if zoneAlerted.insert(weak).inserted {
                                out.alerts.append(SecAlert(key: weak, text: "ZONE \(z.id) POSSIBLE PERSON // CHECK VISUALLY", critical: false))
                            }
                        } else {
                            zoneAlerted.remove(key)
                            zoneAlerted.remove(weak)
                        }
                    }
                }
                inside[t.id] = now
                if now.isEmpty {
                    dwellStart[t.id] = nil
                } else {
                    let start = dwellStart[t.id] ?? time
                    dwellStart[t.id] = start
                    var sec = per[t.id] ?? TrackSecurity()
                    sec.dwell = time - start
                    sec.zone = now.sorted().first
                    per[t.id] = sec
                    // 2. Loitering: a person stays in a watch area
                    if t.kind == .person, time - start > 60 * k, !loiterAlerted.contains(t.id) {
                        loiterAlerted.insert(t.id)
                        out.alerts.append(SecAlert(key: "LOITER:\(t.id)",
                                                   text: "LOITERING // \(t.code) // ZONE \(sec.zone ?? "?") // \(Int(time - start)) S",
                                                   critical: false))
                    }
                }
            }
            for z in zones where z.shape == .area {
                var st = stats[z.id] ?? ZoneStat()
                st.inside = inside.values.filter { $0.contains(z.id) }.count
                stats[z.id] = st
            }
        } else {
            footPrev = [:]
            inside = [:]
            zoneAlerted = []
            dwellStart = [:]
        }
        out.zoneStats = stats

        // 3. Unattended bags
        if armed {
            updateBags(detections: detections, people: people, time: time, k: k, out: &out)
        } else {
            bags = []
        }

        // 4. Objects in hands, with danger level (works handheld too; weapons only as "POSSIBLE")
        // Whoever is not shown yet can hold the weapon, too.
        let anybody = tracks.filter { $0.kind == .person && !$0.rejected && !$0.noPerson && !$0.duplicate && !$0.group && $0.misses <= 5 }
        weighLooks(looks.filter { $0.person != HandLook.scene }, people: people, anybody: anybody, time: time, strict: strict)
        for look in looks where look.person == HandLook.scene { weighScene(look, people: people, time: time, strict: strict, both: bothFinders, out: &out) }
        updateHeld(people: people, detections: detections + handDetections, time: time, strict: strict,
                   per: &per, out: &out)

        // 5. Falls: upright → lying within 1.5 s and staying down
        for t in people {
            guard let angle = Self.torsoAngle(t), time - t.poseTime < 0.6 else { continue }
            var f = falls[t.id] ?? Fall()
            f.hist.append((time, angle))
            f.hist.removeAll { time - $0.t > 6 }
            let wasUpright = f.hist.contains { time - $0.t < 3.5 && time - $0.t > 0.3 && $0.angle < 30 }
            if angle > 60 {
                if f.downSince == nil && wasUpright { f.downSince = time }
            } else if angle < 40 {
                f.downSince = nil
                f.alerted = false
            }
            if let d = f.downSince, time - d > 2 * k {
                var sec = per[t.id] ?? TrackSecurity()
                sec.fallen = true
                per[t.id] = sec
                if !f.alerted {
                    f.alerted = true
                    out.alerts.append(SecAlert(key: "FALL:\(t.id)", text: "PERSON DOWN // \(t.code)", critical: true))
                }
            }
            falls[t.id] = f
        }
        // 6. Camera tamper (lens covered, image suddenly blurred)
        if let l = luma {
            updateTamper(l, time: time, k: k, out: &out)
        }
        out.unattended = bags.compactMap { b in
            guard let s = b.aloneSince, time - s > 10 else { return nil }
            return UnattendedItem(id: b.id, label: b.label.uppercased(), rect: b.rect, seconds: time - s)
        }
        // Not twice when the same firearm is already shown at a person.
        heldAlerted = heldAlerted.filter { time - $0.value < 120 }
        out.loose = loose.compactMap { w in
            guard var item = w.evidence.items.first(where: { WeaponEvidence.group($0.label) == .firearm }) else { return nil }
            let c = CGPoint(x: w.rect.midX, y: w.rect.midY)
            if people.contains(where: { p in p.rect.contains(c) && !(weapons[p.id]?.items.isEmpty ?? true) }) { return nil }
            item.rect = w.rect
            return item
        }
        out.tamper = tamper
        return (out, per)
    }

    // MARK: bags

    private func updateBags(detections: [Detection], people: [ObjectTracker.Track], time: Double, k: Double,
                            out: inout SecurityFrame) {
        let found = detections.filter { Self.bagLabels.contains($0.label) && $0.conf >= 0.45 }
        var matched = Set<Int>()
        for d in found {
            if let i = bags.indices.first(where: { !matched.contains($0) && ObjectTracker.iou(bags[$0].rect, d.rect) > 0.4 }) {
                matched.insert(i)
                bags[i].rect = d.rect
                bags[i].lastSeen = time
                bags[i].seen += 1
            } else {
                bagCounter += 1
                bags.append(Bag(id: bagCounter, label: d.label, rect: d.rect, firstRect: d.rect, firstSeen: time,
                                lastSeen: time, seen: 1))
                matched.insert(bags.count - 1)
            }
        }
        for i in bags.indices { bags[i].checks += 1 }
        bags.removeAll { time - $0.lastSeen > 5 || ObjectTracker.iou($0.rect, $0.firstRect) < 0.5 }
        for i in bags.indices {
            let c = CGPoint(x: bags[i].rect.midX, y: bags[i].rect.midY)
            let owner = people.contains { p in
                p.rect.insetBy(dx: -max(p.rect.width * 0.6, 0.06), dy: -0.04).contains(c)
            }
            if owner {
                bags[i].aloneSince = nil
                bags[i].alerted = false
            } else if bags[i].aloneSince == nil {
                bags[i].aloneSince = time
            }
            let steady = Double(bags[i].seen) / Double(max(1, bags[i].checks)) > 0.7
            if let s = bags[i].aloneSince, time - s > 30 * k, steady, !bags[i].alerted {
                bags[i].alerted = true
                out.alerts.append(SecAlert(key: "UNATTENDED:\(bags[i].id)",
                                           text: "UNATTENDED OBJECT // \(bags[i].label.uppercased()) // \(Int(time - s)) S",
                                           critical: true))
            }
        }
    }

    // MARK: held objects

    /// Weapons: one entry per independent look, see WeaponEvidence.
    private func weighLooks(_ looks: [HandLook], people: [ObjectTracker.Track], anybody: [ObjectTracker.Track], time: Double, strict: Bool) {
        for look in looks {
            guard let p = people.first(where: { $0.id == look.person }) else { continue }
            let body = p.rect.insetBy(dx: -p.rect.width * 0.2, dy: -p.rect.height * 0.05)
            var best: [WeaponEvidence.Group: (label: String, conf: Float, rect: CGRect)] = [:]
            for d in look.dets {
                guard let g = WeaponEvidence.group(d.label), d.conf > best[g]?.conf ?? 0,
                      body.contains(CGPoint(x: d.rect.midX, y: d.rect.midY)),
                      d.rect.width * d.rect.height < p.area * 1.1 else { continue }
                // A weapon belongs to the person it covers most, not to everybody standing behind.
                func share(_ t: ObjectTracker.Track) -> CGFloat {
                    let i = t.rect.intersection(d.rect)
                    return i.isNull ? 0 : i.width * i.height
                }
                if anybody.contains(where: { $0 !== p && share($0) > share(p) * 1.05 }) { continue }
                // Nearly all of it next to the person: reins, a branch, something on the table behind. Of 297 real firearms at a person
                // 1 has less than a tenth inside the person's box, 11 less than a quarter (tools/opinions/overlap.py).
                if share(p) < d.rect.width * d.rect.height * 0.15 { continue }
                best[g] = (d.label, d.conf, d.rect)
            }
            var e = weapons[p.id] ?? WeaponEvidence()
            e.look(model: look.model, best: best, time: time, need: strict ? WeaponEvidence.strictAlarm : WeaponEvidence.alarm)
            weapons[p.id] = e
        }
    }

    /// Look at the whole scene: firearms only (a knife on a kitchen table is nothing special).
    /// `both`: two finders are there, and an alarm needs both. On 830 pictures without a firearm the finder that searches by words saw one
    /// in 0.6 % (columns, tools), the own one agreed with none of them, but with nine of ten real ones (tools/opinions/look.py).
    private func weighScene(_ look: HandLook, people: [ObjectTracker.Track], time: Double, strict: Bool, both: Bool,
                            out: inout SecurityFrame) {
        var found = look.dets.filter { WeaponEvidence.group($0.label) == .firearm && $0.rect.width * $0.rect.height < 0.5 }
            .sorted { $0.conf > $1.conf }
        let need = strict ? WeaponEvidence.strictAlarm : WeaponEvidence.alarm
        for i in loose.indices where look.area.contains(CGPoint(x: loose[i].rect.midX, y: loose[i].rect.midY)) {
            var best: [WeaponEvidence.Group: (label: String, conf: Float, rect: CGRect)] = [:]
            if let d = found.first(where: { loose[i].matches($0.rect) }) {
                best[.firearm] = (d.label, d.conf, d.rect)
                found.removeAll { loose[i].matches($0.rect) }
                loose[i].rect = d.rect
            }
            loose[i].evidence.look(model: look.model, best: best, time: time, need: need, finders: both ? 2 : 1)
        }
        // The own finder learned from close looks at people: it confirms, but starts nothing on its own.
        for d in found where loose.count < 4 && !(both && look.model == "w") {
            // Firearms at a person are judged with the closer look at that person.
            let c = CGPoint(x: d.rect.midX, y: d.rect.midY)
            if people.contains(where: { $0.rect.contains(c) }) || loose.contains(where: { $0.matches(d.rect) }) { continue }
            looseCounter += 1
            var w = LooseWeapon(id: looseCounter, rect: d.rect)
            w.evidence.look(model: look.model, best: [.firearm: (d.label, d.conf, d.rect)], time: time, need: need, finders: both ? 2 : 1)
            loose.append(w)
        }
        loose.removeAll { w in
            let a = w.evidence.accounts[.firearm]
            return (a?.score ?? 0) <= 0 || time - (a?.time ?? 0) > 6
        }
        for w in loose where w.evidence.accounts[.firearm]?.active == true {
            if news("LOOSE:\(w.id)", time) {
                out.alerts.append(SecAlert(key: "WEAPON:SCENE:\(w.id)", text: "THREAT // POSSIBLE FIREARM // NO PERSON // CHECK VISUALLY", critical: true))
            }
        }
    }

    private func updateHeld(people: [ObjectTracker.Track], detections: [Detection], time: Double, strict: Bool,
                            per: inout [Int: TrackSecurity], out: inout SecurityFrame) {
        // Re-evaluated 10 times a second; the ring of 15 checks covers 1.5 s.
        if time - lastHeldT < 0.1 {
            for p in people {
                if let list = heldList[p.id], !list.isEmpty {
                    var sec = per[p.id] ?? TrackSecurity()
                    sec.holding = list
                    per[p.id] = sec
                }
            }
            return
        }
        lastHeldT = time
        let items = detections.filter { d in
            (Self.handLabels.contains(d.label) || !ObjectTracker.isCocoLabel(d.label)) &&
                !Self.bagLabels.contains(d.label) && d.conf >= 0.35 && WeaponEvidence.group(d.label) == nil
        }
        for p in people {
            let h = max(p.rect.height, 0.001)
            let wrists = [p.pose["lWrist"], p.pose["rWrist"]].compactMap { $0 }
            let poseFresh = time - p.poseTime < 0.6 && !wrists.isEmpty
            var present: [String: (conf: Float, rect: CGRect)] = [:]
            for d in items {
                let c = CGPoint(x: d.rect.midX, y: d.rect.midY)
                let inHand: Bool
                if poseFresh {
                    inHand = wrists.contains { hypot($0.x - c.x, $0.y - c.y) < h * 0.13 + d.rect.width * 0.5 }
                } else {
                    let body = CGRect(x: p.rect.minX - p.rect.width * 0.2, y: p.rect.minY + h * 0.25,
                                      width: p.rect.width * 1.4, height: h * 0.6)
                    inHand = body.contains(c) && d.rect.width * d.rect.height < p.rect.width * p.rect.height * 0.5
                }
                let name = HeldItem.canonical(d.label)
                if inHand, d.conf > present[name]?.conf ?? 0 { present[name] = (d.conf, d.rect) }
            }
            var mine = held[p.id] ?? [:]
            for label in Set(mine.keys).union(present.keys) {
                var e = mine[label] ?? Held()
                e.ring.append(present[label] != nil)
                if e.ring.count > 15 { e.ring.removeFirst() }
                if let c = present[label] {
                    e.conf = e.conf * 0.7 + c.conf * 0.3
                    e.rect = c.rect
                }
                mine[label] = e
            }
            mine = mine.filter { $0.value.ring.contains(true) }
            held[p.id] = mine

            var list: [HeldItem] = []
            for (label, e) in mine where e.ring.count >= 6 {
                guard Double(e.ring.filter { $0 }.count) >= Double(e.ring.count) * 0.5, e.conf >= 0.35 else { continue }
                list.append(HeldItem(label: label.uppercased(), threat: HeldItem.threat(for: label), conf: e.conf, rect: e.rect))
            }
            for item in weapons[p.id]?.items ?? [] {
                list.append(item)
                // One alarm per person and kind of danger, also when the name changes from "firearm" to "rifle".
                let key = "WEAPON:\(p.id):\(WeaponEvidence.group(item.label)?.rawValue ?? item.label)"
                if news(key, time) {
                    out.alerts.append(SecAlert(
                        key: key,
                        text: "THREAT // POSSIBLE \(item.label) // \(p.code) // CHECK VISUALLY",
                        critical: true))
                }
            }
            heldList[p.id] = list.sorted { $0.threat > $1.threat }
            if !list.isEmpty {
                var sec = per[p.id] ?? TrackSecurity()
                sec.holding = heldList[p.id] ?? []
                per[p.id] = sec
            }
        }
    }

    // MARK: tamper

    private func updateTamper(_ l: (mean: Double, edge: Double), time: Double, k: Double, out: inout SecurityFrame) {
        guard let since = armedSince, time - since > 5 else {
            baseMean = nil; baseEdge = nil; coveredRun = 0; blurRun = 0; tamper = nil
            return
        }
        guard let bm = baseMean, let be = baseEdge else {
            baseMean = l.mean; baseEdge = l.edge
            return
        }
        let covered = l.mean < 0.07 && bm > 0.18 && l.edge < be * 0.3
        let blurred = !covered && be > 0.02 && l.edge < be * 0.3 && l.mean > bm * 0.5
        coveredRun = covered ? coveredRun + 1 : 0
        blurRun = blurred ? blurRun + 1 : 0
        let need = Int(30 * k)     // samples at ~15 Hz → 2 s (strict 3 s)
        var now: String?
        if coveredRun > need { now = "LENS COVERED" } else if blurRun > need { now = "IMAGE BLURRED" }
        if let n = now, tamper == nil {
            out.alerts.append(SecAlert(key: "TAMPER", text: "CAMERA TAMPER // \(n)", critical: true))
        }
        tamper = now
        if now == nil && !covered && !blurred {   // learn slowly (follows dusk, not sudden changes)
            baseMean = bm * 0.99 + l.mean * 0.01
            baseEdge = be * 0.99 + l.edge * 0.01
        }
    }

    // MARK: geometry

    static func side(_ a: CGPoint, _ b: CGPoint, _ p: CGPoint) -> CGFloat {
        (b.x - a.x) * (p.y - a.y) - (b.y - a.y) * (p.x - a.x)
    }

    static func intersects(_ p1: CGPoint, _ p2: CGPoint, _ q1: CGPoint, _ q2: CGPoint) -> Bool {
        let d1 = side(q1, q2, p1), d2 = side(q1, q2, p2)
        let d3 = side(p1, p2, q1), d4 = side(p1, p2, q2)
        return (d1 > 0) != (d2 > 0) && (d3 > 0) != (d4 > 0)
    }

    /// Angle of the torso from vertical in degrees (0 = upright, 90 = lying).
    static func torsoAngle(_ t: ObjectTracker.Track) -> Double? {
        guard let neck = t.pose["neck"] else { return nil }
        let hip: CGPoint?
        if let r = t.pose["root"] {
            hip = r
        } else if let l = t.pose["lHip"], let r = t.pose["rHip"] {
            hip = CGPoint(x: (l.x + r.x) / 2, y: (l.y + r.y) / 2)
        } else {
            hip = nil
        }
        guard let h = hip else { return nil }
        // Image is 9:16 – convert to square units before measuring the angle.
        let dx = Double(h.x - neck.x) * 9, dy = Double(h.y - neck.y) * 16
        guard dx * dx + dy * dy > 0.01 else { return nil }
        return atan2(abs(dx), abs(dy)) * 180 / .pi
    }
}
