#!/bin/sh
# 小規模テスト: 括弧不一致・テープ外アクセスでエラーになること、
# 既知シードで adachi.bf の出力が一致すること、train.bf が動くこと
set -u
cd "$(dirname "$0")"
fail=0
check() { # name expected_status actual_status
  if [ "$2" = "$3" ]; then echo "ok: $1"; else echo "NG: $1 (want $2, got $3)"; fail=1; fi
}

printf '[' > /tmp/bf_test_open.bf
./bf /tmp/bf_test_open.bf >/dev/null 2>&1; check "unmatched [" 1 $?
printf ']' > /tmp/bf_test_close.bf
./bf /tmp/bf_test_close.bf >/dev/null 2>&1; check "unmatched ]" 1 $?
printf '<+' > /tmp/bf_test_oob.bf
./bf /tmp/bf_test_oob.bf >/dev/null 2>&1; check "tape out of bounds" 1 $?
printf '+++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++.' > /tmp/bf_test_a.bf
out=$(./bf /tmp/bf_test_a.bf 2>/dev/null)
check "hello A" "A" "$out"

# 既知シード (seed=42) の出力が固定値と一致
out=$(printf '*' | ./bf adachi.bf 2>/dev/null)
want='ツンデレキュートな感じで美味しかった…動画を闇市って言うの進出を投稿した。ゆかりさんが可愛く描けた。'
check "adachi.bf seed=42" "$want" "$out"

# train.bf が小さい入力で完走してカウントを出す
out=$(printf '今日はいい天気です。\nおはようございます！\n' | ./bf train.bf 2>/dev/null)
case "$out" in *==COUNTS==*) check "train.bf counts" 0 0 ;; *) check "train.bf counts" 0 1 ;; esac

# -v のときだけ steps が出る
err=$(printf '*' | ./bf adachi.bf 2>&1 >/dev/null)
check "no steps without -v" "" "$err"
err=$(printf '*' | ./bf -v adachi.bf 2>&1 >/dev/null)
case "$err" in *steps=*) check "steps with -v" 0 0 ;; *) check "steps with -v" 0 1 ;; esac

exit $fail
