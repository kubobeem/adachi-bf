import json, math

# 文単位マルコフモデル（gen_clause.py）をbrainfuckにコンパイルする。
# 状態遷移・乱数・文の選択・出力は全部BFのテープ上で動く。
# 生成は2文: 投稿冒頭らしい文 -> 文体が合う遷移先の文。

m = json.load(open('/home/hatch/workspace/brainfuck/adachi_clause.json'))
STATES = m['states']
sidx = {s: i + 1 for i, s in enumerate(STATES)}
pool = m['pool']; START_N = m['start_n']; POOL_N = len(pool[STATES[0]])
start_states, trans = m['start_states'], m['trans']

STATE, RNG, TMP, IDX, CNT, MATCHED, CTR, SCR = range(8)
FLAG0, SCR0, FLAG1, SCR1, FLAG2, SCR2, FLAG3, SCR3, TMP3, OUT = range(8, 18)
PREV_IDX, STEP, FIRST = range(18, 21)

out = []
pos = 0

def goto(i):
    global pos
    out.append('>' * (i - pos) if i > pos else '<' * (pos - i))
    pos = i

def emit(s):
    out.append(s)

def clear(c):
    goto(c); emit('[-]')

def add(c, n):
    if n:
        goto(c); emit('+' * n if n > 0 else '-' * (-n))

def setc(c, n):
    clear(c); add(c, n)

def add_fast(c, d):
    # 符号付きデルタを乗算ループで足す（コード長最小化）
    if d == 0:
        return
    sign = 1 if d > 0 else -1
    a_d = abs(d)
    best = (a_d, None)
    for a in range(2, 20):
        b = a_d // a
        r = a_d - a * b
        cost = a + b + r + 12
        if cost < best[0]:
            best = (cost, (a, b, r))
    if best[1] is None:
        add(c, d); return
    a, b, r = best[1]
    setc(CTR, a)
    goto(CTR); emit('['); add(c, sign * b); add(CTR, -1); goto(CTR); emit(']')
    add(c, sign * r)

def set_fast(c, n):
    clear(c); add_fast(c, n)

def copy(src, dst, tmp):
    clear(dst); clear(tmp)
    goto(src); emit('['); add(dst, 1); add(tmp, 1); add(src, -1); goto(src); emit(']')
    goto(tmp); emit('['); add(src, 1); add(tmp, -1); goto(tmp); emit(']')

def if_zero(cell, body, flag, scr):
    setc(flag, 1); clear(scr)
    goto(cell); emit('['); clear(flag); add(scr, 1); add(cell, -1); goto(cell); emit(']')
    goto(scr); emit('['); add(cell, 1); add(scr, -1); goto(scr); emit(']')
    goto(flag); emit('['); body(); clear(flag); goto(flag); emit(']')

def print_str(s):
    prev = None
    for b in s.encode():
        if prev is None:
            set_fast(OUT, b)
        else:
            d = (b - prev) % 256
            if d > 128:
                d -= 256
            add_fast(OUT, d)
        goto(OUT); emit('.')
        prev = b

def rng_next():
    copy(RNG, TMP3, SCR); clear(RNG)
    goto(TMP3); emit('['); add(RNG, 73); add(TMP3, -1); goto(TMP3); emit(']')
    add(RNG, 41)

def pick(k):
    # IDX = (RNG >> 3) % k。呼ぶたびに定数を混ぜて相関を崩す。
    add(RNG, 97)
    copy(RNG, CNT, SCR); clear(IDX); clear(TMP3)
    goto(CNT); emit('[')
    add(CNT, -1); add(TMP3, 1)
    copy(TMP3, MATCHED, SCR); add(MATCHED, -8)
    def inc():
        clear(TMP3); add(IDX, 1)
    if_zero(MATCHED, inc, FLAG3, SCR3)
    goto(CNT); emit(']')
    copy(IDX, CNT, SCR); clear(IDX)
    goto(CNT); emit('[')
    add(CNT, -1); add(IDX, 1)
    copy(IDX, TMP3, SCR); add(TMP3, -k)
    if_zero(TMP3, lambda: clear(IDX), FLAG3, SCR3)
    goto(CNT); emit(']')

def slots(counter, k=16):
    items = sorted(counter.items(), key=lambda x: -x[1]) or [('。P', 1)]
    total = sum(n for _, n in items) or 1
    out = []
    for t, n in items:
        out += [t] * max(1, round(n / total * k))
    out = out[:k]
    while len(out) < k:
        out.append(out[-1])
    return out

def choose_state(counter):
    sl = slots(counter)
    pick(len(sl))
    copy(IDX, CNT, SCR)
    for j, st in enumerate(sl):
        if j:
            add(CNT, -1)
        def body(st=st):
            setc(STATE, sidx[st])
        if_zero(CNT, body, FLAG2, SCR2)

def dispatch_pool(pool):
    # STATEで状態を、IDXで文を選んで出力する
    copy(STATE, TMP, SCR)
    for st in STATES:
        add(TMP, -1)
        def branch(st=st):
            copy(IDX, CNT, SCR)
            for j, sent in enumerate(pool[st]):
                if j:
                    add(CNT, -1)
                def body(sent=sent):
                    print_str(sent)
                if_zero(CNT, body, FLAG1, SCR1)
        if_zero(TMP, branch, FLAG0, SCR0)

# --- 生成本体: 3文ループ。プールdispatchは1回だけ埋め込む ---
def sub_cell(dst, src):
    copy(src, CNT, SCR)
    goto(CNT); emit('['); add(dst, -1); add(CNT, -1); goto(CNT); emit(']')

goto(RNG); emit(',')
rng_next(); rng_next()
choose_state(start_states)
setc(PREV_IDX, 255); setc(FIRST, 1); setc(STEP, 3)
goto(STEP); emit('['); add(STEP, -1)
# 1文目はプール前半（冒頭文）から、以降は全体から選ぶ
copy(FIRST, TMP, SCR)
def whole():
    rng_next(); pick(POOL_N)
if_zero(TMP, whole, FLAG0, SCR0)
copy(FIRST, TMP, SCR); add(TMP, -1)
def half():
    rng_next(); pick(START_N)
    clear(FIRST)
if_zero(TMP, half, FLAG0, SCR0)
# 直前と同じ文なら1つずらす
copy(IDX, TMP, SCR); sub_cell(TMP, PREV_IDX)
def bump():
    add(IDX, 1)
    copy(IDX, TMP3, SCR); add(TMP3, -POOL_N)
    if_zero(TMP3, lambda: clear(IDX), FLAG2, SCR2)
if_zero(TMP, bump, FLAG0, SCR0)
copy(IDX, PREV_IDX, SCR)
dispatch_pool(pool)
# 次の状態へ遷移
copy(STATE, TMP, SCR)
for st in STATES:
    add(TMP, -1)
    def branch2(st=st):
        rng_next(); choose_state(trans[st])
    if_zero(TMP, branch2, FLAG0, SCR0)
goto(STEP); emit(']')
print_str('\n')

code = ''.join(out)
open('/home/hatch/workspace/brainfuck/adachi.bf', 'w').write(code)
print(len(code), 'bytes')
