import SwiftUI

/// Boxes, crosshairs and info panels on top of the camera image.
struct TrackOverlay: View {
    @EnvironmentObject var state: AppState
    let size: CGSize

    var body: some View {
        let mapper = FillMapper(view: size, image: state.imageSize)
        // The three largest vehicles and two largest people get the full panel, all others a compact tag.
        let bySize = state.tracks.sorted { $0.rect.width * $0.rect.height > $1.rect.width * $1.rect.height }
        let detailed = Set(bySize.filter { $0.kind == .vehicle }.prefix(3).map { $0.id } +
            bySize.filter { $0.kind == .person }.prefix(2).map { $0.id })

        ZStack(alignment: .topLeading) {
            if state.crowd.count >= 3 {
                HeatLayer(heat: state.crowd.heat, mapper: mapper)
            }
            if !state.debugBoxes.isEmpty || UserDefaults.standard.bool(forKey: SettingsKey.debug) {
                DebugLayer(boxes: state.debugBoxes, mapper: mapper)
            }
            ZoneLayer(zones: state.zones, stats: state.security.zoneStats, armed: state.armed, mapper: mapper)
            UnattendedLayer(items: state.security.unattended, mapper: mapper)
            DangerLayer(tracks: state.tracks.filter { ($0.sec.holding.first?.threat ?? 0) >= 2 }, mapper: mapper)
            BodyLayer(tracks: state.tracks, mapper: mapper)
            ForEach(state.tracks) { t in
                let r = mapper.rect(t.rect)
                TrackMarker(track: t, frame: r, locked: state.lockedId == t.id)
                TrackLabel(track: t, info: state.vehicleInfo[t.id], detailed: detailed.contains(t.id),
                           box: r, screen: size, ego: state.telemetry.speed, air: state.airMatch[t.id])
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
                if let t = hit(event.location, mapper) { state.openDossier(t) }
            })
        )
        .animation(.linear(duration: 0.08), value: state.tracks)
    }

    private func hit(_ p: CGPoint, _ mapper: FillMapper) -> TrackSnapshot? {
        state.tracks
            .map { ($0, mapper.rect($0.rect).insetBy(dx: -14, dy: -14)) }
            .filter { $0.1.contains(p) }
            .min { $0.1.width * $0.1.height < $1.1.width * $1.1.height }?.0
    }
}

struct TrackMarker: View {
    let track: TrackSnapshot
    let frame: CGRect
    var locked = false

    var color: Color {
        if track.sec.fallen || (track.sec.holding.first?.threat ?? 0) >= 2 { return HUD.red }
        switch track.kind {
        case .vehicle: return HUD.white
        case .person: return HUD.amber
        case .object: return HUD.green
        }
    }

    var body: some View {
        ZStack {
            Brackets(length: track.kind == .vehicle ? 16 : 9)
                .stroke(color, lineWidth: track.kind == .vehicle ? 1.6 : 1)
                .frame(width: frame.width, height: frame.height)
                .position(x: frame.midX, y: frame.midY)
            if track.kind == .vehicle {
                Crosshair()
                    .stroke(HUD.red, lineWidth: 1.6)
                    .frame(width: 16, height: 16)
                    .position(x: frame.midX, y: frame.midY)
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
    let box: CGRect
    let screen: CGSize
    var ego: Double?
    var air: String?

    private var speedText: String? {
        guard let v = track.groundSpeedKmh(ego: ego, view: info?.view), v >= 2 else { return nil }
        return "~\(Fmt.n(v)) KM/H"
    }

    private var panelWidth: CGFloat { detailed ? 196 : 150 }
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
        r.append(Row(key: "FACE", value: "▮▮▮▮▮▮▮ MASKED"))
        return r
    }

    private var statusText: String {
        if track.motion == "EGO-MOTION" || track.motion == "UNKNOWN",
           let g = info?.statusGuess, g != "unknown" {
            return g.uppercased() + "*"
        }
        return track.motion
    }

    private var distText: String {
        guard let d = track.distM else { return "--" }
        var s = track.lidar ? "\(Fmt.n(d, 1)) M LIDAR" : "~\(Fmt.n(d)) M"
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
        case .vehicle: return info?.title != nil ? HUD.white : HUD.amber
        case .person:
            return track.sec.fallen || (track.sec.holding.first?.threat ?? 0) >= 2 ? HUD.red : HUD.amber
        case .object: return air == "NO TRANSPONDER" ? HUD.red : HUD.green
        }
    }

    var body: some View {
        let height = estimatedHeight
        // Above the box if there is room, otherwise below it.
        let above = box.minY - height - 6 > 60
        let x = min(max(box.minX, 4), screen.width - panelWidth - 4)
        let y = above ? box.minY - height - 6 : min(box.maxY + 6, screen.height - height - 4)

        VStack(alignment: .leading, spacing: 1) {
            Text(title)
                .font(HUD.mono(detailed ? 10 : 9, .semibold))
                .foregroundColor(titleColor)
                .lineLimit(1)
            if track.kind != .object && !detailed {
                Text("\(distText)  \(statusText)").font(HUD.mono(8)).foregroundColor(HUD.dim)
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
        .offset(x: x, y: y)
    }

    private var estimatedHeight: CGFloat {
        if track.kind == .object { return 20 }
        if !detailed { return 30 }
        return 22 + CGFloat(rows.count) * 12.5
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
                    ctx.stroke(bones, with: .color(HUD.green), style: StrokeStyle(lineWidth: 2, lineCap: .round))
                    for (key, p) in pose where key != "nose" {
                        let c = mapper.point(p)
                        ctx.fill(Path(ellipseIn: CGRect(x: c.x - 2.5, y: c.y - 2.5, width: 5, height: 5)),
                                 with: .color(HUD.white))
                    }
                    if let nose = pose["nose"], let neck = pose["neck"] {
                        let c = mapper.point(nose)
                        let rad = max(6, hypot(c.x - mapper.point(neck).x, c.y - mapper.point(neck).y) * 0.8)
                        ctx.stroke(Path(ellipseIn: CGRect(x: c.x - rad, y: c.y - rad, width: rad * 2, height: rad * 2)),
                                   with: .color(HUD.green), lineWidth: 1.5)
                    }
                }
                if let p = t.predicted {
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
            let a = ctx.date.timeIntervalSinceReferenceDate
            ZStack {
                Brackets(length: 22).stroke(HUD.red, lineWidth: 2.2)
                Rectangle().stroke(HUD.red.opacity(0.35), style: StrokeStyle(lineWidth: 1, dash: [4, 6],
                                                                               dashPhase: CGFloat(a * 30)))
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


/// Red danger field around a person who seems to hold a weapon, plus a box on the object itself.
struct DangerLayer: View {
    let tracks: [TrackSnapshot]
    let mapper: FillMapper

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
                    Text("⚠ THREAT // POSSIBLE \(item.label) \(Int(item.conf * 100))%")
                        .font(HUD.mono(9, .heavy))
                        .foregroundColor(.white)
                        .padding(.horizontal, 4).padding(.vertical, 2)
                        .background(HUD.red)
                        .fixedSize()
                        .position(x: r.midX, y: max(8, r.minY - 9))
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
