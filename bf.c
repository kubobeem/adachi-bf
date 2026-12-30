#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <sys/stat.h>
#include <unistd.h>
#if defined(__linux__)
#include <sys/mman.h>
#include <fcntl.h>
#include <limits.h>
#include <errno.h>
#endif
#if defined(__linux__) && defined(__x86_64__)
#define BF_JIT 1
#include <signal.h>
#include <setjmp.h>
#endif

/* brainfuck実行系（最適化版）
   - 連長圧縮、[-]クリア、[->+>+<<]型の加算ループ、[>]型scanループを
     parse時に1命令へ畳む（畳んだ本体は命令列に残らない）。
     加算ループは現在セルの変化が奇数なら一般に畳める（mod 256の逆元）。
   - 命令は8バイト。意味論は素のBFと同じ。テープ65536セル、セル8bit。
   - parse結果（命令列＋x86-64ネイティブコード）は
     ~/.cache/brainfuck/ にキャッシュし、次回はmmapで読むだけ。
     BF_NO_CACHE=1で無効。キャッシュの検証はパス・サイズ・mtime・inode。
   - x86-64 LinuxではJIT実行（テープ前後にguard領域を置き、
     範囲外アクセスはSIGSEGVを捕まえてエラーにする）。
     BF_NO_JIT=1、または他環境ではインタプリタで実行。
   - ポインタがテープ外へ出るプログラムと括弧不一致はエラーで止める。
   使い方: bf [-v] program.bf   (-vでstepsをstderrに出す) */

#define TAPE_SIZE 65536
#define MAX_TARGETS 8
#define CACHE_VERSION 3

enum { OP_ADD, OP_MOVE, OP_OUT, OP_IN, OP_JZ, OP_JNZ, OP_CLEAR, OP_ADDLP, OP_SCAN };

typedef struct { int32_t arg; uint8_t op; uint8_t pad[3]; } Ins; /* 8バイト */
typedef struct { int32_t n; int32_t off[MAX_TARGETS]; int32_t val[MAX_TARGETS]; } AddLp;

typedef struct {
 Ins *ins; long m;
 AddLp *side; long nside;
 uint8_t *code; long code_size;   /* JITネイティブコード（あれば） */
 long margin;                     /* JIT用guard幅 */
 void *map_base; size_t map_size; /* キャッシュmmap（あれば） */
 uint8_t *code_map; size_t code_map_size;
} Prog;

typedef struct {
 void (*out)(int);
 int (*in)(void);
 long long steps;
 unsigned char *tape_base;
 unsigned char *tape_end;
} Helper;

static void helper_out(int c){ putchar_unlocked(c); }
static int helper_in(void){ int c=getchar_unlocked(); return c==EOF?0:c; }

/* ---------- parse ---------- */
typedef struct {
 long pc; int pos; int self; int ok; int no;
 int offs[MAX_TARGETS]; int vals[MAX_TARGETS];
} Frame;

