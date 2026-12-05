#!/bin/sh
# G-CRASH-1 in CI: runs emulator_test.sh and passes its exit status through, with two exceptions, both only where the
# matrix entry allows the diagnosed camera service crash (API 21 only: the image's own mediaserver SIGSEGV, see
# android.yml). There, exit 3 ("passed after a camera service restart": every check passed, no app crash, but the
# camera service died) and exit 4 (a check failed after that crash and because of it, as classify_failure.sh shows)
# become success with a workflow warning. Every other failure (an app crash, a check failing before the crash or for
# another reason, a different crash, install or boot) fails the job, on every API; exit 3 or 4 where the entry does
# not allow the crash fails it too.
# Usage: emulator_gate.sh <restart-ok: true|false> <apk> [out-dir]
restart_ok=$1
shift
rc=0
sh "$(dirname "$0")/emulator_test.sh" "$@" || rc=$?
if [ "$restart_ok" = true ] && [ "$rc" -eq 3 ]; then
  echo "::warning title=G-CRASH-1 not a clean pass::Every check passed, but the emulator's camera service died and restarted during the run (the API 21 image's mediaserver crash; see android.yml). Tolerated on this entry only."
  exit 0
fi
if [ "$restart_ok" = true ] && [ "$rc" -eq 4 ]; then
  echo "::warning title=G-CRASH-1 not a pass::A camera check failed after the API 21 image's diagnosed mediaserver crash (goldfish_dma_write / PreviewWindow), with the camera service unavailable; probe and selftest passed and the app did not crash (see android.yml). Tolerated on this entry only."
  exit 0
fi
exit "$rc"
