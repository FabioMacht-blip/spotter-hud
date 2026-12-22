import CoreGraphics
import Foundation

/// Decides which face and head masks are believable, and whether a "person" is only a hand.
/// Pure geometry, checked in Checks/main.swift; the limits are measured with tools/vision.
enum HeadRules {
    /// A face this large (share of the picture) belongs to somebody close, whom the detector sees as a person too.
    static let largeFace: CGFloat = 0.012

    /// Apple's face detector now and then reports one huge face where there is none.
    static func supported(face f: CGRect, people: [CGRect]) -> Bool {
        if f.width * f.height < largeFace { return true }
        let c = CGPoint(x: f.midX, y: f.midY)
        return people.contains { p in
            p.insetBy(dx: -p.width * 0.1, dy: -p.height * 0.1).contains(c) && p.width >= f.width * 0.8 && p.height >= f.height * 0.8
        }
    }

    /// Share of a person's box height taken by the head: about a fifth of a whole body, half of head and shoulders.
    /// In between it grows evenly, so somebody standing with legs apart does not get a head like a close-up.
    static func headShare(widthToHeight a: CGFloat) -> CGFloat {
        0.21 + (0.48 - 0.21) * min(1, max(0, (a - 0.5) / 0.4))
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
