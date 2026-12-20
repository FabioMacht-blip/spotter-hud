import SwiftUI
import UIKit

/// Test mode bar: mark the newest alarms right or wrong, add misses, mark false boxes.
struct TestPanel: View {
    @EnvironmentObject var state: AppState
    @State private var showReport = false

    private var open: [TestEntry] {
        Array(state.testLog.filter { $0.verdict == nil && TestKinds.alarms[$0.kind] != nil }.suffix(3).reversed())
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 6) {
                TimelineView(.periodic(from: .now, by: 30)) { ctx in
                    Text(title(ctx.date)).font(HUD.mono(9, .bold)).foregroundColor(HUD.amber)
                }
                Spacer(minLength: 4)
                Button("AUSWERTUNG") { showReport = true }
                    .font(HUD.mono(9, .bold)).modifier(HUDButtonLook(on: false))
            }
            ForEach(open) { e in
                HStack(spacing: 6) {
                    Text(e.text).font(HUD.mono(8, .semibold)).foregroundColor(HUD.white)
                        .lineLimit(1).minimumScaleFactor(0.7)
                    Spacer(minLength: 4)
                    verdictButton("checkmark", "richtig", HUD.green) { state.mark(e.id, .right) }
                    verdictButton("xmark", "falsch", HUD.red) { state.mark(e.id, .wrong) }
                }
            }
            if state.markingBox {
                Text("JETZT AUF DEN FALSCHEN RAHMEN TIPPEN").font(HUD.mono(8, .bold)).foregroundColor(HUD.amber)
            }
            HStack(spacing: 6) {
                Menu {
                    ForEach(TestKinds.missable, id: \.key) { m in
                        Button(m.name) { state.addMissed(m.key) }
                    }
                } label: {
                    Text("VERPASST …").font(HUD.mono(9, .bold)).modifier(HUDButtonLook(on: false))
                }
                Button(state.markingBox ? "ABBRECHEN" : "RAHMEN FALSCH") { state.markingBox.toggle() }
                    .font(HUD.mono(9, .bold)).modifier(HUDButtonLook(on: state.markingBox))
                Button { state.undoLastTest() } label: {
                    Image(systemName: "arrow.uturn.backward").font(.system(size: 11, weight: .bold))
                        .modifier(HUDButtonLook(on: false))
                }
                .accessibilityLabel("Letzten Eintrag zurücknehmen")
                .disabled(state.testLog.isEmpty)
            }
        }
        .padding(6)
        .background(HUD.panel)
        .overlay(Rectangle().stroke(HUD.amber.opacity(0.6), lineWidth: 1))
        .sheet(isPresented: $showReport) { TestReportView().environmentObject(state) }
    }

    private func title(_ now: Date) -> String {
        let min = state.testSince.map { Int(now.timeIntervalSince($0) / 60) } ?? 0
        let n = state.testLog.filter { $0.verdict == nil && TestKinds.alarms[$0.kind] != nil }.count
        return "TEST // \(min) MIN // \(state.testLog.count) EINTRÄGE" + (n > 0 ? " // \(n) OFFEN" : "")
    }

    private func verdictButton(_ icon: String, _ name: String, _ color: Color, _ action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: icon).font(.system(size: 13, weight: .bold)).foregroundColor(color)
                .frame(width: 34, height: 26)
                .background(RoundedRectangle(cornerRadius: 5).fill(Color.black.opacity(0.6)))
                .overlay(RoundedRectangle(cornerRadius: 5).stroke(color.opacity(0.7), lineWidth: 1))
        }
        .accessibilityLabel(name)
    }
}

/// Evaluation of the test: per kind found, false and missed, plus the list of entries.
struct TestReportView: View {
    @EnvironmentObject var state: AppState
    @Environment(\.dismiss) private var dismiss
    @State private var confirmReset = false

