import SwiftUI

/// Symbols after the open NATO standard (APP-6 / MIL-STD-2525): the frame says what is known about something.
/// Yellow clover = unknown, green square = neutral, blue circle = own. "Hostile" does not exist here: the app never judges
/// anybody. Dashed = not confirmed yet. A red ring = an alarm to check.
enum Glyph {
    static func frame(_ kind: ObjectKind, _ c: CGPoint, _ s: CGFloat) -> Path {
        var p = Path()
        if kind == .person {
            let r = s / 2
            p.move(to: CGPoint(x: c.x + r, y: c.y - r))
            p.addArc(center: CGPoint(x: c.x + r, y: c.y), radius: r, startAngle: .degrees(-90), endAngle: .degrees(90), clockwise: false)
            p.addArc(center: CGPoint(x: c.x, y: c.y + r), radius: r, startAngle: .degrees(0), endAngle: .degrees(180), clockwise: false)
            p.addArc(center: CGPoint(x: c.x - r, y: c.y), radius: r, startAngle: .degrees(90), endAngle: .degrees(270), clockwise: false)
            p.addArc(center: CGPoint(x: c.x, y: c.y - r), radius: r, startAngle: .degrees(180), endAngle: .degrees(360), clockwise: false)
            p.closeSubpath()
        } else {
            let k = kind == .vehicle ? s * 0.85 : s * 0.6
            p.addRect(CGRect(x: c.x - k, y: c.y - k, width: 2 * k, height: 2 * k))
        }
        return p
    }

    /// Small picture inside the frame.
    static func icon(_ kind: ObjectKind, _ c: CGPoint, _ s: CGFloat) -> Path {
        var p = Path()
        switch kind {
        case .person:
            p.addEllipse(in: CGRect(x: c.x - s * 0.2, y: c.y - s * 0.55, width: s * 0.4, height: s * 0.4))
            p.addRoundedRect(in: CGRect(x: c.x - s * 0.36, y: c.y - s * 0.05, width: s * 0.72, height: s * 0.5),
                             cornerSize: CGSize(width: s * 0.2, height: s * 0.2))
        case .vehicle:
            p.addRoundedRect(in: CGRect(x: c.x - s * 0.5, y: c.y - s * 0.32, width: s, height: s * 0.42),
                             cornerSize: CGSize(width: s * 0.12, height: s * 0.12))
            p.addEllipse(in: CGRect(x: c.x - s * 0.4, y: c.y + s * 0.14, width: s * 0.28, height: s * 0.28))
            p.addEllipse(in: CGRect(x: c.x + s * 0.12, y: c.y + s * 0.14, width: s * 0.28, height: s * 0.28))
        case .object:
            p.addEllipse(in: CGRect(x: c.x - s * 0.15, y: c.y - s * 0.15, width: s * 0.3, height: s * 0.3))
        }
        return p
    }

    static func draw(_ ctx: GraphicsContext, _ kind: ObjectKind, at c: CGPoint, size s: CGFloat, confirmed: Bool = true,
                     alarm: Bool = false, faded: Bool = false) {
        let color = HUD.tint(kind), f = frame(kind, c, s), a = faded ? 0.45 : 1.0
        ctx.fill(f, with: .color(.black.opacity(0.55 * a)))
        ctx.fill(f, with: .color(color.opacity(faded ? 0.06 : 0.22)))
        ctx.stroke(f, with: .color(color.opacity(a)), style: StrokeStyle(lineWidth: s > 8 ? 1.4 : 1.1, dash: confirmed && !faded ? [] : [2.5, 2]))
        if s > 5 { ctx.fill(icon(kind, c, s), with: .color(color.opacity(a))) }
        if alarm {
            let r = s * 1.55
            ctx.stroke(Path(ellipseIn: CGRect(x: c.x - r, y: c.y - r, width: 2 * r, height: 2 * r)), with: .color(HUD.red), lineWidth: 2)
        }
    }
}

struct GlyphView: View {
    let kind: ObjectKind
    var confirmed = true
    var alarm = false
    var faded = false
    var size: CGFloat = 6

