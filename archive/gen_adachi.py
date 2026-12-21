import json,re,collections
d=json.load(open('/home/hatch/workspace/brainfuck/adachi.json'))
raw=[]
for x in d:
 t=x.get('text') or ''
 t=re.sub(r'https?://\S+','',t); t=re.sub(r'@\w+','',t); t=re.sub(r'\s+','',t).strip()
 t=''.join(c for c in t if re.match(r'[ぁ-んァ-ヶ一-龠々ー、。！？…「」]',c))
 if 5<=len(t)<=60: raw.append(t)
freq=collections.Counter(''.join(raw))
vocab=[c for c,n in freq.most_common(160)]; vset=set(vocab)
runs=[]
for t in raw:
 cur=''
 for c in t+'\0':
  if c in vset: cur+=c
  else:
   if len(cur)>=3: runs.append(cur)
   cur=''
tri=collections.defaultdict(collections.Counter); bi=collections.defaultdict(collections.Counter); starts=collections.Counter()
for t in raw:
 if len(t)>=2 and t[0] in vset and t[1] in vset: starts[t[:2]]+=1
for s in runs:
 for a,b,c in zip(s,s[1:],s[2:]): tri[a+b][c]+=1
 for a,b in zip(s,s[1:]): bi[a][b]+=1
PUN=set('…！？ー')
def slots(counter,prev,k=10,top=6):
 items=[(ch,n//4 if ch==prev else n) for ch,n in counter.most_common(14) if not (prev in PUN and ch in PUN)][:top]
 if not items: items=counter.most_common(top)
 total=sum(n for _,n in items); out=[]
 for ch,n in items: out += [ch]*max(1,round(n/total*k))
 out=out[:k]
 while len(out)<k: out.append(out[-1])
 return out
ctx={c:slots(n,c[-1]) for c,n in tri.items() if sum(n.values())>=30}
bic={c:slots(n,c) for c in vocab for n in [bi[c]]}
start_slots=[]
items=starts.most_common(20); total=sum(n for _,n in items)
for s,n in items: start_slots += [s]*max(1,round(n/total*32))
start_slots=start_slots[:32]
while len(start_slots)<32: start_slots.append(start_slots[-1])
json.dump({"vocab":vocab,"contexts":ctx,"bigram":bic,"starts":start_slots},
 open('/home/hatch/workspace/brainfuck/adachi_model.json','w'),ensure_ascii=False)
print('posts',len(raw),'vocab',len(vocab),'contexts',len(ctx),'starts',start_slots)
