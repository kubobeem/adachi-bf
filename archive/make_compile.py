import sys
sys.setrecursionlimit(10000)

# compile.bf を生成するコンパイラ。選抜と生成器コードの出力自体は
# compile.bf がテープ上でやる（make_train.py -> train.bf と同じ関係）。
#
# compile.bf の仕様:
#   入力: train.bf の出力（文 + タブ + 状態コード or X、最後に ==COUNTS== と
#         S/T カウント。カウント行の順序は train.bf の固定順を前提にする）
#   出力: 生成器 adachi_new.bf（シード1バイト入力、3文出力）
#
# 選抜（ストリーミング、状態ごとに上限128文）:
#   文字種フィルタ（先頭バイト判定 + 「」・〜等の除外、…/！/？は正確に判定）、
#   接続詞始まり・悪しき部分文字列・同じ文字3連続・文中の… を除外。
#   スコア = 文末の形+3 / バイト長<=72で+2 / 読点条件+1（train側で保証）/
#            足立レイらしい語彙の出現ごとに+2。
#   閾値は文体ごと（です・ます6 / 常体3 / 中立4）。頻出状態は間引き
#   （stride）してコーパス全体から拾う。重複文の除去はしない。
#
# 生成器の構造（出力順と実行順のずれを吸収する）:
#   選抜した文のdispatch表を先に流し出力し、カウントを読んだ後に
#   開始/遷移の選択コードを出す。生成器は4回ループし、1回目は状態未定
#   （STATE=0）で何も出さず開始状態を決め、2〜4回目で3文出す。
#   遷移/開始の16スロットはカウント順位ベースの近似（比例配分ではない）。
#   文体が合わない遷移（同じ文体か中立以外）と、プールが空の状態は除外。

KEYS = ('足立', 'ロボット', 'ゆかり', 'ニコニコ', '動画', '歌', '可愛',
        'かわい', 'イタコ', '誕生日', 'イラスト', '投稿', '東京地方', '予想',
        '占い', 'ゲーム', '美味', 'おいし', '頑張', '一緒', '明日', '今日', '最近')
CONN = ('でも', 'そして', 'だから', 'それで', 'あと', 'また', 'ちなみに',
        'ところで', 'しかも', 'つまり', '要するに', 'それから', 'すると',
        'なのに', 'けれど', 'けど')
BADW = ('みたいなだ', 'ってる', 'とか', 'なんか', 'やつ', 'ことだ', 'ものだ')
BADC = '「」『』【】・〜゛゜〰〽'
ENDINGS = ('した', 'する', 'いる', 'ある', 'です', 'ます', 'ない', 'たい',
           'れる', 'った', 'でした', 'ました', 'ください', 'しょう', 'だ', 'い')
QUOTA = 128
TH = [6, 3, 4] * 4
STRIDE = [3, 1, 3, 2, 1, 2, 1, 1, 1, 1, 4, 2]
RANK_COUNTS = {
    0: [16], 1: [16], 2: [9, 7], 3: [6, 5, 5], 4: [5, 4, 4, 3],
    5: [4, 4, 3, 3, 2], 6: [4, 3, 3, 2, 2, 2], 7: [3, 3, 2, 2, 2, 2, 2],
    8: [3, 2, 2, 2, 2, 2, 2, 1],
}
RANK_COUNTS_DEFAULT = [3, 3, 2, 2, 2, 1, 1, 1, 1]


