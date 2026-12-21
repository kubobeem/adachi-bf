import json, re, collections

# 足立レイ投稿から「文」単位のマルコフモデルを学習する。
# 文節単位だと繋ぎが崩れるので、完結した文を2つ繋ぐ形にした。
# 状態 = (文末記号, 文体) 文体は P=です・ます / C=常体 / N=中立。
# 遷移は文体が合うもの（同じ文体か中立）だけに絞る。

d = json.load(open('/home/hatch/workspace/brainfuck/adachi.json'))
posts = []
for x in d:
    t = x.get('text') or ''
    t = re.sub(r'https?://\S+', '', t)
    t = re.sub(r'@\w+', '', t)
    t = re.sub(r'\s+', '', t).strip()
    if t:
        posts.append(t)

CHARSET = re.compile(r'^[ぁ-んァ-ヶ一-龠々ー、。！？…]+$')
CONN = ('でも', 'そして', 'だから', 'それで', 'あと', 'また', 'ちなみに',
        'ところで', 'しかも', 'つまり', '要するに', 'それから', 'すると',
        'なのに', 'けれど', 'けど')

def ok(s):
    core = s.rstrip('。！？…')
    if not (12 <= len(s) <= 26):
        return False
    if not CHARSET.match(s):
        return False
    if not re.search(r'[ぁ-ん]', core):
        return False
    if re.match(r'^[ぁぃぅぇぉっゃゅょー、。]', s):
        return False
    if re.search(r'(.)\1\1', s):
        return False
    if re.search(r'(.{2,3})\1\1', s):
        return False
    if s.count('、') > 1:
        return False
    if core[-1] in 'はがをにへともで':
        return False
    if '…' in core:
        return False
    if re.search(r'(みたいなだ|ってる|とか|なんか|やつ|ことだ|ものだ)', core):
        return False
    return True

def sents_of(t):
    return [s for s in re.findall(r'[^。！？…]+[。！？…]', t) if ok(s)]

POLITE = ('です', 'ます', 'でした', 'ました', 'ください', 'ですね', 'ますね',
          'ですか', 'ますか', 'でしょう', 'ですよ', 'ますよ', 'ございます',
          'くださいませ')
CASUAL = ('だよ', 'だね', 'じゃん', 'だ', 'よ', 'ね', 'か', 'な', 'ぞ', 'さ',
          'わ', 'ぜ')

def register(s):
    core = s.rstrip('。！？…')
    if core.endswith(POLITE) or 'です' in core[-6:] or 'ます' in core[-6:]:
        return 'P'
    if core.endswith(CASUAL):
        return 'C'
    return 'N'

def state(s):
    return s[-1] + register(s)

def score(s):
    core = s.rstrip('。！？…')
    sc = 0
    if core.endswith(('した', 'する', 'いる', 'ある', 'です', 'ます', 'ない',
                      'たい', 'れる', 'った', 'でした', 'ました', 'ください',
                      'しょう', 'だ', 'い')):
        sc += 3
    if 12 <= len(s) <= 24:
        sc += 2
    if s.count('、') <= 1:
        sc += 1
    if re.search(r'[ぁ-ん]{4,}', core):
        sc += 1
    sc += 2 * sum(1 for w in ('足立','ロボット','ゆかり','ニコニコ','動画','歌',
        '可愛','かわい','イタコ','誕生日','イラスト','投稿','東京地方','予想',
        '占い','ゲーム','美味','おいし','頑張','一緒','明日','今日','最近') if w in s)
    return sc

start_pool = collections.defaultdict(collections.Counter)
all_pool = collections.defaultdict(collections.Counter)
trans = collections.defaultdict(collections.Counter)
start_states = collections.Counter()

for t in posts:
    ss = sents_of(t)
    if not ss:
        continue
    if not ss[0].startswith(CONN):
        start_pool[state(ss[0])][ss[0]] += 1
        start_states[state(ss[0])] += 1
    for s in ss:
        all_pool[state(s)][s] += 1
    for a, b in zip(ss, ss[1:]):
        trans[state(a)][state(b)] += 1

STATES = [e + r for e in '。！？…' for r in 'PCN']
START_N, ALL_N = 96, 128  # 単一プール224文（前半が冒頭文）

USED = set()

def top_pool(counter, n, exclude=()):
    items = sorted((s for s in counter if s not in USED and s not in exclude),
                   key=lambda s: (-score(s), -counter[s], s))
    pool = items[:n]
    while len(pool) < n:
        pool += items[:n - len(pool)] or ['。']
    USED.update(pool)
    return pool

def combined(st):
    head = top_pool(start_pool[st], START_N)
    tail = top_pool(all_pool[st], ALL_N, exclude=set(head))
    return head + tail

model = {
    'states': STATES,
    'start_n': START_N,
    'pool': {st: combined(st) for st in STATES},
    'start_states': {st: start_states[st] for st in STATES},
    'trans': {st: {s2: n for s2, n in trans[st].items()
                   if s2[1] in (st[1], 'N')}
              for st in STATES},
}
json.dump(model, open('/home/hatch/workspace/brainfuck/adachi_clause.json', 'w'),
          ensure_ascii=False)
print('posts', len(posts))
print('start pool', {st: len(start_pool[st]) for st in STATES})
print('all pool', {st: len(all_pool[st]) for st in STATES})
