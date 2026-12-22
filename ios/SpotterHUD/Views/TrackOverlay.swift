import SwiftUI

/// Where each label was placed last, so labels do not jump between two spots.
private final class LabelMemory {
    var spot: [Int: Int] = [:]
}

/// Boxes, crosshairs and info panels on top of the camera image.
struct TrackOverlay: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var live: LiveFrame
    let size: CGSize
    /// Screen areas covered by the HUD panels; labels are never placed there.
    var avoid: [CGRect] = []
    /// Lower edge of the header: warnings stay below it.
    var top: CGFloat = 8
    @AppStorage(SettingsKey.compact) private var compact = true
    @State private var memory = LabelMemory()

    var body: some View {
        let mapper = FillMapper(view: size, image: state.imageSize)
        let placed = layout(mapper)

        ZStack(alignment: .topLeading) {
            if live.crowd.count >= 3 && !HUD.pro {
                HeatLayer(heat: live.crowd.heat, mapper: mapper)
            }
            if !live.debugBoxes.isEmpty || UserDefaults.standard.bool(forKey: SettingsKey.debug) {
                DebugLayer(boxes: live.debugBoxes, mapper: mapper)
            }
            ZoneLayer(zones: state.zones, stats: live.security.zoneStats, armed: state.armed, mapper: mapper)
            UnattendedLayer(items: live.security.unattended, mapper: mapper)
            // Only when needed: its pulse animation redraws at full display rate.
            let danger = live.tracks.filter { ($0.sec.holding.first?.threat ?? 0) >= 2 }
            if !danger.isEmpty {
                // The label of the person already says what was found; a second text would only lie on top of it.
                DangerLayer(tracks: danger, mapper: mapper, named: Set(placed.keys), top: top)
            }
            if !live.security.loose.isEmpty { LooseWeaponLayer(items: live.security.loose, mapper: mapper, top: top) }
            if HUD.pro { FrameLayer(tracks: live.tracks, mapper: mapper, labelled: Set(placed.keys)) }
            // Professional look: skeleton only where it matters (locked target, alarm, crossing).
            BodyLayer(tracks: HUD.pro
                        ? live.tracks.filter { state.lockedId == $0.id || isAlarm($0) || $0.crossing } : live.tracks,
                      mapper: mapper)
            ForEach(HUD.pro ? live.tracks.filter { state.lockedId == $0.id } : live.tracks) { t in
                TrackMarker(track: t, frame: mapper.rect(t.rect), locked: state.lockedId == t.id,
                            showCode: placed[t.id] == nil)
                    .transition(.identity)
            }
            // Labels last, so they lie above all boxes; none overlaps another or a HUD panel.
            ForEach(live.tracks) { t in
                if let p = placed[t.id] {
                    TrackLabel(track: t, info: state.vehicleInfo[t.id], detailed: p.detailed,
                               origin: p.origin, ego: state.telemetry.speed, air: state.airMatch[t.id])
                        .transition(.identity)     // no ghost labels while fading out
                }
            }
        }
        .frame(width: size.width, height: size.height, alignment: .topLeading)
        .contentShape(Rectangle())
        .gesture(
            // Double tap locks a target, single tap opens the dossier; the smallest matching box wins.
            SpatialTapGesture(count: 2).onEnded { event in
                if let t = hit(event.location, mapper) {
                    if state.lockedId == t.id { state.unlock() } else { state.lock(t.id) }
                }
            }
            .exclusively(before: SpatialTapGesture().onEnded { event in
                let t = hit(event.location, mapper)
                if state.markingBox {
                    // Test mode: this tap marks a false box (a tap beside all boxes cancels).
                    if let t { state.markFalseBox(t) } else { state.markingBox = false }
                } else if let t {
                    state.openDossier(t)
                }
            })
        )
    }

    struct Placement { let origin: CGPoint; let detailed: Bool }

    private func isAlarm(_ t: TrackSnapshot) -> Bool {
        t.sec.fallen || (t.sec.holding.first?.threat ?? 0) >= 2
    }

    /// Greedy label placement: most important first; each label tries above, below, inside and
    /// beside its box and is dropped (the box keeps a small code) when every spot is taken.
    private func layout(_ mapper: FillMapper) -> [Int: Placement] {
        func priority(_ t: TrackSnapshot) -> Double {
            var p = Double(t.rect.width * t.rect.height)
            if t.kind == .person { p += 0.02 }
            if memory.spot[t.id] != nil { p *= 1.4 }       // labels do not change hands all the time
            if state.lockedId == t.id { p += 10 }
            if isAlarm(t) { p += 20 }
            return p
        }
        let ordered = live.tracks.sorted { priority($0) > priority($1) }
        // Full panel: the locked target and alarms; without compact view also the two largest of a kind.
        var detailed = Set(live.tracks.filter { state.lockedId == $0.id || isAlarm($0) }.map { $0.id })
        if !compact {
            detailed.formUnion(ordered.filter { $0.kind == .vehicle }.prefix(2).map { $0.id })
            detailed.formUnion(ordered.filter { $0.kind == .person }.prefix(1).map { $0.id })
        }
        let screen = CGRect(origin: .zero, size: size).insetBy(dx: 2, dy: 2)
        var taken: [CGRect] = avoid.map { $0.insetBy(dx: -4, dy: -4) }
        var out: [Int: Placement] = [:]
        var tags = 0
        var spots: [Int: Int] = [:]
        defer { memory.spot = spots }
        for t in ordered {
            let full = detailed.contains(t.id)
            if !full && tags >= (compact ? 6 : 10) { continue }
            let box = mapper.rect(t.rect)
            // No label without its box: most of the box has to be on screen.
            let seen = box.intersection(screen)
            if seen.isNull || seen.width * seen.height < box.width * box.height * 0.4 { continue }
            let label = TrackLabel(track: t, info: state.vehicleInfo[t.id], detailed: full, origin: .zero)
            let w = label.panelWidth, h = label.estimatedHeight
            let x = min(max(box.minX, 4), size.width - w - 4)
            let candidates = [
                CGPoint(x: x, y: box.minY - h - 4),                      // above
                CGPoint(x: x, y: box.maxY + 4),                          // below
                CGPoint(x: x, y: box.minY + 4),                          // inside, top
                CGPoint(x: box.maxX + 4, y: box.minY),                   // right
                CGPoint(x: box.minX - w - 4, y: box.minY),               // left
            ]
            var chosen: CGPoint?
            let last = memory.spot[t.id]
            for i in (last.map { [$0] } ?? []) + Array(candidates.indices) {
                let c = candidates[i]
                let r = CGRect(x: c.x, y: c.y, width: w, height: h)
                if screen.contains(r) && !taken.contains(where: { $0.intersects(r) }) { chosen = c; spots[t.id] = i; break }
            }
            guard let c = chosen else { continue }
            taken.append(CGRect(x: c.x, y: c.y, width: w, height: h).insetBy(dx: -3, dy: -3))
            out[t.id] = Placement(origin: c, detailed: full)
            if !full { tags += 1 }
        }
        return out
    }

    private func hit(_ p: CGPoint, _ mapper: FillMapper) -> TrackSnapshot? {
        live.tracks
            .map { ($0, mapper.rect($0.rect).insetBy(dx: -14, dy: -14)) }
            .filter { $0.1.contains(p) }
            .min { $0.1.width * $0.1.height < $1.1.width * $1.1.height }?.0
    }
}

