#!/usr/bin/env bash
# Taps through the app in the iPhone simulator on any Mac with Xcode (made-up scene, no camera, no models).
# The pictures and, after a crash, the crash reports end up in ios/out, also when a test fails.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
cd "$HERE/../../ios"
FILTER="^(    |Compile|Swift|Process|Copy|Link|Create|Write|Touch|Register|Validate|Explicit|ScanDep|Precompile)"

rules() {       # pan measurement, privacy masks, night picture and shape rules
  local d; d=$(mktemp -d)
  swiftc -O SpotterHUD/{CameraMotion,SceneCut,PrivacyMask,NightVision,Plausibility,HeadRules,SmallFrame}.swift Checks/main.swift -o "$d/check"
  "$d/check"
}

project() {
  mkdir -p Models/detector.mlmodelc Models/detector_fast.mlmodelc Models/Extra
  local x; x=$(bash "$HERE/xcodegen.sh"); "$x" generate
}

# Build first, then start the simulator and wait until it is really ready: on a slow Mac the tests get killed otherwise.
app() {
  xcodebuild build-for-testing -project SpotterHUD.xcodeproj -scheme SpotterHUD -configuration Debug \
    -destination "id=$ID" -derivedDataPath build CODE_SIGNING_ALLOWED=NO | grep --line-buffered -vE "$FILTER"
  xcrun simctl bootstatus "$ID" -b | tail -3
}

tap() {
  local try
  for try in 1 2 3; do
    rm -rf result.xcresult
    if xcodebuild test-without-building -project SpotterHUD.xcodeproj -scheme SpotterHUD -configuration Debug \
      -destination "id=$ID" -derivedDataPath build -resultBundlePath result.xcresult 2>&1 | tee test.log | grep --line-buffered -vE "$FILTER"; then return 0; fi
    # Only a runner that never got to the first test is tried again; a failed test stays failed.
    if grep -q "Test Case.*started" test.log || ! grep -qE "never finished bootstrapping|before starting test execution" test.log; then return 1; fi
    echo "the test runner did not start, try $try"
    sleep 20
  done
  return 1
}

collect() {
  local good=$?
  set +e
  echo "== pictures and crash reports $(date +%H:%M:%S)"
  rm -rf out; mkdir -p out
  cp ~/Library/Logs/DiagnosticReports/SpotterHUD* out/ 2>/dev/null || echo "no crash report"
  if [ -d result.xcresult ] && xcrun xcresulttool export attachments --path result.xcresult --output-path shots; then
    python3 - <<'PY'
import json, re, shutil
for t in json.load(open("shots/manifest.json")):
    for a in t["attachments"]:
        name = re.sub(r"(_\d+)?_[0-9A-F-]{36}(?=\.)", "", a.get("suggestedHumanReadableName") or a["exportedFileName"])
        shutil.copy("shots/" + a["exportedFileName"], "out/" + name)
PY
    ls -la out
  fi
  grep -E "Test Case.*(passed|failed)|error:|\*\* TEST" test.log 2>/dev/null | sort -u
  for f in out/SpotterHUD*; do [ -f "$f" ] && echo "== $f" && head -c 12000 "$f"; done
  exit $good
}

ID=$(xcrun simctl list devices available -j | python3 -c "import json,sys; d=json.load(sys.stdin)['devices']; print([x['udid'] for k in sorted(d) if 'iOS' in k for x in d[k] if 'Pro' in x['name'] and 'iPhone' in x['name']][-1])")
trap collect EXIT
for part in rules project app tap; do echo "== $part $(date +%H:%M:%S)"; "$part"; done
