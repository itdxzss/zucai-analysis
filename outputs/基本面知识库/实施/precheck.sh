#!/bin/bash
# push 前自检（Claude 写，Codex 只读）。先 git pull --rebase，再在仓库任意位置运行：
#   bash outputs/基本面知识库/实施/precheck.sh
# 检查还没 push 的提交、暂存区、工作区和未跟踪文件：
#   1. 只改了 outputs/基本面知识库/ 下的文件（.gitignore 只许追加）
#   2. 没改 Claude 的文件（README.md、任务书、复核与决策、本脚本）
#   3. 数据库、.venv、原始网页、快照/、本机/ 没进 git（仓库公开期间第三方整批数据只存本机，D-003）
#   4. 没有超过 5MB 的文件
#   5. 没有疑似凭据
set -u
top=$(git rev-parse --show-toplevel) || exit 2
cd "$top" || exit 2
g() { git -c core.quotepath=off "$@"; }
g fetch -q origin main || { echo "✗ git fetch 失败"; exit 2; }
base=$(g merge-base HEAD origin/main) || exit 2

KB='outputs/基本面知识库/'
CLAUDE_FILES="${KB}README.md
${KB}实施/任务书.md
${KB}实施/复核与决策.md
${KB}实施/precheck.sh"

changed=$( { g diff --name-only "$base" HEAD; g diff --name-only --cached; g diff --name-only; g ls-files --others --exclude-standard; } | sort -u )
fail=0

while IFS= read -r f; do
  [ -z "$f" ] && continue
  case "$f" in
    "$KB"*|.gitignore) ;;
    *) echo "✗ 改了本目录以外的文件：$f"; fail=1 ;;
  esac
  if printf '%s\n' "$CLAUDE_FILES" | grep -Fxq -- "$f"; then
    echo "✗ 改了 Claude 的文件：$f"; fail=1
  fi
  case "$f" in
    *.db|*.sqlite|*.sqlite3|*/.venv/*|"${KB}原始/"*|"${KB}快照/"*|"${KB}本机/"*) echo "✗ 不该入库：$f"; fail=1 ;;
  esac
  if [ -f "$f" ]; then
    size=$(wc -c < "$f" | tr -d ' ')
    if [ "$size" -gt 5242880 ]; then echo "✗ 超过 5MB：$f（$size 字节）"; fail=1; fi
  fi
done <<EOF
$changed
EOF

if g diff "$base" -- .gitignore | grep -qE '^-[^-]'; then
  echo "✗ .gitignore 删改了已有的行（只许追加）"; fail=1
fi

SECRET_RE='(api[_-]?key|apikey|x-apisports-key|secret|token|password|passwd)[^A-Za-z0-9]{1,4}[A-Za-z0-9_-]{16,}'
if { g diff "$base" -- "$KB"; g diff --cached -- "$KB"; g diff -- "$KB"; } | grep -E '^\+' | grep -iqE "$SECRET_RE"; then
  echo "✗ 改动里疑似有凭据"; fail=1
fi
while IFS= read -r f; do
  [ -n "$f" ] && [ -f "$f" ] && grep -iqE "$SECRET_RE" "$f" && { echo "✗ 未跟踪的文件里疑似有凭据：$f"; fail=1; }
done <<EOF
$(g ls-files --others --exclude-standard -- "$KB")
EOF

if [ "$fail" -eq 0 ]; then echo "✓ precheck 通过"; else echo "precheck 没通过，先改好再 push"; fi
exit "$fail"