struct TrackMarker: View {
    let track: TrackSnapshot
    let frame: CGRect
    var locked = false
    /// Small code at the box when there was no room for a label.
    var showCode = false

    var color: Color {
        track.sec.fallen || (track.sec.holding.first?.threat ?? 0) >= 2 ? HUD.red : HUD.tint(track.kind)
    }

    var body: some View {
        ZStack {
            // In the professional look FrameLayer draws the frames of all objects at once.
            if !HUD.pro {
                Brackets(length: track.kind == .vehicle ? 16 : 9)
                    .stroke(color, lineWidth: track.kind == .vehicle ? 1.6 : 1)
                    .frame(width: frame.width, height: frame.height)
                    .position(x: frame.midX, y: frame.midY)
            }
            if track.kind == .vehicle && !HUD.pro {
                Crosshair()
                    .stroke(HUD.red, lineWidth: 1.6)
                    .frame(width: 16, height: 16)
                    .position(x: frame.midX, y: frame.midY)
            }
            if showCode && track.kind != .object {
                Text(track.code)
                    .font(HUD.mono(7, .semibold))
                    .foregroundColor(color)
                    .shadow(color: .black, radius: 1.5)
                    .fixedSize()
                    .position(x: frame.minX + 22, y: frame.minY + 7)
            }
            if locked {
                LockReticle()
                    .frame(width: frame.width + 18, height: frame.height + 18)
                    .position(x: frame.midX, y: frame.midY)
            }
        }
    }
}

