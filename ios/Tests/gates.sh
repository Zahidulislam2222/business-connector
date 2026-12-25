#!/usr/bin/env bash
# The checks that need a Mac with Xcode: bash ios/Tests/gates.sh build|parts|job|phone|pictures
set -euo pipefail
cd "$(dirname "$0")/.."
out="$PWD/DerivedData"
mkdir -p "$out/pictures"

phone() {  # BC_PHONE by name, with the iOS that this Xcode is made for or the nearest older one
  if [ ! -s "$out/phone" ]; then
    xcrun simctl list devices available --json | python3 -c '
import json, re, sys
found, (own, name) = json.load(sys.stdin)["devices"], sys.argv[1:]
def age(system): return [int(n) for n in re.findall(r"\d+", system.rsplit(".", 1)[-1])]
own = [int(n) for n in own.split(".")][:2]
phones = [(age(s)[:2], d) for s in found if ".iOS-" in s for d in found[s] if d["name"] == name]
if not phones:
    sys.exit(name + " is not here, only: " + ", ".join(sorted({d["name"] for s in found for d in found[s]})))
print(max(phones, key=lambda p: (p[0] <= own, p[0] if p[0] <= own else [-n for n in p[0]]))[1]["udid"])
' "$(xcrun --sdk iphonesimulator --show-sdk-version)" "${BC_PHONE:-iPhone 17}" > "$out/phone"
  fi
  cat "$out/phone"
}

busy() {  # tells a slow Mac from an app that never rests
  echo "$(date -u +%T) load: $(sysctl -n vm.loadavg)"
  ps -Aceo %cpu,comm -r | sed -n '2,6p'
}

ready() {  # a simulator that just started keeps the Mac busy for minutes, and then an app does not open in time
  local app=com.mehzsolution.businessconnector
  busy
  xcrun simctl bootstatus "$(phone)" -b > /dev/null
  # A new simulator looks through its sample photos for many minutes and takes the whole Mac. Nothing here needs that.
  for service in mediaanalysisd photoanalysisd; do
    xcrun simctl spawn "$(phone)" launchctl disable "system/com.apple.$service" || true
    xcrun simctl spawn "$(phone)" launchctl bootout "system/com.apple.$service" || true
    pkill -x "$service" || true
  done
  xcrun simctl install "$(phone)" "$out/Build/Products/Debug-iphonesimulator/BusinessConnector.app"
  # The tests record for a second. Nobody is there to answer the question of the iPhone.
  xcrun simctl privacy "$(phone)" grant microphone "$app"
  busy
  for _ in $(seq 40); do
    if [ "$(sysctl -n vm.loadavg | awk '{print int($2)}')" -lt "$(($(sysctl -n hw.ncpu) * 2))" ]; then break; fi
    sleep 15
  done
  busy
  xcrun simctl launch "$(phone)" "$app" && sleep 20 && busy && xcrun simctl terminate "$(phone)" "$app" || true
}

xcode() {  # only what matters goes to the screen; all of it is kept beside the pictures
  local name=$1 result=0; shift
  xcodebuild -project BusinessConnector.xcodeproj -scheme BusinessConnector -derivedDataPath "$out" -showBuildTimingSummary "$@" \
    > "$out/pictures/$name.log" 2>&1 || result=$?
  grep -E "error:|warning:|✘|Executed|Test run with|AUDIT|NOT TURNED|SECOND TAP|TYPING |CLOCK |LETTERS LOST|\*\* " "$out/pictures/$name.log" \
    | sort -u | head -400 || true
  return $result
}

tests() {  # the result must not be there from an earlier run
  xcode "$1" test-without-building -destination "platform=iOS Simulator,id=$(phone)" -parallel-testing-enabled NO \
    -only-testing:"$2" -resultBundlePath "$out/$1.xcresult"
}

serve() {
  local base; base="$(brew --prefix postgresql@18)/bin"
  export BC_TEST_ADMIN_URL="postgresql://postgres:throwaway@127.0.0.1:55418/postgres"
  if [ ! -d "$out/db" ]; then
    echo throwaway > "$out/word"
    LC_ALL=C "$base/initdb" -D "$out/db" -U postgres -A scram-sha-256 --pwfile="$out/word" -E UTF8 --locale=C > /dev/null
    LC_ALL=C "$base/pg_ctl" -D "$out/db" -w -l "$out/db.log" -o "-p 55418 -k /tmp" start > /dev/null
  fi
  (cd .. && nohup uv run python ios/Tests/server.py "$out/account.json" > "$out/pictures/server.log" 2>&1 &)
  for _ in $(seq 480); do  # a busy Mac needs minutes for the first start
    if curl -fs http://localhost:8400/readyz > /dev/null; then return; fi
    sleep 1
  done
  tail -30 "$out/pictures/server.log"
  return 1
}