class Emitter:
    def __init__(self, scratch_base, scratch_limit, pools=None):
        self.out = []
        self.pos = 0
        self.scratch_limit = scratch_limit
        self.tmp_next = scratch_base
        self.pools = pools or [(scratch_base, scratch_limit)]
        self.pool_next = [a for a, _ in self.pools]
        self.tmp_free = []
        self.open_stack = []

    def alloc(self, target=None):
        # goto距離がコードサイズになるので、対象セルの近くの一時セルを取る
        if target is None:
            target = self.pos
        cands = list(self.tmp_free)
        for i, (a, b) in enumerate(self.pools):
            if self.pool_next[i] <= b:
                cands.append(self.pool_next[i])
        assert cands, "一時セル不足"
        c = min(cands, key=lambda x: abs(x - target))
        if c in self.tmp_free:
            self.tmp_free.remove(c)
        else:
            for i, (a, b) in enumerate(self.pools):
                if self.pool_next[i] == c:
                    self.pool_next[i] += 1
                    self.tmp_next = max(self.tmp_next, c)
                    break
        return c

    def free(self, c):
        self.tmp_free.append(c)

    def goto(self, i):
        if i > self.pos:
            self.out.append('>' * (i - self.pos))
        elif i < self.pos:
            self.out.append('<' * (self.pos - i))
        self.pos = i

    def emit(self, s):
        self.out.append(s)

    def take(self):
        s = ''.join(self.out)
        self.out = []
        return s

    def clear(self, c):
        self.goto(c); self.emit('[-]')

    def add(self, c, n):
        if n:
            self.goto(c)
            self.emit('+' * n if n > 0 else '-' * (-n))

    def setc(self, c, n):
        self.clear(c); self.add(c, n)

    def copy(self, src, dst):
        assert src != dst
        tmp = self.alloc(src)
        self.clear(dst); self.clear(tmp)
        self.goto(src); self.emit('[')
        self.add(dst, 1); self.add(tmp, 1); self.add(src, -1)
        self.goto(src); self.emit(']')
        self.goto(tmp); self.emit('[')
        self.add(src, 1); self.add(tmp, -1)
        self.goto(tmp); self.emit(']')
        self.free(tmp)

    def add_cell(self, dst, src):
        cnt = self.alloc(src)
        self.copy(src, cnt)
        self.goto(cnt); self.emit('[')
        self.add(dst, 1); self.add(cnt, -1)
        self.goto(cnt); self.emit(']')
        self.free(cnt)

    def sub_cell(self, dst, src):
        cnt = self.alloc(src)
        self.copy(src, cnt)
        self.goto(cnt); self.emit('[')
        self.add(dst, -1); self.add(cnt, -1)
        self.goto(cnt); self.emit(']')
        self.free(cnt)

    def if_eq_open(self, cell, const, tmp=None, flag=None):
        own_tmp = tmp is None
        own_flag = flag is None
        if own_tmp:
            tmp = self.alloc(cell)
        if own_flag:
            flag = self.alloc(cell)
        self.copy(cell, tmp)
        self.add(tmp, -const)
        self.setc(flag, 1)
        self.goto(tmp); self.emit('[')
        self.clear(flag); self.clear(tmp)
        self.goto(tmp); self.emit(']')
        self.goto(flag); self.emit('[')
        self.open_stack.append(('eq', tmp, flag, own_tmp, own_flag))

    def if_flag_open(self, cell, tmp=None):
        own_tmp = tmp is None
        if own_tmp:
            tmp = self.alloc(cell)
        self.copy(cell, tmp)
        self.goto(tmp); self.emit('[')
        self.open_stack.append(('flag', tmp, None, own_tmp, False))

    def if_close(self):
        kind, tmp, flag, own_tmp, own_flag = self.open_stack.pop()
        if kind == 'eq':
            self.clear(flag)
            self.goto(flag); self.emit(']')
            if own_flag:
                self.free(flag)
            if own_tmp:
                self.free(tmp)
        else:
            self.clear(tmp)
            self.goto(tmp); self.emit(']')
            if own_tmp:
                self.free(tmp)

    def if_eq(self, cell, const, body):
        self.if_eq_open(cell, const)
        body()
        self.if_close()

    def if_flag(self, cell, body):
        self.if_flag_open(cell)
        body()
        self.if_close()

    def if_not(self, cell, body):
        self.if_eq(cell, 0, body)

    def if_eq_cell(self, a, b, body):
        tmp = self.alloc(a)
        self.copy(a, tmp)
        self.sub_cell(tmp, b)
        self.if_eq(tmp, 0, body)
        self.free(tmp)

    def if_le(self, cell, k, body):
        tmp = self.alloc(cell); ctr = self.alloc(cell); flag = self.alloc(cell)
        self.copy(cell, tmp)
        self.setc(ctr, k + 1)
        self.clear(flag)
        self.goto(ctr); self.emit('[')
        self.add(ctr, -1)
        def hit():
            self.setc(flag, 1)
            self.clear(ctr)
        self.if_eq(tmp, 0, hit)
        self.add(tmp, -1)
        self.goto(ctr); self.emit(']')
        self.if_flag(flag, body)
        self.free(flag); self.free(ctr); self.free(tmp)

    def if_ge(self, cell, k, body):
        if k <= 0:
            body(); return
        flag = self.alloc(cell)
        self.clear(flag)
        self.if_le(cell, k - 1, lambda: self.setc(flag, 1))
        self.if_not(flag, body)
        self.free(flag)

    def if_lt_cell(self, a, b, body):
        diff = self.alloc(a); flag = self.alloc(a)
        self.copy(b, diff)
        self.sub_cell(diff, a)
        self.clear(flag)
        self.if_le(diff, 100, lambda: self.setc(flag, 1))
        self.if_flag(diff, lambda: self.if_flag(flag, body))
        self.free(flag); self.free(diff)

    def match_bytes(self, cells, bs, body):
        if not bs:
            body(); return
        self.if_eq(cells[0], bs[0],
                   lambda: self.match_bytes(cells[1:], bs[1:], body))


