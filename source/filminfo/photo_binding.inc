/* SPDX-License-Identifier: LicenseRef-MITNC-1.0 */
/* GR III 2.10. No private fields in native objects. Addresses below are
 * identities, never dereferenced after the native call that supplied them. */
struct photo_job {
 U owner, token, main_desc, thumb_desc, value;
 U target[3]; /* StoreImage iterates up to three output records */
};
struct photo_jobs { U busy, stale, next; struct photo_job slot[CAP_RING_SIZE]; };
struct photo_cache {
 U jobs, reader, pending, valid;
 U id[4];
};
_Static_assert(sizeof(struct photo_cache)==32, "photo RAM budget");
#define PHOTO_CACHE ((volatile struct photo_cache *)0x5503a0a0u)

static U photo_pack(struct photo_info p) {
 return p.crop<5 && p.filter<10 ? 1+p.crop+8*p.filter : 0;
}
static U photo_pack_full(struct photo_info p, U film_uid) {
 U base=photo_pack(p);
 return base ? (base | ((film_uid & 0xffffu) << 16u)) : 0;
}
static int photo_has_desc(U v) {
 return (v & 0xffu) > 1u || (v >> 16u) != 0u;
}
static struct photo_info photo_unpack(U v) {
 U b=v & 0xffu;
 return (struct photo_info){(b-1)&7,(b-1)>>3};
}

/* Never wait on a preempted RTOS task. If ownership cannot be obtained,
 * discard outstanding associations before the next operation. */
static int photo_lock(struct photo_jobs *jobs) {
 if (!jobs) return 0;
 for (U n=0;n<64;n++) {
  if (!__sync_bool_compare_and_swap(&jobs->busy,0,1)) continue;
  if (__atomic_exchange_n(&jobs->stale,0,__ATOMIC_ACQUIRE))
   for (U i=0;i<CAP_RING_SIZE;i++) jobs->slot[i].owner=0;
  return 1;
 }
 __atomic_store_n(&jobs->stale,1,__ATOMIC_RELEASE);
 return 0;
}
static void photo_unlock(struct photo_jobs *jobs) {
 __atomic_store_n(&jobs->busy,0,__ATOMIC_RELEASE);
}

/* The JPEG and StoreImage configs are embedded at recipe +9b8 and +b4c.
 * 5350ea7c/a8/ac and 5350e9b0/f0/f4 assign the same token and descriptors.
 * Invalidate recycled owners even for a default or cancelled job. */
static void photo_record(struct photo_jobs *jobs,U owner,U token,U main,U thumb,U value) {
 if (!owner || !photo_lock(jobs)) return;
 for (U i=0;i<CAP_RING_SIZE;i++)
  if (jobs->slot[i].owner==owner) jobs->slot[i].owner=0;
 if (main && thumb && photo_has_desc(value)) {
  struct photo_job *j=&jobs->slot[jobs->next++%CAP_RING_SIZE];
  j->owner=owner; j->token=token; j->main_desc=main; j->thumb_desc=thumb; j->value=value;
  for (U k=0;k<3;k++) j->target[k]=0;
 }
 photo_unlock(jobs);
}

/* 5350c21c builds ImageInformation[main] only for the JPEG branch.
 * 53695474..a8 install main/sub/thumbnail at writeInfo +20/+1c/+18 (+4/+50/+9c). */
static void photo_bind(struct photo_jobs *jobs,U owner,U token,U main,U thumb,U target) {
 if (!target || !photo_lock(jobs)) return;
 struct photo_job *match=0;
 for (U i=0;i<CAP_RING_SIZE;i++) {
  struct photo_job *j=&jobs->slot[i];
  for (U k=0;k<3;k++) if (j->target[k]==target) j->target[k]=0;
  if (owner && j->owner==owner && j->token==token &&
      j->main_desc==main && j->thumb_desc==thumb) match=j;
 }
 if (match) for (U k=0;k<3;k++)
  if (!match->target[k]) { match->target[k]=target; break; }
 photo_unlock(jobs);
}
static U photo_take(struct photo_jobs *jobs,U target) {
 if (!target || !photo_lock(jobs)) return 0;
 U v=0;
 for (U i=0;i<CAP_RING_SIZE;i++) {
  struct photo_job *j=&jobs->slot[i];
  if (!j->owner) continue;
  for (U k=0;k<3;k++) if (j->target[k]==target) {
   j->target[k]=0;
   v=j->value;
  }
 }
 photo_unlock(jobs);
 return v;
}

/* SOI, APP1, then the native subimage marker. The native limit is f7fe
 * for the length field. Reserve the whole next segment before any write. */