looks() {  # the screen test cannot switch between light and dark itself, it writes its wish into a file
  local now=light wanted
  while sleep 1; do
    wanted=$(cat "$out/look" 2> /dev/null || true)
    if [ -n "$wanted" ] && [ "$wanted" != "$now" ]; then
      xcrun simctl ui "$(phone)" appearance "$wanted" && now=$wanted
    fi
  done
}

watch() {  # an app that works without rest for half a minute is stuck; what it does then is kept beside the pictures
  local hot=0 kept=0 id
  while sleep 5; do
    id=$(ps -Aceo pid,%cpu,comm | awk '$3 == "BusinessConnector" && $2 > 70 {print $1; exit}' || true)
    if [ -n "$id" ]; then hot=$((hot + 1)); else hot=0; fi
    if [ "$hot" -ge 6 ] && [ "$kept" -lt 3 ]; then
      kept=$((kept + 1)) hot=0
      echo "STUCK: the app works without rest, see stuck-$kept.txt"
      sample "$id" 3 -file "$out/pictures/stuck-$kept.txt" > /dev/null 2>&1 || true
    fi
  done
}

word() { python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$out/account.json" "$1"; }

case "${1:-}" in
  build) xcode build build-for-testing -destination "platform=iOS Simulator,id=$(phone)" ;;
  parts)
    ready
    tests parts BusinessConnectorTests
    ;;
  job)
    serve
    ready
    # xcodebuild hands TEST_RUNNER_X to the test as X.
    TEST_RUNNER_BC_EMAIL=$(word email)
    TEST_RUNNER_BC_PASSWORD=$(word password)
    TEST_RUNNER_BC_CODE_SECRET=$(word secret)
    TEST_RUNNER_BC_LOOK="$out/look"
    export TEST_RUNNER_BC_EMAIL TEST_RUNNER_BC_PASSWORD TEST_RUNNER_BC_CODE_SECRET TEST_RUNNER_BC_LOOK
    : > "$out/look"
    xcrun simctl ui "$(phone)" appearance light
    looks & helpers=$!
    watch & helpers="$helpers $!"
    trap 'kill $helpers 2> /dev/null || true' EXIT
    tests job BusinessConnectorScreenTests
    ;;
  phone)
    xcode phone build -configuration Release -destination "generic/platform=iOS" CODE_SIGNING_ALLOWED=NO
    app="$out/Build/Products/Release-iphoneos/BusinessConnector.app"
    # The simulated unlock and its ordinary keys must not be in anything that runs on a phone.
    holds() { [ -n "$(grep -rla -- "$2" "$1" || true)" ]; }
    simulated="$out/Build/Products/Debug-iphonesimulator/BusinessConnector.app"
    # Both marks must be found where they belong. Otherwise it would say nothing that they are missing elsewhere.
    holds "$simulated" "simulated-unlock" || { echo "the mark of the simulated unlock is not found where it should be"; exit 1; }
    holds "$app" "SecureEnclave" || { echo "the build for a phone does not use the Secure Enclave"; exit 1; }
    if holds "$app" "simulated-unlock"; then
      echo "the simulated unlock is in a build for a phone"
      exit 1
    fi
    test "$(/usr/libexec/PlistBuddy -c 'Print BCServer' "$app/Info.plist")" = "https://connect.mehzsolution.com"
    test "$(/usr/libexec/PlistBuddy -c 'Print BCWayBack' "$app/Info.plist")" = "https://connect.mehzsolution.com/app/back"
    test -f "$app/PrivacyInfo.xcprivacy"
    ;;
  pictures)
    if [ -d "$out/job.xcresult" ]; then
      xcrun xcresulttool export attachments --path "$out/job.xcresult" --output-path "$out/pictures/job" || true
    fi
    ;;
  *) echo "build, parts, job, phone or pictures"; exit 2 ;;
esac
