import SwiftUI

/// Fixed HUD elements: header, scene panel, host-vehicle panel, recent reads, controls.
struct HUDChrome: View {
    @EnvironmentObject var state: AppState
    @AppStorage(SettingsKey.compact) private var compact = true
    @AppStorage(SettingsKey.debug) private var debug = false
    @AppStorage(SettingsKey.plan) private var showPlan = true
    @State private var showReads = false

    var body: some View {
        VStack(spacing: 0) {
            VStack(spacing: 0) {
                HStack(alignment: .top, spacing: 4) {
                    HeaderLeft(compact: compact)
                    Spacer(minLength: 4)
                    HeaderRight(compact: compact)
                }
                if HUD.pro { CompassTape().padding(.top, 3) }
                if let msg = state.statusMessage ?? state.audioStatus {
                    Text(msg).font(HUD.mono(10, .bold)).foregroundColor(HUD.red)
                        .padding(4).background(HUD.panel).padding(.top, 4)
                }
                AlertBanner()
            }
            .reportFrame("top")
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 4) {
                    if !compact || debug { ScenePanel() }
                    AudioPanel()
                    if !compact { CrowdPanel() }
                    SecurityPanel()
                }
                .reportFrame("left")
                Spacer()
                LockPanel().reportFrame("lock")
            }
            .padding(.top, 6)
            Spacer()
            VStack(spacing: 0) {
            if HUD.pro && showPlan && !state.testOn {
                HStack { Spacer(); MiniPlan() }.padding(.bottom, 5)
            }
            if state.testOn { TestPanel().padding(.bottom, 4) }
            HStack(alignment: .bottom, spacing: 6) {
                // Compact view: host panel only while scanning or matched, reads on demand.
                if !compact || state.hostScan || state.host.locked == true { HostPanel() }
                if !compact || showReads { RecentReadsPanel() }
            }
            HStack {
                Button { state.showSettings = true } label: {
                    Image(systemName: "gearshape").font(.system(size: 15)).foregroundColor(HUD.dim)
                        .padding(6)
                }
                if HUD.pro {
                    HUDButton(title: "LAGE", on: showPlan) { showPlan.toggle() }
                } else {
                    SkyButton(title: "AIR", key: SettingsKey.aircraft)
                    SkyButton(title: "SAT", key: SettingsKey.satellites)
                }
                HUDButton(title: "ZONE", on: state.editingZones || !state.zones.isEmpty) {
                    state.editingZones.toggle()
                }
                HUDButton(title: state.viewMode == .normal ? "VIEW" : String(state.viewMode.title.prefix(7)),
                          on: state.viewMode != .normal) { state.cycleViewMode() }
                if HUD.pro {
                    Menu {
                        Button(UserDefaults.standard.bool(forKey: SettingsKey.aircraft) ? "✓ Flugzeuge" : "Flugzeuge") { state.toggleSky(SettingsKey.aircraft) }
                        Button(UserDefaults.standard.bool(forKey: SettingsKey.satellites) ? "✓ Satelliten" : "Satelliten") { state.toggleSky(SettingsKey.satellites) }
                        Button(state.hostScan ? "✓ Eigenes Auto erkennen" : "Eigenes Auto erkennen") { state.toggleHostScan() }
                            .disabled(!state.linkUp)
                        Button(showReads ? "✓ Letzte Fahrzeuge" : "Letzte Fahrzeuge") { showReads.toggle() }
                    } label: {
                        Text("MEHR").font(HUD.mono(8, .bold)).modifier(HUDButtonLook(on: false))
                    }
                } else if compact {
                    HUDButton(title: "HOST", on: state.hostScan || state.host.locked == true) {
                        state.toggleHostScan()
                    }
                    .disabled(!state.linkUp)
                    HUDButton(title: "READS", on: showReads) { showReads.toggle() }
                }
                Spacer()
                Text(footer)
                    .font(HUD.mono(8)).foregroundColor(HUD.dim)
                    .lineLimit(2)
                    .minimumScaleFactor(0.7)
            }
            }
            .reportFrame("bottom")
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 2)
    }

    private var footer: String {
        var parts: [String] = []
        if state.power.saving { parts.append("ECO") }
        if state.night { parts.append("NIGHT") }
        parts.append("\(Fmt.n(state.fps)) FPS")
        // Model and timing only where somebody looks for them.
        if debug || !(compact && HUD.pro) {
            parts.append(state.detInfo + (state.weaponModel ? " +WPN" : ""))
            parts.append(state.visionEnabled ? "VISION ON" : "VISION OFF")
        }
        return parts.joined(separator: " // ")
    }
}