struct TrackLabel: View {
    let track: TrackSnapshot
    let info: VehicleInfo?
    let detailed: Bool
    let origin: CGPoint
    var ego: Double?
    var air: String?

    private var speedText: String? {
        guard let v = track.groundSpeedKmh(ego: ego, view: info?.view), v >= 2 else { return nil }
        return "~\(Fmt.n(v)) KM/H"
    }

    /// One-line tag of the professional look: what it is and how far away.
    private var tag: String {
        let name: String
        switch track.kind {
        case .vehicle: name = info?.title ?? track.label.uppercased()
        case .person: name = track.code
        case .object: name = track.label.uppercased()
        }
        guard let d = track.distM else { return name }
        // Coming closer or going away, if it is fast enough to be sure.
        let way = track.closingMS.map { $0 > 0.7 ? " ▼" : $0 < -0.7 ? " ▲" : "" } ?? ""
        return "\(name) \(Fmt.n(d)) M\(track.motion == "MOVING" ? way : "")"
    }

    var panelWidth: CGFloat {
        if detailed { return 196 }
        guard HUD.pro else { return 136 }
        let font = UIFont.monospacedDigitSystemFont(ofSize: 9.5, weight: .semibold)
        return min(170, (tag as NSString).size(withAttributes: [.font: font]).width.rounded(.up) + 27)
    }
    struct Row: Identifiable {
        let key: String
        let value: String
        var id: String { key }
    }

    private var rows: [Row] {
        guard detailed else { return [] }
        if track.kind == .person { return personRows }
        guard track.kind == .vehicle else { return [] }
        var r: [Row] = []
        let i = info
        let gen = [i?.generation, i?.years].compactMap { $0 }.filter { $0.lowercased() != "unknown" }
        if !gen.isEmpty { r.append(Row(key: "GEN", value: gen.joined(separator: " // ").uppercased())) }
        if let c = i?.color, c.lowercased() != "unknown" { r.append(Row(key: "COLOR", value: c.uppercased())) }
        r.append(Row(key: "CLASS", value: (i?.vehicleClass ?? i?.bodyStyle ?? track.label).uppercased()))
        r.append(Row(key: "STATUS", value: statusText))
        r.append(Row(key: "DIST", value: distText))
        if let v = speedText { r.append(Row(key: "SPEED", value: v)) }
        if let f = i?.fuelType, f != "unknown" { r.append(Row(key: "DRIVE", value: f.uppercased())) }
        if let v = i?.valueText { r.append(Row(key: "VALUE", value: v)) }
        if let feats = i?.features, !feats.isEmpty {
            r.append(Row(key: "FEAT", value: feats.prefix(2).joined(separator: ", ").uppercased()))
        }
        if let d = track.sec.dwell { r.append(Row(key: "DWELL", value: dwellText(d))) }
        r.append(Row(key: "ID", value: idText))
        if HUD.pro { r.append(Row(key: "TRACK", value: trackText)) }
        r.append(Row(key: "PLATE", value: "▮▮▮▮▮▮▮ MASKED"))
        return r
    }

