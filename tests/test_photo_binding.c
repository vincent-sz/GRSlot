/* SPDX-License-Identifier: LicenseRef-MITNC-1.0 */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint32_t U;
#define CAP_RING_SIZE 64u
#include "../source/filminfo/photo_info.inc"
#include "../source/filminfo/photo_app1.inc"
#include "../source/filminfo/photo_binding.inc"

static void burst(void) {
 struct photo_jobs jobs={0};
 for (unsigned i=1;i<=64;i++)
  photo_record(&jobs,i,7,i+100,i+200,photo_pack((struct photo_info){i%5,1+i%9}));
 for (unsigned i=1;i<=64;i++) {
  photo_bind(&jobs,i,7,i+100,i+201,i);
  assert(!photo_take(&jobs,i));
  photo_bind(&jobs,i,7,i+100,i+200,i);
 }
 for (unsigned i=64;i;i--) {
  struct photo_info p=photo_unpack(photo_take(&jobs,i));
  assert(p.crop==i%5 && p.filter==1+i%9 && !photo_take(&jobs,i));
 }
 photo_record(&jobs,9,0,1,2,photo_pack((struct photo_info){3,0}));
 for (U i=1;i<=3;i++) photo_bind(&jobs,9,0,1,2,i);
 assert(photo_take(&jobs,3)==4 && photo_take(&jobs,1)==4);
 photo_record(&jobs,9,0,1,2,1);
 assert(!photo_take(&jobs,2));
 photo_record(&jobs,9,0,1,2,2);
 photo_bind(&jobs,9,0,1,2,5);
 photo_bind(&jobs,10,0,1,2,5);
 assert(!photo_take(&jobs,5));
 photo_bind(&jobs,9,0,1,2,6);
 jobs.busy=1;
 photo_record(&jobs,9,0,1,2,1);
 jobs.busy=0;
 assert(!photo_take(&jobs,6));
}
static void playback(void) {
 struct photo_cache c={0};
 U words[14]={1,4,8,0,12};
 uint8_t *m=(uint8_t *)words;
 m[0x26]=1; words[12]=6000; words[13]=4000;
 char s[PHOTO_DESCRIPTION_SIZE];
 U n=photo_description(s,1,"LinksLumi 400",0,8);
 assert(!strcmp(s,"GRSlot: LinksLumi 400 | 3:2 | BlackMist 1/4"));
 photo_begin(&c,1); photo_ifd(&c,1,256); photo_tag(&c,1,64,s,n); photo_commit(&c,1,m);
 struct photo_info p=photo_current(&c,m);
 unsigned short line[40];
 assert(!p.crop && p.filter==8 && photo_visible(0x04000001,2,p) && photo_line(line,p,1,0));
 for (unsigned i=0;i<5;i++) {
  unsigned index=(unsigned[]){4,8,12,14,16}[i];
  m[index]++;
  assert(photo_current(&c,m).filter==PHOTO_UNKNOWN);
  m[index]--;
 }
 m[18]=1; words[12]=4000;
 assert(!photo_current(&c,m).crop && photo_current(&c,m).filter==PHOTO_UNKNOWN);
 m[18]=0;
 photo_begin(&c,1); photo_ifd(&c,1,128);
 assert(photo_current(&c,m).filter==PHOTO_UNKNOWN);
 photo_tag(&c,1,64,s,n); photo_begin(&c,2);
 photo_tag(&c,1,64,s,n); photo_commit(&c,1,m); photo_commit(&c,2,m);
 p=photo_current(&c,m);
 assert(p.crop==4 && p.filter==PHOTO_UNKNOWN);
 photo_begin(&c,3); photo_ifd(&c,3,128); photo_tag(&c,3,64,s,n); photo_tag(&c,3,64,s,n); photo_commit(&c,3,m);
 assert(photo_current(&c,m).filter==PHOTO_UNKNOWN);
}
int main(int argc,char **argv) {
 burst(); playback();
 static unsigned char a[131072],copy[131072];
 if (argc==2 && !strcmp(argv[1],"--jpeg")) {
  U n=(U)fread(a,1,sizeof(a),stdin);
  U end=photo_extend(a,n,sizeof(a),photo_pack_full((struct photo_info){0,8},96),"LinksLumi 400");
  assert(end>n && !(end&31));
  assert(fwrite(a,1,end,stdout)==end);
  return 0;
 }
 for (U c=0;c<5;c++) for (U f=0;f<10;f++) {
  memset(a,0xff,sizeof(a));
  memcpy(a,"\xff\xd8\xff\xe1\0\x3c" "Exif\0\0II\x2a\0\x08\0\0\0",20);
  memset(a+20,0,6);
  memcpy(copy,a,sizeof(a));
  U v=photo_pack((struct photo_info){c,f});
  assert(photo_extend(a,64,65599,v,0)==64 && !memcmp(copy,a,sizeof(a)));
  U end=photo_extend(a,64,sizeof(a),v,0);
  assert(!(end&31) && (end>64)==!!(c||f));
  assert(!memcmp(a+end,copy+end,sizeof(a)-end));
  if (!c && !f) assert(!memcmp(a,copy,sizeof(a)));
  struct photo_info p;
  photo_load_app1(&p,1,a+2,end-2,0,0);
  assert(p.crop==c && p.filter==((c||f)?f:PHOTO_UNKNOWN));
 }
 /* Film-name-only default 3:2 + Off writes EXIF for phone, stays hidden on Playback Page 1. */
 memset(a,0xff,sizeof(a));
 memcpy(a,"\xff\xd8\xff\xe1\0\x3c" "Exif\0\0II\x2a\0\x08\0\0\0",20);
 memset(a+20,0,6);
 U v_film=photo_pack_full((struct photo_info){0,0},96);
 U end_film=photo_extend(a,64,sizeof(a),v_film,"LinksLumi 400");
 assert(end_film>64 && !(end_film&31));
 struct photo_info p_film;
 photo_load_app1(&p_film,1,a+2,end_film-2,6000,4000);
 assert(p_film.crop==0 && p_film.filter==0 && !photo_visible(0x04000001,2,p_film));
 return 0;
}
