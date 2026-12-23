#!/usr/bin/env bash
# Builds ios/SpotterHUD.ipa without a signature on any Mac with Xcode. $1: folder with the converted models (models.sh).
set -euo pipefail
P=$(cd "${1:-packages}" && pwd)
cd "$(dirname "$0")/../../ios"
xcodebuild -version
# Without one of them the app would be blind for something, so a missing model stops the build.
mkdir -p Models/Extra
for x in detector detector_fast; do xcrun coremlcompiler compile "$P/$x.mlpackage" Models/; test -f Models/$x.mlmodelc/coremldata.bin; done
for x in handheld plates weapons $(test -d "$P/faces.mlpackage" && echo faces); do xcrun coremlcompiler compile "$P/$x.mlpackage" Models/Extra/; test -f Models/Extra/$x.mlmodelc/coremldata.bin; done
du -sh Models/*.mlmodelc Models/Extra/*.mlmodelc
command -v xcodegen >/dev/null || HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_CLEANUP=1 brew install xcodegen
xcodegen generate
xcodebuild -project SpotterHUD.xcodeproj -scheme SpotterHUD -configuration Release \
  -sdk iphoneos -destination 'generic/platform=iOS' -derivedDataPath build \
  CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO CODE_SIGN_IDENTITY="" build
rm -rf Payload SpotterHUD.ipa; mkdir Payload
cp -R build/Build/Products/Release-iphoneos/SpotterHUD.app Payload/
n=$(find Payload -name "*.mlmodelc" -type d | wc -l); [ "$n" -ge 5 ] || { echo "only $n models in the app"; exit 1; }
echo "needs at least iOS $(plutil -extract MinimumOSVersion raw Payload/SpotterHUD.app/Info.plist), $((n)) models inside"
zip -qry SpotterHUD.ipa Payload; ls -la SpotterHUD.ipa
