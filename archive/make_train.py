import sys
sys.setrecursionlimit(10000)

# train.bf を生成するコンパイラ。学習そのものは train.bf がテープ上でやる。
#
# train.bf の仕様:
#   入力: UTF-8テキスト、1行1投稿（空白・タブは無視）
#   文は 。！？… で終わる。文ごとに「文 + タブ + 状態コード or X + 改行」を出力。
#   状態コード = 文末記号(。=0 ！=1 ？=2 …=3)*3 + 文体(です・ます=0 常体=1 中立=2)
#   X は不採用（バイト長36〜78外、ひらがななし、、が2つ以上、URL/メンション混じり
#   (: / @ を含む)、助詞で終わる、小さいかな・ー・、で始まる、文末記号なしで改行）
#   最後に ==COUNTS== に続けて開始状態カウント S と遷移カウント T を十進で出力。
#   カウントは十進5桁のセルで保持し、繰り上がりもBF上でやる。

# --- セル配置 ---
B = 0            # 現在のバイト
LEN = 1          # 文のバイト長
BAD = 2
HIRA = 3
TEN = 4          # 、の数
PREVSTATE = 5    # 0=なし, それ以外は状態+1
PUNCT = 6        # 文末記号index+1, 0=文末でない
REG = 7
STATE = 8
ACCEPT = 9
IDX = 10
F0, F1, F2 = 11, 12, 13   # 文の最初の3バイト
RING = list(range(14, 29))  # 直近15バイト
OUT = 29
TMPBASE = 40     # 一時セル（確保・解放スタック）
COUNTBASE = 200  # カウント: (開始12 + 遷移144) * 5桁
NCOUNT = 12 + 144

out = []
pos = 0
tmp_next = TMPBASE
tmp_free = []

def alloc():
    global tmp_next
    if tmp_free:
        return tmp_free.pop()
    c = tmp_next
    tmp_next += 1
    assert tmp_next < COUNTBASE, "一時セル不足"
    return c

def free(c):
    tmp_free.append(c)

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

def copy(src, dst):
    tmp = alloc()
    clear(dst); clear(tmp)
    goto(src); emit('['); add(dst, 1); add(tmp, 1); add(src, -1); goto(src); emit(']')
    goto(tmp); emit('['); add(src, 1); add(tmp, -1); goto(tmp); emit(']')
    free(tmp)

def if_eq(cell, const, body):
    """cell == const のとき body() を実行。cell は保存される。"""
    tmp = alloc(); flag = alloc()
    copy(cell, tmp); add(tmp, -const)
    setc(flag, 1)
    goto(tmp); emit('['); clear(flag); clear(tmp); goto(tmp); emit(']')
    goto(flag); emit('['); body(); clear(flag); goto(flag); emit(']')
    free(flag); free(tmp)

def if_flag(cell, body):
    """cell != 0 のとき body() を実行。cell は保存される。"""
    tmp = alloc()
    copy(cell, tmp)
    goto(tmp); emit('['); body(); clear(tmp); goto(tmp); emit(']')
    free(tmp)

def if_not_flag(cell, body):
    if_eq(cell, 0, body)

def print_str(s):
    for b in s.encode():
        setc(OUT, b); goto(OUT); emit('.')

def match_bytes(cells, bs, body):
    """cells の値が bs と全部一致したら body()。"""
    if not bs:
        body(); return
    if_eq(cells[0], bs[0], lambda: match_bytes(cells[1:], bs[1:], body))

def inc_count(i):
    """i番目のカウント（十進5桁）を1増やす。"""
    base = COUNTBASE + i * 5
    def digit(d):
        add(base + d, 1)
        if d < 4:
            def carry():
                clear(base + d)
                digit(d + 1)
            if_eq(base + d, 10, carry)
    digit(0)

def dispatch_inc():
    """IDX 番目のカウントを増やす。"""
    for i in range(NCOUNT):
        if_eq(IDX, i, lambda i=i: inc_count(i))

# --- 文の評価（文末記号を読んだ直後） ---
PUNCTS = ['。', '！', '？', '…']
CASUAL_LAST = 'だよねかなぞさわぜ'
PARTICLE_LAST = 'はがをにへともで'
SMALL_FIRST = 'ぁぃぅぇぉっゃゅょー、'

def last_char_cells():
    return RING[9:12]

