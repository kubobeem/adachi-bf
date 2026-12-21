import json,math,sys,collections
m=json.load(open('/home/hatch/workspace/brainfuck/adachi_model.json'))
vocab=m['vocab']; contexts=m['contexts']; bigram=m['bigram']; starts=m['starts']
idx={c:i+1 for i,c in enumerate(vocab)}
PREV,CUR,NEXT,RNG,STEP,TMP,TMP2,IDX,CNT,MATCHED,CTR,SCR=range(12)
FLAG0,SCR0,FLAG1,SCR1,FLAG2,SCR2,FLAG3,SCR3,TMP3,OUT=range(12,22)
SENT=22
out=[];pos=0
def goto(i):
 global pos
 out.append('>'*(i-pos) if i>pos else '<'*(pos-i));pos=i
def emit(s): out.append(s)
def clear(c): goto(c);emit('[-]')
def add(c,n):
 if n: goto(c);emit('+'*n if n>0 else '-'*(-n))
def setc(c,n): clear(c);add(c,n)
def set_fast(c,n):
 clear(c)
 if n<20: add(c,n);return
 a=int(math.sqrt(n));b=n//a;r=n-a*b
 setc(CTR,a);goto(CTR);emit('[');add(c,b);add(CTR,-1);goto(CTR);emit(']');add(c,r)
def copy(src,dst,tmp):
 clear(dst);clear(tmp);goto(src);emit('[');add(dst,1);add(tmp,1);add(src,-1);goto(src);emit(']')
 goto(tmp);emit('[');add(src,1);add(tmp,-1);goto(tmp);emit(']')
def if_zero(cell,body,flag,scr):
 setc(flag,1);clear(scr);goto(cell);emit('[');clear(flag);add(scr,1);add(cell,-1);goto(cell);emit(']')
 goto(scr);emit('[');add(cell,1);add(scr,-1);goto(scr);emit(']')
 goto(flag);emit('[');body();clear(flag);goto(flag);emit(']')
def print_str(s):
 for b in s.encode():
  set_fast(OUT,b);goto(OUT);emit('.')
def rng_next():
 copy(RNG,TMP3,SCR);clear(RNG);goto(TMP3);emit('[');add(RNG,73);add(TMP3,-1);goto(TMP3);emit(']');add(RNG,41)
def pick(k):
 # IDX = (RNG >> 3) % k  (low bits of LCG are too regular)
 copy(RNG,CNT,SCR);clear(IDX);clear(TMP3);goto(CNT);emit('[')
 add(CNT,-1);add(TMP3,1);copy(TMP3,MATCHED,SCR);add(MATCHED,-8)
 def inc():
  clear(TMP3);add(IDX,1)
 if_zero(MATCHED,inc,FLAG3,SCR3)
 goto(CNT);emit(']')
 if k<32:
  copy(IDX,CNT,SCR);clear(IDX);goto(CNT);emit('[')
  add(CNT,-1);add(IDX,1);copy(IDX,TMP3,SCR);add(TMP3,-k)
  if_zero(TMP3,lambda:clear(IDX),FLAG3,SCR3)
  goto(CNT);emit(']')
def choose(slots):
 # dispatch IDX 0..len-1
 copy(IDX,CNT,SCR)
 for j,nxt in enumerate(slots):
  if j: add(CNT,-1)
  def body(nxt=nxt):
   print_str(nxt);set_fast(NEXT,idx[nxt]);setc(MATCHED,1)
  if_zero(CNT,body,FLAG2,SCR2)
# init
goto(RNG);emit(',')
rng_next();pick(len(starts))
copy(IDX,CNT,SCR)
for j,s in enumerate(starts):
 if j: add(CNT,-1)
 def body(s=s):
  print_str(s);set_fast(PREV,idx[s[0]]);set_fast(CUR,idx[s[1]])
 if_zero(CNT,body,FLAG0,SCR0)
setc(STEP,64);setc(SENT,2);goto(STEP);emit('[');add(STEP,-1);clear(NEXT)
rng_next();pick(10)
by_cur=collections.defaultdict(list)
for ctx,slots in contexts.items(): by_cur[ctx[1]].append((ctx[0],slots))
copy(CUR,TMP,SCR);prev_id=0
for cur in vocab:
 add(TMP,-(idx[cur]-prev_id));prev_id=idx[cur]
 def branch_cur(cur=cur):
  clear(MATCHED)
  lst=sorted(by_cur.get(cur,[]),key=lambda x:idx[x[0]])
  if lst:
   copy(PREV,TMP2,SCR);pid=0
   for prev,slots in lst:
    add(TMP2,-(idx[prev]-pid));pid=idx[prev]
    def branch_ctx(slots=slots): choose(slots)
    if_zero(TMP2,branch_ctx,FLAG1,SCR1)
  def fallback(): choose(bigram[cur])
  if_zero(MATCHED,fallback,FLAG1,SCR1)
 if_zero(TMP,branch_cur,FLAG0,SCR0)
copy(CUR,PREV,SCR);copy(NEXT,CUR,SCR)
copy(CUR,TMP,SCR);add(TMP,-idx['。'])
def sent_end():
 add(SENT,-1)
 if_zero(SENT,lambda:clear(STEP),FLAG1,SCR1)
if_zero(TMP,sent_end,FLAG0,SCR0)
goto(STEP);emit(']')
print_str('\n')
code=''.join(out)
open('/home/hatch/workspace/brainfuck/adachi.bf','w').write(code)
print(len(code),'bytes')