/// Screen frames of the HUD panels, so the track labels can keep clear of them.
struct ChromeFrameKey: PreferenceKey {
    static var defaultValue: [String: CGRect] = [:]
    static func reduce(value: inout [String: CGRect], nextValue: () -> [String: CGRect]) {
        value.merge(nextValue()) { $1 }
    }
}

extension View {
    func reportFrame(_ key: String) -> some View {
        background(GeometryReader { g in
            Color.clear.preference(key: ChromeFrameKey.self,
                                   value: g.size.width > 1 && g.size.height > 1 ? [key: g.frame(in: .global)] : [:])
        })
    }
}

// MARK: header

struct HeaderLeft: View {
    @EnvironmentObject var state: AppState
    var compact = false

    var body: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(HUD.pro ? "SPOTTER \(state.unit)" : "SPOTTER // MOBILE UNIT \(state.unit)").font(HUD.mono(11, .bold)).foregroundColor(HUD.white)
            TimelineView(.periodic(from: .now, by: HUD.pro ? 1 : 0.1)) { ctx in
                Text(HUD.pro ? "\(Fmt.short.string(from: ctx.date))  \(Grid.dtg(ctx.date))" : Fmt.clock.string(from: ctx.date))
                    .font(HUD.mono(10)).foregroundColor(HUD.white)
            }
            if HUD.pro, let lat = state.telemetry.lat, let lon = state.telemetry.lon, let g = Grid.mgrs(lat: lat, lon: lon) {
                Text("\(g)  ±\(Fmt.n(state.telemetry.acc)) M").font(HUD.mono(9)).foregroundColor(HUD.white)
            }
            if !compact {
                line("CAM", camText)
                line("ENV", envText)
                TimelineView(.periodic(from: .now, by: 1)) { ctx in
                    line("SUN", sunText(ctx.date))
                }
            }
            // Calm look: no rows full of dashes.
            if !HUD.pro || state.env.road != nil || state.env.place != nil { line("LOC", locText) }
            if !HUD.pro || state.telemetry.speed != nil || state.telemetry.heading != nil { line("SPD", spdText) }
        }
        .shadow(color: .black, radius: 2)
    }

    private var camText: String {
        let gps: String
        if let acc = state.telemetry.acc { gps = "±" + Fmt.n(acc) + " M" } else { gps = "NO LOCK" }
        let res = String(Int(state.imageSize.width)) + "P" + Fmt.n(state.fps)
        return "IPHONE // " + res + " // GPS " + gps
    }

    private var envText: String {
        let e = state.env
        return Fmt.n(e.tempC) + "°C // " + (e.weather ?? "--") + " // RAIN " + Fmt.n(e.rainProbToday) + "% TODAY"
    }

    private func sunText(_ now: Date) -> String {
        let e = state.env
        return Fmt.n(e.sunElev, 1) + "° " + (e.sunCardinal ?? "-") + " // " + daylight(now)
    }

    private var locText: String {
        let e = state.env
        return (e.road ?? "--") + ", " + (e.place ?? "--") + " // LIMIT " + (e.maxspeed ?? "--")
    }

    private var spdText: String {
        let t = state.telemetry
        var kmh: Double?
        if let s = t.speed { kmh = s * 3.6 }
        return Fmt.n(kmh) + " KM/H // HDG " + Fmt.n(t.heading) + "° " + Fmt.cardinal(t.heading)
            + " // ALT " + Fmt.n(t.alt) + " M"
    }

    private func daylight(_ now: Date) -> String {
        guard let s = state.env.sunsetEpoch else { return "DAYLIGHT --" }
        let left = s - now.timeIntervalSince1970
        return left > 0 ? "DAYLIGHT LEFT \(Fmt.hms(left))" : "AFTER SUNSET"
    }

    private func line(_ key: String, _ value: String) -> some View {
        HStack(spacing: 6) {
            Text(key).foregroundColor(HUD.dim).frame(width: 24, alignment: .leading)
            Text(value.uppercased()).foregroundColor(HUD.white)
        }
        .font(HUD.mono(9))
        .lineLimit(1)
        .minimumScaleFactor(0.6)
    }
}

