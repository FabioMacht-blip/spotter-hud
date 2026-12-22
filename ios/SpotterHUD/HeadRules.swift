import CoreGraphics
import Foundation

/// Decides which face and head masks are believable, and whether a "person" is only a hand.
/// Pure geometry, checked in Checks/main.swift; the limits are measured with tools/vision.
enum HeadRules {
    /// A face this large (share of the picture) belongs to somebody close, whom the detector sees as a person too.
    static let largeFace: CGFloat = 0.012

    /// Apple's face detector now and then reports faces in clouds or blankets. A face needs a person: a large one
    /// inside the box, a small one at least nearby (in a crowd not everybody has a box). Otherwise a second look decides.
    static func supported(face f: CGRect, people: [CGRect]) -> Bool {
        let c = CGPoint(x: f.midX, y: f.midY)
        if f.width * f.height < largeFace {
            return people.contains { p in p.insetBy(dx: -p.width, dy: -p.height * 0.5).contains(c) && p.height >= f.height }
        }
        return people.contains { p in
            p.insetBy(dx: -p.width * 0.1, dy: -p.height * 0.1).contains(c) && p.width >= f.width * 0.8 && p.height >= f.height * 0.8
        }
    }

    /// Where to look for faces a second time, larger: the area with all people; when that is nearly the whole
    /// picture, its upper and lower part in turn.
    static func faceArea(people: [CGRect], turn: Int) -> CGRect? {
        let all = people.reduce(CGRect.null) { $0.union($1) }
        guard !all.isNull else { return nil }
        var a = all.insetBy(dx: -0.03, dy: -0.03).intersection(CGRect(x: 0, y: 0, width: 1, height: 1))
        guard !a.isNull, a.width > 0.02, a.height > 0.02 else { return nil }
        if a.height > 0.6 {
            let part = a.height * 0.6
            a = CGRect(x: a.minX, y: turn % 2 == 0 ? a.minY : a.maxY - part, width: a.width, height: part)
        }
        return a
    }

    /// Share of a person's box height taken by the head: about a fifth of a whole body, half of head and shoulders.
    /// In between it grows evenly, so somebody standing with legs apart does not get a head like a close-up.
    static func headShare(widthToHeight a: CGFloat) -> CGFloat {
        // Wider than high: hardly more than the head itself is visible.
        if a > 0.9 { return 0.48 + (0.85 - 0.48) * min(1, (a - 0.9) / 0.3) }
        return 0.21 + (0.48 - 0.21) * max(0, (a - 0.5) / 0.4)
    }

    /// Which people (index) have a found face of their own? `faces` are the masks around the faces, in pixels.
    /// Every face counts for one person only: the neighbour's face inside somebody's box must not leave
    /// that person's own head open.
    static func ownFace(faces: [CGRect], people: [CGRect]) -> Set<Int> {
        var pairs: [(cost: CGFloat, face: Int, person: Int)] = []
        for (i, p) in people.enumerated() {
            let head = p.height * headShare(widthToHeight: p.width / max(p.height, 1))
            let top = CGRect(x: p.minX, y: p.minY - p.height * 0.05, width: p.width, height: p.height * 0.6)
            for (k, f) in faces.enumerated() {
                let c = CGPoint(x: f.midX, y: f.midY)
                // Somebody far behind has a much smaller face, somebody in front a much bigger one.
                guard top.contains(c), f.height > head * 0.4, f.height < head * 3 else { continue }
                pairs.append((hypot(c.x - p.midX, c.y - (p.minY + head * 0.5)) / max(head, 1), k, i))
            }
        }
        var usedFaces = Set<Int>(), out = Set<Int>()
        for x in pairs.sorted(by: { $0.cost < $1.cost }) where !usedFaces.contains(x.face) && !out.contains(x.person) {
            usedFaces.insert(x.face)
            out.insert(x.person)
        }
        return out
    }

    /// Largest believable head (in pixels) for a person's box: joints of two people mixed up give giant heads.
    static func maxHeadWidth(boxWidth w: CGFloat, boxHeight h: CGFloat) -> CGFloat {
        min(w * 1.05, h * headShare(widthToHeight: w / max(h, 1)) * 1.5)
    }

    /// Only a box that fills a good part of the picture can be the user's own hand.
    static func maybeHand(_ box: CGRect) -> Bool { box.width * box.height > 0.12 }

    /// `points`: joints of a hand found inside the box. A person's hand is small compared with their box,
    /// a hand in front of the camera fills it.
    static func isHand(box: CGRect, points: [CGPoint], faces: [CGRect]) -> Bool {
        guard maybeHand(box), points.count >= 12 else { return false }
        if faces.contains(where: { box.contains(CGPoint(x: $0.midX, y: $0.midY)) }) { return false }
        let xs = points.map { $0.x }, ys = points.map { $0.y }
        let w = xs.max()! - xs.min()!, h = ys.max()! - ys.min()!
        return w > box.width * 0.45 || h > box.height * 0.45
    }
}
