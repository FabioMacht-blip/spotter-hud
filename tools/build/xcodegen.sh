#!/usr/bin/env bash
# Fetches XcodeGen (makes the Xcode project out of ios/project.yml) and prints where it is. The maker's own ready-made file for all
# kinds of Macs: Homebrew has none for Intel Macs any more and would build it from source there (probably where one of them hung for
# 45 minutes on 23 December 2026).
set -euo pipefail
V=2.49.1 SUM=85a9fc411a8d0c1679093b9cd56f6cc4d6b360758eb8a0819cc730e10730f63b
D="${TMPDIR:-/tmp}/xcodegen-$V"
if [ ! -x "$D/xcodegen/bin/xcodegen" ]; then
  rm -rf "$D"; mkdir -p "$D"
  curl -fsSL --retry 5 --retry-all-errors --max-time 120 -o "$D/x.zip" "https://github.com/yonaskolb/XcodeGen/releases/download/$V/xcodegen.zip"
  echo "$SUM  $D/x.zip" | { sha256sum -c - 2>/dev/null || shasum -a 256 -c -; } >&2
  unzip -q "$D/x.zip" -d "$D"
fi
test -x "$D/xcodegen/bin/xcodegen" && echo "$D/xcodegen/bin/xcodegen"