struct HeaderRight: View {
    @EnvironmentObject var state: AppState
    var compact = false

    var body: some View {
        VStack(alignment: .trailing, spacing: 1) {
            HStack(spacing: 4) {
                if state.linkUp {
                    Blink(text: "●", color: HUD.red)
                    Text("REC // LIVE").foregroundColor(HUD.white)
                } else {
                    Text("○ OFFLINE").foregroundColor(HUD.dim)
                }
            }
            .font(HUD.mono(11, .bold))
            // Always visible while the PC gets the live picture.
            if state.watched { Text("LIVE AN PC").foregroundColor(HUD.red).font(HUD.mono(9, .bold)) }
            Text("VEHICLES \(state.counts.vehicles)  MOVING \(state.counts.moving)")
            if compact {
                Text("PEDS \(state.counts.people)  SESSION \(state.vehiclesTotal)")
                if state.armed { guardLine }
                if state.host.locked == true || state.hostScan { hostLine }
            } else {
                Text("SESSION \(state.vehiclesTotal)  PEDS \(state.counts.people)")
                Text("PLATES \(state.platesMasked)  FACES \(state.facesMasked) MASKED")
                Text("LINK \(state.rttMs.map { "\($0) MS" } ?? "--")  \(state.telemetry.thermal)")
                SkyLine(sky: state.sky)
                guardLine
                hostLine
            }
        }
        .font(HUD.mono(9))
        .foregroundColor(HUD.white)
        .lineLimit(1)
        .minimumScaleFactor(0.7)
        .shadow(color: .black, radius: 2)
    }

    @ViewBuilder private var guardLine: some View {
        if state.armed {
            Blink(text: "GUARD // ARMED", color: HUD.red).font(HUD.mono(9, .bold))
        } else {
            Text("GUARD // STANDBY (HOLD STILL)").foregroundColor(HUD.dim).font(HUD.mono(8))
        }
    }

    @ViewBuilder private var hostLine: some View {
        if state.host.locked == true {
            Text("HOST // LOCKED").foregroundColor(HUD.red).font(HUD.mono(9, .bold))
        } else if state.hostScan {
            Blink(text: "HOST // ID IN PROGRESS").font(HUD.mono(9, .bold))
        } else {
            Text("HOST // ID PENDING").foregroundColor(HUD.amber).font(HUD.mono(9, .bold))
        }
    }
}

// MARK: scene

struct ScenePanel: View {
    @EnvironmentObject var state: AppState

    var body: some View {
        if !state.scene.isEmpty {
            VStack(alignment: .leading, spacing: 1) {
                Text("SCENE // ON-DEVICE").font(HUD.mono(8, .bold)).foregroundColor(HUD.green)
                ForEach(state.scene, id: \.self) { s in
                    Text(s).font(HUD.mono(8)).foregroundColor(HUD.white)
                }
            }
            .padding(5)
            .background(HUD.panel)
            .overlay(Rectangle().stroke(HUD.green.opacity(0.5), lineWidth: 0.5))
        }
    }
}

