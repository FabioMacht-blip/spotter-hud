import SwiftUI

/// Detail sheet for one tracked object: everything the app knows, plus a web search
/// (vehicles and objects only; people are never searched).
struct DossierView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var frame: LiveFrame
    @Environment(\.dismiss) private var dismiss
    let target: DossierTarget

    struct Row: Identifiable {
        let key: String
        let value: String
        var id: String { key }
    }

    private var live: TrackSnapshot? { frame.tracks.first { $0.id == target.id } }
    private var info: VehicleInfo? { state.vehicleInfo[target.id] }
    private var result: SearchResult? { state.searchResults[target.id] }

    var body: some View {
        NavigationView {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    if target.kind != .person, let img = state.thumbs[target.id] {
                        Image(uiImage: img)
                            .resizable()
                            .scaledToFit()
                            .frame(maxWidth: .infinity, maxHeight: 220)
                            .background(Color.black)
                    }
                    section("DATEN") {
                        ForEach(rows) { r in
                            KV(key: r.key, value: r.value, keyWidth: 96)
                        }
                    }
                    if target.kind == .person {
                        Text("Personen werden nur live beschrieben (Kleidungsfarben, Haltung, mitgeführte Dinge). Gesichter bleiben verpixelt, es wird nichts gespeichert, nichts an den Server geschickt und nicht im Internet gesucht.")
                            .font(.footnote).foregroundColor(.secondary)
                    } else {
                        searchSection
                    }
                }
                .padding()
            }
            .background(Color(white: 0.06).ignoresSafeArea())
            .navigationTitle("\(target.code)")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Fertig") { dismiss() }
                }
            }
        }
        .preferredColorScheme(.dark)
    }

    // MARK: data rows

    private var rows: [Row] {
        var r: [Row] = [Row(key: "TYP", value: target.label.uppercased())]
        if let t = live {
            if let d = t.distM { r.append(Row(key: "DISTANZ", value: String(format: "%.0f M ± %.0f", d, max(1, t.distSD)))) }
            r.append(Row(key: "BEWEGUNG", value: t.motion))
            if let v = t.groundSpeedKmh(ego: state.telemetry.speed, view: info?.view), v >= 2 {
                r.append(Row(key: "TEMPO", value: String(format: "~%.0f KM/H", v)))
            }
            r.append(Row(key: "ERKENNUNG", value: String(format: "%.0f %%", t.conf * 100) + (t.confirmed ? " // BESTÄTIGT" : "")))
            r.append(Row(key: "SPURGÜTE", value: "\(t.quality) VON 15"))
            r.append(Row(key: "IM BILD", value: String(format: "%.0f S", t.age)))
            if let p = t.person {
                r.append(Row(key: "AKTION", value: p.posture))
                r.append(Row(key: "OBERTEIL", value: p.upper ?? "--"))
                r.append(Row(key: "HOSE/ROCK", value: p.lower ?? "--"))
                r.append(Row(key: "SCHUHE", value: p.shoes ?? "--"))
                if !p.carrying.isEmpty { r.append(Row(key: "TRÄGT", value: p.carrying.joined(separator: ", "))) }
            }
        } else {
            r.append(Row(key: "STATUS", value: "NICHT MEHR IM BILD"))
        }
        if target.kind == .vehicle, let i = info {
            func add(_ k: String, _ v: String?) {
                if let v, !v.isEmpty, v.lowercased() != "unknown" { r.append(Row(key: k, value: v.uppercased())) }
            }
            add("MARKE", i.make)
            add("MODELL", i.model)
            add("GENERATION", i.generation)
            add("BAUJAHRE", i.years)
            add("FARBE", i.color)
            add("KAROSSERIE", i.bodyStyle)
            add("KLASSE", i.vehicleClass)
            add("ANTRIEB", i.fuelType)
            add("ZUSTAND", i.condition)
            add("ANSICHT", i.view)
            add("FAHRZEUGART", i.statusGuess)
            if let f = i.features, !f.isEmpty { add("MERKMALE", f.joined(separator: ", ")) }
            add("MARKTWERT", i.valueText)
            add("SICHERHEIT", i.idConfidence)
            if i.status != "done" { add("ID-STATUS", i.status) }
        }
        return r
    }

    // MARK: search

    @ViewBuilder private var searchSection: some View {
        section("WEB-SUCHE") {
            if !state.linkUp {
                Text("Nur mit Verbindung zum PC-Server möglich.").font(.footnote).foregroundColor(.secondary)
            } else if result?.status == "pending" {
                HStack(spacing: 8) {
                    ProgressView()
                    Text("Suche läuft …").font(.footnote).foregroundColor(.secondary)
                }
            } else {
                Button {
                    state.search(target)
                } label: {
                    Label(result == nil ? "Im Internet nachschlagen" : "Erneut suchen", systemImage: "magnifyingglass")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
                .tint(HUD.amber)
            }
            if let res = result, res.status != "pending" {
                if let s = res.subject, !s.isEmpty {
                    Text(s.uppercased()).font(HUD.mono(12, .bold)).foregroundColor(HUD.amber)
                }
                if let text = res.text, !text.isEmpty {
                    Text(text).font(.callout).foregroundColor(.white).textSelection(.enabled)
                }
                if let src = res.sources, !src.isEmpty {
                    Text("QUELLEN").font(HUD.mono(10, .bold)).foregroundColor(HUD.dim).padding(.top, 4)
                    ForEach(src) { s in
                        if let url = URL(string: s.url) {
                            Link(destination: url) {
                                Text(s.title ?? s.url).font(.footnote).lineLimit(2).multilineTextAlignment(.leading)
                            }
                        }
                    }
                }
            }
        }
    }

    private func section<Content: View>(_ title: String, @ViewBuilder _ content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).font(HUD.mono(11, .bold)).foregroundColor(HUD.green)
            content()
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.white.opacity(0.05))
        .overlay(Rectangle().stroke(Color.white.opacity(0.12), lineWidth: 1))
    }
}