# 生成器側テンプレート。セル:
# 0 STATE(0=未定,1..12) 1 RNG 2 IDX 3 REMAIN 4 PRINTED 5 ITER 6 PREV
# 7 OUT 8 TMP 9 CNT 10 TMP3 11 OLD 12..19 外側条件用固定tmp/flag 20.. 一時
G_STATE, G_RNG, G_IDX, G_REMAIN, G_PRINTED, G_ITER, G_PREV, G_OUT = range(8)
G_TMP, G_CNT, G_TMP3, G_OLD = 8, 9, 10, 11
G_F1, G_T1, G_F2, G_T2, G_F3, G_T3, G_OFLAG, G_OTMP = range(12, 20)


def gen_rng_next(e):
    e.copy(G_RNG, G_TMP3)
    e.clear(G_RNG)
    e.goto(G_TMP3); e.emit('[')
    e.add(G_RNG, 73); e.add(G_TMP3, -1)
    e.goto(G_TMP3); e.emit(']')
    e.add(G_RNG, 41)


def build_gen_templates():
    t = {}
    e = Emitter(20, 60)
    e.goto(G_RNG); e.emit(',')
    gen_rng_next(e); gen_rng_next(e)
    e.clear(G_STATE); e.clear(G_IDX)
    e.clear(G_PREV); e.add(G_PREV, -1)
    e.setc(G_ITER, 4)
    e.goto(G_ITER); e.emit('[')
    e.add(G_ITER, -1)
    e.copy(G_IDX, G_REMAIN); e.add(G_REMAIN, 1)
    e.clear(G_PRINTED)
    e.goto(0)
    t['header'] = e.take()

    t['entry_pre'] = []
    for s in range(12):
        e = Emitter(20, 60)
        e.copy(G_STATE, G_TMP)
        e.add(G_TMP, -(s + 1))
        e.if_eq_open(G_TMP, 0, tmp=G_T1, flag=G_F1)
        e.add(G_REMAIN, -1)
        e.if_eq_open(G_REMAIN, 0, tmp=G_T2, flag=G_F2)
        e.if_eq_open(G_PRINTED, 0, tmp=G_T3, flag=G_F3)
        e.goto(G_OUT); e.emit('[-]')
        t['entry_pre'].append(e.take())
        if s == 0:
            e.add(G_PRINTED, 1)
            e.if_close(); e.if_close(); e.if_close()
            e.goto(0)
            t['entry_post'] = e.take()

    e = Emitter(20, 60)
    e.copy(G_STATE, G_OLD)
    e.goto(0)
    t['tail_start'] = e.take()
    t['old_pre'] = []
    for s in range(13):
        e = Emitter(20, 60)
        e.if_eq_open(G_OLD, s, tmp=G_OTMP, flag=G_OFLAG)
        e.goto(0)
        t['old_pre'].append(e.take())
        if s == 0:
            e.if_close()
            e.goto(0)
            t['old_post'] = e.take()

    e = Emitter(20, 60)
    gen_rng_next(e)
    e.add(G_RNG, 97)
    e.copy(G_RNG, G_CNT)
    e.clear(G_IDX); e.clear(G_TMP3)
    e.goto(G_CNT); e.emit('[')
    e.add(G_CNT, -1); e.add(G_TMP3, 1)
    def inc16():
        e.clear(G_TMP3); e.add(G_IDX, 1)
    e.if_eq(G_TMP3, 16, inc16)
    e.goto(G_CNT); e.emit(']')
    e.copy(G_IDX, G_CNT)
    e.goto(0)
    t['choose_header'] = e.take()

    e = Emitter(20, 60)
    e.if_eq_open(G_CNT, 0, tmp=G_T1, flag=G_F1)
    e.clear(G_STATE)
    e.goto(G_STATE)
    t['slot_pre'] = e.take()
    e.if_close()
    e.add(G_CNT, -1)
    e.goto(0)
    t['slot_post'] = e.take()

    t['pick_pre'] = []
    for s in range(12):
        e = Emitter(20, 60)
        e.if_eq_open(G_STATE, s + 1, tmp=G_OTMP, flag=G_OFLAG)
        gen_rng_next(e)
        e.add(G_RNG, 97)
        e.copy(G_RNG, G_CNT)
        e.clear(G_IDX); e.clear(G_TMP3)
        e.goto(G_CNT); e.emit('[')
        e.add(G_CNT, -1); e.add(G_TMP3, 1)
        e.if_eq_open(G_TMP3, 2)
        e.clear(G_TMP3); e.add(G_IDX, 1)
        e.copy(G_IDX, G_TMP)
        e.goto(G_TMP)
        t['pick_pre'].append(e.take())
        if s == 0:
            e.if_eq(G_TMP, 0, lambda: e.clear(G_IDX))
            e.if_close()
            e.goto(G_CNT); e.emit(']')
            e.copy(G_IDX, G_TMP)
            e.sub_cell(G_TMP, G_PREV)
            e.if_eq_open(G_TMP, 0, tmp=G_T1, flag=G_F1)
            e.add(G_IDX, 1)
            e.copy(G_IDX, G_TMP)
            e.goto(G_TMP)
            t['pick_mid'] = e.take()
            e.if_eq(G_TMP, 0, lambda: e.clear(G_IDX))
            e.if_close()
            e.if_close()
            e.goto(0)
            t['pick_post'] = e.take()

    e = Emitter(20, 60)
    e.copy(G_IDX, G_PREV)
    e.goto(G_ITER); e.emit(']')
    e.setc(G_OUT, 10)
    e.goto(G_OUT); e.emit('.')
    e.goto(0)
    t['footer'] = e.take()
    return t