// MARK: host vehicle

struct HostPanel: View {
    @EnvironmentObject var state: AppState

    var body: some View {
        let h = state.host
        let conf = h.confidence ?? 0
        VStack(alignment: .leading, spacing: 2) {
            HStack {
                Text("HOST VEHICLE").font(HUD.mono(9, .bold)).foregroundColor(HUD.red)
                Spacer()
                Text(h.locked == true ? "MATCH" : (state.hostScan ? "ID IN PROGRESS" : "IDLE"))
                    .font(HUD.mono(7)).foregroundColor(h.locked == true ? HUD.red : HUD.amber)
            }
            ForEach((h.evidence ?? []).suffix(5)) { ev in
                HStack {
                    Text("\(ev.label) // \(ev.detail)").lineLimit(1)
                    Spacer(minLength: 2)
                    Text(ev.t.map { Fmt.short.string(from: Date(timeIntervalSince1970: $0)) } ?? "")
                        .foregroundColor(HUD.dim)
                }
                .font(HUD.mono(7))
                .foregroundColor(HUD.white)
            }
            if (h.evidence ?? []).isEmpty {
                Text(state.linkUp ? "TAP SCAN, FILM INTERIOR" : "NO LINK TO SERVER")
                    .font(HUD.mono(7)).foregroundColor(HUD.dim)
            }
            HStack(spacing: 4) {
                Text("MATCH").foregroundColor(HUD.dim)
                Text(h.matchText ?? "--").foregroundColor(h.locked == true ? HUD.white : HUD.amber)
                    .lineLimit(1)
            }
            .font(HUD.mono(8))
            HStack(spacing: 4) {
                GeometryReader { g in
                    ZStack(alignment: .leading) {
                        Rectangle().stroke(HUD.dim, lineWidth: 0.5)
                        Rectangle().fill(HUD.red).frame(width: g.size.width * CGFloat(min(1, max(0, conf))))
                    }
                }
                .frame(height: 5)
                Text("CONF \(Fmt.n(conf, 2))").font(HUD.mono(7)).foregroundColor(HUD.white)
            }
            Button(action: state.toggleHostScan) {
                Text(state.hostScan ? "STOP SCAN" : (h.locked == true ? "RESCAN" : "SCAN"))
                    .font(HUD.mono(8, .bold))
                    .foregroundColor(HUD.red)
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 3)
                    .overlay(Rectangle().stroke(HUD.red, lineWidth: 0.8))
            }
            .disabled(!state.linkUp)
        }
        .padding(6)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(HUD.panel)
        .overlay(Rectangle().stroke(HUD.red.opacity(0.8), lineWidth: 0.8))
    }
}

// MARK: recent reads

struct RecentReadsPanel: View {
    @EnvironmentObject var state: AppState
    private let columns = [GridItem(.flexible(), spacing: 4), GridItem(.flexible(), spacing: 4)]

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text("RECENT READS").font(HUD.mono(9, .bold)).foregroundColor(HUD.white)
            LazyVGrid(columns: columns, spacing: 4) {
                ForEach(state.recent) { r in
                    let info = state.vehicleInfo[r.id]
                    Button { state.openDossier(recent: r) } label: {
                    VStack(alignment: .leading, spacing: 0) {
                        // Fixed-size cell; the picture fills it and is cut off at the edges.
                        Color.black
                            .frame(maxWidth: .infinity)
                            .frame(height: 46)
                            .overlay(Image(uiImage: r.image).resizable().scaledToFill())
                            .clipped()
                            .contentShape(Rectangle())
                        Text(info?.title ?? (info?.status == "pending" ? "ANALYZING…" : "UNRESOLVED"))
                            .font(HUD.mono(7, .semibold)).foregroundColor(HUD.white).lineLimit(1)
                        Text("\((info?.color ?? "--").uppercased()) // \((info?.statusGuess ?? "--").uppercased())")
                            .font(HUD.mono(6)).foregroundColor(HUD.dim).lineLimit(1)
                        Text("\(Fmt.short.string(from: r.time)) // \(r.code)")
                            .font(HUD.mono(6)).foregroundColor(HUD.dim).lineLimit(1)
                    }
                    }
                    .buttonStyle(.plain)
                }
            }
            if state.recent.isEmpty {
                Text("NO READS YET").font(HUD.mono(7)).foregroundColor(HUD.dim)
            }
        }
        .padding(6)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(HUD.panel)
        .overlay(Rectangle().stroke(Color.white.opacity(0.25), lineWidth: 0.5))
    }
}

