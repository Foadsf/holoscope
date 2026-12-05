#!/bin/sh
# Decides whether a failed G-CRASH-1 check on the emulator is explained by the API 21 image's diagnosed camera
# service crash (android.yml): exit 4 if so, 1 if not, with the reason on stdout. All of these must hold:
#   1. every mediaserver/cameraserver tombstone in the log has the diagnosed backtrace (goldfish_dma_write, or
#      camera.ranchu's PreviewWindow), and there is at least one; a service death with any other stack, or with no
#      tombstone, is not this crash;
#   2. the failed check is an action's report check (not a timeout), and that action started after the first death
#      (its "holoscope-ci: start <run>" marker comes later in the log);
#   3. the failed report, and every report with status failed of an action started after the death, is explained by
#      the crash: it says the camera service is unavailable, or its stream died with the service (a camera failure,
#      "camera unavailable: ...", with a camera service tombstone timestamped inside that action's own window, from
#      its start marker to its "report_<run>.json written" line; threadtime logs only, so a log without timestamps
#      never takes this branch);
#   4. probe and selftest passed (reports pr<API> and st<API> with status ok);
#   5. no FATAL EXCEPTION of the app and no ANR.
# Usage: classify_failure.sh <logcat> <out-dir> <failed-run-id or empty> <api>
LOG=$1
OUT=$2
RUN=$3
API=$4
PKG=io.github.foadsf.holoscope
UNAVAILABLE="Camera service is currently unavailable"
no() {
  echo "== not the diagnosed camera service crash: $1"
  exit 1
}
[ -n "$RUN" ] || no "the failure is not an action's report check (a timeout, install or another step)"
[ -f "$OUT/report_$RUN.json" ] || no "no report for the failed check $RUN"

# 1. tombstones: each mediaserver/cameraserver tombstone, up to the next tombstone header or 60 lines, must hold a
# frame of the diagnosed stack. Prints "<tombstones> <without the signature>".
counts=$(awk '
  />>> \/system\/bin\/(mediaserver|cameraserver) <<</ { if (open && !sig) bad++; n++; open = 1; sig = 0; start = NR; next }
  /\*\*\* \*\*\* \*\*\*/ { if (open && !sig) bad++; open = 0 }
  open && NR - start > 60 { if (!sig) bad++; open = 0 }
  open && /goldfish_dma_write|camera\.ranchu\.so \(android::PreviewWindow::/ { sig = 1 }
  END { if (open && !sig) bad++; print n + 0, bad + 0 }' "$LOG")
tombs=${counts% *}
unsigned=${counts#* }
[ "$tombs" -gt 0 ] || no "no mediaserver or cameraserver tombstone (a service death without one is not this crash)"
[ "$unsigned" -eq 0 ] || no "$unsigned of $tombs camera service tombstones have another backtrace"

# 2. order: the first death (tombstone header or media.camera died) before the failed action's start marker
death=$(grep -n -E ">>> /system/bin/(mediaserver|cameraserver) <<<|service 'media.camera' died" "$LOG" | head -1 | cut -d: -f1)
# threadtime or brief format; API 21's toolbox log ends the message with a space
marker() { grep -n -E "holoscope-ci.*: start $1[[:space:]]*\$" "$LOG" | head -1 | cut -d: -f1; }
started=$(marker "$RUN")
[ -n "$started" ] || no "no start marker for $RUN in the log"
[ "$death" -lt "$started" ] || no "$RUN started before the camera service died (log line $started, death at $death)"

# 3. failed reports after the death are explained by the crash: they name the unavailable service, or their stream
# died with it. died_during <run>: a camera service tombstone header is timestamped strictly after the run's start
# marker and before the app logs "report_<run>.json written" (the restarted mediaserver crashing again while the
# action streams: CI run 47517678965, ph21 "no valid capture results" 3 s after it). Timestamps are threadtime's
# "MM-DD HH:MM:SS.mmm", compared as strings; a missing timestamp or window end means not explained.
died_during() {
  awk -v run="$1" '
    function ts(l) { return l ~ /^[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9]\.[0-9][0-9][0-9] / ? substr(l, 1, 18) : "" }
    s == "" && $0 ~ ("holoscope-ci.*: start " run "[[:space:]]*$") { s = ts($0); if (s == "") exit }
    s != "" && e == "" && index($0, "report_" run ".json written") { e = ts($0) }
    />>> \/system\/bin\/(mediaserver|cameraserver) <<</ { t[++n] = ts($0) }
    END {
      if (s == "" || e == "") exit 1
      for (i = 1; i <= n; i++) if (t[i] != "" && t[i] > s && t[i] < e) exit 0
      exit 1
    }' "$LOG"
}
explained() {  # <run> <report>
  grep -q "$UNAVAILABLE" "$2" && return 0
  grep -q '"warnings":\["camera unavailable: ' "$2" && died_during "$1"
}
for f in "$OUT"/report_*.json; do
  [ -f "$f" ] || continue
  r=$(basename "$f" .json)
  r=${r#report_}
  s=$(marker "$r")
  if [ -n "$s" ] && [ "$s" -gt "$death" ] && grep -q '"status":"failed"' "$f" && ! explained "$r" "$f"; then
    no "$r failed after the death for another reason"
  fi
done
explained "$RUN" "$OUT/report_$RUN.json" || no "the failed report $RUN is not explained by the crash (no unavailable camera service, no camera service death while it ran)"

# 4. the camera-independent actions passed
for r in "pr$API" "st$API"; do
  grep -q '"status":"ok"' "$OUT/report_$r.json" 2>/dev/null || no "$r did not pass"
done

# 5. no app crash or ANR
if grep -A 2 "FATAL EXCEPTION" "$LOG" | grep -q "Process: $PKG" || grep -q "ANR in $PKG" "$LOG"; then
  no "the app crashed or stopped responding"
fi

echo "== the failed check $RUN follows the diagnosed camera service crash ($tombs tombstone(s), all through goldfish_dma_write / PreviewWindow)"
exit 4