# compile.bf 本体セル配置
B = 0
LEN, BAD, SCORE, STATE, SELECT, PHASE, ELLIPSIS = range(1, 8)
OKF, ENDF, RUN, ISTAB, ISNL, ISX, ISCOUNTS = range(10, 17)
DIG = list(range(17, 22))
BUF = list(range(26, 106))
RING = list(range(106, 121))
PREV, OUTC, DIFF, NEG = 121, 122, 123, 124
POOLCNT = list(range(175, 187))
STRIDECNT = list(range(187, 199))
SWEIGHT = list(range(199, 211))
W = list(range(211, 223))
SID = list(range(223, 235))
RANKSEQ = list(range(235, 251))
TMPW, VAL, NZ = 251, 252, 253
TWEIGHT = list(range(304, 448))

T = build_gen_templates()
e = Emitter(125, 303, pools=[(125, 174), (254, 303)])


def print_str(s):
    prev = None
    for b in s.encode():
        if prev is None:
            e.setc(OUTC, b)
        else:
            e.add(OUTC, b - prev)
        e.goto(OUTC); e.emit('.')
        prev = b


def print_repeat(ch, value_cell):
    e.setc(OUTC, ord(ch))
    cnt = e.alloc()
    e.copy(value_cell, cnt)
    e.goto(cnt); e.emit('[')
    e.goto(OUTC); e.emit('.')
    e.add(cnt, -1)
    e.goto(cnt); e.emit(']')
    e.free(cnt)


def reset_sentence():
    for c in (LEN, BAD, SCORE, PHASE, ELLIPSIS, SELECT):
        e.clear(c)
    for c in BUF:
        e.clear(c)
    for c in RING:
        e.clear(c)


