#include <stdio.h>
#include <stdlib.h>
#include <string.h>
/* brainfuckインタプリタ（最適化版）
   連長圧縮と、[-]クリア・[->+>+<<]型の加算ループを1命令に畳む。
   意味論は素のBFと同じ。テープは65536セル、セルは8bitで巻き戻る。
   ポインタがテープ外へ出るプログラムと括弧不一致はエラーで止める。
   使い方: bf [-v] program.bf   (-vでstepsをstderrに出す) */
#define TAPE_SIZE 65536
#define MAX_TARGETS 8
static unsigned char tape[TAPE_SIZE];
typedef struct {
 int op; int arg; int arg2;
 int targets[MAX_TARGETS]; int vals[MAX_TARGETS]; int ntargets;
} Ins;
/* op: 0=ADD 1=MOVE 2=OUT 3=IN 4=JZ 5=JNZ 6=CLEAR 7=ADDLP(現在セルを0にしてtargetsへvals倍ずつ加算) */
int main(int argc,char**argv){
 int verbose=0; const char*path=NULL;
 for(int i=1;i<argc;i++){
  if(strcmp(argv[i],"-v")==0)verbose=1;
  else if(!path)path=argv[i];
  else{fprintf(stderr,"usage: bf [-v] program.bf\n");return 1;}
 }
 if(!path){fprintf(stderr,"usage: bf [-v] program.bf\n");return 1;}
 FILE*f=fopen(path,"rb");
 if(!f){perror(path);return 1;}
 if(fseek(f,0,SEEK_END)!=0){perror("fseek");fclose(f);return 1;}
 long n=ftell(f);
 if(n<0){perror("ftell");fclose(f);return 1;}
 if(fseek(f,0,SEEK_SET)!=0){perror("fseek");fclose(f);return 1;}
 char*code=malloc((size_t)n+1);
 if(!code){fclose(f);fprintf(stderr,"out of memory\n");return 1;}
 if(n>0&&fread(code,1,(size_t)n,f)!=(size_t)n){
  fprintf(stderr,"failed to read %s\n",path);fclose(f);free(code);return 1;
 }
 fclose(f);
 Ins*ins=calloc((size_t)n+1,sizeof(Ins));
 if(!ins){free(code);fprintf(stderr,"out of memory\n");return 1;}
 long m=0;
 for(long i=0;i<n;i++){
  char c=code[i]; int d=0;
  if(c=='+'||c=='-'){ while(i<n&&(code[i]=='+'||code[i]=='-')){d+=code[i]=='+'?1:-1;i++;} i--;
   ins[m].op=0; ins[m].arg=d; m++; }
  else if(c=='>'||c=='<'){ while(i<n&&(code[i]=='>'||code[i]=='<')){d+=code[i]=='>'?1:-1;i++;} i--;
   ins[m].op=1; ins[m].arg=d; m++; }
  else if(c=='.'){ins[m].op=2;m++;}
  else if(c==','){ins[m].op=3;m++;}
  else if(c=='['){ins[m].op=4;m++;}
  else if(c==']'){ins[m].op=5;m++;}
 }
 free(code);
 /* ジャンプ先解決（括弧不一致はエラー） */
 long*stack=malloc(sizeof(long)*((size_t)m+1));
 if(!stack){free(ins);fprintf(stderr,"out of memory\n");return 1;}
 long sp=0;
 for(long i=0;i<m;i++){
  if(ins[i].op==4){
   if(sp>=m){fprintf(stderr,"unmatched '['\n");free(stack);free(ins);return 1;}
   stack[sp++]=i;
  }else if(ins[i].op==5){
   if(sp<=0){fprintf(stderr,"unmatched ']'\n");free(stack);free(ins);return 1;}
   long j=stack[--sp]; ins[i].arg=(int)j; ins[j].arg=(int)i;
  }
 }
 if(sp!=0){fprintf(stderr,"unmatched '['\n");free(stack);free(ins);return 1;}
 free(stack);
 /* ループ最適化: 本体がADD/MOVEのみ、ポインタ移動の合計0、現在セルの変化-1 */
 for(long i=0;i<m;i++){
  if(ins[i].op!=4)continue;
  long j=ins[i].arg; if(j-i>40)continue;
  int pos=0, ok=1, self=0;
  int offs[MAX_TARGETS], vals[MAX_TARGETS], no=0;
  for(long k=i+1;k<j;k++){
   if(ins[k].op==1)pos+=ins[k].arg;
   else if(ins[k].op==0){
    if(pos==0)self+=ins[k].arg;
    else{
     int t; for(t=0;t<no;t++)if(offs[t]==pos)break;
     if(t==no){ if(no>=MAX_TARGETS){ok=0;break;} offs[no]=pos; vals[no]=0; no++; }
     vals[t]+=ins[k].arg;
    }
   } else {ok=0;break;}
  }
  if(!ok||pos!=0||self!=-1)continue;
  if(no==0){ins[i].op=6;}
  else{
   ins[i].op=7; ins[i].ntargets=no;
   for(int t=0;t<no;t++){ins[i].targets[t]=offs[t]; ins[i].vals[t]=vals[t];}
  }
  ins[i].arg2=(int)j; /* ループ末尾の次へ飛ぶため */
 }
 long p=0; long long steps=0; int rc=0;
 for(long pc=0;pc<m;pc++){ steps++;
  Ins*in=&ins[pc];
  switch(in->op){
   case 0:tape[p]=(unsigned char)(tape[p]+in->arg);break;
   case 1:{
    long np=p+in->arg;
    if(np<0||np>=TAPE_SIZE){fprintf(stderr,"tape pointer out of bounds\n");rc=1;goto done;}
    p=np;break;}
   case 2:putchar(tape[p]);break;
   case 3:{int c=getchar(); tape[p]=(unsigned char)(c==EOF?0:c);break;}
   case 4:if(!tape[p])pc=in->arg;break;
   case 5:if(tape[p])pc=in->arg;break;
   case 6:tape[p]=0;pc=in->arg2;break;
   case 7:{
    unsigned char v=tape[p];
    if(v){
     for(int t=0;t<in->ntargets;t++){
      long q=p+in->targets[t];
      if(q<0||q>=TAPE_SIZE){fprintf(stderr,"tape pointer out of bounds\n");rc=1;goto done;}
     }
     for(int t=0;t<in->ntargets;t++)
      tape[p+in->targets[t]]=(unsigned char)(tape[p+in->targets[t]]+v*in->vals[t]);
     tape[p]=0;
    }
    pc=in->arg2;break;}
  }
 }
done:
 fflush(stdout);
 if(verbose)fprintf(stderr,"\nsteps=%lld\n",steps);
 free(ins);
 return rc;
}