static U photo_extend(PhotoByte *base,U total,U capacity,U value,const char *film_name) {
 if (!base || !photo_has_desc(value) || total<32 || (total&31) || total>0xf800 ||
     capacity<65536 || total>capacity-65536 || base[0]!=255 || base[1]!=216) return total;
 U limit=(capacity-65536)&~31u;
 if (limit>0xf800) limit=0xf800;
 U n=photo_store_app1(base+2,total-2,limit-2,1,film_name,photo_unpack(value))+2;
 if (n==total) return total;
 U padded=(n+31)&~31u;
 for (U i=n;i<padded;i++) base[i]=255;
 photo_put(base+4,2,1,padded-4);
 return padded;
}

/* FileID is built by 534dffec. Also compare both native identity words
 * and the JPEG type. 534adf34 and 532b2c08 transfer these fields unchanged. */
static U photo_identity(const uint8_t *m,U i) {
 if (i==0) return *(const U *)(m+4);
 if (i==1) return *(const U *)(m+8);
 if (i==2) return m[12] | ((U)*(const uint16_t *)(m+14)<<8);
 return *(const uint16_t *)(m+16) | ((U)m[18]<<16);
}
/* The submitter, EXIF worker and widget can run on different cores.
 * Do not hold this small critical section across calls into the RTOS.
 * A contending parse cancels publication rather than inheriting a tag. */
enum { PHOTO_BUSY=256, PHOTO_CANCEL=257 };
static U photo_enter(volatile struct photo_cache *c) {
 for (U i=0;i<64;i++) {
  U v=__atomic_load_n(&c->valid,__ATOMIC_ACQUIRE);
  if (v<PHOTO_BUSY && __sync_bool_compare_and_swap(&c->valid,v,PHOTO_BUSY)) return v;
 }
 return PHOTO_BUSY;
}
static void photo_leave(volatile struct photo_cache *c,U v) {
 if (__sync_bool_compare_and_swap(&c->valid,PHOTO_BUSY,v)) return;
 c->reader=0;
 c->pending=0;
 __atomic_store_n(&c->valid,0,__ATOMIC_RELEASE);
}
static void photo_begin(volatile struct photo_cache *c,U reader) {
 if (photo_enter(c)==PHOTO_BUSY) {
  U old=__atomic_exchange_n(&c->valid,PHOTO_CANCEL,__ATOMIC_ACQ_REL);
  if (old<PHOTO_BUSY) photo_leave(c,0);
  return;
 }
 c->pending=0;
 c->reader=reader;
 photo_leave(c,0);
}
static void photo_ifd(volatile struct photo_cache *c,U reader,U total) {
 U v=photo_enter(c);
 if (v==PHOTO_BUSY) return;
 /* 535f020c: total includes SOI, marker and length. TIFF begins at 12. */
 if (reader && c->reader==reader)
  c->pending=total>=26 && total<=65539 ? (total-12)<<8 : 0;
 photo_leave(c,v);
}
static void photo_tag(volatile struct photo_cache *c,U reader,U off,const char *s,U n) {
 U v=photo_enter(c);
 if (v==PHOTO_BUSY) return;
 if (reader && c->reader==reader) {
  U len=c->pending>>8;
  U ok=!(c->pending&255) && off>=8 && off<=len && n<=len-off;
  U tag=ok ? photo_pack(photo_read(1,s,n,0,0)) : 0;
  c->pending=(len<<8)|(tag ? tag : 255);
 }
 photo_leave(c,v);
}
/* Matches stock 0x532b3560: 0=JPG, 2=RAW+JPG, 4=Multi-JPG; 1=RAW-only, 3=Movie. */
static inline int photo_is_jpeg_type(U t) {
 return t == 0u || t == 2u || t == 4u;
}
static void photo_commit(volatile struct photo_cache *c,U reader,const uint8_t *m) {
 U v=photo_enter(c);
 if (v==PHOTO_BUSY) return;
 if (reader && c->reader==reader) {
  c->reader=0;
  v=c->pending&255;
  if (v==255 || !photo_is_jpeg_type(m[18])) v=0;
  for (U i=0;i<4;i++) c->id[i]=photo_identity(m,i);
 }
 photo_leave(c,v);
}
static struct photo_info photo_current(volatile struct photo_cache *c,const uint8_t *m) {
 U v=photo_enter(c);
 if (v!=PHOTO_BUSY) {
  int match=v && m[0] && photo_is_jpeg_type(m[18]) && m[0x26];
  for (U i=0;match && i<4;i++) match=c->id[i]==photo_identity(m,i);
  photo_leave(c,v);
  if (match) return photo_unpack(v);
 }
 return photo_read(m[0] && photo_is_jpeg_type(m[18]),0,0,*(const U *)(m+48),*(const U *)(m+52));
}

#ifdef GRS_ENABLE_ASPECT_HDF
_Static_assert(CROP_STATE_ADDR+sizeof(struct crop_state)<=0x5503a0a0u &&
               0x5503a0a0u+sizeof(struct photo_cache)<=HDF_STATE_ADDR,"photo cache overlap");