def process_byte():
    for i in range(80):
        e.if_eq(LEN, i, lambda i=i: e.copy(B, BUF[i]))
    for i in range(14):
        e.copy(RING[i + 1], RING[i])
    e.copy(B, RING[14])
    for w in KEYS:
        bs = w.encode()
        e.match_bytes(RING[15 - len(bs):], bs, lambda: e.add(SCORE, 2))
    for w in BADW:
        bs = w.encode()
        e.match_bytes(RING[15 - len(bs):], bs, lambda: e.setc(BAD, 1))
    for ch in BADC:
        e.match_bytes(RING[12:15], list(ch.encode()),
                      lambda: e.setc(BAD, 1))
    e.match_bytes(RING[12:15], list('…'.encode()),
                  lambda: e.add(ELLIPSIS, 1))
    def char_done():
        def lead226():
            e.clear(OKF)
            e.match_bytes(RING[12:15], list('…'.encode()),
                          lambda: e.setc(OKF, 1))
            e.if_not(OKF, lambda: e.setc(BAD, 1))
        e.if_eq(RING[12], 226, lead226)
        def lead239():
            e.clear(OKF)
            e.match_bytes(RING[12:15], list('！'.encode()),
                          lambda: e.setc(OKF, 1))
            e.match_bytes(RING[12:15], list('？'.encode()),
                          lambda: e.setc(OKF, 1))
            e.if_not(OKF, lambda: e.setc(BAD, 1))
        e.if_eq(RING[12], 239, lead239)
    e.if_eq(PHASE, 2, char_done)
    def lead_check():
        e.clear(OKF)
        for v in (226, 227, 228, 229, 230, 231, 232, 233, 239):
            e.if_eq(B, v, lambda: e.setc(OKF, 1))
        e.if_not(OKF, lambda: e.setc(BAD, 1))
    e.if_eq(PHASE, 0, lead_check)
    e.add(PHASE, 1)
    e.if_eq(PHASE, 3, lambda: e.clear(PHASE))
    full = e.alloc()
    e.clear(full)
    e.if_eq(LEN, 200, lambda: e.setc(full, 1))
    e.if_not(full, lambda: e.add(LEN, 1))
    e.if_flag(full, lambda: e.setc(BAD, 1))
    e.free(full)


def emit_entry():
    for s in range(12):
        e.if_eq(STATE, s, lambda s=s: print_str(T['entry_pre'][s]))
    e.clear(PREV)
    for i in range(80):
        def byte_code(i=i):
            e.copy(BUF[i], DIFF)
            e.sub_cell(DIFF, PREV)
            le = e.alloc()
            e.clear(le)
            e.if_le(DIFF, 128, lambda: e.setc(le, 1))
            e.if_flag(le, lambda: print_repeat('+', DIFF))
            def neg():
                e.clear(NEG)
                e.sub_cell(NEG, DIFF)
                print_repeat('-', NEG)
            e.if_not(le, neg)
            e.free(le)
            print_str('.')
            e.copy(BUF[i], PREV)
        e.if_flag(BUF[i], byte_code)
    print_str(T['entry_post'])


