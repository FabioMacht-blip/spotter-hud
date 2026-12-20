import Foundation

/// Test mode: every alarm is marked as right or wrong, missed events and errors are added by hand.
/// The result says how reliable each kind of alarm is. Kept only on the phone.
struct TestEntry: Identifiable, Equatable, Codable {
    enum Verdict: String, Codable { case right, wrong, missed }

    var id = UUID()
    let kind: String
    let text: String
    let time: Date
    var verdict: Verdict?
}

/// One row of the evaluation.
struct TestStat: Identifiable, Equatable {
    var id: String { kind }
    let kind: String
    var raised = 0
    var right = 0
    var wrong = 0
    var missed = 0

    var open: Int { raised - right - wrong }
    /// Share of real events that were found (nil while nothing was marked).
    var hitRate: Double? { right + missed > 0 ? Double(right) / Double(right + missed) : nil }
    /// Share of marked alarms that were false.
    var falseRate: Double? { right + wrong > 0 ? Double(wrong) / Double(right + wrong) : nil }
}

enum TestKinds {
    /// Alarm keys (before the first ":") → name in the test panel. Server and guard messages are left out.
    static let alarms: [String: String] = [
        "WEAPON": "WAFFE", "FALL": "STURZ", "ZONE": "ZONE / LINIE", "LOITER": "HERUMLUNGERN",
        "UNATTENDED": "TASCHE ALLEIN", "TAMPER": "KAMERA", "CROSS": "QUERUNG", "EMERG": "BLAULICHT / SIRENE",
        "UFO": "FLUGOBJEKT",
    ]
    /// What can be added by hand as "missed" (alarm kinds and picture errors).
    static let missable: [(key: String, name: String)] = [
        ("WEAPON", "WAFFE"), ("FALL", "STURZ"), ("ZONE", "ZONE / LINIE"), ("LOITER", "HERUMLUNGERN"),
        ("UNATTENDED", "TASCHE ALLEIN"), ("CROSS", "QUERUNG"), ("EMERG", "BLAULICHT / SIRENE"),
        ("NOBOX", "OBJEKT OHNE RAHMEN"), ("PLATE", "KENNZEICHEN OFFEN"), ("FACE", "GESICHT OFFEN"),
    ]
    static let errors: [String: String] = [
        "BOX": "FALSCHER RAHMEN", "NOBOX": "OBJEKT OHNE RAHMEN", "PLATE": "KENNZEICHEN OFFEN",
        "FACE": "GESICHT OFFEN",
    ]

    static func name(_ kind: String) -> String { alarms[kind] ?? errors[kind] ?? kind }

    static func kind(ofAlarmKey key: String) -> String? {
        let k = key.components(separatedBy: ":")[0]
        return alarms[k] != nil ? k : nil
    }

    static func stats(_ log: [TestEntry]) -> [TestStat] {
        var by: [String: TestStat] = [:]
        for e in log {
            var s = by[e.kind] ?? TestStat(kind: e.kind)
            switch e.verdict {
            case .missed: s.missed += 1
            case .right: s.raised += 1; s.right += 1
            case .wrong: s.raised += 1; s.wrong += 1
            case nil: s.raised += 1
            }
            by[e.kind] = s
        }
        let order = missable.map { $0.key } + ["BOX", "TAMPER", "UFO"]
        return by.values.sorted { (order.firstIndex(of: $0.kind) ?? 99) < (order.firstIndex(of: $1.kind) ?? 99) }
    }

    /// Readable summary, also for copying.
    static func report(_ log: [TestEntry], since: Date?, boxes: Int) -> String {
        var lines: [String] = []
        if let s = since {
            lines.append("Test seit \(Int(Date().timeIntervalSince(s) / 60)) min, \(boxes) Rahmen gezeigt")
        }
        for s in stats(log) {
            var parts = ["\(name(s.kind)):"]
            if alarms[s.kind] == nil {
                parts.append("\(s.raised + s.missed)×")
            } else {
                parts.append("\(s.raised) Alarme, \(s.right) richtig, \(s.wrong) falsch, \(s.missed) verpasst")
                if let h = s.hitRate { parts.append("· erkannt \(Int((h * 100).rounded())) %") }
                if let f = s.falseRate { parts.append("· Fehlalarme \(Int((f * 100).rounded())) %") }
            }
            lines.append(parts.joined(separator: " "))
        }
        return lines.joined(separator: "\n")
    }
}
