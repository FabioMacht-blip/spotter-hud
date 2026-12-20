import SwiftUI

/// Fixed HUD elements: header, scene panel, host-vehicle panel, recent reads, controls.
struct HUDChrome: View {
    @EnvironmentObject var state: AppState

    var body: some View {
        VStack(spacing: 0) {
            HStack(alignment: .top, spacing: 4) {
                HeaderLeft()
                Spacer(minLength: 4)
                HeaderRight()
            }
            if let msg = state.statusMessage ?? state.audioStatus {
                Text(msg).font(HUD.mono(10, .bold)).foregroundColor(HUD.red)
                    .padding(4).background(HUD.panel).padding(.top, 4)
            }
            AlertBanner()
            HStack(alignment: .top) {
                VStack(alignment: .leading, spacing: 4) {
                    ScenePanel()
                    AudioPanel()
                    CrowdPanel()
                }
                Spacer()
            }
            .padding(.top, 6)
            Spacer()
            HStack(alignment: .bottom, spacing: 6) {
                HostPanel()
                RecentReadsPanel()
            }
            HStack {
                Button { state.showSettings = true } label: {
                    Image(systemName: "gearshape").font(.system(size: 15)).foregroundColor(HUD.dim)
                        .padding(6)
                }
                SkyButton(title: "AIR", key: SettingsKey.aircraft)
                SkyButton(title: "SAT", key: SettingsKey.satellites)
                Spacer()
                Text("\(Fmt.n(state.fps)) FPS // \(state.visionEnabled ? "VISION ON" : "VISION OFF")")
                    .font(HUD.mono(8)).foregroundColor(HUD.dim)
            }
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 2)
    }
}

// MARK: header

struct HeaderLeft: View {
    @EnvironmentObject var state: AppState

    var body: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text("SPOTTER // MOBILE UNIT \(state.unit)").font(HUD.mono(11, .bold)).foregroundColor(HUD.white)
            TimelineView(.periodic(from: .now, by: 0.05)) { ctx in
                Text(Fmt.clock.string(from: ctx.date)).font(HUD.mono(10)).foregroundColor(HUD.white)
            }
            line("CAM", camText)
            line("ENV", envText)
            TimelineView(.periodic(from: .now, by: 1)) { ctx in
                line("SUN", sunText(ctx.date))
            }
            line("LOC", locText)
            line("SPD", spdText)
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

    var body: some View {
        let vehicles = state.tracks.filter { $0.kind == .vehicle }
        let moving = vehicles.filter { $0.motion == "MOVING" }.count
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
            Text("VEHICLES \(vehicles.count)  MOVING \(moving)")
            Text("SESSION \(state.vehiclesTotal)  PEDS \(state.tracks.filter { $0.kind == .person }.count)")
            Text("PLATES \(state.platesMasked)  FACES \(state.facesMasked) MASKED")
            Text("LINK \(state.rttMs.map { "\($0) MS" } ?? "--")  \(state.telemetry.thermal)")
            SkyLine(sky: state.sky)
            hostLine
        }
        .font(HUD.mono(9))
        .foregroundColor(HUD.white)
        .lineLimit(1)
        .minimumScaleFactor(0.7)
        .shadow(color: .black, radius: 2)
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
            ForEach(state.alerts) { a in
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

    var body: some View {
        if !state.sounds.isEmpty || state.blueFlash {
            VStack(alignment: .leading, spacing: 1) {
                Text("AUDIO // ON-DEVICE").font(HUD.mono(8, .bold)).foregroundColor(HUD.amber)
                ForEach(state.sounds) { s in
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
    @EnvironmentObject var state: AppState

    var body: some View {
        if state.crowd.count >= 3 {
            VStack(alignment: .leading, spacing: 1) {
                Text("CROWD // ANALYSIS").font(HUD.mono(8, .bold)).foregroundColor(HUD.red)
                Text("PERSONS \(state.crowd.count)").font(HUD.mono(8)).foregroundColor(HUD.white)
                Text("FLOW \(state.crowd.flow)").font(HUD.mono(8)).foregroundColor(HUD.white)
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
                .foregroundColor(on ? HUD.green : HUD.dim)
                .padding(.horizontal, 6)
                .padding(.vertical, 3)
                .overlay(Rectangle().stroke(on ? HUD.green : HUD.dim, lineWidth: 0.8))
        }
    }
}