    private func dwellText(_ d: Double) -> String {
        String(format: "%02d:%02d", Int(d) / 60, Int(d) % 60) + " // ZONE " + (track.sec.zone ?? "?")
    }

    private var personRows: [Row] {
        let p = track.person
        var r: [Row] = [Row(key: "DIST", value: distText),
                        Row(key: "ACTION", value: track.sec.fallen ? "PERSON DOWN" : (p?.posture ?? "--"))]
        if let top = track.sec.holding.first {
            let value = track.sec.holding.prefix(2)
                .map { "\($0.label) \($0.threatName)\($0.threat >= 2 ? "?" : "")" }
                .joined(separator: ", ")
            r.append(Row(key: top.threat >= 2 ? "THREAT" : "HOLDS", value: value))
        }
        if let d = track.sec.dwell { r.append(Row(key: "DWELL", value: dwellText(d))) }
        if let v = speedText { r.append(Row(key: "SPEED", value: v)) }
        r.append(Row(key: "TOP", value: p?.upper ?? "--"))
        r.append(Row(key: "BOTTOM", value: p?.lower ?? "--"))
        r.append(Row(key: "SHOES", value: p?.shoes ?? "--"))
        if let c = p?.carrying, !c.isEmpty { r.append(Row(key: "CARRY", value: c.joined(separator: ", "))) }
        if HUD.pro { r.append(Row(key: "TRACK", value: trackText)) }
        r.append(Row(key: "FACE", value: "▮▮▮▮▮▮▮ MASKED"))
        return r
    }

    /// Track quality 0…15 and whether a second check agreed.
    private var trackText: String { "TQ \(track.quality)/15 " + (track.confirmed ? "CONFIRMED" : "PENDING") }

    private var statusText: String {
        if track.motion == "EGO-MOTION" || track.motion == "UNKNOWN",
           let g = info?.statusGuess, g != "unknown" {
            return g.uppercased() + "*"
        }
        return track.motion
    }

    private var distText: String {
        guard let d = track.distM else { return "--" }
        var s = track.lidar ? "\(Fmt.n(d, 1)) M LIDAR"
            : track.distSD >= 0.5 ? "\(Fmt.n(d)) ±\(Fmt.n(track.distSD)) M" : "~\(Fmt.n(d)) M"
        if let c = track.closingMS, abs(c) > 0.5 {
            s += c > 0 ? "  ▼ \(Fmt.n(c, 1)) M/S" : "  ▲ \(Fmt.n(-c, 1)) M/S"
        }
        return s
    }

    private var idText: String {
        switch info?.status {
        case "done": return (info?.idConfidence ?? "low").uppercased()
        case "pending": return "IN PROGRESS"
        case "offline": return "NO LINK"
        case "budget": return "DAILY LIMIT"
        case "disabled": return "VISION OFF"
        case "refused", "error", "not_vehicle": return "UNRESOLVED"
        default: return "PENDING"
        }
    }

    private var title: String {
        switch track.kind {
        case .vehicle:
            return "\(track.code) // \(info?.title ?? track.label.uppercased())"
        case .person:
            if track.sec.fallen { return "\(track.code) // PERSON DOWN" }
            if let h = track.sec.holding.first, h.threat >= 2 { return "\(track.code) // POSSIBLE \(h.label)" }
            return "\(track.code) // PERSON"
        case .object:
            if let a = air { return "OBJ // \(track.label.uppercased()) // \(a)" }
            return "OBJ // \(track.label.uppercased())"
        }
    }

    private var titleColor: Color {
        switch track.kind {
        case .vehicle: return info?.title != nil ? HUD.white : (HUD.pro ? HUD.vehicle : HUD.amber)
        case .person:
            return track.sec.fallen || (track.sec.holding.first?.threat ?? 0) >= 2 ? HUD.red : HUD.tint(.person)
        case .object: return air == "NO TRANSPONDER" ? HUD.red : HUD.tint(.object)
        }
    }