    var body: some View {
        NavigationView {
            List {
                Section {
                    let stats = TestKinds.stats(state.testLog)
                    if stats.isEmpty {
                        Text("Noch keine Einträge. Lass einen Film laufen und bewerte jeden Alarm mit ✓ oder ✗. Was die App übersieht, trägst du über „VERPASST …“ ein.")
                            .foregroundColor(.secondary)
                    }
                    ForEach(stats) { s in row(s) }
                } header: {
                    Text(header)
                } footer: {
                    Text("Erkannt = richtige Alarme geteilt durch (richtige + verpasste). Fehlalarme = falsche geteilt durch alle bewerteten Alarme. Nicht bewertete Alarme zählen nicht mit. Ab etwa 10 Fällen pro Art sind die Zahlen aussagekräftig.")
                }
                Section("Einträge") {
                    ForEach(state.testLog.reversed()) { e in
                        HStack {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(e.text).font(.system(.footnote, design: .monospaced))
                                Text("\(Fmt.short.string(from: e.time)) · \(TestKinds.name(e.kind))")
                                    .font(.caption2).foregroundColor(.secondary)
                            }
                            Spacer()
                            Text(verdictText(e)).font(.caption.bold()).foregroundColor(verdictColor(e))
                        }
                    }
                }
            }
            .navigationTitle("Testauswertung")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Neuer Test") { confirmReset = true }.disabled(state.testLog.isEmpty)
                }
                ToolbarItem(placement: .primaryAction) {
                    Menu {
                        Button("Ergebnis kopieren") { UIPasteboard.general.string = report }
                        Button("Fertig") { dismiss() }
                    } label: { Text("Fertig") } primaryAction: { dismiss() }
                }
            }
            .confirmationDialog("Alle Einträge löschen und neu anfangen?", isPresented: $confirmReset,
                                titleVisibility: .visible) {
                Button("Löschen und neu anfangen", role: .destructive) { state.resetTest() }
            }
        }
    }

    private var report: String {
        TestKinds.report(state.testLog, since: state.testSince, boxes: state.testBoxes)
    }

    private var header: String {
        let min = state.testSince.map { Int(Date().timeIntervalSince($0) / 60) } ?? 0
        return "Seit \(min) min · \(state.testBoxes) Rahmen gezeigt (diese App-Sitzung)"
    }

    @ViewBuilder private func row(_ s: TestStat) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(TestKinds.name(s.kind)).font(.subheadline.bold())
            if TestKinds.alarms[s.kind] == nil {
                Text(s.kind == "BOX" && state.testBoxes > 0
                     ? "\(s.raised + s.missed)× bei \(state.testBoxes) gezeigten Rahmen"
                     : "\(s.raised + s.missed)×")
                    .font(.footnote).foregroundColor(.secondary)
            } else {
                Text("\(s.raised) Alarme · \(s.right) richtig · \(s.wrong) falsch · \(s.missed) verpasst"
                     + (s.open > 0 ? " · \(s.open) offen" : ""))
                    .font(.footnote).foregroundColor(.secondary)
                HStack(spacing: 14) {
                    if let h = s.hitRate { meter("Erkannt", h, good: h >= 0.8) }
                    if let f = s.falseRate { meter("Fehlalarme", f, good: f <= 0.2) }
                }
            }
        }
        .padding(.vertical, 2)
    }

    private func meter(_ name: String, _ v: Double, good: Bool) -> some View {
        HStack(spacing: 4) {
            Image(systemName: good ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                .foregroundColor(good ? .green : .orange)
            Text("\(name) \(Int((v * 100).rounded())) %").font(.footnote.monospacedDigit())
        }
    }

    private func verdictText(_ e: TestEntry) -> String {
        switch e.verdict {
        case .right: return "RICHTIG"
        case .wrong: return e.kind == "BOX" ? "FALSCH" : "FEHLALARM"
        case .missed: return "VERPASST"
        case nil: return "OFFEN"
        }
    }

    private func verdictColor(_ e: TestEntry) -> Color {
        switch e.verdict {
        case .right: return .green
        case .wrong, .missed: return .orange
        case nil: return .secondary
        }
    }
}
