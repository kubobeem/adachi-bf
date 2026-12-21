#!/bin/sh
# 生成: adachi.bf（または引数で差し替え）をシード付きで実行して1件出す。
# 使い方: sh modelrun.sh [program.bf] [seed 0-255]
#   seed省略時は /dev/urandom から1バイト。
set -eu
cd "$(dirname "$0")"
prog="${1:-adachi.bf}"
if [ ! -f "$prog" ]; then
  echo "プログラムが無い: $prog" >&2
  exit 1
fi
if [ ! -x ./bf ]; then
  gcc -O2 -o bf bf.c
fi
if [ "${2:-}" != "" ]; then
  # seedを1バイトとして渡す（printfの八進エスケープ経由）
  printf "\\$(printf '%03o' "$2")" | ./bf "$prog"
else
  head -c1 /dev/urandom | ./bf "$prog"
fi