    var body: some View {
        if HUD.pro && !detailed {
            HStack(spacing: 4) {
                GlyphView(kind: track.kind, confirmed: track.confirmed, size: 5.5)
                Text(tag)
                    .font(HUD.mono(9, .semibold))
                    .foregroundColor(HUD.white)
                    .lineLimit(1)
                    .minimumScaleFactor(0.8)
            }
            .padding(.horizontal, 4)
            .frame(width: panelWidth, height: estimatedHeight, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 3).fill(Color.black.opacity(0.68)))
            .overlay(alignment: .leading) { Rectangle().fill(HUD.tint(track.kind)).frame(width: 2) }
            .offset(x: origin.x, y: origin.y)
        } else {
            panel
        }
    }

    private var panel: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(title)
                .font(HUD.mono(detailed ? 10 : 9, .semibold))
                .foregroundColor(titleColor)
                .lineLimit(1)
            if track.kind != .object && !detailed {
                Text("\(distText)  \(statusText)").font(HUD.mono(8)).foregroundColor(HUD.dim).lineLimit(1)
            }
            ForEach(rows) { row in
                if row.key == "ID" && info?.status != "done" {
                    HStack(spacing: 4) {
                        Text("ID").foregroundColor(HUD.dim).frame(width: 46, alignment: .leading)
                        Blink(text: idText)
                    }
                    .font(HUD.mono(9))
                } else {
                    KV(key: row.key, value: row.value)
                }
            }
        }
        .padding(.horizontal, 6)
        .padding(.vertical, 4)
        .frame(width: panelWidth, alignment: .leading)
        .background(HUD.panel)
        .overlay(Rectangle().stroke(Color.white.opacity(0.18), lineWidth: 0.5))
        .offset(x: origin.x, y: origin.y)
    }

    var estimatedHeight: CGFloat {
        if HUD.pro && !detailed { return 17 }
        if track.kind == .object { return 20 }
        if !detailed { return 30 }
        return 22 + CGFloat(rows.count) * 12.5
    }
}


/// Corner frames of all objects, drawn in one go: dashed until a second check agrees, with the way of the last seconds
/// and a line to where the object will be in two seconds.
struct FrameLayer: View {
    let tracks: [TrackSnapshot]
    let mapper: FillMapper
    let labelled: Set<Int>

    var body: some View {
        Canvas { ctx, _ in
            for t in tracks {
                let r = mapper.rect(t.rect), strong = labelled.contains(t.id)
                let alarm = t.sec.fallen || (t.sec.holding.first?.threat ?? 0) >= 2
                let color = alarm ? HUD.red : HUD.tint(t.kind)
                if strong, t.motion == "MOVING", t.trail.count > 2 {
                    for (i, p) in t.trail.enumerated() {
                        let q = mapper.point(p), a = Double(i + 1) / Double(t.trail.count)
                        ctx.fill(Path(ellipseIn: CGRect(x: q.x - 1.4, y: q.y - 1.4, width: 2.8, height: 2.8)), with: .color(color.opacity(0.75 * a)))
                    }
                }
                let frame = Brackets(length: max(7, min(18, min(r.width, r.height) * 0.25))).path(in: r)
                let w: CGFloat = alarm ? 2.6 : strong ? 1.8 : 1.2
                // A dark edge keeps the frame readable on bright pictures.
                ctx.stroke(frame, with: .color(.black.opacity(strong ? 0.55 : 0.35)), style: StrokeStyle(lineWidth: w + 1.8, lineCap: .round))
                ctx.stroke(frame, with: .color(color.opacity(strong ? 1 : 0.7)),
                           style: StrokeStyle(lineWidth: w, lineCap: .butt, dash: t.confirmed || alarm ? [] : [4, 2.5]))
                if strong, !t.crossing, let p = t.predicted {
                    let from = CGPoint(x: r.midX, y: r.maxY), to = mapper.point(p)
                    var line = Path()
                    line.move(to: from)
                    line.addLine(to: to)
                    ctx.stroke(line, with: .color(color.opacity(0.9)), lineWidth: 1.4)
                    ctx.fill(Path(ellipseIn: CGRect(x: to.x - 2.5, y: to.y - 2.5, width: 5, height: 5)), with: .color(color))
                }
            }
        }
        .allowsHitTesting(false)
    }
}

