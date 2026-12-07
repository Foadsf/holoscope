#!/bin/sh
# Publish verified holoscope APKs and SHA-256 checksums to GitHub Releases.
#
# Modes (inferred from GITHUB_REF):
#   - Default branch (refs/heads/<default_branch>): updates the rolling
#     `continuous` pre-release and moves the `continuous` tag to GITHUB_SHA.
#   - Version tag (refs/tags/v*): publishes an immutable release for that tag
#     (pre-release when the tag contains '-', latest release otherwise).
#
# Pass --dry-run to stage assets, generate checksums and notes, and print the
# exact git/gh commands without touching the remote.

set -eu

DRY_RUN=0
if [ "${1:-}" = "--dry-run" ]; then
    DRY_RUN=1
    shift
fi

if [ "$#" -lt 3 ] || [ "$#" -gt 4 ]; then
    echo "usage: $0 [--dry-run] <release-apk> <debug-apk> <staging-dir> [gradle-file]" >&2
    exit 2
fi

RELEASE_APK="$1"
DEBUG_APK="$2"
STAGE_DIR="$3"
GRADLE_FILE="${4:-android/app/build.gradle.kts}"

for f in "$RELEASE_APK" "$DEBUG_APK" "$GRADLE_FILE"; do
    if [ ! -f "$f" ]; then
        echo "publish_release.sh: missing required file: $f" >&2
        exit 1
    fi
done

GITHUB_REF="${GITHUB_REF:?GITHUB_REF is required}"
GITHUB_SHA="${GITHUB_SHA:?GITHUB_SHA is required}"
DEFAULT_BRANCH="${DEFAULT_BRANCH:-main}"
SIGNING_MODE="${SIGNING_MODE:-debug-key}"
GITHUB_REPOSITORY="${GITHUB_REPOSITORY:-Foadsf/holoscope}"
GITHUB_RUN_ID="${GITHUB_RUN_ID:-}"

SHORT_SHA=$(printf '%s' "$GITHUB_SHA" | cut -c1-8)
COMMIT_SUBJECT=$(git log -1 --pretty=%s "$GITHUB_SHA" 2>/dev/null || echo "")
COMMIT_DATE=$(git show -s --format=%cI "$GITHUB_SHA" 2>/dev/null || date -u +%Y-%m-%dT%H:%M:%SZ)
VERSION_NAME=$(sed -n 's/^[[:space:]]*versionName[[:space:]]*=[[:space:]]*"\([^"]*\)".*/\1/p' "$GRADLE_FILE" | head -n 1)
VERSION_CODE=$(sed -n 's/^[[:space:]]*versionCode[[:space:]]*=[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$GRADLE_FILE" | head -n 1)
VERSION_NAME="${VERSION_NAME:-unknown}"
VERSION_CODE="${VERSION_CODE:-unknown}"

case "$GITHUB_REF" in
    "refs/heads/$DEFAULT_BRANCH")
        MODE="continuous"
        TAG="continuous"
        PRERELEASE=1
        TITLE="holoscope continuous ($SHORT_SHA)"
        REL_NAME="holoscope-release.apk"
        DBG_NAME="holoscope-debug.apk"
        ;;
    refs/tags/v*)
        MODE="tag"
        TAG="${GITHUB_REF#refs/tags/}"
        VERSION="${TAG#v}"
        case "$TAG" in
            *-*) PRERELEASE=1 ;;
            *)   PRERELEASE=0 ;;
        esac
        TITLE="holoscope $VERSION"
        REL_NAME="holoscope-${VERSION}.apk"
        DBG_NAME="holoscope-${VERSION}-debug.apk"
        ;;
    *)
        echo "publish_release.sh: unsupported GITHUB_REF '$GITHUB_REF' (expected refs/heads/$DEFAULT_BRANCH or refs/tags/v*)" >&2
        exit 1
        ;;
esac

rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR"

cp "$RELEASE_APK" "$STAGE_DIR/$REL_NAME"
cp "$DEBUG_APK" "$STAGE_DIR/$DBG_NAME"

(
    cd "$STAGE_DIR"
    sha256sum "$REL_NAME" > "${REL_NAME}.sha256"
    sha256sum "$DBG_NAME" > "${DBG_NAME}.sha256"
    sha256sum "$REL_NAME" "$DBG_NAME" > SHA256SUMS.txt
)

if [ "$SIGNING_MODE" = "release-keystore" ]; then
    SIGNING_NOTE="Signed with the repository release keystore (in-place upgrades supported)."