def evaluate():
    for w in CONN:
        bs = w.encode()
        e.match_bytes(BUF[:len(bs)], bs, lambda: e.setc(BAD, 1))
    for p in range(22):
        i = 3 * p
        pairs = [(i, i + 3), (i + 1, i + 4), (i + 2, i + 5),
                 (i, i + 6), (i + 1, i + 7), (i + 2, i + 8)]
        def nest(k, pairs=pairs):
            if k == len(pairs):
                e.setc(BAD, 1)
                return
            a, b = pairs[k]
            e.if_eq_cell(BUF[a], BUF[b], lambda: nest(k + 1))
        e.if_flag(BUF[i], lambda nest=nest: nest(0))
    e.clear(OKF)
    e.match_bytes(RING[12:15], list('…'.encode()), lambda: e.setc(OKF, 1))
    e.if_eq(ELLIPSIS, 1, lambda: e.if_not(OKF, lambda: e.setc(BAD, 1)))
    e.if_ge(ELLIPSIS, 2, lambda: e.setc(BAD, 1))
    e.clear(ENDF)
    for pat in ENDINGS:
        bs = pat.encode()
        e.match_bytes(RING[12 - len(bs):12], bs, lambda: e.setc(ENDF, 1))
    e.if_flag(ENDF, lambda: e.add(SCORE, 3))
    e.if_le(LEN, 72, lambda: e.add(SCORE, 2))
    e.add(SCORE, 1)
    e.clear(SELECT)
    for s in range(12):
        def per_state(s=s):
            qual = e.alloc()
            e.clear(qual)
            e.if_ge(SCORE, TH[s], lambda: e.setc(qual, 1))
            def qualified():
                acc = e.alloc()
                e.clear(acc)
                e.if_eq(STRIDECNT[s], 0, lambda: e.setc(acc, 1))
                e.add(STRIDECNT[s], 1)
                e.if_eq(STRIDECNT[s], STRIDE[s],
                        lambda: e.clear(STRIDECNT[s]))
                def accepted():
                    full = e.alloc()
                    e.clear(full)
                    e.if_eq(POOLCNT[s], QUOTA, lambda: e.setc(full, 1))
                    def take():
                        e.setc(SELECT, 1)
                        e.add(POOLCNT[s], 1)
                    e.if_not(full, take)
                    e.free(full)
                e.if_flag(acc, accepted)
                e.free(acc)
            e.if_flag(qual, lambda: e.if_not(BAD, qualified))
            e.free(qual)
        e.if_eq(STATE, s, per_state)
    e.if_flag(SELECT, emit_entry)


def read_discard(n):
    for _ in range(n):
        e.goto(B); e.emit(',')


def read_digit(cell):
    e.goto(B); e.emit(',')
    e.copy(B, cell)
    e.add(cell, -48)


def parse_counts():
    for i in range(12):
        read_discard(len(f'S {i} '))
        for d in DIG:
            read_digit(d)
        read_discard(1)
        cell = SWEIGHT[i]
        e.clear(cell)
        def compute(cell=cell):
            cnt = e.alloc()
            e.copy(DIG[1], cnt)
            e.goto(cnt); e.emit('[')
            e.add(cell, 16); e.add(cnt, -1)
            e.goto(cnt); e.emit(']')
            e.free(cnt)
            e.add_cell(cell, DIG[2])
            # c//2 を足す（100の位は約1.56倍）
            half = e.alloc()
            e.clear(half)
            e.copy(DIG[2], cnt)
            e.goto(cnt); e.emit('[')
            e.add(cnt, -1)
            def half_inc(cnt=cnt, half=half):
                e.add(half, 1)
                e.add(cnt, -1)
            e.if_flag(cnt, half_inc)
            e.goto(cnt); e.emit(']')
            e.add_cell(cell, half)
            e.free(half)
            carry = e.alloc()
            e.clear(carry)
            e.if_ge(DIG[3], 7, lambda: e.setc(carry, 1))
            e.if_eq(DIG[3], 6,
                    lambda: e.if_ge(DIG[4], 4, lambda: e.setc(carry, 1)))
            e.if_flag(carry, lambda: e.add(cell, 1))
            e.free(carry)
            e.if_ge(cell, 101, lambda: e.setc(cell, 100))
        e.if_flag(DIG[0], lambda cell=cell: e.setc(cell, 100))
        e.if_not(DIG[0], compute)
    for i in range(12):
        for j in range(12):
            read_discard(len(f'T {i} {j} '))
            for d in DIG:
                read_digit(d)
            read_discard(1)
            cell = TWEIGHT[i * 12 + j]
            e.clear(cell)
            cnt = e.alloc()
            e.copy(DIG[3], cnt)
            e.goto(cnt); e.emit('[')
            e.add(cell, 10); e.add(cnt, -1)
            e.goto(cnt); e.emit(']')
            e.free(cnt)
            e.add_cell(cell, DIG[4])
            for d in DIG[:3]:
                e.if_flag(d, lambda cell=cell: e.setc(cell, 100))


