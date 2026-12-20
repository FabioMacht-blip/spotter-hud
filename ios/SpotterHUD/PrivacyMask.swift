import CoreImage

/// Area that gets pixellated (normalized, top-left origin); heads and faces are round, plates are not.
struct PrivacyMask {
    var rect: CGRect
    var round = true

    /// White disc with radius 100 around the origin (scaled to the mask size).
    private static let disc: CIImage = CIFilter(name: "CIRadialGradient", parameters: [
        "inputCenter": CIVector(x: 0, y: 0), "inputRadius0": 96.0, "inputRadius1": 100.0,
        "inputColor0": CIColor(red: 1, green: 1, blue: 1, alpha: 1),
        "inputColor1": CIColor(red: 0, green: 0, blue: 0, alpha: 0),
    ])?.outputImage ?? CIImage(color: CIColor(red: 1, green: 1, blue: 1, alpha: 1))

    static func apply(_ masks: [PrivacyMask], to base: CIImage, size: CGSize) -> CIImage {
        var image = base
        let endless = base.clampedToExtent()
        for m in masks {
            let full = CGRect(x: m.rect.minX * size.width, y: (1 - m.rect.maxY) * size.height,
                              width: m.rect.width * size.width, height: m.rect.height * size.height)
            let r = full.intersection(base.extent)
            if r.isNull || r.isEmpty { continue }
            // About seven blocks across the mask, whatever its size: big faces get big blocks.
            let blocks = endless.applyingFilter("CIPixellate", parameters: [
                kCIInputScaleKey: max(8.0, Double(full.width) / 7),
                kCIInputCenterKey: CIVector(x: full.midX, y: full.midY),
            ]).cropped(to: r)
            guard m.round else {
                image = blocks.composited(over: image)
                continue
            }
            let oval = disc
                .transformed(by: CGAffineTransform(translationX: full.midX, y: full.midY)
                    .scaledBy(x: full.width / 200, y: full.height / 200))
                .cropped(to: r)
            image = blocks.applyingFilter("CIBlendWithAlphaMask", parameters: [
                kCIInputBackgroundImageKey: image, kCIInputMaskImageKey: oval,
            ]).cropped(to: base.extent)
        }
        return image
    }
}
