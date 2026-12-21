#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static unsigned char tape[65536];
int main(int argc,char**argv){
 FILE*f=fopen(argv[1],"rb"); if(!f)return 1;
 fseek(f,0,SEEK_END); long n=ftell(f); fseek(f,0,SEEK_SET);
 char*code=malloc(n+1); fread(code,1,n,f); fclose(f);
 long*jump=malloc(sizeof(long)*n); long stack[65536]; int sp=0;
 for(long i=0;i<n;i++){ if(code[i]=='[')stack[sp++]=i; else if(code[i]==']'){long j=stack[--sp]; jump[i]=j; jump[j]=i;} }
 unsigned char*p=tape; long long steps=0;
 for(long pc=0;pc<n;pc++){ steps++;
  switch(code[pc]){
   case '>':p++;break; case '<':p--;break;
   case '+':(*p)++;break; case '-':(*p)--;break;
   case '.':putchar(*p);fflush(stdout);break;
   case ',':{int c=getchar(); *p=c==EOF?0:c;break;}
   case '[':if(!*p)pc=jump[pc];break;
   case ']':if(*p)pc=jump[pc];break;
  }
 }
 fprintf(stderr,"\nsteps=%lld\n",steps);
 return 0;
}