// MARK: alerts, audio, crowd, sky

struct AlertBanner: View {
    @EnvironmentObject var state: AppState

    var body: some View {
        VStack(spacing: 3) {
            // At most two banners: alarms first, then the newest.
            ForEach(Array(state.alerts.sorted { $0.critical && !$1.critical }.prefix(2))) { a in
                HStack(spacing: 6) {
                    Image(systemName: "exclamationmark.triangle.fill")
                    Blink(text: a.text, color: a.critical ? HUD.red : HUD.amber)
                }
                .font(HUD.mono(10, .bold))
                .foregroundColor(a.critical ? HUD.red : HUD.amber)
                .padding(.horizontal, 8)
                .padding(.vertical, 4)
                .background(Color.black.opacity(0.75))
                .overlay(Rectangle().stroke(a.critical ? HUD.red : HUD.amber, lineWidth: 1))
            }
        }
        .padding(.top, state.alerts.isEmpty ? 0 : 6)
        .animation(.easeOut(duration: 0.2), value: state.alerts)
    }
}

struct AudioPanel: View {
    @EnvironmentObject var state: AppState

    @AppStorage(SettingsKey.compact) private var compact = true

    /// Compact view: only sounds that matter on the road or for safety, and only when fairly sure.
    private var sounds: [AudioRadar.Sound] {
        guard compact else { return state.sounds }
        let words = ["SIREN", "EMERGENCY", "CAR HORN", "AIR HORN", "TRAIN HORN", "GLASS BREAK",
                     "GUNSHOT", "ALARM", "EXPLOSION", "SKID", "SMOKE"]
        return state.sounds.filter { s in s.conf >= 0.5 && words.contains { s.label.contains($0) } }
    }

    var body: some View {
        if !sounds.isEmpty || state.blueFlash {
            VStack(alignment: .leading, spacing: 1) {
                Text("AUDIO // ON-DEVICE").font(HUD.mono(8, .bold)).foregroundColor(HUD.amber)
                ForEach(sounds) { s in
                    Text("\(s.label) \(String(format: "%.2f", s.conf))").font(HUD.mono(8))
                        .foregroundColor(s.label.contains("SIREN") ? HUD.red : HUD.white)
                }
                if state.blueFlash {
                    Blink(text: "BLUE LIGHT FLASHING", color: HUD.red).font(HUD.mono(8, .bold))
                }
            }
            .padding(5)
            .background(HUD.panel)
            .overlay(Rectangle().stroke(HUD.amber.opacity(0.5), lineWidth: 0.5))
        }
    }
}

struct CrowdPanel: View {
    @EnvironmentObject var live: LiveFrame

    var body: some View {
        if live.crowd.count >= 3 {
            VStack(alignment: .leading, spacing: 1) {
                Text("CROWD // ANALYSIS").font(HUD.mono(8, .bold)).foregroundColor(HUD.red)
                Text("PERSONS \(live.crowd.count)").font(HUD.mono(8)).foregroundColor(HUD.white)
                Text("FLOW \(live.crowd.flow)").font(HUD.mono(8)).foregroundColor(HUD.white)
            }
            .padding(5)
            .background(HUD.panel)
            .overlay(Rectangle().stroke(HUD.red.opacity(0.5), lineWidth: 0.5))
        }
    }
}