_Static_assert(__builtin_offsetof(struct jpeg_crop_backup,applied_crop)==40 &&
               __builtin_offsetof(struct jpeg_crop_backup,applied_filter)==44,"JPEG frame ABI");

static struct photo_jobs *photo_table(int create) {
 U p=__atomic_load_n(&PHOTO_CACHE->jobs,__ATOMIC_ACQUIRE);
 if (!p && create) {
  struct photo_jobs *fresh=((void *(*)(U))0x536af2a8u)(sizeof(*fresh));
  if (!fresh) return 0;
  for (U i=0;i<sizeof(*fresh);i++) ((uint8_t *)fresh)[i]=0;
  if (!__sync_bool_compare_and_swap(&PHOTO_CACHE->jobs,0,(U)fresh))
   ((void (*)(void *))0x536af2e4u)(fresh);
  p=__atomic_load_n(&PHOTO_CACHE->jobs,__ATOMIC_ACQUIRE);
 }
 return (struct photo_jobs *)p;
}
void grs_photo_init(void *recipe) {
 photo_record(photo_table(0),(U)recipe,0,0,0,0);
}
void grs_photo_encoded(const U *cfg,const struct jpeg_crop_backup *bk) {
 if (!cfg || !crop_valid_ptr((U)cfg) || ((U)cfg&3) || cfg[0]!=0x53d0fbe0u) return;
 U owner=(U)cfg-RD_JPEG_OFFSET;
 U crop=bk->applied_crop & 0xffu;
 U film_uid=bk->applied_crop >> 16u;
 U value=bk->cap_valid ? photo_pack_full((struct photo_info){crop,bk->applied_filter},film_uid) : 0;
 photo_record(photo_table(photo_has_desc(value)),owner,cfg[13],cfg[19],cfg[20],value);
}
void grs_photo_store(const U *store,const void *thumbnail) {
 if (store[0]!=0x53d0fc20u) { photo_take(photo_table(0),(U)thumbnail); return; }
 photo_bind(photo_table(0),(U)store-0xb4c,store[13],store[20],store[21],(U)thumbnail);
}
void grs_photo_wrap(U *writer,const void *thumbnail) {
 const U *info=(const U *)writer[2];
 if (!info || !crop_valid_ptr((U)info)) return;
 U slot=*(const uint8_t *)info;
 if (slot>1u) return;
 U base_idx=6u+slot*4u;
 U thm_ptr=info[base_idx+0u];
 U sub_ptr=info[base_idx+1u];
 U main_ptr=info[base_idx+2u];
 /* 0x53695474..a8 installs main=r4+0x04, sub=r4+0x50 (+76), thumb=r4+0x9c (+152).
  * 0x5350c21c (r3=0) binds main_ptr, while 0x53603898 receives thm_ptr. */
 if (thm_ptr!=(U)thumbnail || sub_ptr!=main_ptr+76u || thm_ptr!=main_ptr+152u) return;
 U value=photo_take(photo_table(0),main_ptr);
 if (!photo_has_desc(value)) value=photo_take(photo_table(0),(U)thumbnail);
 if (!photo_has_desc(value) || writer[18]<4 || writer[17]!=writer[18]-4) return;
 U film_uid=value >> 16u;
 const struct film *f=film_uid ? lookup(film_uid) : 0;
 const char *film_name=f ? f->name : 0;
 U total=photo_extend((PhotoByte *)writer[6],writer[18],writer[7],value,film_name);
 if (total==writer[18]) return;
 /* 536038a4 consumes +48 before building the following APP segment. */
 writer[17]=total-4;
 writer[18]=total;
 photo_put((PhotoByte *)writer+0x70,2,1,total-4);
}

/* 534ecaa0 submits and waits. The same readInfo is passed through
 * 535f0bb4 -> 535f02c4 -> 535efb70, then to 534eae74 on success only. */
void grs_photo_begin(const void *info) {
 photo_begin(PHOTO_CACHE,(U)info);
}
void grs_photo_ifd(const U *reader) {
 photo_ifd(PHOTO_CACHE,reader[2],reader[0x84/4]);
}
void grs_photo_entry(const U *handler,const U *entry) {
 const uint16_t *fields=(const uint16_t *)entry;
 if (fields[2]!=0x10e || fields[3]!=2 || entry[2]<=4 || entry[2]>PHOTO_DESCRIPTION_SIZE) return;
 /* 535d0504: out-of-line ASCII is the parsed value at +10, never
  * interpret the in-file offset at +0c as an address. */
 U ptr=entry[4];
 if (!crop_valid_ptr(ptr) || ptr>0xc0000000u-entry[2]) return;
 photo_tag(PHOTO_CACHE,handler[1],entry[3],(const char *)ptr,entry[2]);
}
void grs_photo_commit(const void *info,const uint8_t *model) {
 photo_commit(PHOTO_CACHE,(U)info,model);
}
#endif
