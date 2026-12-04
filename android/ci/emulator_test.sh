#!/bin/sh
# G-CRASH-1 (docs/GATES.md): on a booted emulator, install the APK, then run every action once (probe, selftest,
# photo, focus_search, live_bench, calibrate, raw_burst), polling report_<run>.json written by the app. Every action must end with a
# report; a mode the emulated camera cannot run must say so in its report (status failed + a warning) and the app
# must stay usable. At the end logcat must hold no FATAL EXCEPTION or ANR for the package.
# Usage: emulator_test.sh <apk> [out-dir]. Pattern from holoscan-core's android/ci/emulator_test.sh (Apache-2.0).
set -eu

APK=$1
OUT=${2:-ci-out}
PKG=io.github.foadsf.holoscope
DIR=/sdcard/Android/data/$PKG/files
mkdir -p "$OUT"

API=$(adb shell getprop ro.build.version.sdk | tr -d '\r')
echo "== API $API"
[ -n "${KEEP_LOGCAT:-}" ] || adb logcat -c || true  # KEEP_LOGCAT=1 on a real phone: leave its log alone
adb install -r "$APK"
if [ "$API" -ge 23 ]; then adb shell pm grant "$PKG" android.permission.CAMERA; fi
adb shell input keyevent 82 || true
adb shell wm dismiss-keyguard 2>/dev/null || true

# The app writes to its external files dir, or to its internal one when no external storage is mounted (the API 21
# image); the debug APK is debuggable, so run-as reads the latter.
app_cat() {
  adb exec-out "if [ -f $DIR/$1 ]; then cat $DIR/$1; else run-as $PKG cat files/$1; fi" 2>/dev/null
}

run_action() {
  action=$1; run=$2; shift 2
  # am start -W waits for the activity to report itself drawn, with no limit of its own: on the API 21 image it
  # never returned (CI jobs cancelled at 45 min). Bound it; the report poll below decides, and dumps the log if not.
  timeout 60 adb shell am start -W -n "$PKG/.MainActivity" --es action "$action" --es run_id "$run" "$@" \
    || echo "am start -W did not return within 60 s; polling for the report anyway"
  i=0
  while [ "$i" -lt "${POLL_S:-150}" ]; do
    if app_cat "report_$run.json" | tr -d '\r' > "$OUT/report_$run.json" \
       && grep -q '"status":"\(ok\|failed\)"' "$OUT/report_$run.json"; then
      cat "$OUT/report_$run.json"; echo
      return 0
    fi
    i=$((i + 1)); sleep 1
  done
  echo "timeout waiting for report_$run.json"
  adb logcat -d -s holoscope AndroidRuntime:E ActivityManager:I | tail -80
  adb shell dumpsys activity activities | grep -E "mResumedActivity|mFocusedActivity" || true
  return 1
}

# check <report> <python expression over d>: the action finished; status ok, or failed with a stated reason
check() {
  python3 - "$1" "$2" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
assert d.get("schema") == "holoscope.report/1", d
assert d["status"] == "ok" or (d["status"] == "failed" and d["warnings"]), d
assert eval(sys.argv[2]), (sys.argv[2], d)
print("check ok:", d["action"], d["status"], d["warnings"])
PY
}

run_action probe "pr$API"
check "$OUT/report_pr$API.json" 'd["status"] == "ok" and d["native"] is True'
app_cat "device_pr$API.json" > "$OUT/device_pr$API.json"

run_action selftest "st$API"
check "$OUT/report_st$API.json" 'd["status"] == "ok" and "vulkan" in d'

run_action photo "ph$API"
check "$OUT/report_ph$API.json" 'd["status"] != "ok" or ("png" in d["files"] or "jpeg" in d["files"])'

run_action focus_search "fs$API" --ef lo 0 --ef hi 4 --ei n 5
check "$OUT/report_fs$API.json" 'True'

run_action live_bench "lv$API" --ei seconds 5
check "$OUT/report_lv$API.json" 'd["status"] != "ok" or d["live"]["frames"] > 0'

# calibrate replaces the stored calibration: on a real phone (KEEP_LOGCAT=1) that is the user's, so skip it there.
if [ -z "${KEEP_LOGCAT:-}" ]; then
  run_action calibrate "ca$API" --ef f_px 1000 --ei width 640 --ef k1 0.01
  check "$OUT/report_ca$API.json" 'd["status"] == "ok" and d["calibration"]["lens"]["f_px"] == 1000'
  run_action calibrate "cl$API" --ef length_mm 10 --ef x0 100 --ef y0 100 --ef x1 300 --ef y1 100 --ef focus_d 0
  check "$OUT/report_cl$API.json" 'd["status"] != "ok" or d["calibration"]["new_height_mm"] > 0'
  run_action calibrate "cr$API" --ez reset true
  check "$OUT/report_cr$API.json" 'd["status"] == "ok" and "lens" not in d["calibration"]'
else
  echo "real phone: calibrate skipped (it would replace the phone's calibration)"
fi

# RAW: emulated cameras usually have no RAW_SENSOR stream; then the report says so. The session must come back
# without RAW either way: a photo afterwards ends like the first one did.
run_action raw_burst "rb$API" --ei n 4
check "$OUT/report_rb$API.json" 'd["status"] != "ok" or (sum(k.startswith("dng_") for k in d["files"]) == 4 and "merged" in d["files"])'
run_action photo "pa$API"
check "$OUT/report_pa$API.json" 'd["status"] == json.load(open(r"'"$OUT/report_ph$API.json"'"))["status"]'

# Still usable after every mode: a second probe must succeed.
run_action probe "pr2$API"
check "$OUT/report_pr2$API.json" 'd["status"] == "ok"'

adb logcat -d > "$OUT/logcat.txt" || true
# FATAL EXCEPTION blocks name their process on the next line; other processes' crashes are not the app's.
if grep -A 2 "FATAL EXCEPTION" "$OUT/logcat.txt" | grep -q "Process: $PKG" || grep -q "ANR in $PKG" "$OUT/logcat.txt"; then
  grep -n -A 20 -E "FATAL EXCEPTION|ANR in $PKG" "$OUT/logcat.txt" | head -80
  echo "G-CRASH-1 FAIL on API $API"; exit 1
fi
echo "G-CRASH-1 PASS on API $API"
