#include "../../source/filminfo/photo_info.inc"
#define CHECK(x) do { if (!(x)) return __LINE__; } while (0)
int main(void) {
 char text[PHOTO_DESCRIPTION_SIZE];
 for (unsigned a=0;a<5;a++) for (unsigned f=0;f<10;f++) {
  text[0]='!';
  CHECK(!photo_description(text,0,0,a,f) && text[0]=='!');
  unsigned n=photo_description(text,1,0,a,f);
  CHECK((n!=0)==(a || f));
  if (!n) CHECK(text[0]=='!');
  struct photo_info p=photo_read(1,text,n,6000,4000);
  /* Also verify with film name prefix */
  char ftext[PHOTO_DESCRIPTION_SIZE];
  unsigned fn=photo_description(ftext,1,"LinksLumi 400",a,f);
  CHECK(fn>0 && fn<=PHOTO_DESCRIPTION_SIZE);
  struct photo_info fp=photo_read(1,ftext,fn,6000,4000);
  CHECK(fp.crop==a && fp.filter==f);
  CHECK(photo_visible(0x04000001,2,fp)==(a || f));
  unsigned short line[40];
  for (int zh=0;zh<2;zh++) {
   unsigned full=photo_line(line,p,zh,0);
   CHECK(full<40 && !line[full]);
   unsigned compact=photo_line(line,p,zh,1);
   CHECK(compact<full && !line[compact]);
  }
  CHECK(p.crop==a && p.filter==(n?f:PHOTO_UNKNOWN));
  CHECK(photo_visible(0x04000001,2,p)==(a || f));
  CHECK(!photo_visible(0x04000001,0x102,p));
  CHECK(!photo_visible(0x04000001,0,p));
  CHECK(!photo_visible(0,2,p));
  CHECK(!photo_visible(0x04000001,2,photo_read(0,text,n,4000,4000)));
  CHECK(!photo_visible(0x04000001,2,photo_read(1,0,0,6000,4000)));
  for (unsigned i=0;i<n;i++) CHECK(photo_read(1,text,i,6000,4000).filter==PHOTO_UNKNOWN);
 }
 CHECK(photo_read(1,0,0,5336,4000).crop==2);
 CHECK(photo_read(1,0,0,6000,2216).crop==3);
 CHECK(photo_read(1,0,0,4000,4000).crop==4);
 CHECK(photo_read(1,0,0,4200,2800).crop==0);
 CHECK(photo_read(1,text,999,6000,2216).filter==PHOTO_UNKNOWN);
 return 0;
}
