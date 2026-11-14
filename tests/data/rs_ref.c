/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Referenz: Transkription von reedSolomonCoder::encode/distribute (QSSTV) auf Karns rs.cpp.
 * Herkunft: ON4QZ/QSSTV, Zweig master, Dateien src/utils/reedsolomoncoder.cpp (ON4QZ, GPL-2-or-later)
 * und src/utils/rs.cpp/rs.h (Phil Karn KA9Q, GNU public licence), geholt am 2026-11-14 von
 * https://raw.githubusercontent.com/ON4QZ/QSSTV/master/src/utils/ (letzter Commit auf diesen Dateien:
 * 4e1f0d04e5451fbfe27ca848a3030e0f23dd63b2). Ausgabe: BLOCK*/FILE_* als Hex, siehe tests/test_drm_rs.py.
 * Die Zeile CHECK ist nur eine Selbstprobe des Referenzlaufs (Karns Decoder mit 63 Erasures, RS2):
 * sie muss "r=63 same=1" melden und wird von den Tests nicht ausgewertet. */
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "rs.h"
static void distribute(unsigned char*src,unsigned char*dst,int rows,int cols,int reverse){
  unsigned i,j,rc=rows*cols,ri=0,rl=reverse?cols:rows;
  for(i=0;i<rc;i+=64) for(j=0;j<64&&i+j<rc;j++){ dst[ri]=src[i+j]; ri+=rl; if(ri>=rc) ri-=rc-1; }
}
static int encfile(unsigned char*in,int got,const char*ext,int k,unsigned char*out){
  init_rs(k);
  int chunks=(got+7)/k; if((got+7)%k>0) chunks++;
  int bep=chunks; unsigned char*ec=(unsigned char*)calloc(bep*255+512,1); int n=0;
  ec[n++]=(unsigned char)(k-(got%k)); ec[n++]=chunks%256; ec[n++]=chunks/256;
  ec[n++]=ext[0];ec[n++]=ext[1];ec[n++]=ext[2];ec[n++]=0;
  int take=k-7; if(take>got) take=got; memcpy(ec+n,in,take); n+=take;
  /* auffuellen bis k, dann Paritaet */
  n=k; /* Rest 0 */
  encode_rs(ec,ec+k);
  for(int i=1;i<bep;i++){
    unsigned char*cw=ec+i*255; int off=i*k-7; int cnt=got-off; if(cnt>k)cnt=k; if(cnt<0)cnt=0;
    memset(cw,0,255); memcpy(cw,in+off,cnt); encode_rs(cw,cw+k);
  }
  distribute(ec,out,bep,255,0);
  free(ec); return bep*255;
}
static void hex(const char*name,unsigned char*b,int n){ printf("%s=",name); for(int i=0;i<n;i++)printf("%02x",b[i]); printf("\n"); }
int main(){
  int ks[4]={224,192,160,128};
  for(int a=0;a<4;a++){ int k=ks[a]; init_rs(k); unsigned char cw[255]; memset(cw,0,255);
    for(int i=0;i<k;i++) cw[i]=(i*37+11)&255; encode_rs(cw,cw+k); char nm[20]; sprintf(nm,"BLOCK%d",a+1); hex(nm,cw+k,255-k); }
  unsigned char in[400],out[4000]; for(int i=0;i<400;i++) in[i]=(i*7+3)^(i>>3);
  int n=encfile(in,300,"jpg",192,out); hex("FILE_RS2_300",out,n);
  n=encfile(in,220,"jpg",224,out); hex("FILE_RS1_220",out,n);
  n=encfile(in,400,"png",128,out); hex("FILE_RS4_400",out,n);
  /* Gegenprobe: Decoder mit Erasures an RS2-Datei, zufaellige distinkte Positionen */
  init_rs(192); unsigned char cw[255]; srand(9);
  for(int i=0;i<192;i++)cw[i]=rand(); encode_rs(cw,cw+192); unsigned char c2[255]; memcpy(c2,cw,255);
  int pos[63],used[255]={0}; for(int i=0;i<63;i++){int p; do p=rand()%255; while(used[p]); used[p]=1; pos[i]=p; c2[p]=0;}
  int r=eras_dec_rs(c2,pos,63); printf("CHECK erasure63 r=%d same=%d\n",r,!memcmp(c2,cw,255));
  return 0;
}
