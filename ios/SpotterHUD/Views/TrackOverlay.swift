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
            ForEach(state.tracks) { t in
                let r = mapper.rect(t.rect)
                TrackMarker(track: t, frame: r)
                TrackLabel(track: t, info: state.vehicleInfo[t.id], detailed: detailed.contains(t.id),
                           box: r, screen: size)
            }
        }
        .frame(width: size.width, height: size.height, alignment: .topLeading)
        .contentShape(Rectangle())
        .gesture(SpatialTapGesture().onEnded { event in
            // Tap on a box (or close to it) opens the dossier; the smallest matching box wins.
            let hit = state.tracks
                .map { ($0, mapper.rect($0.rect).insetBy(dx: -14, dy: -14)) }
                .filter { $0.1.contains(event.location) }
                .min { $0.1.width * $0.1.height < $1.1.width * $1.1.height }
            if let t = hit?.0 { state.openDossier(t) }
        })
        .animation(.linear(duration: 0.08), value: state.tracks)
    }
}

struct TrackMarker: View {
    let track: TrackSnapshot
    let frame: CGRect

    var color: Color {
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
        }
    }
}

struct TrackLabel: View {
    let track: TrackSnapshot
    let info: VehicleInfo?
    let detailed: Bool
    let box: CGRect
    let screen: CGSize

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
        if let f = i?.fuelType, f != "unknown" { r.append(Row(key: "DRIVE", value: f.uppercased())) }
        if let feats = i?.features, !feats.isEmpty {
            r.append(Row(key: "FEAT", value: feats.prefix(2).joined(separator: ", ").uppercased()))
        }
        r.append(Row(key: "ID", value: idText))
        r.append(Row(key: "PLATE", value: "▮▮▮▮▮▮▮ MASKED"))
        return r
    }

    private var personRows: [Row] {
        let p = track.person
        var r: [Row] = [Row(key: "DIST", value: distText), Row(key: "POSE", value: p?.posture ?? "--")]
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
        var s = "~\(Fmt.n(d)) M"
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
            return "\(track.code) // PERSON"
        case .object:
            return "OBJ // \(track.label.uppercased())"
        }
    }

    private var titleColor: Color {
        switch track.kind {
        case .vehicle: return info?.title != nil ? HUD.white : HUD.amber
        case .person: return HUD.amber
        case .object: return HUD.green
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
