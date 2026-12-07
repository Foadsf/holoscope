#!/bin/sh
# G-CRASH-1 (docs/GATES.md): on a booted emulator, install the APK, then run every action once (probe, selftest,
# photo, focus_search, live_bench, calibrate), polling report_<run>.json written by the app. Every action must end with a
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
# True when the log shows the camera service's process dying: mediaserver (API <= 23) or cameraserver (API 24+).
camera_service_died() {
  grep -q -E ">>> /system/bin/(mediaserver|cameraserver) <<<|service 'media.camera' died" "$1"
}
# Keep the device log however the run ends: a failed check exits here early (set -e), and the log explains it.
on_exit() {
  rc=$?
  adb logcat -d -v threadtime > "$OUT/logcat.txt" 2>/dev/null || true
  if [ "$rc" -ne 0 ]; then
    echo "== camera and media server log (exit $rc)"
    grep -iE "camera|mediaserver|cameraserver|DEBUG|tombstone|died" "$OUT/logcat.txt" | tail -120 || true
    if [ "$rc" -ne 3 ] && camera_service_died "$OUT/logcat.txt"; then
      echo "== the camera service died during this run (see above): its failures may follow from that"
      # exit 4 only when the failure is shown to follow the diagnosed crash (classify_failure.sh); else unchanged
      if [ "$rc" -eq 1 ]; then
        sh "$(dirname "$0")/classify_failure.sh" "$OUT/logcat.txt" "$OUT" "$FAILED_RUN" "$API"
        if [ "$?" -eq 4 ]; then
          echo "G-CRASH-1 failed after the diagnosed camera service crash on API $API: not a pass (not an app crash)"
          exit 4
        fi
      fi
    fi
  fi
}
FAILED_RUN=
trap on_exit EXIT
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
  adb shell log -t holoscope-ci "start $run" || true  # orders each action against platform events in the log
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
  if python3 - "$1" "$2" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
assert d.get("schema") == "holoscope.report/1", d
assert d["status"] == "ok" or (d["status"] == "failed" and d["warnings"]), d
assert eval(sys.argv[2]), (sys.argv[2], d)
print("check ok:", d["action"], d["status"], d["warnings"])
PY
  then
    return 0
  fi
  FAILED_RUN=$(basename "$1" .json)
  FAILED_RUN=${FAILED_RUN#report_}  # for on_exit: which action's check failed
  return 1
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

# Still usable after every mode: a second probe must succeed.
run_action probe "pr2$API"
check "$OUT/report_pr2$API.json" 'd["status"] == "ok"'

# Edge to edge (#122): Android 15 (targetSdk 35) lays the window out under the system bars. No clickable control of
# the main screen may lie on a visible navigation bar (insets_check.py; the status bar is hidden by the full-screen
# theme). uiautomator needs an idle UI, which the live preview may never give, so the view hierarchy of
# `dumpsys activity top` stands in when its dump is empty.
for t in 1 2 3; do
  adb shell uiautomator dump /sdcard/hs_ui.xml >> "$OUT/uiautomator$API.log" 2>&1 || true
  adb shell cat /sdcard/hs_ui.xml 2>/dev/null | tr -d '\r' > "$OUT/ui_main$API.xml" || true
  adb shell rm -f /sdcard/hs_ui.xml > /dev/null 2>&1 || true
  grep -q "$PKG" "$OUT/ui_main$API.xml" && break
  sleep 2
done
adb shell dumpsys activity top 2>/dev/null | tr -d '\r' > "$OUT/activity_top$API.txt" || true
adb shell dumpsys window 2>/dev/null | tr -d '\r' > "$OUT/window$API.txt" || true
if ! python3 "$(dirname "$0")/insets_check.py" "$OUT/ui_main$API.xml" "$OUT/activity_top$API.txt" \
     "$OUT/window$API.txt" "$PKG"; then
  echo "G-UX-INSETS FAIL on API $API: a control of the main screen lies on the navigation bar"; exit 1
fi
# G-UX-1 (#125): every clickable control of the main screen is at least 48 x 48 dp; these images are 320 dp wide.
if ! python3 "$(dirname "$0")/touch_check.py" "$OUT/ui_main$API.xml" "$OUT/activity_top$API.txt" \
     "$OUT/window$API.txt" "$PKG"; then
  echo "G-UX-1 FAIL on API $API: a control of the main screen is smaller than 48 dp"; exit 1
fi
# #128: the gallery viewer keeps the picture on the view (pinch out, pan, pinch back to 1x, lift one finger), driven
# with raw multitouch events on the API 35 image; a gesture that does not register is a failure, not a pass.
if [ "$API" -ge 35 ]; then
  if ! python3 "$(dirname "$0")/zoom_check.py" "$OUT/zoom" "$PKG"; then
    echo "G-UX-ZOOM FAIL on API $API (see $OUT/zoom/zoom_check.json)"; exit 1
  fi
fi
# G-LIB-1 on the emulator (#128): gallery open time as is and with 200 saved items. A measurement, not a verdict:
# emulator timing is not the phone's, so it never fails the job.
if [ "$API" -ge 35 ]; then
  python3 "$(dirname "$0")/glib_check.py" "$OUT/glib" "$PKG" || echo "G-LIB-1 emulator: not measured"
fi
adb logcat -d > "$OUT/logcat.txt" || true
# FATAL EXCEPTION blocks name their process on the next line; other processes' crashes are not the app's.
if grep -A 2 "FATAL EXCEPTION" "$OUT/logcat.txt" | grep -q "Process: $PKG" || grep -q "ANR in $PKG" "$OUT/logcat.txt"; then
  grep -n -A 20 -E "FATAL EXCEPTION|ANR in $PKG" "$OUT/logcat.txt" | head -80
  echo "G-CRASH-1 FAIL on API $API"; exit 1
fi
# The platform's camera service dying (its tombstone names the process, or the service manager reports
# media.camera died) is not the app's crash, but the actions after it ran on a restarted service: never a clean pass.
if camera_service_died "$OUT/logcat.txt"; then
  grep -n -E "Fatal signal|>>> /system/bin/(mediaserver|cameraserver) <<<|#0[0-9] pc|'media.camera' died" \
    "$OUT/logcat.txt" | head -40
  echo "G-CRASH-1 passed after a camera service restart on API $API: not a clean pass (not an app crash)"
  exit 3
fi
echo "G-CRASH-1 PASS on API $API"
