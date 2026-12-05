#!/bin/sh
# Self-test of classify_failure.sh. The crash is real: testdata/ holds the API 21 image's mediaserver tombstone and
# "media.camera died" as two CI runs logged them (threadtime: the -feature -GLDMA trial on PR #20, 2026-12-04;
# brief: main's run 47381835401). Around it the test puts synthetic action markers and reports. The diagnosed crash
# before a camera check that then fails gives 4; each negative control changes one thing and must give 1.
set -u
D=$(cd "$(dirname "$0")" && pwd)
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
UNAV='camera unavailable: camera list: Camera service is currently unavailable'
fails=0

# markers as the emulators write them: API 21's toolbox log adds a trailing space (CI run 47457200167), newer
# images do not
mark() { if [ "$fmt" = threadtime ]; then echo "12-05 00:53:42.310  2759  2759 I holoscope-ci: start $1 "; else echo "I/holoscope-ci( 2759): start $1"; fi; }
report() {  # run status [warning]
  w='[]'
  [ -n "${3:-}" ] && w="[\"$3\"]"
  printf '{"schema":"holoscope.report/1","run_id":"%s","status":"%s","warnings":%s}\n' "$1" "$2" "$w" > "$T/out/report_$1.json"
}
reports() {  # the run of the real failure: probe and selftest ok, camera actions refused after the crash
  rm -rf "$T/out"
  mkdir -p "$T/out"
  report pr21 ok
  report st21 ok
  report ph21 failed "$UNAV"
  report ca21 failed "$UNAV"
}
other_stack() {  # the same tombstone with the diagnosed frames replaced by another stack
  sed -e 's/goldfish_dma_write(goldfish_dma_context\*, void\*, unsigned int)/ion_alloc(int, unsigned int)/' \
      -e 's/camera\.ranchu\.so (android::PreviewWindow::onNextFrameAvailable/libstagefright.so (android::OMXCodec::read/' "$1"
}
expect() {  # name expected-exit failed-run
  sh "$D/classify_failure.sh" "$T/log" "$T/out" "$3" 21 > "$T/msg"
  rc=$?
  if [ "$rc" -eq "$2" ]; then
    echo "ok   $1: exit $rc  $(cat "$T/msg")"
  else
    echo "FAIL $1: exit $rc, expected $2  $(cat "$T/msg")"
    fails=$((fails + 1))
  fi
}

for fmt in threadtime brief; do
  C="$D/testdata/api21_crash_$fmt.logcat"
  { mark pr21; mark st21; cat "$C"; mark ph21; mark ca21; } > "$T/log"

  reports
  expect "$fmt: the diagnosed crash, then the calibrate check fails" 4 ca21

  { mark pr21; mark st21; other_stack "$C"; mark ph21; mark ca21; } > "$T/log"
  reports
  expect "$fmt: a death with a different backtrace" 1 ca21

  { mark pr21; mark st21; mark ph21; mark ca21; cat "$C"; } > "$T/log"
  reports
  expect "$fmt: the check failed before the death" 1 ca21

  { mark pr21; mark st21; cat "$C"; other_stack "$C"; mark ph21; mark ca21; } > "$T/log"
  reports
  expect "$fmt: a second camera service death with another stack" 1 ca21

  { mark pr21; mark st21; grep "media.camera' died" "$C"; mark ph21; mark ca21; } > "$T/log"
  reports
  expect "$fmt: media.camera died with no tombstone" 1 ca21

  { mark pr21; mark st21; cat "$C"; mark ph21; mark ca21; } > "$T/log"
  reports
  report ca21 failed "calibrate: lens rejected"
  expect "$fmt: the failed check has another reason" 1 ca21

  reports
  report ph21 failed "photo: encoder error"
  expect "$fmt: an earlier action failed after the death for another reason" 1 ca21

  reports
  report st21 failed "selftest: vulkan init failed"
  expect "$fmt: selftest did not pass" 1 ca21

  reports
  expect "$fmt: a timeout, not a report check" 1 ""

  { mark pr21; mark st21; cat "$C"; mark ph21; mark ca21
    echo "12-04 18:11:20.000  2600  2600 E AndroidRuntime: FATAL EXCEPTION: main"
    echo "12-04 18:11:20.000  2600  2600 E AndroidRuntime: Process: io.github.foadsf.holoscope, PID: 2600"; } > "$T/log"
  reports
  expect "$fmt: the app crashed" 1 ca21
done

[ "$fails" -eq 0 ] && echo "classify_failure: all cases ok" || echo "classify_failure: $fails case(s) failed"
[ "$fails" -eq 0 ]
