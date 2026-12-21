#!/bin/sh
# 学習: コーパス（1行1投稿）から生成器 adachi_new.bf を作る。全部brainfuck。
# 使い方: sh study.sh [corpus.txt] [出力先adachi_new.bf]
#   引数省略時は corpus.txt を読んで adachi_new.bf を出す。
#   中間のモデル（タグ付き文+カウント）は model.txt に残る。
set -eu
cd "$(dirname "$0")"
corpus="${1:-corpus.txt}"
out="${2:-adachi_new.bf}"
if [ ! -f "$corpus" ]; then
  echo "コーパスが無い: $corpus（1行1投稿のテキストを用意して）" >&2
  exit 1
fi
if [ ! -x ./bf ]; then
  gcc -O2 -o bf bf.c
fi
echo "train.bf: 学習中…" >&2
./bf train.bf < "$corpus" > model.txt
echo "compile.bf: 生成器をコンパイル中…" >&2
./bf compile.bf < model.txt > "$out"
echo "できた: $out" >&2
echo "実行: sh modelrun.sh $out" >&2
