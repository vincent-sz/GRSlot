/* SPDX-License-Identifier: LicenseRef-MITNC-1.0 */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "../source/filminfo/photo_info.inc"
#include "../source/filminfo/photo_app1.inc"

int main(int argc,char **argv) {
 unsigned char a[65537],before[256];
 struct photo_info p;
 for (unsigned big=0;big<=1;big++) {
  for (unsigned c=0;c<5;c++) for (unsigned f=0;f<10;f++) {
   memset(a,0xa5,sizeof(before));
   memcpy(a,"\xff\xe1\0\x2e" "Exif\0\0",10);
   a[10]=a[11]=big?'M':'I';
   photo_put(a+12,2,big,42);
   photo_put(a+14,4,big,8);
   photo_put(a+18,2,big,2);
   for (unsigned i=0;i<2;i++) {
    unsigned char *e=a+20+i*12;
    photo_put(e,2,big,i?0x112:0x100);
    photo_put(e+2,2,big,3);
    photo_put(e+4,4,big,1);
    photo_put(e+8,4,big,0);
    photo_put(e+8,2,big,i?1:6000);
   }
   memset(a+44,0,4);
   memcpy(before,a,sizeof(before));
   struct photo_info shot={c,f};
   assert(photo_store_app1(a,48,256,0,0,shot)==48);
   assert(photo_store_app1(a,48,48,1,0,shot)==48);
   assert(!memcmp(before,a,sizeof(before)));
   unsigned len=photo_store_app1(a,48,256,1,0,shot);
   if (!c && !f) assert(len==48 && !memcmp(before,a,sizeof(before)));
   else assert(len>48 && len<256);
   photo_load_app1(&p,1,a,len,6000,4000);
   assert(p.crop==c && p.filter==((c||f)?f:PHOTO_UNKNOWN));
   assert(photo_visible(0x4000001,2,p)==!!(c||f));
   assert(!photo_visible(0x4000001,1,p) && !photo_visible(0x4000002,2,p));
   for (int zh=0;zh<=1;zh++) for (int compact=0;compact<=1;compact++) {
    unsigned short line[40];
    unsigned n=photo_line(line,p,zh,compact);
    assert(n && n<40 && !line[n]);
   }
   memcpy(before,a,sizeof(before));
   assert(photo_store_app1(a,len,256,1,0,shot)==len && !memcmp(before,a,sizeof(before)));
   photo_load_app1(&p,0,a,len,4000,4000);
   assert(!p.crop && p.filter==PHOTO_UNKNOWN);
   for (unsigned k=0;k<len;k++) {
    photo_load_app1(&p,1,a,k,4000,5336);
    assert(p.crop==2 && p.filter==PHOTO_UNKNOWN);
   }
   if (len>48) {
    unsigned char *desc=a+48+2+12;
    photo_put(desc+8,4,big,0xffffffffu);
    photo_load_app1(&p,1,a,len,6000,2216);
    assert(p.crop==3 && p.filter==PHOTO_UNKNOWN);
   }
  }
 }
 if (argc==2 && !strcmp(argv[1],"--app1")) {
  unsigned len=(unsigned)fread(a,1,sizeof(a),stdin);
  unsigned end=photo_store_app1(a,len,sizeof(a),1,"LinksLumi 400",(struct photo_info){3,9});
  assert(end>len);
  photo_load_app1(&p,1,a,end,0,0);
  assert(p.crop==3 && p.filter==9);
  assert(fwrite(a,1,end,stdout)==end);
 }
 return 0;
}