def eval_sentence():
    # 文体判定: 既定は中立(2)、常体(1)、です・ます(0) の順に上書き
    setc(REG, 2)
    for ch in CASUAL_LAST:
        match_bytes(last_char_cells(), list(ch.encode()),
                    lambda: setc(REG, 1))
    match_bytes(last_char_cells(), list('す'.encode()), lambda: setc(REG, 0))
    match_bytes(RING[6:12], list('さい'.encode()), lambda: setc(REG, 0))
    match_bytes(RING[0:12], list('でしょう'.encode()), lambda: setc(REG, 0))
    # 採用判定
    setc(ACCEPT, 1)
    if_flag(BAD, lambda: clear(ACCEPT))
    if_not_flag(HIRA, lambda: clear(ACCEPT))
    lenok = alloc(); clear(lenok)
    for n in range(36, 79):
        if_eq(LEN, n, lambda: setc(lenok, 1))
    if_not_flag(lenok, lambda: clear(ACCEPT))
    free(lenok)
    for ch in PARTICLE_LAST:
        match_bytes(last_char_cells(), list(ch.encode()),
                    lambda: clear(ACCEPT))
    for ch in SMALL_FIRST:
        match_bytes([F0, F1, F2], list(ch.encode()),
                    lambda: clear(ACCEPT))
    # 状態 = (PUNCT-1)*3 + REG
    clear(STATE)
    for p in range(4):
        def set_state(p=p):
            copy(REG, STATE); add(STATE, p * 3)
        if_eq(PUNCT, p + 1, set_state)
    # 出力: タブ + (状態2桁 or X) + 改行
    print_str('\t')
    def print_state():
        # STATE は 0..11。十の位と一の位を出す
        tens = alloc(); ones = alloc()
        clear(tens); copy(STATE, ones)
        for _ in range(10):
            pass
        def ge10():
            setc(tens, 1); add(ones, -10)
        for v in (10, 11):
            if_eq(STATE, v, ge10)
        add(tens, 48); goto(tens); emit('.')
        add(ones, 48); goto(ones); emit('.')
        free(ones); free(tens)
    if_flag(ACCEPT, print_state)
    if_not_flag(ACCEPT, lambda: print_str('X'))
    print_str('\n')
    # カウント
    def count_it():
        # IDX = PREVSTATE==0 ? STATE : 12 + (PREVSTATE-1)*12 + STATE
        copy(STATE, IDX)
        if_flag(PREVSTATE, lambda: None)  # ダミー（下で分岐）
        prev = alloc(); copy(PREVSTATE, prev)
        def trans_idx():
            # IDX = 12 + (prev-1)*12 + STATE
            tmp = alloc(); copy(prev, tmp); add(tmp, -1)
            clear(IDX); add(IDX, 12)
            goto(tmp); emit('['); add(IDX, 12); add(tmp, -1); goto(tmp); emit(']')
            free(tmp)
            tmp2 = alloc(); copy(STATE, tmp2)
            goto(tmp2); emit('['); add(IDX, 1); add(tmp2, -1); goto(tmp2); emit(']')
            free(tmp2)
        if_flag(prev, trans_idx)
        free(prev)
        dispatch_inc()
        copy(STATE, PREVSTATE); add(PREVSTATE, 1)
    if_flag(ACCEPT, count_it)
    reset_sentence()

def reset_sentence():
    clear(LEN); clear(BAD); clear(HIRA); clear(TEN)
    clear(F0); clear(F1); clear(F2)

# --- 本体ループ ---
goto(B); emit(',')
goto(B); emit('[')
# 改行か？
is_nl = alloc(); clear(is_nl)
if_eq(B, 10, lambda: setc(is_nl, 1))
def on_newline():
    if_flag(LEN, lambda: print_str('\tX\n'))
    reset_sentence()
    clear(PREVSTATE)
if_flag(is_nl, on_newline)
def on_byte():
    # 空白・タブは無視
    skip = alloc(); clear(skip)
    if_eq(B, 32, lambda: setc(skip, 1))
    if_eq(B, 9, lambda: setc(skip, 1))
    def process():
        goto(B); emit('.')  # 文のバイトをそのまま出す
        # 最初の3バイトを保存
        if_eq(LEN, 0, lambda: copy(B, F0))
        if_eq(LEN, 1, lambda: copy(B, F1))
        if_eq(LEN, 2, lambda: copy(B, F2))
        add(LEN, 1)
        if_eq(LEN, 200, lambda: setc(BAD, 1))
        for bad_byte in (47, 58, 64):  # / : @
            if_eq(B, bad_byte, lambda: setc(BAD, 1))
        # リングをずらして現在バイトを入れる
        for i in range(14):
            copy(RING[i + 1], RING[i])
        copy(B, RING[14])
        # ひらがな検出: E3 81 xx / E3 82 xx (xx<=0x93) が U+3041〜U+3093
        def hira2():
            if_eq(RING[13], 0x81, lambda: setc(HIRA, 1))
            def hira3():
                for v in range(0x80, 0x94):
                    if_eq(RING[14], v, lambda: setc(HIRA, 1))
            if_eq(RING[13], 0x82, hira3)
        if_eq(RING[12], 0xE3, hira2)
        # 、検出
        def ten():
            add(TEN, 1)
            if_eq(TEN, 2, lambda: setc(BAD, 1))
        match_bytes(RING[12:15], list('、'.encode()), ten)
        # 文末記号検出
        clear(PUNCT)
        for p, ch in enumerate(PUNCTS):
            match_bytes(RING[12:15], list(ch.encode()),
                        lambda p=p: setc(PUNCT, p + 1))
        if_flag(PUNCT, eval_sentence)
    if_not_flag(skip, process)
    free(skip)
if_not_flag(is_nl, on_byte)
free(is_nl)
goto(B); emit(',')
goto(B); emit(']')
# EOF: 未完の文があれば X で閉じる
if_flag(LEN, lambda: print_str('\tX\n'))
# カウント出力
print_str('==COUNTS==\n')
for i in range(NCOUNT):
    if i < 12:
        print_str(f'S {i} ')
    else:
        j = i - 12
        print_str(f'T {j // 12} {j % 12} ')
    base = COUNTBASE + i * 5
    for d in range(4, -1, -1):
        add(base + d, 48); goto(base + d); emit('.')
    print_str('\n')

code = ''.join(out)
open('/home/hatch/workspace/brainfuck/train.bf', 'w').write(code)
print(len(code), 'bytes, tmp cells used up to', tmp_next)
