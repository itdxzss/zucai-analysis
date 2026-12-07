#!/bin/bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
runtime="${CODEX_WORKSPACE_DEPENDENCIES:-$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies}"
work="$(mktemp -d "${TMPDIR:-/tmp}/ni-observe.XXXXXXXX")"
trap 'rm -rf "$work"' EXIT
ln -s "$runtime/node/node_modules" "$work/node_modules"
cp "$here/生成观察表.mjs" "$work/build.mjs"
export HIST_TOP_FILE="$work/history-header.json"
export SHEET_PYTHON="$runtime/python/bin/python3"
"$runtime/python/bin/python3" "$here/提取历史页首.py" "$(dirname "$here")" > "$HIST_TOP_FILE"
"$runtime/node/bin/node" "$work/build.mjs" "$(dirname "$here")" "$@"
"$runtime/python/bin/python3" -B "$here/复核扫盘及观察.py"