static int parse_prog(const char *code, long n, Prog *pr){
 Ins *ins=malloc(sizeof(Ins)*((size_t)n+1));
 if(!ins)return -1;
 AddLp *side=NULL; long nside=0, cap=0;
 Frame *st=malloc(sizeof(Frame)*256); long sp=0, scap=256;
 if(!st){ free(ins); return -1; }
 long m=0;
 for(long i=0;i<n;i++){
  char c=code[i]; int d=0;
  if(c=='+'||c=='-'||c=='>'||c=='<'){
   int ismove=(c=='>'||c=='<');
   if(ismove){ while(i<n&&(code[i]=='>'||code[i]=='<')){ d+=code[i]=='>'?1:-1; i++; } }
   else{ while(i<n&&(code[i]=='+'||code[i]=='-')){ d+=code[i]=='+'?1:-1; i++; } }
   i--; if(!d)continue;
   ins[m].op=ismove?OP_MOVE:OP_ADD; ins[m].arg=d; m++;
   if(sp){ Frame *fr=&st[sp-1]; if(fr->ok){
    if(ismove)fr->pos+=d;
    else if(fr->pos==0)fr->self+=d;
    else{
     int t; for(t=0;t<fr->no;t++)if(fr->offs[t]==fr->pos)break;
     if(t==fr->no){
      if(fr->no>=MAX_TARGETS)fr->ok=0;
      else{ fr->offs[fr->no]=fr->pos; fr->vals[fr->no]=0; fr->no++; }
     }
     if(fr->ok)fr->vals[t]+=d;
    }
   }}
  }
  else if(c=='.'||c==','){
   ins[m].op=(c=='.'?OP_OUT:OP_IN); ins[m].arg=0; m++;
   if(sp)st[sp-1].ok=0;
  }
  else if(c=='['){
   if(sp)st[sp-1].ok=0;
   if(sp==scap){ scap*=2; Frame *ns=realloc(st,sizeof(Frame)*scap); if(!ns){free(ins);free(side);free(st);return -1;} st=ns; }
   st[sp].pc=m; st[sp].pos=0; st[sp].self=0; st[sp].ok=1; st[sp].no=0; sp++;
   ins[m].op=OP_JZ; ins[m].arg=0; m++;
  }
  else if(c==']'){
   if(!sp){ fprintf(stderr,"unmatched ']'\n"); free(ins); free(side); free(st); return 1; }
   Frame fr=st[--sp];
   if(m==fr.pc+2&&ins[fr.pc+1].op==OP_MOVE){ /* scanループ */
    int step=ins[fr.pc+1].arg;
    m=fr.pc; ins[m].op=OP_SCAN; ins[m].arg=step; m++;
    continue;
   }
   if(fr.ok&&fr.pos==0&&(fr.self&1)){ /* 加算ループを畳む */
    int inv=1; for(int t=0;t<8;t++)inv=inv*(2-(-fr.self)*inv); /* -selfのmod256逆元 */
    m=fr.pc;
    if(fr.no==0){ ins[m].op=OP_CLEAR; ins[m].arg=0; m++; }
    else{
     if(nside==cap){
      cap=cap?cap*2:(n/64+64);
      AddLp *ns=realloc(side,sizeof(AddLp)*cap);
      if(!ns){ free(ins); free(side); free(st); return -1; }
      side=ns;
     }
     side[nside].n=fr.no;
     for(int t=0;t<fr.no;t++){ side[nside].off[t]=fr.offs[t]; side[nside].val[t]=fr.vals[t]*inv; }
     ins[m].op=OP_ADDLP; ins[m].arg=(int32_t)nside++; m++;
    }
    continue;
   }
   ins[m].op=OP_JNZ; ins[m].arg=(int32_t)fr.pc; ins[fr.pc].arg=(int32_t)m; m++;
  }
 }
 free(st);
 if(sp){ fprintf(stderr,"unmatched '['\n"); free(ins); free(side); return 1; }
 pr->ins=ins; pr->m=m; pr->side=side; pr->nside=nside;
 return 0;
}

/* ---------- インタプリタ ---------- */
static unsigned char tape_buf[TAPE_SIZE];
static int run_interp(Prog *pr, Helper *h){
 unsigned char *ptr=tape_buf;
 memset(tape_buf,0,TAPE_SIZE);
 h->tape_base=tape_buf; h->tape_end=tape_buf+TAPE_SIZE;
 long long steps=0;
 for(long pc=0;pc<pr->m;pc++){
  Ins *in=&pr->ins[pc]; steps++;
  switch(in->op){
   case OP_ADD: *ptr=(unsigned char)(*ptr+in->arg); break;
   case OP_MOVE: {
    ptr+=in->arg;
    if((unsigned long)(ptr-tape_buf)>=TAPE_SIZE){ h->steps=steps; return 1; }
    break; }
   case OP_OUT: h->out(*ptr); break;
   case OP_IN: *ptr=(unsigned char)h->in(); break;
   case OP_JZ: if(!*ptr)pc=in->arg; break;
   case OP_JNZ: if(*ptr)pc=in->arg; break;
   case OP_CLEAR: *ptr=0; break;
   case OP_SCAN: {
    int step=in->arg;
    while(*ptr){ ptr+=step; if((unsigned long)(ptr-tape_buf)>=TAPE_SIZE){ h->steps=steps; return 1; } }
    break; }
   case OP_ADDLP: {
    AddLp *s=&pr->side[in->arg]; unsigned char v=*ptr;
    if(v){
     for(int t=0;t<s->n;t++)
      if((unsigned long)(ptr+s->off[t]-tape_buf)>=TAPE_SIZE){ h->steps=steps; return 1; }
     for(int t=0;t<s->n;t++)ptr[s->off[t]]=(unsigned char)(ptr[s->off[t]]+v*s->val[t]);
     *ptr=0;
    }
    break; }
  }
 }
 h->steps=steps;
 return 0;
}