struct SkyLine: View {
    @ObservedObject var sky: SkyTracker

    var body: some View {
        if sky.aircraftCount + sky.satelliteCount > 0 {
            Text("SKY \(sky.aircraftCount) AC  \(sky.satelliteCount) SAT  \(sky.markers.count) IN VIEW")
        }
    }
}

/// Small on/off button for aircraft or satellites in the bottom bar.
struct SkyButton: View {
    @EnvironmentObject var state: AppState
    let title: String
    let key: String

    var body: some View {
        let on = UserDefaults.standard.bool(forKey: key)
        Button { state.toggleSky(key) } label: {
            Text(title)
                .font(HUD.mono(8, .bold))
                .modifier(HUDButtonLook(on: on))
        }
    }
}


/// Generic small toggle button for the bottom bar.
struct HUDButton: View {
    let title: String
    let on: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(title)
                .font(HUD.mono(8, .bold))
                .modifier(HUDButtonLook(on: on))
        }
    }
}

struct HUDButtonLook: ViewModifier {
    let on: Bool

    func body(content: Content) -> some View {
        if HUD.pro {
            content
                .fixedSize()
                .foregroundColor(on ? .black : HUD.white)
                .padding(.horizontal, 8)
                .padding(.vertical, 6)
                .background(RoundedRectangle(cornerRadius: 5).fill(on ? Color.white : Color.black.opacity(0.6)))
        } else {
            content
                .foregroundColor(on ? HUD.green : HUD.dim)
                .padding(.horizontal, 6)
                .padding(.vertical, 3)
                .overlay(Rectangle().stroke(on ? HUD.green : HUD.dim, lineWidth: 0.8))
        }
    }
}

/// Guard mode, zone counters, unattended objects, tamper state, view mode, LiDAR.
struct SecurityPanel: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var live: LiveFrame

    var body: some View {
        let sec = live.security
        let show = !state.zones.isEmpty || !sec.unattended.isEmpty || sec.tamper != nil
            || state.viewMode != .normal || state.lidarActive
        if show {
            VStack(alignment: .leading, spacing: 1) {
                Text("SECURITY // \(state.armed ? "ARMED" : "STANDBY") // BETA").font(HUD.mono(8, .bold))
                    .foregroundColor(state.armed ? HUD.red : HUD.dim)
                ForEach(state.zones) { z in
                    let st = sec.zoneStats[z.id] ?? ZoneStat()
                    Text(z.shape == .line ? "WIRE \(z.id)  IN \(st.inCount)  OUT \(st.outCount)"
                                          : "ZONE \(z.id)  INSIDE \(st.inside)")
                        .font(HUD.mono(8)).foregroundColor(HUD.white)
                }
                ForEach(sec.unattended) { u in
                    Text("UNATTENDED \(u.label) \(Int(u.seconds)) S").font(HUD.mono(8))
                        .foregroundColor(u.seconds > 30 ? HUD.red : HUD.amber)
                }
                if let t = sec.tamper {
                    Blink(text: "TAMPER // \(t)", color: HUD.red).font(HUD.mono(8, .bold))
                }
                if state.viewMode != .normal {
                    Text("VIEW // \(state.viewMode.title)").font(HUD.mono(8)).foregroundColor(HUD.green)
                }
                if state.lidarActive {
                    Text("LIDAR // ACTIVE").font(HUD.mono(8)).foregroundColor(HUD.green)
                }
            }
            .padding(5)
            .background(HUD.panel)
            .overlay(Rectangle().stroke((state.armed ? HUD.red : HUD.dim).opacity(0.5), lineWidth: 0.5))
        }
    }
}

