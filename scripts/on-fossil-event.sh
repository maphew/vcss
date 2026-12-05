#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="${1:-.}"
OUT_FILE="${REPO_DIR}/.well-known/repo.json"
GEN_SCRIPT="${GEN_SCRIPT:-${SCRIPT_DIR}/../src/gen_repo_json.py}"
VAL_SCRIPT="${VAL_SCRIPT:-${SCRIPT_DIR}/../src/validate_repo_json.py}"
PYTHON_BIN="${PYTHON_BIN:-python3}"
AUTHORITY_URL="${AUTHORITY_URL:-https://code.example.org/my-project}"
CLONE_URL="${CLONE_URL:-${AUTHORITY_URL}}"
TMP_FILE="$(mktemp)"

cleanup() {
    rm -f "$TMP_FILE"
}
trap cleanup EXIT

LATEST_TAG="$( (cd "$REPO_DIR" && fossil tag list) 2>/dev/null | tail -n 1 | tr -d '[:space:]' || true )"
NOW_UTC="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"

CMD=(
    "$PYTHON_BIN" "$GEN_SCRIPT" "$REPO_DIR"
    --vcs fossil
    --authority-url "$AUTHORITY_URL"
    --clone-url "$CLONE_URL"
    --output "$TMP_FILE"
)

if [[ -n "$LATEST_TAG" ]]; then
    ARTIFACT_HASH="$( (cd "$REPO_DIR" && fossil sql --readonly \
        "SELECT b.uuid FROM tag t JOIN tagxref tx ON t.tagid=tx.tagid JOIN blob b ON tx.rid=b.rid WHERE t.tagname='sym-${LATEST_TAG}' ORDER BY tx.mtime DESC LIMIT 1;") \
        2>/dev/null | tr -d "'[:space:]" || true )"

    CMD+=(--release-tag "$LATEST_TAG" --release-date "$NOW_UTC")
    if [[ -n "$ARTIFACT_HASH" ]]; then
        CMD+=(--release-artifact "$ARTIFACT_HASH")
    fi
fi

"${CMD[@]}"
"$PYTHON_BIN" "$VAL_SCRIPT" "$TMP_FILE"

mkdir -p "$(dirname "$OUT_FILE")"
mv -f "$TMP_FILE" "$OUT_FILE"
echo "Updated and validated: $OUT_FILE"
