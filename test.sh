#!/bin/sh
# 小規模テスト: 括弧不一致・テープ外アクセスでエラーになること、
# 既知シードで adachi.bf の出力が一致すること、train.bf が動くこと。
# JIT+キャッシュ / JITのみ / インタプリタのみ の3モードで同じ結果になること。
set -u
cd "$(dirname "$0")"
fail=0
check() { # name expected_status actual_status
  if [ "$2" = "$3" ]; then echo "ok: $1"; else echo "NG: $1 (want $2, got $3)"; fail=1; fi
}
export BF_CACHE_DIR=$(mktemp -d)

for mode in jit-cache jit-nocache interp; do
  case $mode in
    jit-cache)   run() { ./bf "$@"; } ;;
    jit-nocache) run() { BF_NO_CACHE=1 ./bf "$@"; } ;;
    interp)      run() { BF_NO_JIT=1 BF_NO_CACHE=1 ./bf "$@"; } ;;
  esac

  printf '[' > /tmp/bf_test_open.bf
  run /tmp/bf_test_open.bf >/dev/null 2>&1; check "$mode unmatched [" 1 $?
  printf ']' > /tmp/bf_test_close.bf
  run /tmp/bf_test_close.bf >/dev/null 2>&1; check "$mode unmatched ]" 1 $?
  printf '<+' > /tmp/bf_test_oob.bf
  run /tmp/bf_test_oob.bf >/dev/null 2>&1; check "$mode tape out of bounds" 1 $?
  printf '<' > /tmp/bf_test_oob_end.bf
  run /tmp/bf_test_oob_end.bf >/dev/null 2>&1; check "$mode move out of bounds at end" 1 $?
  printf '+++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++.' > /tmp/bf_test_a.bf
  out=$(run /tmp/bf_test_a.bf 2>/dev/null)
  check "$mode hello A" "A" "$out"
  # scanループと、現在セル+1の加算ループ（一般化した畳み込み）
  printf '>+++>++[<]>++++++++++.' > /tmp/bf_test_scan.bf
  out=$(run /tmp/bf_test_scan.bf 2>/dev/null | od -An -tu1 | tr -d ' ')
  check "$mode scan loop" "13" "$out"
  printf '+++++[+>+<]>.' > /tmp/bf_test_mul.bf
  out=$(run /tmp/bf_test_mul.bf 2>/dev/null | od -An -tu1 | tr -d ' ')
  check "$mode multiply loop +1" "251" "$out"

  # 既知シード (seed=42) の出力が固定値と一致
  out=$(printf '*' | run adachi.bf 2>/dev/null)
  want='ツンデレキュートな感じで美味しかった…動画を闇市って言うの進出を投稿した。ゆかりさんが可愛く描けた。'
  check "$mode adachi.bf seed=42" "$want" "$out"
done

# train.bf が小さい入力で完走してカウントを出す
out=$(printf '今日はいい天気です。\nおはようございます！\n' | ./bf train.bf 2>/dev/null)
case "$out" in *==COUNTS==*) check "train.bf counts" 0 0 ;; *) check "train.bf counts" 0 1 ;; esac

# -v のときだけ steps が出る
err=$(printf '*' | ./bf adachi.bf 2>&1 >/dev/null)
check "no steps without -v" "" "$err"
err=$(printf '*' | ./bf -v adachi.bf 2>&1 >/dev/null)
case "$err" in *steps=*) check "steps with -v" 0 0 ;; *) check "steps with -v" 0 1 ;; esac

rm -rf "$BF_CACHE_DIR"
exit $fail