else
    SIGNING_NOTE="Signed with an ephemeral CI debug key (directly installable; uninstall an earlier CI build first if Android reports a package signature conflict, matching holoscan-core)."
fi

NOTES_FILE="$STAGE_DIR/release-notes.md"
{
    if [ "$MODE" = "continuous" ]; then
        echo "Rolling pre-release automatically built from the latest commit on \`$DEFAULT_BRANCH\`."
    else
        echo "Tagged release \`$TAG\` of holoscope."
    fi
    echo ""
    echo "- **Commit:** [\`$SHORT_SHA\`](https://github.com/$GITHUB_REPOSITORY/commit/$GITHUB_SHA) ($COMMIT_DATE)"
    if [ -n "$COMMIT_SUBJECT" ]; then
        echo "- **Subject:** $COMMIT_SUBJECT"
    fi
    echo "- **App version:** \`$VERSION_NAME\` (versionCode \`$VERSION_CODE\`)"
    echo "- **ABIs:** \`arm64-v8a\`, \`armeabi-v7a\`, \`x86\`, \`x86_64\` (minSdk 21, targetSdk 35, 16 KB ELF/zipalign verified)"
    echo "- **Verified on CI:** Gradle \`assembleDebug\`, \`assembleRelease\`, \`testDebugUnitTest\`, \`lintGate\`, manifest & 16 KB alignment checks, and G-CRASH-1 emulator suite (Android API 21, 24, 29, 34, 35)."
    if [ -n "$GITHUB_RUN_ID" ]; then
        echo "- **Workflow run:** https://github.com/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID"
    fi
    echo "- **Signing:** $SIGNING_NOTE"
    echo ""
    echo "### SHA-256 Checksums"
    echo '```text'
    cat "$STAGE_DIR/SHA256SUMS.txt"
    echo '```'
} > "$NOTES_FILE"

ASSETS="$STAGE_DIR/$REL_NAME $STAGE_DIR/${REL_NAME}.sha256 $STAGE_DIR/$DBG_NAME $STAGE_DIR/${DBG_NAME}.sha256 $STAGE_DIR/SHA256SUMS.txt"

if [ "$DRY_RUN" = "1" ]; then
    echo "MODE=$MODE"
    echo "TAG=$TAG"
    echo "PRERELEASE=$PRERELEASE"
    echo "TITLE=$TITLE"
    echo "REL_NAME=$REL_NAME"
    echo "DBG_NAME=$DBG_NAME"
    echo "NOTES_FILE=$NOTES_FILE"
    exit 0
fi

if [ "$MODE" = "continuous" ]; then
    # Move the rolling tag to the exact commit before updating the release so
    # the GitHub Releases UI always points to the latest commit of the default branch.
    git tag -f "$TAG" "$GITHUB_SHA"
    git push -f origin "refs/tags/$TAG"
fi

if gh release view "$TAG" >/dev/null 2>&1; then
    if [ "$PRERELEASE" = "1" ]; then
        gh release edit "$TAG" \
            --prerelease \
            --target "$GITHUB_SHA" \
            --title "$TITLE" \
            --notes-file "$NOTES_FILE"
    else
        gh release edit "$TAG" \
            --prerelease=false \
            --latest \
            --target "$GITHUB_SHA" \
            --title "$TITLE" \
            --notes-file "$NOTES_FILE"
    fi
    # shellcheck disable=SC2086
    gh release upload "$TAG" --clobber $ASSETS
else
    if [ "$PRERELEASE" = "1" ]; then
        # shellcheck disable=SC2086
        gh release create "$TAG" \
            --prerelease \
            --target "$GITHUB_SHA" \
            --title "$TITLE" \
            --notes-file "$NOTES_FILE" \
            $ASSETS
    else
        # shellcheck disable=SC2086
        gh release create "$TAG" \
            --latest \
            --target "$GITHUB_SHA" \
            --title "$TITLE" \
            --notes-file "$NOTES_FILE" \
            $ASSETS
    fi
fi

# Remove any obsolete assets left over from older naming schemes.
EXISTING_ASSETS=$(gh release view "$TAG" --json assets --jq '.assets[].name')
for name in $EXISTING_ASSETS; do
    case "$name" in
        "$REL_NAME"|"${REL_NAME}.sha256"|"$DBG_NAME"|"${DBG_NAME}.sha256"|SHA256SUMS.txt)
            ;;
        *)
            gh release delete-asset "$TAG" "$name" --yes
            ;;
    esac
done
