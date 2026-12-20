import SwiftUI

enum HUD {
    static let red = Color(red: 0.95, green: 0.24, blue: 0.22)
    static let green = Color(red: 0.48, green: 0.95, blue: 0.58)
    static let amber = Color(red: 1.0, green: 0.70, blue: 0.22)
    static let white = Color.white.opacity(0.94)
    static let dim = Color.white.opacity(0.55)
    static let panel = Color.black.opacity(0.62)

    /// Calm look of professional camera systems (filled tags, plain frames); off = the classic HUD.
    static var pro = true
    static let vehicle = Color(red: 0.22, green: 0.53, blue: 0.90)
    static let person = Color(red: 0.79, green: 0.52, blue: 0.0)
    static let object = Color(red: 0.10, green: 0.62, blue: 0.44)

    static func mono(_ size: CGFloat, _ weight: Font.Weight = .regular) -> Font {
        pro ? Font.system(size: size + 0.5, weight: weight).monospacedDigit()
            : Font.system(size: size, weight: weight, design: .monospaced)
    }
}

/// Maps normalized image coordinates to view coordinates for an aspect-fill image.
struct FillMapper {
    let view: CGSize
    let image: CGSize

    var scale: CGFloat { max(view.width / image.width, view.height / image.height) }
    var offset: CGPoint {
        CGPoint(x: (view.width - image.width * scale) / 2, y: (view.height - image.height * scale) / 2)
    }

    func point(_ n: CGPoint) -> CGPoint {
        CGPoint(x: offset.x + n.x * image.width * scale, y: offset.y + n.y * image.height * scale)
    }

    /// View point → normalized image point (inverse of `point`).
    func normalized(_ v: CGPoint) -> CGPoint {
        CGPoint(x: min(1, max(0, (v.x - offset.x) / (image.width * scale))),
                y: min(1, max(0, (v.y - offset.y) / (image.height * scale))))
    }

    func rect(_ n: CGRect) -> CGRect {
        CGRect(x: offset.x + n.minX * image.width * scale,
               y: offset.y + n.minY * image.height * scale,
               width: n.width * image.width * scale,
               height: n.height * image.height * scale)
    }
}

/// Corner brackets around a box.
struct Brackets: Shape {
    var length: CGFloat = 14

    func path(in r: CGRect) -> Path {
        let l = min(length, r.width / 3, r.height / 3)
        var p = Path()
        p.move(to: CGPoint(x: r.minX, y: r.minY + l)); p.addLine(to: CGPoint(x: r.minX, y: r.minY))
        p.addLine(to: CGPoint(x: r.minX + l, y: r.minY))
        p.move(to: CGPoint(x: r.maxX - l, y: r.minY)); p.addLine(to: CGPoint(x: r.maxX, y: r.minY))
        p.addLine(to: CGPoint(x: r.maxX, y: r.minY + l))
        p.move(to: CGPoint(x: r.maxX, y: r.maxY - l)); p.addLine(to: CGPoint(x: r.maxX, y: r.maxY))
        p.addLine(to: CGPoint(x: r.maxX - l, y: r.maxY))
        p.move(to: CGPoint(x: r.minX + l, y: r.maxY)); p.addLine(to: CGPoint(x: r.minX, y: r.maxY))
        p.addLine(to: CGPoint(x: r.minX, y: r.maxY - l))
        return p
    }
}

/// Small "+" crosshair.
struct Crosshair: Shape {
    func path(in r: CGRect) -> Path {
        var p = Path()
        p.move(to: CGPoint(x: r.midX, y: r.minY)); p.addLine(to: CGPoint(x: r.midX, y: r.maxY))
        p.move(to: CGPoint(x: r.minX, y: r.midY)); p.addLine(to: CGPoint(x: r.maxX, y: r.midY))
        return p
    }
}

/// Key/value row for HUD panels.
struct KV: View {
    let key: String
    let value: String
    var keyWidth: CGFloat = 46
    var color: Color = HUD.white

    var body: some View {
        HStack(spacing: 4) {
            Text(key).foregroundColor(HUD.dim).frame(width: keyWidth, alignment: .leading)
            Text(value).foregroundColor(color).lineLimit(1)
        }
        .font(HUD.mono(9))
    }
}

/// Text that blinks (for "pending" states).
struct Blink: View {
    let text: String
    var color: Color = HUD.amber

    var body: some View {
        TimelineView(.periodic(from: .now, by: 0.5)) { ctx in
            let on = Int(ctx.date.timeIntervalSince1970 * 2) % 2 == 0
            Text(text).foregroundColor(color.opacity(on ? 1 : 0.35))
        }
    }
}
