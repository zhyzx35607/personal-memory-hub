#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
TEMP_ROOT="${TMPDIR:-/tmp}"
if [[ ! -d "$TEMP_ROOT" || ! -w "$TEMP_ROOT" ]]; then
  TEMP_ROOT=/tmp
fi
TEMP_DIR="$(mktemp -d "$TEMP_ROOT/memory-correction.XXXXXX")"
trap 'rm -rf "$TEMP_DIR"' EXIT
DATABASE="$TEMP_DIR/memories.sqlite3"

run_cli() {
  PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}" \
    python -m memory_hub --db "$DATABASE" "$@"
}

assert_search() {
  local query="$1"
  local expected_id="${2:-}"
  local expected_content="${3:-}"
  local results

  results="$(run_cli search "$query" --json)"
  SEARCH_EXPECTED_ID="$expected_id" SEARCH_EXPECTED_CONTENT="$expected_content" \
    python -c '
import json
import os
import sys

results = json.load(sys.stdin)
expected_id = os.environ["SEARCH_EXPECTED_ID"]
expected_content = os.environ["SEARCH_EXPECTED_CONTENT"]
if not expected_id:
    assert results == [], f"expected no results, got {results!r}"
else:
    assert len(results) == 1, f"expected one result, got {results!r}"
    assert results[0]["id"] == int(expected_id), results[0]
    assert results[0]["content"] == expected_content, results[0]
' <<< "$results"
}

ORIGINAL='The fictional moonstone observatory stores calibration notes in drawer amber.'
CORRECTED='The fictional moonstone observatory stores calibration notes in drawer cobalt.'

ADDED="$(run_cli add "$ORIGINAL" --json)"
MEMORY_ID="$(python -c 'import json, sys; print(json.load(sys.stdin)["id"])' <<< "$ADDED")"
assert_search amber "$MEMORY_ID" "$ORIGINAL"

run_cli edit "$MEMORY_ID" "$CORRECTED" --json >/dev/null
assert_search amber
assert_search cobalt "$MEMORY_ID" "$CORRECTED"

printf 'Memory correction smoke check passed (record %s).\n' "$MEMORY_ID"