#ifdef BF_JIT
/* ---------- x86-64 JIT ----------
   rbx=テープポインタ, r12=Helper*, r13=tape_base, r15=tape_end, r14=steps(-v時)
   直線部分はポインタを動かさずdisp(%rbx)でアクセスし（offset融合）、
   ジャンプ・scanの前でだけ実体化する。範囲外dispアクセスはguard領域で
   SIGSEGVになり、捕まえてエラーにする。 */
typedef struct { uint8_t *buf; long len, cap; } Emit;
static int emit_reserve(Emit *e,long extra){
 if(e->len+extra<=e->cap)return 0;
 long nc=e->cap?e->cap:65536;
 while(nc<e->len+extra)nc*=2;
 uint8_t *nb=realloc(e->buf,nc);
 if(!nb)return -1;
 e->buf=nb; e->cap=nc; return 0;
}
static void e1(Emit *e,int b){ if(emit_reserve(e,1)==0)e->buf[e->len++]=(uint8_t)b; }
static void e32(Emit *e,int32_t v){ if(emit_reserve(e,4)==0){ memcpy(e->buf+e->len,&v,4); e->len+=4; } }
/* modrm: mod=00/01/10, reg, rm=rbx(011) */
static void e_modrm_rbx(Emit *e,int reg,int disp){
 if(disp==0)e1(e,((reg&7)<<3)|3);
 else if(disp>=-128&&disp<=127){ e1(e,0x40|((reg&7)<<3)|3); e1(e,disp); }
 else{ e1(e,0x80|((reg&7)<<3)|3); e32(e,disp); }
}
typedef struct { long pos; long target; } Fixup;
typedef struct { Fixup *v; long n, cap; } Fixups;
static void fix_push(Fixups *f,long pos,long target){
 if(f->n==f->cap){ f->cap=f->cap?f->cap*2:1024; f->v=realloc(f->v,sizeof(Fixup)*f->cap); }
 if(f->v){ f->v[f->n].pos=pos; f->v[f->n].target=target; f->n++; }
}