    var body: some View {
        Canvas { ctx, box in
            Glyph.draw(ctx, kind, at: CGPoint(x: box.width / 2, y: box.height / 2), size: size, confirmed: confirmed, alarm: alarm, faded: faded)
        }
        .frame(width: size * 2 + (alarm ? 8 : 3), height: size * 2 + (alarm ? 8 : 3))
    }
}

/// Holds the plan for the views; changes a few times a second, apart from the rest of the state.
final class LageModel: ObservableObject {
    @Published var picture = LagePicture()
}

/// The situation from above, with the direction of view pointing up.
struct PlanCanvas: View {
    let picture: LagePicture
    var big = false
    var lockedId: Int?

    var body: some View {
        Canvas { ctx, size in
            // The phone sits low: what matters is mostly in front of it.
            let c = CGPoint(x: size.width / 2, y: size.height * (big ? 0.8 : 0.86))
            let reach: CGFloat = c.y - (big ? 18 : 12)
            let k: CGFloat = reach / CGFloat(picture.range)
            let a: Double = picture.heading * .pi / 180
            let ca: Double = cos(a), sa: Double = sin(a)
            func at(_ north: Double, _ east: Double) -> CGPoint {
                let n: Double = north - picture.north, e: Double = east - picture.east
                let right = CGFloat(e * ca - n * sa), up = CGFloat(n * ca + e * sa)
                return CGPoint(x: c.x + right * k, y: c.y - up * k)
            }
            /// Point on a ring; `deg` = 0 is straight ahead.
            func ring(_ deg: Double, _ r: CGFloat) -> CGPoint {
                let w: Double = deg * .pi / 180
                return CGPoint(x: c.x + CGFloat(sin(w)) * r, y: c.y - CGFloat(cos(w)) * r)
            }
            let grid = Color.white.opacity(0.2)
            // Field of view
            let half: Double = min(picture.fov, 160) / 2
            var cone = Path()
            cone.move(to: c)
            cone.addArc(center: c, radius: reach, startAngle: .degrees(-90 - half), endAngle: .degrees(-90 + half), clockwise: false)
            cone.closeSubpath()
            ctx.fill(cone, with: .color(HUD.own.opacity(0.1)))
            ctx.stroke(cone, with: .color(HUD.own.opacity(0.4)), lineWidth: 0.8)
            // Range rings with their distance
            for i in 1...2 {
                let r = reach * CGFloat(i) / 2
                ctx.stroke(Path(ellipseIn: CGRect(x: c.x - r, y: c.y - r, width: 2 * r, height: 2 * r)), with: .color(grid), lineWidth: 0.8)
                // The distances stand beside the field of view, where they cover nothing.
                let p = ring(-half - 4, r), text: String = Fmt.n(picture.range * Double(i) / 2) + " m"
                ctx.draw(Text(text).font(HUD.mono(big ? 9 : 7)).foregroundColor(HUD.dim), at: CGPoint(x: p.x, y: p.y + 6), anchor: .trailing)
            }
            // Directions around the outer ring
            for (deg, name) in [(0.0, "N"), (90.0, "O"), (180.0, "S"), (270.0, "W")] {
                let p = ring(deg - picture.heading, reach + 8)
                guard picture.trueNorth, p.x > 4, p.x < size.width - 4, p.y > 4, p.y < size.height - 4 else { continue }
                ctx.draw(Text(name).font(HUD.mono(big ? 10 : 8, .bold)).foregroundColor(deg == 0 ? HUD.white : HUD.dim), at: p)
            }
            for b in picture.bearings {
                var ray = Path()
                ray.move(to: ring(b.deg - picture.heading, reach * 0.88))
                ray.addLine(to: ring(b.deg - picture.heading, reach))
                ctx.stroke(ray, with: .color(HUD.tint(b.kind)), lineWidth: 2)
            }
            var marks: [(e: LageEntity, box: CGRect)] = []
            for e in picture.sorted.reversed() {
                let p = at(e.north, e.east)
                guard p.x > -20, p.x < size.width + 20, p.y > -20, p.y < size.height + 20 else { continue }
                let color = e.alarm ? HUD.red : HUD.tint(e.kind)
                // Trail
                if e.trail.count > 1 {
                    var way = Path()
                    way.move(to: at(Double(e.trail[0].y), Double(e.trail[0].x)))
                    for q in e.trail.dropFirst() { way.addLine(to: at(Double(q.y), Double(q.x))) }
                    way.addLine(to: p)
                    ctx.stroke(way, with: .color(color.opacity(e.inView ? 0.6 : 0.3)), style: StrokeStyle(lineWidth: 1.2, dash: [1.5, 2.5]))
                }
                // Uncertainty: long along the line of sight, narrow across
                if e.inView {
                    let d: Double = picture.distance(e)
                    let along: CGFloat = CGFloat(e.sd) * k, across: CGFloat = max(CGFloat(d * 0.02) * k, 2)
                    if along > 3 {
                        var g = ctx
                        g.translateBy(x: p.x, y: p.y)
                        g.rotate(by: .degrees(picture.bearing(e) - picture.heading))
                        g.stroke(Path(ellipseIn: CGRect(x: -across, y: -along, width: 2 * across, height: 2 * along)),
                                 with: .color(color.opacity(0.45)), lineWidth: 0.8)
                    }
                }
                // Where it will be in three seconds
                if e.inView, e.speed > 0.6 {
                    var v = Path()
                    v.move(to: p)
                    v.addLine(to: at(e.north + e.vn * 3, e.east + e.ve * 3))
                    ctx.stroke(v, with: .color(color), lineWidth: 1.4)
                }
                Glyph.draw(ctx, e.kind, at: p, size: big ? 7.5 : 4.5, confirmed: e.confirmed, alarm: e.alarm, faded: !e.inView)
                if lockedId == e.id {
                    ctx.stroke(Path(CGRect(x: p.x - 12, y: p.y - 12, width: 24, height: 24)), with: .color(HUD.white), lineWidth: 1.2)
                }
                marks.append((e, CGRect(x: p.x - 8, y: p.y - 8, width: 16, height: 16)))
            }
            if big { drawCodes(marks, ctx) }
            // The phone itself
            let own = Path(ellipseIn: CGRect(x: c.x - 5, y: c.y - 5, width: 10, height: 10))
            ctx.fill(own, with: .color(.black.opacity(0.6)))
            ctx.stroke(own, with: .color(HUD.own), lineWidth: 1.6)
            ctx.fill(Path(ellipseIn: CGRect(x: c.x - 1.5, y: c.y - 1.5, width: 3, height: 3)), with: .color(HUD.own))
        }
    }
}

