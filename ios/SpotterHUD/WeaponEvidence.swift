import CoreGraphics
import Foundation

/// Result of one close look at one person by one model (also when nothing was found: that counts as well).
struct HandLook {
    let person: Int
    let model: String
    let dets: [Detection]
    /// Part of the picture that was searched (only for looks at the scene, person = `scene`).
    var area = CGRect(x: 0, y: 0, width: 1, height: 1)
    static let scene = -1
}

/// Firearm without a person: on a bed, on a table, or held into the picture from outside.
struct LooseWeapon {
    let id: Int
    var rect: CGRect
    var evidence = WeaponEvidence()

    /// Same thing as in the look before? The box changes its shape a lot when the phone moves.
    func matches(_ r: CGRect) -> Bool {
        let d = hypot(r.midX - rect.midX, r.midY - rect.midY)
        return d < max(rect.width, rect.height, r.width, r.height) * 0.6
    }
}

/// Collects evidence for a weapon over several independent looks at the same person.
/// Every look adds how much more often such a result occurs with a weapon than without one (log-likelihood
/// ratio, Wald's sequential test). One lucky or unlucky picture decides nothing.
/// The weights are measured with tools/weapons on free pictures.
struct WeaponEvidence {
    /// All firearms share one account: "rifle" in one look and "gun" in the next belong together.
    enum Group: String, CaseIterable { case firearm = "FIREARM", blade = "KNIFE", tool = "STRIKING TOOL" }

    static func group(_ label: String) -> Group? {
        let l = label.lowercased()
        if ["firearm", "gun", "rifle", "pistol", "revolver"].contains(where: { l.contains($0) }) { return .firearm }
        if ["knife", "machete", "sword", "dagger", "scissors"].contains(where: { l.contains($0) }) { return .blade }
        if ["striking tool", "axe", "baseball bat", "crowbar", "hammer"].contains(where: { l.contains($0) }) { return .tool }
        return nil
    }

    static let alarm = 4.5          // about 1 : 90 against a false alarm from the looks alone
    static let strictAlarm = 5.4
    static let keep = 1.5           // shown until the evidence has dropped to this
    static let cap = 6.0            // so that it fades within a few looks when the weapon is gone
    static let halfLife = 4.0       // seconds

    /// Evidence of one look for a confidence (0 = nothing found): logarithm of "how often with" ÷ "how often without".
    /// Measured on 53 + 368 pictures, checked on 198 + 620 others; the pictures without a weapon show people with
    /// tripods, guitars, umbrellas and other look-alikes. For knives there were few pictures: careful guesses.
    /// Two finders in turn, within 8 seconds, on 198 + 620 pictures not used for the weights: 83 % of the armed people, wrong alarms at
    /// 1.1 % of the others; on shaky copies of the pictures 75 % and 1.2 %. With the own finder from before the training of
    /// 23 December 2026 it was 89 % and 1.3 %, on shaky ones 54 % and 1.2 %.
    static func weight(_ g: Group, model: String, conf: Double) -> Double {
        // The normal detector knows no firearms and takes rifles for bats: it may support an alarm, never raise one.
        if model == "c" { return g == .firearm ? 0 : conf >= 0.5 ? 1 : conf >= 0.3 ? 0.4 : -0.2 }
        let steps: [Double]
        switch (g, model) {
        // The own finder, measured on sharp pictures and on shaky copies of them (tools/weapons/rough.py), the mean of both.
        case (.firearm, "w"): steps = [-2.1, 0.2, 1.1, 2.2, 4.3, 5.2]
        case (.blade, "w"): steps = [-0.2, 0.2, 1.3, 1.8, 2.8, 3.5]
        // Since that training it sees only every third bat: an empty look says little.
        case (.tool, "w"): steps = [-0.8, 0.5, 1.5, 2.5, 3.5, 3.5]
        case (.firearm, _): steps = [-1.6, 0.0, 2.2, 2.8, 4.2, 4.2]
        case (.blade, _): steps = [-0.6, 0.3, 1.0, 2.0, 3.0, 3.0]
        case (.tool, _): steps = [-1.7, 0.0, 0.9, 1.0, 3.6, 3.6]
        }
        // Looks shortly after each other see nearly the same picture, so each counts only partly.
        return 0.6 * steps[[0.05, 0.15, 0.3, 0.5, 0.7].filter { conf >= $0 }.count]
    }

    struct Account: Equatable {
        var score = 0.0
        var hits = 0
        var time = 0.0
        var active = false
        var conf: Float = 0
        var rect: CGRect = .zero
        var names: [String: Double] = [:]
        /// Which finders have seen it.
        var finders: Set<String> = []
    }
    private(set) var accounts: [Group: Account] = [:]

    /// `best`: strongest find per group in this look (nothing = looked and found nothing).
    mutating func look(model: String, best: [Group: (label: String, conf: Float, rect: CGRect)], time: Double,
                       need: Double = WeaponEvidence.alarm, finders: Int = 1) {
        for g in Group.allCases {
            var a = accounts[g] ?? Account(time: time)
            a.score *= pow(0.5, max(0, time - a.time) / Self.halfLife)
            a.time = time
            let w = Self.weight(g, model: model, conf: Double(best[g]?.conf ?? 0))
            a.score = min(Self.cap, max(0, a.score + w))
            if let b = best[g], w > 0 {
                a.hits += 1
                a.finders.insert(model)
                a.conf = a.conf == 0 ? b.conf : a.conf * 0.6 + b.conf * 0.4
                a.rect = b.rect
                a.names[HeldItem.canonical(b.label), default: 0] += w
            }
            if a.score == 0 { a = Account(time: time) }
            if a.score >= need && a.hits >= 2 && a.finders.count >= finders { a.active = true }
            if a.score < Self.keep { a.active = false }
            accounts[g] = a
        }
    }

    var pending: Bool { accounts.values.contains { !$0.active && $0.score >= 0.8 } }

    /// What to show; a firearm hides "axe", "bat" and the like at the same person: they are the usual mix-ups.
    var items: [HeldItem] {
        var out: [HeldItem] = []
        for g in Group.allCases {
            guard let a = accounts[g], a.active else { continue }
            if g != .firearm, let f = accounts[.firearm], f.score >= Self.keep { continue }
            out.append(HeldItem(label: name(g, a), threat: g == .tool ? 2 : 3, conf: a.conf, rect: a.rect))
        }
        return out
    }

    private func name(_ g: Group, _ a: Account) -> String {
        // "Gun" says no more than the group; a kind is only named when most of the evidence is for it.
        let total = a.names.values.reduce(0, +)
        if let top = a.names.max(by: { $0.value < $1.value }), top.key != "gun", top.value > total * 0.6 { return top.key.uppercased() }
        return g.rawValue
    }
}