static int jit_compile(Prog *pr,int count_steps){
 /* guard幅: dispアクセスがテープ端からどれだけはみ出し得るか */
 long off=0, maxabs=0;
 for(long i=0;i<pr->m;i++){
  Ins *in=&pr->ins[i];
  switch(in->op){
   case OP_MOVE: off+=in->arg; if(labs(off)>maxabs)maxabs=labs(off); break;
   case OP_JZ: case OP_JNZ: off=0; break;
   case OP_SCAN: if(labs((long)in->arg)>maxabs)maxabs=labs((long)in->arg); off=0; break;
   case OP_ADDLP: {
    AddLp *s=&pr->side[in->arg];
    for(int t=0;t<s->n;t++){ long a=labs(off+s->off[t]); if(a>maxabs)maxabs=a; }
    break; }
   default: if(labs(off)>maxabs)maxabs=labs(off); break;
  }
 }
 long margin=maxabs+8192;
 margin=(margin+4095)&~4095L;
 if(margin>256L*1024*1024)return -1;
 pr->margin=margin;

 char *is_target=calloc((size_t)pr->m+1,1);
 long *code_off=malloc(sizeof(long)*((size_t)pr->m+1));
 if(!is_target||!code_off){ free(is_target); free(code_off); return -1; }
 is_target[0]=1;
 for(long i=0;i<pr->m;i++)
  if(pr->ins[i].op==OP_JZ||pr->ins[i].op==OP_JNZ)is_target[pr->ins[i].arg+1]=1;

 Emit e={0}; e.cap=pr->m*12+4096; e.buf=malloc(e.cap); if(!e.buf){free(is_target);free(code_off);return -1;} Fixups jumps={0}, errors={0};
 long pending=0; /* 未加算steps */
 #define FLUSH_STEPS() do{ if(count_steps&&pending){ \
   e1(&e,0x4D); e1(&e,0x8D); e1(&e,0xB6); e32(&e,(int32_t)pending); /* lea pending(%r14),%r14 */ \
 } pending=0; }while(0)
 #define MATERIALIZE() do{ if(off){ \
   if(off>=-128&&off<=127){ e1(&e,0x48); e1(&e,0x83); e1(&e,0xC3); e1(&e,(int)off); } \
   else{ e1(&e,0x48); e1(&e,0x81); e1(&e,0xC3); e32(&e,(int32_t)off); } \
   off=0; } }while(0)

 /* prologue */
 e1(&e,0x53);                         /* push rbx */
 e1(&e,0x41); e1(&e,0x54);            /* push r12 */
 e1(&e,0x41); e1(&e,0x55);            /* push r13 */
 e1(&e,0x41); e1(&e,0x56);            /* push r14 */
 e1(&e,0x41); e1(&e,0x57);            /* push r15 */
 e1(&e,0x48); e1(&e,0x89); e1(&e,0xFB); /* mov rdi,rbx */
 e1(&e,0x49); e1(&e,0x89); e1(&e,0xF4); /* mov rsi,r12 */
 e1(&e,0x4D); e1(&e,0x8B); e1(&e,0x6C); e1(&e,0x24); e1(&e,0x18); /* mov 24(r12),r13 */
 e1(&e,0x4D); e1(&e,0x8B); e1(&e,0x7C); e1(&e,0x24); e1(&e,0x20); /* mov 32(r12),r15 */
 if(count_steps){ e1(&e,0x45); e1(&e,0x31); e1(&e,0xF6); } /* xor r14d,r14d */

 off=0;
 for(long i=0;i<pr->m;i++){
  Ins *in=&pr->ins[i];
  if(is_target[i]){ FLUSH_STEPS(); code_off[i]=e.len; }
  pending++;
  switch(in->op){
   case OP_ADD:
    e1(&e,0x80); e_modrm_rbx(&e,0,(int)off); e1(&e,in->arg&0xFF); /* addb $imm,disp(%rbx) */
    break;
   case OP_MOVE: off+=in->arg; break;
   case OP_CLEAR:
    e1(&e,0xC6); e_modrm_rbx(&e,0,(int)off); e1(&e,0); /* movb $0,disp(%rbx) */
    break;
   case OP_OUT:
    if(count_steps){ e1(&e,0x4D); e1(&e,0x89); e1(&e,0x74); e1(&e,0x24); e1(&e,0x10); } /* mov r14,16(r12) */
    e1(&e,0x48); e1(&e,0x0F); e1(&e,0xB6); e_modrm_rbx(&e,7,(int)off); /* movzbq disp(%rbx),rdi */
    e1(&e,0x41); e1(&e,0xFF); e1(&e,0x14); e1(&e,0x24); /* call *0(r12) */
    break;
   case OP_IN:
    if(count_steps){ e1(&e,0x4D); e1(&e,0x89); e1(&e,0x74); e1(&e,0x24); e1(&e,0x10); }
    e1(&e,0x41); e1(&e,0xFF); e1(&e,0x54); e1(&e,0x24); e1(&e,0x08); /* call *8(r12) */
    e1(&e,0x88); e_modrm_rbx(&e,0,(int)off); /* movb al,disp(%rbx) */
    break;
   case OP_JZ: case OP_JNZ: {
    MATERIALIZE();
    e1(&e,0x80); e1(&e,0x3B); e1(&e,0); /* cmpb $0,(%rbx) */
    FLUSH_STEPS();
    e1(&e,0x0F); e1(&e,in->op==OP_JZ?0x84:0x85); /* je/jne rel32 */
    fix_push(&jumps,e.len,in->arg+1); e32(&e,0);
    break; }
   case OP_SCAN: {
    MATERIALIZE();
    long loop=e.len;
    e1(&e,0x80); e1(&e,0x3B); e1(&e,0); /* cmpb $0,(%rbx) */
    e1(&e,0x0F); e1(&e,0x84); long je_pos=e.len; e32(&e,0); /* je done */
    int step=in->arg;
    if(step>=-128&&step<=127){ e1(&e,0x48); e1(&e,0x83); e1(&e,0xC3); e1(&e,step); }
    else{ e1(&e,0x48); e1(&e,0x81); e1(&e,0xC3); e32(&e,step); }
    e1(&e,0xE9); e32(&e,(int32_t)(loop-(e.len+4))); /* jmp loop */
    int32_t rel=(int32_t)(e.len-(je_pos+4)); memcpy(e.buf+je_pos,&rel,4);
    break; }
   case OP_ADDLP: {
    AddLp *s=&pr->side[in->arg];
    e1(&e,0x48); e1(&e,0x0F); e1(&e,0xB6); e_modrm_rbx(&e,0,(int)off); /* movzbq disp(%rbx),rax */
    e1(&e,0x84); e1(&e,0xC0); /* test al,al */
    e1(&e,0x0F); e1(&e,0x84); long je_pos=e.len; e32(&e,0); /* je done */
    for(int t=0;t<s->n;t++){
     int disp=(int)(off+s->off[t]); int val=s->val[t];
     if(val==1){ e1(&e,0x00); e_modrm_rbx(&e,0,disp); }        /* addb al,disp(%rbx) */
     else if(val==-1){ e1(&e,0x28); e_modrm_rbx(&e,0,disp); }  /* subb al,disp(%rbx) */
     else if(val!=0){
      e1(&e,0x48); e1(&e,0x89); e1(&e,0xC1);                   /* mov rax,rcx */
      if(val>=-128&&val<=127){ e1(&e,0x48); e1(&e,0x6B); e1(&e,0xC9); e1(&e,val); }
      else{ e1(&e,0x48); e1(&e,0x69); e1(&e,0xC9); e32(&e,val); } /* imul $val,rcx,rcx */
      e1(&e,0x00); e_modrm_rbx(&e,1,disp);                     /* addb cl,disp(%rbx) */
     }
    }
    e1(&e,0xC6); e_modrm_rbx(&e,0,(int)off); e1(&e,0); /* movb $0,disp(%rbx) */
    int32_t rel=(int32_t)(e.len-(je_pos+4)); memcpy(e.buf+je_pos,&rel,4);
    break; }
  }
 }
 FLUSH_STEPS();
 if(off){
  MATERIALIZE();
  e1(&e,0x4C); e1(&e,0x39); e1(&e,0xEB); /* cmp r13,rbx */
  e1(&e,0x0F); e1(&e,0x82); fix_push(&errors,e.len,-1); e32(&e,0); /* jb error */
  e1(&e,0x4C); e1(&e,0x39); e1(&e,0xFB); /* cmp r15,rbx */
  e1(&e,0x0F); e1(&e,0x83); fix_push(&errors,e.len,-1); e32(&e,0); /* jae error */
 }
 code_off[pr->m]=e.len;
 /* epilogue: 成功 */
 if(count_steps){ e1(&e,0x4D); e1(&e,0x89); e1(&e,0x74); e1(&e,0x24); e1(&e,0x10); }
 e1(&e,0x31); e1(&e,0xC0); /* xor eax,eax */
 e1(&e,0x41); e1(&e,0x5F); e1(&e,0x41); e1(&e,0x5E);
 e1(&e,0x41); e1(&e,0x5D); e1(&e,0x41); e1(&e,0x5C);
 e1(&e,0x5B); e1(&e,0xC3); /* pop rbx; ret */
 /* epilogue: エラー */
 long error_off=e.len;
 if(count_steps){ e1(&e,0x4D); e1(&e,0x89); e1(&e,0x74); e1(&e,0x24); e1(&e,0x10); }
 e1(&e,0xB8); e32(&e,1); /* mov $1,eax */
 e1(&e,0x41); e1(&e,0x5F); e1(&e,0x41); e1(&e,0x5E);
 e1(&e,0x41); e1(&e,0x5D); e1(&e,0x41); e1(&e,0x5C);
 e1(&e,0x5B); e1(&e,0xC3);

 for(long k=0;k<jumps.n;k++){
  int32_t rel=(int32_t)(code_off[jumps.v[k].target]-(jumps.v[k].pos+4));
  memcpy(e.buf+jumps.v[k].pos,&rel,4);
 }
 for(long k=0;k<errors.n;k++){
  int32_t rel=(int32_t)(error_off-(errors.v[k].pos+4));
  memcpy(e.buf+errors.v[k].pos,&rel,4);
 }
 free(is_target); free(code_off); free(jumps.v); free(errors.v);
 if(!e.buf)return -1;
 pr->code=e.buf; pr->code_size=e.len;
 return 0;
 #undef FLUSH_STEPS
 #undef MATERIALIZE
}