/// Zoomed picture of the target locked with a double tap.
struct LockPanel: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var live: LiveFrame

    var body: some View {
        if let id = state.lockedId {
            let t = live.tracks.first { $0.id == id }
            VStack(alignment: .leading, spacing: 2) {
                HStack {
                    if state.lockLost {
                        Blink(text: "TARGET LOST", color: HUD.amber)
                    } else {
                        Text("TARGET LOCKED").foregroundColor(HUD.red)
                    }
                    Spacer()
                    Button { state.unlock() } label: { Image(systemName: "xmark").foregroundColor(HUD.dim) }
                }
                .font(HUD.mono(8, .bold))
                Color.black
                    .frame(width: 120, height: 120)
                    .overlay(Group {
                        if let img = state.lockImage {
                            Image(uiImage: img).resizable().scaledToFill()
                        }
                    })
                    .clipped()
                    .overlay(Crosshair().stroke(HUD.red.opacity(0.7), lineWidth: 1).frame(width: 18, height: 18))
                    .overlay(Brackets(length: 12).stroke(HUD.red, lineWidth: 1.2))
                Text(t.map { "\($0.code) // \($0.label.uppercased())" } ?? "--").font(HUD.mono(7))
                    .foregroundColor(HUD.white).lineLimit(1)
                if let d = t?.distM {
                    Text("DIST \(Fmt.n(d, t?.lidar == true ? 1 : 0)) M").font(HUD.mono(7)).foregroundColor(HUD.white)
                }
            }
            .padding(5)
            .frame(width: 132)
            .background(HUD.panel)
            .overlay(Rectangle().stroke(HUD.red.opacity(0.8), lineWidth: 0.8))
        }
    }
}

/// Full-screen editor: drag to draw a tripwire line or a watch area.
struct ZoneEditor: View {
    @EnvironmentObject var state: AppState
    let size: CGSize
    @State private var shape = Zone.Shape.line
    @State private var start: CGPoint?
    @State private var current: CGPoint?

    var body: some View {
        let mapper = FillMapper(view: size, image: state.imageSize)
        ZStack {
            Color.black.opacity(0.25)
                .contentShape(Rectangle())
                .gesture(DragGesture(minimumDistance: 8)
                    .onChanged { v in
                        start = v.startLocation
                        current = v.location
                    }
                    .onEnded { v in
                        let a = mapper.normalized(v.startLocation), b = mapper.normalized(v.location)
                        if hypot(a.x - b.x, a.y - b.y) > 0.05 { state.addZone(shape, from: a, to: b) }
                        start = nil
                        current = nil
                    })
            if let s = start, let c = current {
                if shape == .line {
                    Path { p in p.move(to: s); p.addLine(to: c) }.stroke(HUD.red, lineWidth: 2)
                } else {
                    Path(CGRect(x: min(s.x, c.x), y: min(s.y, c.y), width: abs(s.x - c.x), height: abs(s.y - c.y)))
                        .stroke(HUD.red, style: StrokeStyle(lineWidth: 2, dash: [6, 4]))
                }
            }
            VStack(spacing: 6) {
                Text("DRAW \(shape == .line ? "TRIPWIRE: DRAG A LINE" : "WATCH ZONE: DRAG A BOX")")
                    .font(HUD.mono(10, .bold)).foregroundColor(HUD.white)
                Text("ALARMS ONLY WHILE THE PHONE IS STILL (GUARD MODE)")
                    .font(HUD.mono(8)).foregroundColor(HUD.dim)
                HStack(spacing: 8) {
                    HUDButton(title: "LINE", on: shape == .line) { shape = .line }
                    HUDButton(title: "ZONE", on: shape == .area) { shape = .area }
                    HUDButton(title: "CLEAR", on: false) { state.clearZones() }
                    HUDButton(title: "DONE", on: true) { state.editingZones = false }
                }
            }
            .padding(8)
            .background(HUD.panel)
            .frame(maxHeight: .infinity, alignment: .center)
        }
    }
}
