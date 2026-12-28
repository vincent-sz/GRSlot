/* SPDX-License-Identifier: LicenseRef-MITNC-1.0 */
/* 0x53179e34 checks controller +124 and +306 before calling this site.
 * Table 0x53b30fa0, index 97: native StringView at (380,380), 320x40.
 * Native 0x5339150c hardcodes language=0 (Latin font), so pass clean ASCII
 * directly to stock 0x53390ef8 (max 15 chars / 264px <= 320px). */
static U photo_ascii_line(char out[32], struct photo_info p) {
 static const char *const filters[]={
  "Off","HDF Lo","HDF Mid","HDF Hi","800T Lo","800T Mid","800T Hi",
  "BM 1/8","BM 1/4","BM 1/2","--"};
 if (p.crop>=5 || p.filter>PHOTO_UNKNOWN) return 0;
 U n=0;
 for (const char *a=photo_aspects[p.crop];*a;a++) out[n++]=*a;
 out[n++]=' '; out[n++]='|'; out[n++]=' ';
 for (const char *f=filters[p.filter];*f;f++) out[n++]=*f;
 out[n]=0;
 return n;
}

U grs_playback_line(uint8_t *widget, const char *stock) {
 if (!widget || !stock || *stock) return 0;
 void *ap=((void *(*)(void))0x5320ad88u)();
 if (!ap) return 0;
 const uint8_t *model=((const uint8_t *(*)(void *))0x5320b97cu)(ap);
 if (!model || !model[0] || !photo_is_jpeg_type(model[0x12])) return 0;
 struct photo_info p=photo_current(PHOTO_CACHE,model);
 if (!p.crop && (p.filter == 0 || p.filter == PHOTO_UNKNOWN)) return 0;

 char line[32];
 if (!photo_ascii_line(line,p)) return 0;
 ((void (*)(void *,const char *))0x53390ef8u)(widget,line);
 return 1;
}
