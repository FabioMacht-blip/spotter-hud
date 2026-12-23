#!/bin/bash
# Compiles the app's own tracker for Linux: build.sh <program>. Used by all tracker tests.
set -e
cd "$(dirname "$0")/../.."
b=$(mktemp -d)
# Linux has the geometry types in Foundation; of Models.swift the tracker needs only the part before FrameOutput.
sed '/^struct FrameOutput/,$d' ios/SpotterHUD/Models.swift > "$b/Models.swift"
cp ios/SpotterHUD/{ObjectTracker,SmallFrame,RangeModel,Plausibility,CameraMotion,SceneCut,SecurityEngine,WeaponEvidence}.swift tools/street/main.swift "$b/"
sed -i '/^import \(UIKit\|CoreGraphics\|Accelerate\)$/d' "$b"/*.swift
for f in "$b"/*.swift; do sed -i '1i import Foundation' "$f"; done
echo 'struct CGVector: Equatable { var dx: CGFloat; var dy: CGFloat; init(dx: CGFloat, dy: CGFloat) { self.dx = dx; self.dy = dy }; init(dx: Double, dy: Double) { self.dx = CGFloat(dx); self.dy = CGFloat(dy) }; static let zero = CGVector(dx: CGFloat(0), dy: CGFloat(0)) }' >> "$b/Models.swift"
swiftc -O -static-stdlib "$b"/*.swift -o "$1"