private extension PlanCanvas {
    /// The codes beside the symbols, nearest first; one that would cover something is left out (the list below has it).
    func drawCodes(_ marks: [(e: LageEntity, box: CGRect)], _ ctx: GraphicsContext) {
        var taken = marks.map { $0.box }
        for (i, m) in marks.enumerated().reversed() {
            let w: CGFloat = CGFloat(m.e.code.count) * 5 + 2, b = m.box
            let spots: [CGPoint] = [CGPoint(x: b.maxX + 3, y: b.midY - 5), CGPoint(x: b.minX - 3 - w, y: b.midY - 5),
                         CGPoint(x: b.maxX, y: b.minY - 9), CGPoint(x: b.maxX, y: b.maxY - 1)]
            let boxes: [CGRect] = spots.map { CGRect(origin: $0, size: CGSize(width: w, height: 10)) }
            let free: CGRect? = boxes.first { spot in !taken.enumerated().contains { $0.offset != i && $0.element.intersects(spot) } }
            guard let spot = free else { continue }
            taken.append(spot)
            ctx.draw(Text(m.e.code).font(HUD.mono(8, .semibold)).foregroundColor(m.e.inView ? HUD.white : HUD.dim),
                     at: CGPoint(x: spot.minX, y: spot.midY), anchor: .leading)
        }
    }
}

