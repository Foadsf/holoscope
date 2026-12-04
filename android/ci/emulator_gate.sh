#!/bin/sh
# G-CRASH-1 in CI: runs emulator_test.sh and passes its exit status through, with one exception. When the matrix
# entry allows a camera service restart (API 21 only: the image's own mediaserver SIGSEGV, see android.yml), exit 3
# ("passed after a camera service restart": every check passed, no app crash, but the platform's camera service
# died) becomes success with a workflow warning. Every other failure (an app crash, a failed check, install or boot)
# fails the job, on every API; an exit 3 where the entry does not allow a restart fails it too.
# Usage: emulator_gate.sh <restart-ok: true|false> <apk> [out-dir]
restart_ok=$1
shift
rc=0
sh "$(dirname "$0")/emulator_test.sh" "$@" || rc=$?
if [ "$rc" -eq 3 ] && [ "$restart_ok" = true ]; then
  echo "::warning title=G-CRASH-1 not a clean pass::Every check passed, but the emulator's camera service died and restarted during the run (the API 21 image's mediaserver crash; see android.yml). Tolerated on this entry only."
  exit 0
fi
exit "$rc"
