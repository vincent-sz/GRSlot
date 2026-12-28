/* SPDX-License-Identifier: LicenseRef-MITNC-1.0 */
/* One isolated JPEG APP1 segment, including FF E1 and length. Never pass a
 * pointer to a packed JPEG with occupied data following the segment. */
typedef unsigned char PhotoByte;
struct photo_ifd { unsigned offset, entries, big; };

static unsigned photo_get(const PhotoByte *p, unsigned n, unsigned big) {
 unsigned v=0;
 for (unsigned i=0;i<n;i++) v=(v<<8)|p[big?i:n-1-i];
 return v;
}
static void photo_put(PhotoByte *p,unsigned n,unsigned big,unsigned v) {
 for (unsigned i=0;i<n;i++,v>>=8) p[big?n-1-i:i]=(PhotoByte)v;
}

static int photo_ifd0(const PhotoByte *a,unsigned len,struct photo_ifd *out) {
 static const PhotoByte exif[]={'E','x','i','f',0,0};
 if (!a || len<24 || len>65537 || a[0]!=255 || a[1]!=225 ||
     photo_get(a+2,2,1)!=len-2) return 0;
 for (unsigned i=0;i<6;i++) if (a[4+i]!=exif[i]) return 0;
 const PhotoByte *t=a+10;
 unsigned big=t[0]=='M';
 if ((!big && t[0]!='I') || t[0]!=t[1] || photo_get(t+2,2,big)!=42) return 0;
 unsigned off=photo_get(t+4,4,big);
 if (off<8 || off>len-16) return 0;
 unsigned entries=photo_get(t+off,2,big);
 if (entries*12>len-16-off) return 0;
 *out=(struct photo_ifd){off,entries,big};
 return 1;
}

/* Reset before inspecting the file. Never use a previous file's value on error. */
static inline void photo_load_app1(struct photo_info *out,unsigned jpeg,const PhotoByte *a,
                            unsigned len,unsigned w,unsigned h) {
 *out=photo_read(jpeg,0,0,w,h);
 struct photo_ifd d;
 if (!jpeg || !photo_ifd0(a,len,&d)) return;
 const PhotoByte *e=a+12+d.offset;
 const char *s=0;
 unsigned n=0;
 for (unsigned i=0;i<d.entries;i++,e+=12) {
  if (photo_get(e,2,d.big)!=0x10e) continue;
  if (s || photo_get(e+2,2,d.big)!=2) return;
  n=photo_get(e+4,4,d.big);
  unsigned off=photo_get(e+8,4,d.big);
  if (n<=4 || n>PHOTO_DESCRIPTION_SIZE || n>len-10 || off<8 || off>len-10-n) return;
  s=(const char *)(a+10+off);
 }
 if (s) *out=photo_read(1,s,n,w,h);
}

/* Clone only the root directory into the caller's unused tail. Preserve all
 * existing TIFF-relative pointers, next IFD, thumbnail and MakerNote bytes.
 * Returns original length without writes on refusal. */
static unsigned photo_store_app1(PhotoByte *a,unsigned len,unsigned capacity,
                                 unsigned jpeg,const char *film_name,struct photo_info applied) {
 char text[PHOTO_DESCRIPTION_SIZE];
 unsigned n=photo_description(text,jpeg,film_name,applied.crop,applied.filter);
 struct photo_ifd d;
 if (!n || len>capacity || !photo_ifd0(a,len,&d)) return len;
 unsigned root=(len+1u)&~1u, data=root+18+12*d.entries;
 unsigned end=(data+n+1u)&~1u;
 if (end>65537 || end>capacity) return len;
 const PhotoByte *src=a+12+d.offset;
 unsigned split=0,prev=0;
 for (unsigned i=0;i<d.entries;i++) {
  unsigned tag=photo_get(src+12*i,2,d.big);
  if (tag==0x10e || (i && tag<=prev)) return len;
  if (tag<0x10e) split+=12;
  prev=tag;
 }
 if (root!=len) a[len]=0;
 photo_put(a+root,2,d.big,d.entries+1);
 PhotoByte *dst=a+root+2;
 for (unsigned i=0;i<12*d.entries+4;i++) dst[i+(i>=split?12:0)]=src[i];
 photo_put(dst+split,2,d.big,0x10e);
 photo_put(dst+split+2,2,d.big,2);
 photo_put(dst+split+4,4,d.big,n);
 photo_put(dst+split+8,4,d.big,data-10);
 for (unsigned i=0;i<n;i++) a[data+i]=(PhotoByte)text[i];
 if (data+n<end) a[data+n]=0;
 photo_put(a+14,4,d.big,root-10);
 photo_put(a+2,2,1,end-2);
 return end;
}