/// Small plan above the buttons; a tap opens the large one.
struct MiniPlan: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lage: LageModel

    var body: some View {
        Button { state.showLage = true } label: {
            PlanCanvas(picture: lage.picture, lockedId: state.lockedId)
                .frame(width: 138, height: 118)
                .background(HUD.panel)
                .clipShape(RoundedRectangle(cornerRadius: 6))
                .overlay(RoundedRectangle(cornerRadius: 6).stroke(Color.white.opacity(0.2), lineWidth: 0.7))
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Lagebild öffnen")
    }
}

/// Compass tape: direction of view in the middle, a mark for everything in and near the picture.
struct CompassTape: View {
    @EnvironmentObject var lage: LageModel

    var body: some View {
        let p = lage.picture
        Canvas { ctx, size in
            let perDeg: CGFloat = size.width / 90, mid: CGFloat = size.width / 2
            let first = Int(((p.heading - 46) / 5).rounded(.up)) * 5
            for deg in stride(from: first, through: Int(p.heading + 46), by: 5) {
                let x = mid + CGFloat(Double(deg) - p.heading) * perDeg
                let main = deg % 15 == 0
                var t = Path()
                t.move(to: CGPoint(x: x, y: size.height))
                t.addLine(to: CGPoint(x: x, y: size.height - (main ? 6 : 3)))
                ctx.stroke(t, with: .color(.white.opacity(main ? 0.75 : 0.4)), lineWidth: 1)
                if main, abs(x - mid) > 24, x > 12, x < size.width - 12 {
                    let v = Int(Grid.wrap(Double(deg)))
                    let name = [0: "N", 90: "O", 180: "S", 270: "W"][v]
                    let text: String = name ?? String(format: "%03d", v)
                    let font: Font = name == nil ? HUD.mono(7.5) : HUD.mono(9, .bold)
                    ctx.draw(Text(text).font(font).foregroundColor(name == nil ? HUD.dim : HUD.white), at: CGPoint(x: x, y: size.height - 13))
                }
            }
            func mark(_ deg: Double, _ color: Color) {
                let x = mid + CGFloat(Grid.diff(deg, p.heading)) * perDeg
                guard x > 0, x < size.width else { return }
                var m = Path()
                m.move(to: CGPoint(x: x, y: size.height - 1))
                m.addLine(to: CGPoint(x: x - 3.5, y: size.height - 8))
                m.addLine(to: CGPoint(x: x + 3.5, y: size.height - 8))
                m.closeSubpath()
                ctx.fill(m, with: .color(color))
            }
            for b in p.bearings { mark(b.deg, HUD.tint(b.kind)) }
            for e in p.sorted.reversed() { mark(p.bearing(e), e.alarm ? HUD.red : HUD.tint(e.kind).opacity(e.inView ? 1 : 0.4)) }
            let box = CGRect(x: mid - 19, y: 1, width: 38, height: 14)
            ctx.fill(Path(roundedRect: box, cornerRadius: 3), with: .color(.black.opacity(0.75)))
            ctx.stroke(Path(roundedRect: box, cornerRadius: 3), with: .color(HUD.own), lineWidth: 1)
            let look: String = String(format: "%03d°", Int(Grid.wrap(p.heading).rounded()) % 360)
            ctx.draw(Text(look).font(HUD.mono(9.5, .bold)).foregroundColor(HUD.white), at: CGPoint(x: mid, y: 8))
        }
        .frame(height: 24)
        .background(LinearGradient(colors: [.black.opacity(0), .black.opacity(0.5), .black.opacity(0.5), .black.opacity(0)],
                                   startPoint: .leading, endPoint: .trailing))
        .accessibilityHidden(true)
    }
}

