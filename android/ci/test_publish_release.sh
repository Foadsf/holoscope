#!/bin/sh
# Self-test for android/ci/publish_release.sh (positive cases + negative control).
set -eu

DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
SCRIPT="$DIR/publish_release.sh"
GRADLE="$DIR/../app/build.gradle.kts"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

printf 'fake-release-apk' > "$TMP/rel.apk"
printf 'fake-debug-apk'   > "$TMP/dbg.apk"

# 1. Default branch -> continuous rolling pre-release
OUT=$(GITHUB_REF="refs/heads/main" GITHUB_SHA="0123456789abcdef0123456789abcdef01234567" \
    DEFAULT_BRANCH="main" SIGNING_MODE="debug-key" \
    sh "$SCRIPT" --dry-run "$TMP/rel.apk" "$TMP/dbg.apk" "$TMP/stage-main" "$GRADLE")
printf '%s\n' "$OUT" | grep -q '^MODE=continuous$'
printf '%s\n' "$OUT" | grep -q '^TAG=continuous$'
printf '%s\n' "$OUT" | grep -q '^PRERELEASE=1$'
printf '%s\n' "$OUT" | grep -q '^REL_NAME=holoscope-release.apk$'
printf '%s\n' "$OUT" | grep -q '^DBG_NAME=holoscope-debug.apk$'
(cd "$TMP/stage-main" && sha256sum -c SHA256SUMS.txt >/dev/null)
(cd "$TMP/stage-main" && sha256sum -c holoscope-release.apk.sha256 >/dev/null)
(cd "$TMP/stage-main" && sha256sum -c holoscope-debug.apk.sha256 >/dev/null)
grep -q '01234567' "$TMP/stage-main/release-notes.md"
grep -q 'ephemeral CI debug key' "$TMP/stage-main/release-notes.md"

# 2. Stable version tag -> immutable latest release
OUT=$(GITHUB_REF="refs/tags/v0.2.0" GITHUB_SHA="fedcba9876543210fedcba9876543210fedcba98" \
    DEFAULT_BRANCH="main" SIGNING_MODE="release-keystore" \
    sh "$SCRIPT" --dry-run "$TMP/rel.apk" "$TMP/dbg.apk" "$TMP/stage-tag" "$GRADLE")
printf '%s\n' "$OUT" | grep -q '^MODE=tag$'
printf '%s\n' "$OUT" | grep -q '^TAG=v0.2.0$'
printf '%s\n' "$OUT" | grep -q '^PRERELEASE=0$'
printf '%s\n' "$OUT" | grep -q '^REL_NAME=holoscope-0.2.0.apk$'
printf '%s\n' "$OUT" | grep -q '^DBG_NAME=holoscope-0.2.0-debug.apk$'
(cd "$TMP/stage-tag" && sha256sum -c SHA256SUMS.txt >/dev/null)
grep -q 'repository release keystore' "$TMP/stage-tag/release-notes.md"

# 3. Pre-release version tag -> PRERELEASE=1
OUT=$(GITHUB_REF="refs/tags/v0.2.0-rc1" GITHUB_SHA="fedcba9876543210fedcba9876543210fedcba98" \
    sh "$SCRIPT" --dry-run "$TMP/rel.apk" "$TMP/dbg.apk" "$TMP/stage-rc" "$GRADLE")
printf '%s\n' "$OUT" | grep -q '^PRERELEASE=1$'

# 4. Negative control: feature branch must be refused
if GITHUB_REF="refs/heads/feature/x" GITHUB_SHA="0123456789abcdef0123456789abcdef01234567" \
    sh "$SCRIPT" --dry-run "$TMP/rel.apk" "$TMP/dbg.apk" "$TMP/stage-bad" "$GRADLE" >/dev/null 2>&1; then
    echo "FAIL: feature branch ref should have been rejected" >&2
    exit 1
fi

echo "test_publish_release.sh: all 4 checks passed"
