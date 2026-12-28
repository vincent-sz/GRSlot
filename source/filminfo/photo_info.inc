/* SPDX-License-Identifier: LicenseRef-MITNC-1.0 */
/* Stateless helpers. The caller must supply completed JPEG results, never menu settings. */
struct photo_info { unsigned crop, filter; };
enum { PHOTO_UNKNOWN = 10, PHOTO_DESCRIPTION_SIZE = 80 };
static const char *const photo_aspects[] = {"3:2","40mm","4:3","65:24","1:1"};
static const char *const photo_filters[] = {
 "Off","HDF Low","HDF Mid","HDF High","800T Low","800T Mid","800T High",
 "BlackMist 1/8","BlackMist 1/4","BlackMist 1/2"
};
_Static_assert(sizeof("GRSlot: 65:24 | BlackMist 1/2") <= PHOTO_DESCRIPTION_SIZE, "IFD0 ASCII capacity");

/* Zero means leave the original IFD entry alone. Count includes the TIFF terminator.
 * Formats:
 *   film + crop/filter: "GRSlot: <film> | <aspect> | <filter>"
 *   film only (3:2+Off): "GRSlot: <film>"
 *   crop/filter only:    "GRSlot: <aspect> | <filter>" */
static inline unsigned photo_description(char out[PHOTO_DESCRIPTION_SIZE], unsigned jpeg,
                                  const char *film_name, unsigned crop, unsigned applied_filter) {
 int has_film = film_name && film_name[0];
 int has_cf = (crop != 0u || applied_filter != 0u);
 if (!jpeg || crop >= 5 || applied_filter >= 10 || (!has_film && !has_cf)) return 0;
 unsigned n = 0;
 const char *prefix = "GRSlot: ";
 for (const char *p = prefix; *p; p++) out[n++] = *p;
 if (has_film) {
  /* Reserve space for optional " | <aspect> | <filter>" (<= 24B) + NUL so aspect/filter never truncate. */
  unsigned max_film = has_cf ? (PHOTO_DESCRIPTION_SIZE - 1u - n - 24u) : (PHOTO_DESCRIPTION_SIZE - 1u - n);
  unsigned copied = 0;
  for (const char *p = film_name; *p && copied < max_film; p++) {
   unsigned char ch = (unsigned char)*p;
   if (ch >= 0x20u && ch < 0x7fu) {
    out[n++] = (char)ch;
    copied++;
   }
  }
  if (!copied) has_film = 0;
  if (!has_film && !has_cf) return 0;
 }
 if (has_cf) {
  if (has_film) {
   out[n++] = ' '; out[n++] = '|'; out[n++] = ' ';
  }
  const char *parts[] = {photo_aspects[crop], " | ", photo_filters[applied_filter]};
  for (unsigned i = 0; i < 3; i++)
   for (const char *p = parts[i]; *p; p++) {
    if (n >= PHOTO_DESCRIPTION_SIZE - 1u) return 0;
    out[n++] = *p;
   }
 }
 out[n] = 0;
 return n + 1;
}

static int photo_match(const char **s, const char *end, const char *token) {
 const char *p=*s;
 while (*token) {
  if (p==end || *p++!=*token++) return 0;
 }
 *s=p;
 return 1;
}

static int photo_parse_cf(const char *s, const char *end, struct photo_info *out) {
 for (unsigned a = 0; a < 5; a++) {
  const char *p = s;
  if (!photo_match(&p, end, photo_aspects[a])) continue;
  if (!photo_match(&p, end, " | ")) return 0;
  for (unsigned f = 0; f < 10; f++) {
   const char *q = p;
   if (photo_match(&q, end, photo_filters[f]) && q == end) {
    out->crop = a;
    out->filter = f;
    return 1;
   }
  }
  return 0;
 }
 return 0;
}

/* Only pass a range already validated against the current file's APP1 bounds. */
static struct photo_info photo_read(unsigned jpeg, const char *s, unsigned count,
                                    unsigned w, unsigned h) {
 struct photo_info result={0,PHOTO_UNKNOWN};
 if (!jpeg) return result;
 if (s && count && count<=PHOTO_DESCRIPTION_SIZE && !s[count-1]) {
  const char *end=s+count-1;
  if (photo_match(&s,end,"GRSlot: ") && s<end) {
   struct photo_info parsed={0,0};
   if (photo_parse_cf(s,end,&parsed)) return parsed;
   /* Format with film name prefix: "GRSlot: <film> | <aspect> | <filter>" or "GRSlot: <film>". */
   for (const char *p=s; p+3<=end; p++) {
    if (p[0]==' ' && p[1]=='|' && p[2]==' ' && photo_parse_cf(p+3,end,&parsed)) return parsed;
   }
   /* Film-name-only GRSlot tag means default 3:2 + Off (hidden on Playback Page 1). */
   return (struct photo_info){0,0};
  }
 }
 /* Main JPEG sizes are rounded to 8 pixels by crop_compute_rect. */
 if (w<h) { unsigned t=w;w=h;h=t; }
 if (h<128 || w>65535) return result;
 if (w==h) result.crop=4;
 else if (w*3+15>=h*4 && w*3<=h*4+15) result.crop=2;
 else if (h*65+325>=w*24 && h*65<=w*24+325) result.crop=3;
 return result;
}

static inline int photo_visible(unsigned state, unsigned page, struct photo_info info) {
 return state==0x04000001u && page==2 && info.crop<5 && info.filter<=PHOTO_UNKNOWN &&
        (info.crop || (info.filter && info.filter!=PHOTO_UNKNOWN));
}

/* UTF-16, terminated. Measure the labeled line first, retry compact if needed. */
static inline unsigned photo_line(unsigned short out[40], struct photo_info p, int zh, int compact) {
 static const unsigned short *const en_filter[]={
  u"Off",u"HDF Lo",u"HDF Mid",u"HDF Hi",u"800T Lo",u"800T Mid",u"800T Hi",
  u"BM 1/8",u"BM 1/4",u"BM 1/2",u"--"};
 static const unsigned short *const zh_filter[]={
  u"关",u"HDF弱",u"HDF中",u"HDF强",u"800T弱",u"800T中",u"800T强",
  u"黑柔弱",u"黑柔中",u"黑柔强",u"--"};
 if (p.crop>=5 || p.filter>PHOTO_UNKNOWN) return 0;
 unsigned n=0;
 const unsigned short *prefix=compact?u"":zh?u"画幅: ":u"Crop: ";
 const unsigned short *middle=compact?u" | ":zh?u"  滤镜: ":u"  Filter: ";
 const unsigned short *filter=(zh?zh_filter:en_filter)[p.filter];
 while (*prefix) out[n++]=*prefix++;
 for (const char *a=photo_aspects[p.crop];*a;a++) out[n++]=*a;
 while (*middle) out[n++]=*middle++;
 while (*filter) out[n++]=*filter++;
 out[n]=0;
 return n;
}
