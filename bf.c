#include <stdio.h>
#include <stdlib.h>
#include <string.h>
/* brainfuckインタプリタ（最適化版）
   連長圧縮と、[-]クリア・[->+>+<<]型の加算ループを1命令に畳む。
   意味論は素のBFと同じ。テープは65536セル、セルは8bitで巻き戻る。 */
static unsigned char tape[65536];
typedef struct { int op; int arg; int arg2; int targets[8]; int ntargets; } Ins;
/* op: 0=ADD 1=MOVE 2=OUT 3=IN 4=JZ 5=JNZ 6=CLEAR 7=ADDLP(現在セルを0にしてtargetsへarg倍ずつ加算) */
int main(int argc,char**argv){
 if(argc<2)return 1;
 FILE*f=fopen(argv[1],"rb"); if(!f)return 1;
 fseek(f,0,SEEK_END); long n=ftell(f); fseek(f,0,SEEK_SET);
 char*code=malloc(n+1); if(fread(code,1,n,f)!=(size_t)n)return 1; fclose(f);
 Ins*ins=malloc(sizeof(Ins)*(n+1)); long m=0;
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
 /* ジャンプ先解決 */
 long*stack=malloc(sizeof(long)*(m+1)); long sp=0;
 for(long i=0;i<m;i++){
  if(ins[i].op==4)stack[sp++]=i;
  else if(ins[i].op==5){long j=stack[--sp]; ins[i].arg=j; ins[j].arg=i;}
 }
 /* ループ最適化: 本体がADD/MOVEのみ、ポインタ移動の合計0、現在セルの変化-1 */
 for(long i=0;i<m;i++){
  if(ins[i].op!=4)continue;
  long j=ins[i].arg; if(j-i>40)continue;
  int pos=0, ok=1, self=0;
  int offs[16], vals[16], no=0;
  for(long k=i+1;k<j;k++){
   if(ins[k].op==1)pos+=ins[k].arg;
   else if(ins[k].op==0){
    if(pos==0)self+=ins[k].arg;
    else{
     int t; for(t=0;t<no;t++)if(offs[t]==pos)break;
     if(t==no){ if(no>=8){ok=0;break;} offs[no]=pos; vals[no]=0; no++; }
     vals[t]+=ins[k].arg;
    }
   } else {ok=0;break;}
  }
  if(!ok||pos!=0||self!=-1)continue;
  if(no==0){ins[i].op=6;}
  else{
   ins[i].op=7; ins[i].ntargets=no;
   for(int t=0;t<no;t++){ins[i].targets[t]=offs[t]; }
   /* 係数は後続命令のargに格納 */
   for(int t=0;t<no;t++)ins[i+1+t].arg=vals[t];
  }
  ins[i].arg2=j; /* ループ末尾の次へ飛ぶため */
 }
 unsigned char*p=tape; long long steps=0;
 for(long pc=0;pc<m;pc++){ steps++;
  Ins*in=&ins[pc];
  switch(in->op){
   case 0:*p+=in->arg;break;
   case 1:p+=in->arg;break;
   case 2:putchar(*p);break;
   case 3:{int c=getchar(); *p=c==EOF?0:c;break;}
   case 4:if(!*p)pc=in->arg;break;
   case 5:if(*p)pc=in->arg;break;
   case 6:*p=0;pc=in->arg2;break;
   case 7:{unsigned char v=*p; if(v){for(int t=0;t<in->ntargets;t++)p[in->targets[t]]+=v*ins[pc+1+t].arg; *p=0;} pc=in->arg2;break;}
  }
 }
 fflush(stdout);
 fprintf(stderr,"\nsteps=%lld\n",steps);
 return 0;
}