static sigjmp_buf jit_jmp;
static volatile sig_atomic_t jit_active;
static uintptr_t jit_guard_lo, jit_guard_hi;
static void jit_segv(int sig,siginfo_t *si,void *uc){
 (void)sig; (void)uc;
 uintptr_t a=(uintptr_t)si->si_addr;
 if(jit_active&&a>=jit_guard_lo&&a<jit_guard_hi)siglongjmp(jit_jmp,1);
 signal(SIGSEGV,SIG_DFL);
 raise(SIGSEGV);
 _exit(139);
}

static int run_jit(Prog *pr,Helper *h){
 long margin=pr->margin>0?pr->margin:8192;
 size_t total=(size_t)margin*2+TAPE_SIZE;
 uint8_t *reserve=mmap(NULL,total,PROT_NONE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
 if(reserve==MAP_FAILED)return -1;
 unsigned char *tape=reserve+margin;
 if(mprotect(tape,TAPE_SIZE,PROT_READ|PROT_WRITE)!=0){ munmap(reserve,total); return -1; }
 /* コードを実行可能メモリへ */
 uint8_t *volatile code=pr->code;
 void *volatile code_map=NULL; volatile size_t code_map_size=0;
 if(!pr->code_map){
  code_map_size=(pr->code_size+4095)&~4095L;
  code_map=mmap(NULL,code_map_size,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
  if(code_map==MAP_FAILED){ munmap(reserve,total); return -1; }
  memcpy(code_map,pr->code,pr->code_size);
  if(mprotect(code_map,code_map_size,PROT_READ|PROT_EXEC)!=0){
   munmap(code_map,code_map_size); munmap(reserve,total); return -1;
  }
  code=code_map;
 }
 h->tape_base=tape; h->tape_end=tape+TAPE_SIZE; h->steps=0;
 struct sigaction sa, old;
 memset(&sa,0,sizeof(sa));
 sa.sa_sigaction=jit_segv; sa.sa_flags=SA_SIGINFO;
 sigemptyset(&sa.sa_mask);
 sigaction(SIGSEGV,&sa,&old);
 jit_guard_lo=(uintptr_t)reserve; jit_guard_hi=(uintptr_t)reserve+total;
 int rc;
 if(sigsetjmp(jit_jmp,1)==0){
  jit_active=1;
  typedef int (*JitFn)(unsigned char*,Helper*);
  rc=((JitFn)code)(tape,h);
  jit_active=0;
 }else{
  jit_active=0;
  rc=1;
 }
 sigaction(SIGSEGV,&old,NULL);
 if(code_map)munmap(code_map,code_map_size);
 munmap(reserve,total);
 return rc;
}
#endif /* BF_JIT */

/* ---------- parseキャッシュ ---------- */
#if defined(__linux__)
typedef struct {
 char magic[4]; uint32_t version; uint32_t flags; uint32_t reserved;
 int64_t m; int64_t nside; int64_t code_size; int64_t margin;
 int64_t src_size; int64_t src_mtime_sec; int64_t src_mtime_nsec; uint64_t src_inode;
} CacheHeader; /* 80バイト */

static uint64_t fnv(const void *data,size_t len,uint64_t h){
 const uint8_t *p=data;
 for(size_t i=0;i<len;i++){ h^=p[i]; h*=1099511628211ULL; }
 return h;
}
static int mkdir_p(char *path){
 for(char *p=path+1;*p;p++){
  if(*p=='/'){ *p=0; mkdir(path,0755); *p='/'; }
 }
 return mkdir(path,0755)==0||errno==EEXIST;
}
static int cache_path(const char *src,const struct stat *st,int flags,char *out,size_t out_size){
 const char *dir=getenv("BF_CACHE_DIR");
 char base[PATH_MAX];
 if(dir&&*dir)snprintf(base,sizeof(base),"%s",dir);
 else{
  const char *xdg=getenv("XDG_CACHE_HOME");
  const char *home=getenv("HOME");
  if(xdg&&*xdg)snprintf(base,sizeof(base),"%s/brainfuck",xdg);
  else if(home&&*home)snprintf(base,sizeof(base),"%s/.cache/brainfuck",home);
  else return -1;
 }
 char *canon=realpath(src,NULL);
 uint64_t h=1469598103934665603ULL;
 h=fnv(canon?canon:src,strlen(canon?canon:src),h);
 free(canon);
 int64_t vals[]={st->st_size,st->st_mtim.tv_sec,st->st_mtim.tv_nsec,(int64_t)st->st_ino,flags,CACHE_VERSION};
 h=fnv(vals,sizeof(vals),h);
 char tmp[PATH_MAX];
 snprintf(tmp,sizeof(tmp),"%s",base);
 if(!mkdir_p(tmp))return -1;
 if(snprintf(out,out_size,"%s/%016lx.bfc",base,(unsigned long)h)>=(int)out_size)return -1;
 return 0;
}
static int cache_load(const char *path,const struct stat *st,Prog *pr){
 int fd=open(path,O_RDONLY);
 if(fd<0)return -1;
 struct stat cst;
 if(fstat(fd,&cst)!=0){ close(fd); return -1; }
 size_t size=(size_t)cst.st_size;
 if(size<sizeof(CacheHeader)){ close(fd); return -1; }
 uint8_t *map=mmap(NULL,size,PROT_READ,MAP_PRIVATE,fd,0);
 close(fd);
 if(map==MAP_FAILED)return -1;
 CacheHeader hd; memcpy(&hd,map,sizeof(hd));
 int ok=memcmp(hd.magic,"BFC1",4)==0&&hd.version==CACHE_VERSION
  &&hd.src_size==st->st_size&&hd.src_mtime_sec==st->st_mtim.tv_sec
  &&hd.src_mtime_nsec==st->st_mtim.tv_nsec&&hd.src_inode==(uint64_t)st->st_ino
  &&hd.m>=0&&hd.m<=st->st_size+1&&hd.nside>=0&&hd.nside<=st->st_size+1
  &&hd.code_size>=0&&hd.margin>=0&&hd.margin<=256L*1024*1024;
 size_t code_off=sizeof(CacheHeader)+(size_t)hd.m*sizeof(Ins)+(size_t)hd.nside*sizeof(AddLp);
 code_off=(code_off+15)&~(size_t)15;
 if(ok)ok=(code_off+(size_t)hd.code_size==size);
 if(!ok){ munmap(map,size); return -1; }
 pr->ins=(Ins*)(map+sizeof(CacheHeader));
 pr->m=(long)hd.m;
 pr->side=(AddLp*)(map+sizeof(CacheHeader)+(size_t)hd.m*sizeof(Ins));
 pr->nside=(long)hd.nside;
 pr->margin=(long)hd.margin;
 if(hd.code_size>0){
  pr->code=map+code_off;
  if(mprotect(map,size,PROT_READ|PROT_EXEC)==0)pr->code_map=map;
 }
 pr->code_size=(long)hd.code_size;
 pr->map_base=map; pr->map_size=size;
 return 0;
}
static void cache_store(const char *path,const struct stat *st,int flags,Prog *pr){
 char tmp[PATH_MAX];
 if(snprintf(tmp,sizeof(tmp),"%s.tmp%ld",path,(long)getpid())>=(int)sizeof(tmp))return;
 FILE *f=fopen(tmp,"wb");
 if(!f)return;
 CacheHeader hd; memset(&hd,0,sizeof(hd));
 memcpy(hd.magic,"BFC1",4); hd.version=CACHE_VERSION; hd.flags=(uint32_t)flags;
 int omit_ir=(flags&2)&&pr->code_size>0; /* JITキャッシュはコードだけ。fallback時は再parse */
 hd.m=omit_ir?0:pr->m; hd.nside=omit_ir?0:pr->nside; hd.code_size=pr->code_size; hd.margin=pr->margin;
 hd.src_size=st->st_size; hd.src_mtime_sec=st->st_mtim.tv_sec;
 hd.src_mtime_nsec=st->st_mtim.tv_nsec; hd.src_inode=(uint64_t)st->st_ino;
 size_t code_off=sizeof(CacheHeader)+(size_t)hd.m*sizeof(Ins)+(size_t)hd.nside*sizeof(AddLp);
 size_t pad=((code_off+15)&~(size_t)15)-code_off;
 static const char zeros[16]={0};
 int ok=fwrite(&hd,sizeof(hd),1,f)==1
  &&fwrite(pr->ins,sizeof(Ins),hd.m,f)==(size_t)hd.m
  &&fwrite(pr->side,sizeof(AddLp),hd.nside,f)==(size_t)hd.nside
  &&fwrite(zeros,1,pad,f)==pad
  &&(pr->code_size==0||fwrite(pr->code,1,pr->code_size,f)==(size_t)pr->code_size);
 if(fclose(f)!=0)ok=0;
 if(ok)rename(tmp,path);
 else unlink(tmp);
}
#endif /* __linux__ */

int main(int argc,char **argv){
 int verbose=0; const char *path=NULL;
 for(int i=1;i<argc;i++){
  if(strcmp(argv[i],"-v")==0)verbose=1;
  else if(!path)path=argv[i];
  else{ fprintf(stderr,"usage: bf [-v] program.bf\n"); return 1; }
 }
 if(!path){ fprintf(stderr,"usage: bf [-v] program.bf\n"); return 1; }
 setvbuf(stdout,NULL,_IOFBF,65536);
 int use_jit=0;
#ifdef BF_JIT
 use_jit=!getenv("BF_NO_JIT");
#endif
 int flags=(verbose?1:0)|(use_jit?2:0);
 Prog pr; memset(&pr,0,sizeof(pr));
 struct stat st;
 int have_stat=stat(path,&st)==0;
 char cpath[PATH_MAX]; int have_cache=0;
#if defined(__linux__)
 if(have_stat&&!getenv("BF_NO_CACHE")&&cache_path(path,&st,flags,cpath,sizeof(cpath))==0)
  have_cache=cache_load(cpath,&st,&pr)==0;
#else
 (void)have_stat; (void)cpath;
#endif
 if(!have_cache){
  FILE *f=fopen(path,"rb");
  if(!f){ perror(path); return 1; }
  if(fseek(f,0,SEEK_END)!=0){ perror("fseek"); fclose(f); return 1; }
  long n=ftell(f);
  if(n<0){ perror("ftell"); fclose(f); return 1; }
  if(fseek(f,0,SEEK_SET)!=0){ perror("fseek"); fclose(f); return 1; }
  char *code=malloc((size_t)n+1);
  if(!code){ fclose(f); fprintf(stderr,"out of memory\n"); return 1; }
  if(n>0&&fread(code,1,(size_t)n,f)!=(size_t)n){
   fprintf(stderr,"failed to read %s\n",path); fclose(f); free(code); return 1;
  }
  fclose(f);
  int prc=parse_prog(code,n,&pr);
  free(code);
  if(prc!=0){
   if(prc<0)fprintf(stderr,"out of memory\n");
   return 1;
  }
#ifdef BF_JIT
  if(use_jit)jit_compile(&pr,verbose);
#endif
#if defined(__linux__)
  if(have_stat&&!getenv("BF_NO_CACHE")&&cache_path(path,&st,flags,cpath,sizeof(cpath))==0)
   cache_store(cpath,&st,flags,&pr);
#endif
 }
 Helper h; memset(&h,0,sizeof(h));
 h.out=helper_out; h.in=helper_in;
 int rc;
#ifdef BF_JIT
 if(use_jit&&pr.code){
  rc=run_jit(&pr,&h);
  if(rc<0&&pr.m>0)rc=run_interp(&pr,&h); /* JIT基盤が使えない場合はインタプリタ */
  else if(rc<0)rc=1;
 }else rc=run_interp(&pr,&h);
#else
 rc=run_interp(&pr,&h);
#endif
 fflush(stdout);
 if(rc==1)fprintf(stderr,"tape pointer out of bounds\n");
 if(verbose)fprintf(stderr,"\nsteps=%lld\n",h.steps);
 return rc;
}