/// Large plan with the list of everything in it and the latest events.
struct LageScreen: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lage: LageModel
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        let p = lage.picture
        NavigationView {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    PlanCanvas(picture: p, big: true, lockedId: state.lockedId)
                        .aspectRatio(1, contentMode: .fit)
                        .background(Color.black)
                        .clipShape(RoundedRectangle(cornerRadius: 8))
                        .overlay(RoundedRectangle(cornerRadius: 8).stroke(Color.white.opacity(0.15), lineWidth: 1))
                    HStack(spacing: 14) {
                        key(.person, "Person (unbekannt)")
                        key(.vehicle, "Fahrzeug")
                        key(.object, "Gegenstand")
                    }
                    Text(position).font(HUD.mono(11)).foregroundColor(HUD.dim)
                    title("Objekte", p.entities.count)
                    if p.entities.isEmpty { Text("Gerade ist nichts mit bekannter Entfernung im Bild.").font(.footnote).foregroundColor(.secondary) }
                    ForEach(p.sorted) { e in row(e, p) }
                    title("Ereignisse", state.events.count)
                    if state.events.isEmpty { Text("Noch keine Meldungen.").font(.footnote).foregroundColor(.secondary) }
                    ForEach(state.events.reversed()) { e in
                        HStack(alignment: .top, spacing: 10) {
                            Text(Fmt.short.string(from: e.time)).foregroundColor(HUD.dim)
                            Text(e.text).foregroundColor(e.critical ? HUD.red : HUD.white)
                        }
                        .font(HUD.mono(11))
                    }
                    Text("Gestrichelt = noch nicht bestätigt oder nicht mehr im Bild (bleibt höchstens 10 Sekunden stehen). Die Ellipse zeigt, wie genau die Entfernung ist, der Strich, wo etwas in 3 Sekunden sein wird. Das Lagebild wird nicht gespeichert.")
                        .font(.footnote).foregroundColor(.secondary)
                }
                .padding()
            }
            .background(Color(white: 0.06).ignoresSafeArea())
            .navigationTitle("Lagebild")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Fertig") { dismiss() } } }
        }
        .preferredColorScheme(.dark)
    }

    private var position: String {
        let t = state.telemetry
        guard let lat = t.lat, let lon = t.lon, let g = Grid.mgrs(lat: lat, lon: lon) else { return "Kein GPS" }
        return "\(g)  ±\(Fmt.n(t.acc)) m  \(Grid.dtg(Date()))"
    }

    private func key(_ k: ObjectKind, _ name: String) -> some View {
        HStack(spacing: 5) {
            GlyphView(kind: k)
            Text(name).font(.caption).foregroundColor(.secondary)
        }
    }

    private func title(_ t: String, _ n: Int) -> some View {
        HStack {
            Text(t).font(.headline)
            if n > 0 { Text("\(n)").font(.subheadline).foregroundColor(.secondary) }
        }
        .padding(.top, 4)
    }

    private func name(_ e: LageEntity) -> String {
        if e.kind == .person { return e.code }
        let what: String = state.vehicleInfo[e.id]?.title ?? e.label.uppercased()
        return e.code + "  " + what
    }

    private func way(_ e: LageEntity) -> String {
        if !e.inView { return "zuletzt gesehen" }
        if e.speed <= 0.6 { return "steht" }
        let to: Double = atan2(e.ve, e.vn) * 180 / .pi
        return Fmt.n(e.speed * 3.6) + " km/h nach " + Fmt.cardinal(to)
    }

    private func row(_ e: LageEntity, _ p: LagePicture) -> some View {
        let distance: String = Fmt.n(p.distance(e)) + " m ±" + Fmt.n(max(e.sd, 0.5), e.sd < 2 ? 1 : 0)
        let place: String = String(format: "%03d°  Güte %d/15", Int(p.bearing(e).rounded()) % 360, e.quality)
        return HStack(spacing: 10) {
            GlyphView(kind: e.kind, confirmed: e.confirmed, alarm: e.alarm, faded: !e.inView, size: 8).frame(width: 26)
            VStack(alignment: .leading, spacing: 1) {
                Text(name(e))
                    .font(HUD.mono(12, .semibold)).foregroundColor(e.alarm ? HUD.red : HUD.white).lineLimit(1)
                Text(way(e))
                    .font(HUD.mono(10)).foregroundColor(HUD.dim)
            }
            Spacer()
            VStack(alignment: .trailing, spacing: 1) {
                Text(distance).font(HUD.mono(12, .semibold)).foregroundColor(HUD.white)
                Text(place).font(HUD.mono(10)).foregroundColor(HUD.dim)
            }
        }
        .padding(.vertical, 5)
        .overlay(Rectangle().fill(Color.white.opacity(0.1)).frame(height: 0.5), alignment: .bottom)
    }
}