/// Stick figures for people and 2-second motion arrows for everything that moves.
struct BodyLayer: View {
    let tracks: [TrackSnapshot]
    let mapper: FillMapper

    var body: some View {
        Canvas { ctx, _ in
            for t in tracks {
                if let pose = t.person?.pose, !pose.isEmpty {
                    var bones = Path()
                    for (a, b) in Skeleton.bones {
                        guard let pa = pose[a], let pb = pose[b] else { continue }
                        bones.move(to: mapper.point(pa))
                        bones.addLine(to: mapper.point(pb))
                    }
                    let ink = HUD.pro ? HUD.white : HUD.green
                    ctx.stroke(bones, with: .color(ink), style: StrokeStyle(lineWidth: HUD.pro ? 1.5 : 2, lineCap: .round))
                    for (key, p) in pose where key != "nose" {
                        let c = mapper.point(p)
                        ctx.fill(Path(ellipseIn: CGRect(x: c.x - 2.5, y: c.y - 2.5, width: 5, height: 5)),
                                 with: .color(HUD.white))
                    }
                    if let nose = pose["nose"], let neck = pose["neck"] {
                        let c = mapper.point(nose)
                        let neckLen = hypot(c.x - mapper.point(neck).x, c.y - mapper.point(neck).y)
                        let rad = max(5, min(neckLen * 0.55, mapper.rect(t.rect).width * 0.25))
                        ctx.stroke(Path(ellipseIn: CGRect(x: c.x - rad, y: c.y - rad, width: rad * 2, height: rad * 2)),
                                   with: .color(ink), lineWidth: 1.5)
                    }
                }
                if !HUD.pro || t.crossing, let p = t.predicted {
                    let from = mapper.point(CGPoint(x: t.rect.midX, y: t.rect.maxY))
                    let to = mapper.point(p)
                    let color = t.crossing ? HUD.red : HUD.amber
                    var line = Path()
                    line.move(to: from)
                    line.addLine(to: to)
                    ctx.stroke(line, with: .color(color), style: StrokeStyle(lineWidth: 1.5, dash: [5, 3]))
                    let ang = atan2(to.y - from.y, to.x - from.x)
                    var head = Path()
                    head.move(to: to)
                    head.addLine(to: CGPoint(x: to.x - 9 * cos(ang - 0.45), y: to.y - 9 * sin(ang - 0.45)))
                    head.move(to: to)
                    head.addLine(to: CGPoint(x: to.x - 9 * cos(ang + 0.45), y: to.y - 9 * sin(ang + 0.45)))
                    ctx.stroke(head, with: .color(color), lineWidth: 2)
                }
            }
        }
        .allowsHitTesting(false)
    }
}

/// Where people have been standing and walking during the last seconds.
struct HeatLayer: View {
    let heat: [Float]
    let mapper: FillMapper

    var body: some View {
        Canvas { ctx, _ in
            let w = 1.0 / CGFloat(CrowdInfo.cols), h = 1.0 / CGFloat(CrowdInfo.rows)
            for row in 0..<CrowdInfo.rows {
                for col in 0..<CrowdInfo.cols {
                    let v = heat[row * CrowdInfo.cols + col]
                    guard v > 0.05 else { continue }
                    let r = mapper.rect(CGRect(x: CGFloat(col) * w, y: CGFloat(row) * h, width: w, height: h))
                    ctx.fill(Path(r), with: .color(HUD.red.opacity(Double(v) * 0.35)))
                }
            }
        }
        .allowsHitTesting(false)
    }
}


