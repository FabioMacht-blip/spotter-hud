#!/usr/bin/env bash
# Checks the whole app for mistakes without a Mac: the real compiler on Linux, with only the outside of Apple's parts (apple/*.swift).
# It finds wrong names, types, forgotten cases and lines the compiler takes very long for. It cannot find a wrong use of something of
# Apple's that apple/*.swift describes wrongly; so if a Mac disagrees, the Mac is right and apple/*.swift needs a correction.
set -euo pipefail
cd "$(dirname "$0")/../.."
D=$(mktemp -d)
for f in ios/SpotterHUD/*.swift ios/SpotterHUD/Views/*.swift tools/build/apple/*.swift; do
  # The first line stays the first line, so that the places of mistakes are right.
  sed -E 's/^import (AVFoundation|Combine|CoreGraphics|CoreImage|CoreLocation|CoreML|CoreMotion|SoundAnalysis|SwiftUI|UIKit|Vision|Accelerate)$/import Foundation; import FoundationNetworking; import Dispatch/' "$f" > "$D/$(basename "$f")"
  grep -q "^import Foundation" "$D/$(basename "$f")" || sed -i '1s/^/import Foundation; import FoundationNetworking; /' "$D/$(basename "$f")"
  grep -q "FoundationNetworking" "$D/$(basename "$f")" || sed -i 's/^import Foundation$/import Foundation; import FoundationNetworking/' "$D/$(basename "$f")"
done
# Two things that Foundation on Linux does not have in the same way.
sed -i "s/cfg.waitsForConnectivity = false/_ = cfg/" "$D/ServerLink.swift"
bad=0
for kind in "" "-D DEBUG"; do
  echo "== check ${kind:-Release}"
  # As one module, or it would stop after the first group of files with a mistake.
  swiftc -typecheck -wmo -parse-as-library -swift-version 5 $kind -Xfrontend -solver-expression-time-threshold=60 -Xfrontend -warn-long-expression-type-checking=1500 "$D"/*.swift 2>&1 \
    | sed "s|$D/||" | tee "$D/log" | grep -E "error:|expression took" | sort -u | head -${MAX:-60} || true
  bad=$((bad + $(grep -c "error:" "$D/log" || true)))
done
[ "$bad" = 0 ] && echo "no mistakes in $(cat ios/SpotterHUD/*.swift ios/SpotterHUD/Views/*.swift | wc -l) lines" || { echo "$bad mistakes"; exit 1; }