def emit_choose_state(weight_cells, from_reg):
    for i in range(12):
        e.copy(weight_cells[i], W[i])
        e.if_eq(POOLCNT[i], 0, lambda i=i: e.clear(W[i]))
        if from_reg is not None and i % 3 not in (from_reg, 2):
            e.clear(W[i])
        e.setc(SID[i], i)
    for end in range(11, 0, -1):
        for j in range(end):
            lt = e.alloc()
            e.clear(lt)
            e.if_lt_cell(W[j], W[j + 1], lambda: e.setc(lt, 1))
            def swap(j=j):
                e.copy(W[j], TMPW)
                e.copy(W[j + 1], W[j])
                e.copy(TMPW, W[j + 1])
                e.copy(SID[j], TMPW)
                e.copy(SID[j + 1], SID[j])
                e.copy(TMPW, SID[j + 1])
            e.if_flag(lt, swap)
            e.free(lt)
    e.clear(NZ)
    for i in range(12):
        e.if_flag(W[i], lambda: e.add(NZ, 1))
    for nz in range(13):
        counts = RANK_COUNTS.get(nz, RANK_COUNTS_DEFAULT)
        ranks = []
        for r, c in enumerate(counts):
            ranks += [r] * c
        assert len(ranks) == 16
        def set_ranks(ranks=ranks):
            for slot, r in enumerate(ranks):
                e.setc(RANKSEQ[slot], r)
        e.if_eq(NZ, nz, set_ranks)
    print_str(T['choose_header'])
    for slot in range(16):
        print_str(T['slot_pre'])
        for r in range(12):
            e.if_eq(RANKSEQ[slot], r, lambda r=r: e.copy(SID[r], VAL))
        e.add(VAL, 1)
        print_repeat('+', VAL)
        print_str(T['slot_post'])


def emit_tail():
    print_str(T['tail_start'])
    print_str(T['old_pre'][0])
    emit_choose_state(SWEIGHT, None)
    print_str(T['old_post'])
    for s in range(12):
        print_str(T['old_pre'][s + 1])
        emit_choose_state(TWEIGHT[s * 12:(s + 1) * 12], s % 3)
        print_str(T['old_post'])
    for s in range(12):
        print_str(T['pick_pre'][s])
        print_repeat('-', POOLCNT[s])
        print_str(T['pick_mid'])
        print_repeat('-', POOLCNT[s])
        print_str(T['pick_post'])
    print_str(T['footer'])


def tab_handler():
    e.goto(B); e.emit(',')
    e.clear(ISX)
    e.if_eq(B, ord('X'), lambda: e.setc(ISX, 1))
    def rejected():
        read_discard(1)
        reset_sentence()
    e.if_flag(ISX, rejected)
    def accepted():
        e.copy(B, DIG[0]); e.add(DIG[0], -48)
        read_digit(DIG[1])
        read_discard(1)
        e.clear(STATE)
        cnt = e.alloc()
        e.copy(DIG[0], cnt)
        e.goto(cnt); e.emit('[')
        e.add(STATE, 10); e.add(cnt, -1)
        e.goto(cnt); e.emit(']')
        e.free(cnt)
        e.add_cell(STATE, DIG[1])
        evaluate()
        reset_sentence()
    e.if_not(ISX, accepted)


def newline_handler():
    e.clear(ISCOUNTS)
    def check():
        e.match_bytes(BUF[:10], list(b'==COUNTS=='),
                      lambda: e.setc(ISCOUNTS, 1))
    e.if_eq(LEN, 10, check)
    def counts():
        parse_counts()
        e.clear(RUN)
    e.if_flag(ISCOUNTS, counts)
    e.if_not(ISCOUNTS, reset_sentence)


def main():
    print_str(T['header'])
    reset_sentence()
    e.setc(RUN, 1)
    e.goto(RUN); e.emit('[')
    e.goto(B); e.emit(',')
    e.if_eq(B, 0, lambda: e.clear(RUN))
    def process():
        e.clear(ISTAB); e.clear(ISNL)
        e.if_eq(B, 9, lambda: e.setc(ISTAB, 1))
        e.if_eq(B, 10, lambda: e.setc(ISNL, 1))
        e.if_flag(ISTAB, tab_handler)
        e.if_flag(ISNL, newline_handler)
        e.if_not(ISTAB, lambda: e.if_not(ISNL, process_byte))
    e.if_flag(RUN, process)
    e.goto(RUN); e.emit(']')
    emit_tail()
    code = e.take()
    open('/home/hatch/workspace/brainfuck/compile.bf', 'w').write(code)
    print(len(code), 'bytes, tmp cells used up to', e.tmp_next)


if __name__ == '__main__':
    main()