/// Rotating red brackets around a locked target.
struct LockReticle: View {
    var body: some View {
        TimelineView(.animation) { ctx in
            // Keep the phase inside one dash pattern (10 points): with the raw clock it would be a number in
            // the billions, and drawing the dashed line can then take forever.
            let phase = (ctx.date.timeIntervalSinceReferenceDate * 30).truncatingRemainder(dividingBy: 10)
            ZStack {
                Brackets(length: 22).stroke(HUD.red, lineWidth: 2.2)
                Rectangle().stroke(HUD.red.opacity(0.35), style: StrokeStyle(lineWidth: 1, dash: [4, 6],
                                                                               dashPhase: CGFloat(phase)))
                Text("LOCKED").font(HUD.mono(8, .bold)).foregroundColor(HUD.red)
                    .padding(.horizontal, 3).background(Color.black.opacity(0.7))
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottomTrailing)
                    .offset(y: 12)
            }
        }
    }
}

/// Tripwires and watch areas with their counters.
struct ZoneLayer: View {
    let zones: [Zone]
    let stats: [String: ZoneStat]
    let armed: Bool
    let mapper: FillMapper

    var body: some View {
        ZStack(alignment: .topLeading) {
            ForEach(zones) { z in
                let st = stats[z.id] ?? ZoneStat()
                let color = armed ? HUD.red : HUD.dim
                switch z.shape {
                case .line:
                    let a = mapper.point(z.a), b = mapper.point(z.b)
                    Path { p in p.move(to: a); p.addLine(to: b) }
                        .stroke(color, style: StrokeStyle(lineWidth: 2, dash: [8, 4]))
                    Text("TRIPWIRE \(z.id)  IN \(st.inCount)  OUT \(st.outCount)\(armed ? "" : "  // PAUSED")")
                        .font(HUD.mono(8, .bold)).foregroundColor(color)
                        .padding(2).background(Color.black.opacity(0.6))
                        .position(x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 - 12)
                case .area:
                    let r = mapper.rect(z.rect)
                    Rectangle().fill(color.opacity(0.08))
                        .overlay(Rectangle().stroke(color, style: StrokeStyle(lineWidth: 1.5, dash: [6, 4])))
                        .frame(width: r.width, height: r.height)
                        .position(x: r.midX, y: r.midY)
                    Text("ZONE \(z.id)  INSIDE \(st.inside)\(armed ? "" : "  // PAUSED")")
                        .font(HUD.mono(8, .bold)).foregroundColor(color)
                        .padding(2).background(Color.black.opacity(0.6))
                        .position(x: r.minX + 60, y: r.minY + 8)
                }
            }
        }
        .allowsHitTesting(false)
    }
}

/// Bags left alone, with a running timer.
struct UnattendedLayer: View {
    let items: [UnattendedItem]
    let mapper: FillMapper

    var body: some View {
        ZStack(alignment: .topLeading) {
            ForEach(items) { it in
                let r = mapper.rect(it.rect)
                let color = it.seconds > 30 ? HUD.red : HUD.amber
                Rectangle().stroke(color, style: StrokeStyle(lineWidth: 2, dash: [5, 3]))
                    .frame(width: r.width + 8, height: r.height + 8)
                    .position(x: r.midX, y: r.midY)
                Text(String(format: "UNATTENDED %@ // %02d:%02d", it.label, Int(it.seconds) / 60, Int(it.seconds) % 60))
                    .font(HUD.mono(8, .bold)).foregroundColor(color)
                    .padding(2).background(Color.black.opacity(0.7))
                    .position(x: r.midX, y: r.maxY + 14)
            }
        }
        .allowsHitTesting(false)
    }
}


/// Box on a possible firearm that belongs to no person.
struct LooseWeaponLayer: View {
    let items: [HeldItem]
    let mapper: FillMapper
    var top: CGFloat = 8

    var body: some View {
        ZStack(alignment: .topLeading) {
            ForEach(items.indices, id: \.self) { i in
                let r = mapper.rect(items[i].rect).insetBy(dx: -5, dy: -5)
                Rectangle().fill(HUD.red.opacity(0.16))
                    .overlay(Rectangle().stroke(HUD.red, lineWidth: 3))
                    .frame(width: r.width, height: r.height)
                    .position(x: r.midX, y: r.midY)
                Text("⚠ POSSIBLE \(items[i].label) \(Int(items[i].conf * 100))%")
                    .font(HUD.mono(9, .heavy)).foregroundColor(.white)
                    .padding(.horizontal, 4).padding(.vertical, 2).background(HUD.red).fixedSize()
                    .position(x: r.midX, y: max(top + 10, r.minY - 9))
            }
        }
        .allowsHitTesting(false)
    }
}

/// Red danger field around a person who seems to hold a weapon, plus a box on the object itself.
struct DangerLayer: View {
    let tracks: [TrackSnapshot]
    let mapper: FillMapper
    /// Tracks whose own label is on the screen.
    var named: Set<Int> = []
    var top: CGFloat = 8

    var body: some View {
        TimelineView(.animation) { ctx in
            let pulse = 0.5 + 0.5 * sin(ctx.date.timeIntervalSinceReferenceDate * 6)
            ZStack(alignment: .topLeading) {
                ForEach(tracks) { t in
                    let r = mapper.rect(t.rect).insetBy(dx: -6, dy: -6)
                    let item = t.sec.holding[0]
                    Rectangle()
                        .fill(HUD.red.opacity(0.14 + 0.1 * pulse))
                        .overlay(Rectangle().stroke(HUD.red, lineWidth: 2.5 + 1.5 * pulse))
                        .frame(width: r.width, height: r.height)
                        .position(x: r.midX, y: r.midY)
                    if !named.contains(t.id) {
                        Text("⚠ POSSIBLE \(item.label) \(Int(item.conf * 100))% // CHECK")
                            .font(HUD.mono(9, .heavy))
                            .foregroundColor(.white)
                            .padding(.horizontal, 4).padding(.vertical, 2)
                            .background(HUD.red)
                            .fixedSize()
                            .position(x: r.midX, y: max(top + 10, r.minY - 9))
                    }
                    if item.rect.width > 0 {
                        let w = mapper.rect(item.rect).insetBy(dx: -4, dy: -4)
                        Rectangle()
                            .stroke(Color.white, lineWidth: 1.5)
                            .background(Rectangle().stroke(HUD.red, lineWidth: 4))
                            .frame(width: w.width, height: w.height)
                            .position(x: w.midX, y: w.midY)
                        Text(item.label).font(HUD.mono(8, .bold)).foregroundColor(.white)
                            .padding(.horizontal, 2).background(HUD.red)
                            .fixedSize()
                            .position(x: w.midX, y: w.maxY + 8)
                    }
                }
            }
        }
        .allowsHitTesting(false)
    }
}


/// Debug mode: candidates that are not shown, and the zoom tile.
struct DebugLayer: View {
    let boxes: [DebugBox]
    let mapper: FillMapper

    var body: some View {
        ZStack(alignment: .topLeading) {
            let tile = mapper.rect(CameraPipeline.tile)
            Rectangle().stroke(Color.cyan.opacity(0.5), style: StrokeStyle(lineWidth: 1, dash: [3, 5]))
                .frame(width: tile.width, height: tile.height)
                .position(x: tile.midX, y: tile.midY)
            Text("ZOOM TILE").font(HUD.mono(7)).foregroundColor(Color.cyan.opacity(0.7))
                .position(x: tile.minX + 26, y: tile.minY + 6)
            ForEach(boxes) { b in
                let r = mapper.rect(b.rect)
                let color: Color = b.state == "FAILED" ? HUD.red.opacity(0.7)
                    : (b.state == "CHECK" ? HUD.amber.opacity(0.8) : Color.gray.opacity(0.8))
                Rectangle().stroke(color, style: StrokeStyle(lineWidth: 1, dash: [4, 3]))
                    .frame(width: r.width, height: r.height)
                    .position(x: r.midX, y: r.midY)
                Text(b.text).font(HUD.mono(7)).foregroundColor(color)
                    .padding(.horizontal, 2).background(Color.black.opacity(0.55))
                    .fixedSize()
                    .position(x: r.midX, y: r.maxY + 6)
            }
        }
        .allowsHitTesting(false)
    }
}
