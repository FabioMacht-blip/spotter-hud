import SwiftUI

/// Aircraft and satellite markers in the camera image (point the phone at the sky).
struct SkyOverlay: View {
    @ObservedObject var sky: SkyTracker
    let size: CGSize

    var body: some View {
        let mapper = FillMapper(view: size, image: sky.imageSize)
        ZStack(alignment: .topLeading) {
            ForEach(sky.markers) { m in
                let p = mapper.point(m.point)
                SkyMarkerView(marker: m)
                    .position(x: min(max(p.x + 70, 80), size.width - 80), y: min(max(p.y + 28, 40), size.height - 40))
                symbol(m)
                    .position(p)
            }
        }
        .frame(width: size.width, height: size.height)
        .allowsHitTesting(false)
    }

    @ViewBuilder private func symbol(_ m: SkyMarker) -> some View {
        switch m.kind {
        case .aircraft:
            Rectangle().stroke(HUD.amber, lineWidth: 1.5).frame(width: 16, height: 16).rotationEffect(.degrees(45))
        case .iss:
            Circle().stroke(HUD.red, lineWidth: 2).frame(width: 22, height: 22)
                .overlay(Crosshair().stroke(HUD.red, lineWidth: 1).frame(width: 30, height: 30))
        case .satellite:
            Circle().stroke(HUD.green, lineWidth: 1.2).frame(width: 10, height: 10)
        }
    }
}

struct SkyMarkerView: View {
    let marker: SkyMarker

    private var color: Color {
        switch marker.kind {
        case .aircraft: return HUD.amber
        case .iss: return HUD.red
        case .satellite: return HUD.green
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(marker.title).font(HUD.mono(9, .bold)).foregroundColor(color)
            ForEach(marker.lines, id: \.self) { l in
                Text(l).font(HUD.mono(7)).foregroundColor(HUD.white)
            }
        }
        .lineLimit(1)
        .padding(4)
        .frame(width: 140, alignment: .leading)
        .background(HUD.panel)
        .overlay(Rectangle().stroke(color.opacity(0.6), lineWidth: 0.5))
    }
}
