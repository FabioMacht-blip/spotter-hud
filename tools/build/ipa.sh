#!/usr/bin/env bash
# Builds ios/SpotterHUD.ipa without a signature on any Mac with Xcode. $1: folder with the converted models (models.sh).
# $2: only one of the parts (models, project, app, pack), so that GitHub shows which one takes how long; without it all of them.
set -euo pipefail
P=$(cd "${1:-packages}" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)
cd "$HERE/../../ios"

# Without one of them the app would be blind for something, so a missing model stops the build.
models() {
  mkdir -p Models/Extra
  for x in detector detector_fast; do xcrun coremlcompiler compile "$P/$x.mlpackage" Models/; test -f Models/$x.mlmodelc/coremldata.bin; done
  for x in handheld plates weapons $(test -d "$P/faces.mlpackage" && echo faces); do xcrun coremlcompiler compile "$P/$x.mlpackage" Models/Extra/; test -f Models/Extra/$x.mlmodelc/coremldata.bin; done
  du -sh Models/*.mlmodelc Models/Extra/*.mlmodelc
}

project() { local x; x=$(bash "$HERE/xcodegen.sh"); "$x" generate; }

# A line that the compiler cannot make out within two minutes is an error with its place, not an endless wait.
app() {
  xcodebuild -version
  xcodebuild -project SpotterHUD.xcodeproj -scheme SpotterHUD -configuration Release \
    -sdk iphoneos -destination 'generic/platform=iOS' -derivedDataPath build -showBuildTimingSummary \
    OTHER_SWIFT_FLAGS='$(inherited) -Xfrontend -solver-expression-time-threshold=120 -Xfrontend -warn-long-expression-type-checking=3000' \
    CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO CODE_SIGN_IDENTITY="" build
}

pack() {
  rm -rf Payload SpotterHUD.ipa; mkdir Payload
  cp -R build/Build/Products/Release-iphoneos/SpotterHUD.app Payload/
  # The app tells the control room which version it is, so that the hit rate can be compared from one to the next.
  plutil -replace SpotterBuild -string "$(git rev-parse --short=7 HEAD 2>/dev/null || echo own)" Payload/SpotterHUD.app/Info.plist
  local n; n=$(find Payload -name "*.mlmodelc" -type d | wc -l); [ "$n" -ge 5 ] || { echo "only $n models in the app"; exit 1; }
  echo "needs at least iOS $(plutil -extract MinimumOSVersion raw Payload/SpotterHUD.app/Info.plist), $((n)) models inside"
  zip -qry SpotterHUD.ipa Payload; ls -la SpotterHUD.ipa
}

for part in ${2:-models project app pack}; do echo "== $part $(date +%H:%M:%S)"; "$part"; done
