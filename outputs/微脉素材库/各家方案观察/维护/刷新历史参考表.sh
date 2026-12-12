#!/bin/bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
runtime="${CODEX_WORKSPACE_DEPENDENCIES:-$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies}"
work="$(mktemp -d "${TMPDIR:-/tmp}/ni-history.XXXXXXXX")"
trap 'rm -rf "$work"' EXIT
ln -s "$runtime/node/node_modules" "$work/node_modules"
cp "$here/生成历史参考表.mjs" "$work/build.mjs"
if [[ -z "${HIST_UNIT:-}" ]]; then
  HIST_UNIT="$("$runtime/python/bin/python3" "$here/读取历史模拟金额.py" "$(dirname "$here")/各家历史方案参考.xlsx")"
fi
export HIST_UNIT
export HIST_VERIFY_PY="$runtime/python/bin/python3"
export HIST_VERIFY_SCRIPT="$here/复核历史汇总.py"
"$runtime/node/bin/node" "$work/build.mjs" "$(dirname "$here")" "$@"
