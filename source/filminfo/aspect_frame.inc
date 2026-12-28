/* SPDX-License-Identifier: LicenseRef-MITNC-1.0 */
/* GRSlot Aspect Frame Overlay + JPEG-only Center Crop + ADJ Crop (0x10) Hook.
 * Zero GRMod code, zero ICONBIN edits, zero RAW pipeline edits.
 * Modes: 0=3:2 (stock 28mm), 1=40mm (3:2), 2=4:3, 3=65:24 (XPan), 4=1:1.
 * Persistence: independent single-key DomainData records GRS4A_CFM (Crop) and
 * GRS4A_HFM (HDF) — matching XerFilm's two-file design (XerFrame + XerFilmGR)
 * so setting one can never overwrite the other — with native F: + H:\DOMDTBK\
 * dual-copy redundancy (0x53825fa8 / 0x53825648) and 0x5323f274 commit flush.
 * Capture gating: synchronous Shooting capture-token registration at 0x5346afec
 * matched against *(config + 0x34) inside async JPEG worker 0x535047d4. */

#define CROP_MODE_COUNT 5u
#define HDF_MODE_COUNT 10u /* 0=Off, 1..3=White HDF, 4..6=Red 800T, 7..9=Black Mist 1/8,1/4,1/2 */
#define CFM_MAGIC 0x314d4643u  /* 'CFM1' */
#define HFM_MAGIC 0x314d4648u  /* 'HFM1' */
#define CAP_RING_SIZE 64u
/* Dedicated 128-byte gap between stock .data end (0x5503a080) and stock .bss
 * start (0x5503a100), 8 MB before the stock main heap (0x558043c0).
 * Hardware-zeroed on every cold and warm boot by Core-0's pre-SMP BSS loop
 * (0x530003a8..0x530003c4, start patched at 0x5300045c -> 0x5503a080).
 * CROP_STATE and HDF_STATE sit on separate 64-byte cache lines. */
#define CROP_STATE_ADDR 0x5503a080u /* 0x5503a080..0x5503a09f (32B) */
#define HDF_STATE_ADDR  0x5503a0c0u /* 0x5503a0c0..0x5503a0d7 (24B) */

struct crop_state {
 U ready;       /* 0=unloaded, 1=loaded, 2=runtime set before store ready */
 U busy;        /* CAS spinlock for persistence */
 U mode;        /* active crop mode 0..4 */
 U saved_mode;  /* last persisted crop mode (0xffffffff = dirty) */
 void *shoot_ctrl;
 void *shoot_win;
 void *cap_ring; /* heap-allocated struct cap_ring* */
 U cap_fb_idx;   /* reserved / fallback counter */
};

struct hdf_state {
 U ready;       /* 0=unloaded, 1=loaded, 2=runtime set before store ready */
 U busy;        /* reserved */
 U mode;        /* active HDF mode 0..6 */
 U saved_mode;  /* last persisted HDF mode (0xffffffff = dirty) */
 U cap_fb_tok;  /* inline 1-entry capture token fallback if heap OOM */
 U cap_fb_val;  /* packed crop_mode | (hdf_mode << 8) */
};

struct dd_mode_record {
 U magic;
 U mode;
 U reserved;
 U crc;
};

struct cap_entry {
 U token;
 U packed; /* single aligned 32-bit word: crop_mode | (hdf_mode << 8) — immune to split/ABA reads */
};

struct cap_ring {
 U next_idx;
 U reserved;
 struct cap_entry entries[CAP_RING_SIZE];
};

struct jpeg_crop_backup {
 void *desc;
 U orig_y;
 U orig_uv;
 U orig_wh;
 void *config;
 void *aux_buf;
 void *orig_thumb;
 void *orig_prev;
 U cap_valid;
 U hdf_mode;
 U applied_crop;
 U applied_filter;
};

#define CROP_STATE ((volatile struct crop_state *)CROP_STATE_ADDR)
#define HDF_STATE ((volatile struct hdf_state *)HDF_STATE_ADDR)
_Static_assert(CROP_STATE_ADDR + sizeof(struct crop_state) <= HDF_STATE_ADDR, "crop_state fits before hdf_state");
_Static_assert(HDF_STATE_ADDR + sizeof(struct hdf_state) <= 0x5503a100u, "hdf_state fits in 128B gap");
_Static_assert(sizeof(struct dd_mode_record) == 16u, "dd mode record layout");
_Static_assert(sizeof(struct jpeg_crop_backup) <= 48u, "jpeg_crop_backup fits trampoline frame");

static const char cfm_key[] = "GRS4A_CFM";
static const char hfm_key[] = "GRS4A_HFM";
static const uint16_t crop_u16_0[] = {u'3', u':', u'2', 0};
static const uint16_t crop_u16_1[] = {u'4', u'0', u'm', u'm', 0};
static const uint16_t crop_u16_2[] = {u'4', u':', u'3', 0};
static const uint16_t crop_u16_3[] = {u'6', u'5', u':', u'2', u'4', 0};
static const uint16_t crop_u16_4[] = {u'1', u':', u'1', 0};
static const U crop_text_descs[CROP_MODE_COUNT][2] = {
 {0x100u | 4u, (U)crop_u16_0},
 {0x100u | 5u, (U)crop_u16_1},
 {0x100u | 4u, (U)crop_u16_2},
 {0x100u | 6u, (U)crop_u16_3},
 {0x100u | 4u, (U)crop_u16_4},
};

static U *grs_crop_text(U rid) {
 if (rid >= 931u && rid < 931u + CROP_MODE_COUNT) return (U *)crop_text_descs[rid - 931u];
 return 0;
}

static int crop_valid_ptr(U addr) {
 return addr >= 0x40000000u && addr < 0xc0000000u;
}

static void crop_cache_clean(const void *addr, U bytes) {
 U start = ((U)addr) & ~63u;
 U end = (((U)addr) + bytes + 63u) & ~63u;
 void (*clean)(U, U) = (void (*)(U, U))0x5383c870u;
 if (end > start) clean(start, end - start);
}

static int crop_ranges_overlap(U a0, U alen, U b0, U blen) {
 if (alen == 0u || blen == 0u) return 0;
 if (alen > 0xffffffffu - a0 || blen > 0xffffffffu - b0) return 1;
 return (a0 < b0 + blen) && (b0 < a0 + alen);
}

static void crop_cache_invalidate(void *cobj, U addr, U len) {
 U start = addr & ~63u;
 U end = (addr + len + 63u) & ~63u;
 if (end > start) {
  void (*inv)(void *, U, U) = (void (*)(void *, U, U))0x536bbcc0u;
  inv(cobj, start, end - start);
 }
}

/* Direct DomainData::Read without size_fn (matches XerFilm XerFrame/XerFilmGR). */
static int dd_mode_read(void *s, const char *key, U magic, U limit, U *out_mode) {
 int (*read_fn)(void *, const char *, U, void *) = (int (*)(void *, const char *, U, void *))0x53825648u;
 struct dd_mode_record r;
 for (U i = 0; i < sizeof(r); i++) ((uint8_t *)&r)[i] = 0;
 if (!read_fn(s, key, sizeof(r), &r)) return 0;
 if (r.magic != magic || r.reserved != 0u || r.mode >= limit) return 0;
 if (r.crc != crc(&r, 12u)) return 0;
 *out_mode = r.mode;
 return 1;
}

static int dd_mode_write_verify(void *s, const char *key, U magic, U limit, U mode) {
 struct dd_mode_record r = {magic, mode, 0u, 0u};
 r.crc = crc(&r, 12u);
 int (*write_fn)(void *, const char *, U, const void *) = (int (*)(void *, const char *, U, const void *))0x53825fa8u;
 U check_mode = 0xffffffffu;
 return write_fn(s, key, sizeof(r), &r) && dd_mode_read(s, key, magic, limit, &check_mode) && check_mode == mode;
}

/* Returns 1 if store accessible/loaded, -1 if DomainData store is unavailable, 0 if lock is busy. */
int grs_crop_load(void) {
 if (CROP_STATE->ready == 1u) return 1;
 if (!__sync_bool_compare_and_swap(&CROP_STATE->busy, 0u, 1u)) return 0;
 if (CROP_STATE->ready == 1u) { CROP_STATE->busy = 0u; return 1; }
 void *s = store();
 if (!s) { CROP_STATE->busy = 0u; return -1; }

 U disk_crop = 0u;
 int found = dd_mode_read(s, cfm_key, CFM_MAGIC, CROP_MODE_COUNT, &disk_crop);
 if (CROP_STATE->ready != 2u) {
  CROP_STATE->mode = disk_crop;
  CROP_STATE->saved_mode = found ? disk_crop : 0u;
 }
 /* Only lock ready=1 when a valid GRS4A_CFM record was actually read;
  * transient empty/failed reads never lock defaults. */
 if (found) {
  __sync_synchronize();
  CROP_STATE->ready = 1u;
  __sync_synchronize();
 }
 CROP_STATE->busy = 0u;
 return 1;
}

U grs_crop_mode(void) {
 if (CROP_STATE->ready == 0u) return 0u;
 U m = CROP_STATE->mode;
 return m < CROP_MODE_COUNT ? m : 0u;
}

int grs_crop_set(U mode) {
 if (mode >= CROP_MODE_COUNT) mode = 0u;
 if (!__sync_bool_compare_and_swap(&CROP_STATE->busy, 0u, 1u)) return 0;
 void *s = store();
 if (!s) {
  CROP_STATE->saved_mode = 0xffffffffu;
  __sync_synchronize();
  CROP_STATE->mode = mode;
  if (CROP_STATE->ready != 1u) CROP_STATE->ready = 2u;
  __sync_synchronize();
  CROP_STATE->busy = 0u;
  return 0;
 }
 if (CROP_STATE->ready == 1u && CROP_STATE->mode == mode && CROP_STATE->saved_mode == mode) {
  CROP_STATE->busy = 0u;
  return 1;
 }
 int ok = dd_mode_write_verify(s, cfm_key, CFM_MAGIC, CROP_MODE_COUNT, mode);
 CROP_STATE->saved_mode = ok ? mode : 0xffffffffu;
 __sync_synchronize();
 CROP_STATE->mode = mode;
 CROP_STATE->ready = ok ? 1u : (CROP_STATE->ready == 1u ? 1u : 2u);
 __sync_synchronize();
 CROP_STATE->busy = 0u;
 void *win = CROP_STATE->shoot_win;
 if (win && crop_valid_ptr((U)win)) {
  /* Do NOT pre-set win+0xa0=1: native 0x533ad308 returns early if +0xa0!=0. */
  void (*invalidate)(void *) = (void (*)(void *))0x533ad308u;
  invalidate(win);
 }
 return ok;
}

static void grs_hdf_commit_if_needed(void);

/* Called after stock 0x5323f274 settings commit (including camera power-off).
 * Commits GRS4A_CFM and GRS4A_HFM independently so neither can ever overwrite the other. */
void grs_settings_commit(void) {
 if (CROP_STATE->ready != 0u && __sync_bool_compare_and_swap(&CROP_STATE->busy, 0u, 1u)) {
  void *s = store();
  if (s) {
   U cur_crop = (CROP_STATE->mode < CROP_MODE_COUNT) ? CROP_STATE->mode : 0u;
   U disk_crop = 0u;
   int same = dd_mode_read(s, cfm_key, CFM_MAGIC, CROP_MODE_COUNT, &disk_crop) && disk_crop == cur_crop;
   if (same) {
    CROP_STATE->saved_mode = cur_crop;
    __sync_synchronize();
    CROP_STATE->ready = 1u;
    __sync_synchronize();
   } else if (cur_crop != 0u || CROP_STATE->saved_mode != cur_crop) {
    if (dd_mode_write_verify(s, cfm_key, CFM_MAGIC, CROP_MODE_COUNT, cur_crop)) {
     CROP_STATE->saved_mode = cur_crop;
     __sync_synchronize();
     CROP_STATE->ready = 1u;
     __sync_synchronize();
    }
   }
  }
  CROP_STATE->busy = 0u;
 }
 grs_hdf_commit_if_needed();
}

/* Compute centered crop rectangle for a 3:2 frame (w x h).
 * align: 8 for JPEG YUV422 main image, 2 for OSD overlay & previews. */
static int crop_compute_rect(U mode, U w, U h, U align, U *ox, U *oy, U *cw, U *ch) {
 U tw = w, th = h;
 if (mode == 0u || mode >= CROP_MODE_COUNT || align < 2u || (align & (align - 1u)) != 0u) return 0;
 U mask = ~(align - 1u);
 U half = align >> 1u;
 if (mode == 1u) {
  /* Equivalent 40mm on 28mm lens: 28/40 = 7/10 scale, keeping 3:2 ratio. */
  tw = (((w * 7u) / 10u) + half) & mask;
  th = (((h * 7u) / 10u) + half) & mask;
 } else if (mode == 2u) {
  /* 4:3 */
  tw = (((h * 4u) / 3u) + half) & mask;
  th = h & mask;
 } else if (mode == 3u) {
  /* 65:24 (XPan) */
  tw = w & mask;
  th = (((w * 24u) / 65u) + half) & mask;
 } else if (mode == 4u) {
  /* 1:1 */
  tw = h & mask;
  th = h & mask;
 }
 if (tw == 0u || th == 0u || tw > w || th > h) return 0;
 U x = (w - tw) >> 1u;
 U y = (h - th) >> 1u;
 if (align >= 8u) {
  x &= ~3u;
  y &= ~1u;
 }
 if (x + tw > w || y + th > h) return 0;
 *ox = x;
 *oy = y;
 *cw = tw;
 *ch = th;
 return 1;
}

/* --- ADJ Crop (0x10) Handlers --- */

U grs_crop_adj_count(void *adj) {
 (void)adj;
 return CROP_MODE_COUNT;
}

U grs_crop_adj_is_current(void *adj, U idx) {
 (void)adj;
 grs_crop_load();
 return idx == grs_crop_mode() ? 1u : 0u;
}

void grs_crop_adj_set(void *adj, U idx) {
 (void)adj;
 grs_crop_set(idx < CROP_MODE_COUNT ? idx : 0u);
}

void grs_crop_adj_draw(void *adj, U idx) {
 if (!adj) return;
 void *list = *(void **)((uint8_t *)adj + 0x1f0);
 if (!list) return;
 void *(*list_item)(void *, U) = (void *(*)(void *, U))0x53394758u;
 void (*item_set_text)(void *, U) = (void (*)(void *, U))0x533a1808u;
 void *item = list_item(list, idx & 0xffu);
 if (!item) return;
 item_set_text(item, idx < CROP_MODE_COUNT ? (931u + idx) : 0u);
}

/* --- Shooting Capture-Token Ring Buffer (0x5346afec -> 0x535047d4) --- */

/* Return active GRSlot film UID (1..65535) when Shooting Image Control is in
 * GRSlot slots 30..35; returns 0 for stock Image Control or outside Shooting. */
static U grs_active_film_uid(void) {
 if (!CROP_STATE->shoot_ctrl) return 0u;
 void **(*get_model)(void) = (void **(*)(void))0x53525d5cu;
 U (*get_ic)(void *) = (U (*)(void *))0x53549ee8u;
 void **p = get_model();
 if (p && (U)p >= 0x55000000u && (U)p < 0x80000000u) {
  void *obj = *p;
  if (obj && (U)obj >= 0x55000000u && (U)obj < 0x80000000u) {
   void *sub = *(void **)((uint8_t *)obj + 1304);
   if (sub && (U)sub >= 0x55000000u && (U)sub < 0x80000000u) {
    U mode = get_ic(obj);
    if (mode >= 30u && mode <= 35u) {
     const struct film *f = assigned(mode - 30u);
     return f ? (f->id & 0xffffu) : 0u;
    }
   }
  }
 }
 return 0u;
}

void grs_capture_register(U token) {
 if (token == 0u) return;
 grs_crop_load();
 grs_hdf_load();
 U cm = grs_crop_mode();
 U hm = grs_hdf_mode();
 U fuid = grs_active_film_uid();
 U packed = (cm & 0xffu) | ((hm & 0xffu) << 8u) | ((fuid & 0xffffu) << 16u);
 struct cap_ring *ring = (struct cap_ring *)CROP_STATE->cap_ring;
 if (!ring) {
  if (cm == 0u && hm == 0u && fuid == 0u) {
   if (HDF_STATE->cap_fb_tok == token) HDF_STATE->cap_fb_tok = 0u;
   return;
  }
  void *(*heap_alloc)(U) = (void *(*)(U))0x536af2a8u;
  void (*heap_free)(void *) = (void (*)(void *))0x536af2e4u;
  struct cap_ring *fresh = (struct cap_ring *)heap_alloc(sizeof(struct cap_ring));
  if (fresh && crop_valid_ptr((U)fresh)) {
   for (U i = 0; i < sizeof(struct cap_ring); i++) ((uint8_t *)fresh)[i] = 0;
   __sync_synchronize();
   if (__sync_bool_compare_and_swap((void *volatile *)&CROP_STATE->cap_ring, (void *)0, (void *)fresh)) {
    ring = fresh;
   } else {
    heap_free(fresh);
    ring = (struct cap_ring *)CROP_STATE->cap_ring;
   }
  } else if (fresh) {
   heap_free(fresh);
  }
 }
 if (!ring) {
  /* OOM fallback: 1-entry BSS slot keeps single-shot capture working safely. */
  HDF_STATE->cap_fb_tok = 0u;
  __sync_synchronize();
  HDF_STATE->cap_fb_val = packed;
  __sync_synchronize();
  HDF_STATE->cap_fb_tok = token;
  return;
 }
 /* Clear any stale OOM fallback or older ring entry for this token, then always
  * append at the fresh tail slot so re-registered tokens never sit at the eviction head. */
 if (HDF_STATE->cap_fb_tok == token) HDF_STATE->cap_fb_tok = 0u;
 for (U i = 0; i < CAP_RING_SIZE; i++) {
  if (ring->entries[i].token == token) ring->entries[i].token = 0u;
 }
 __sync_synchronize();
 U slot_idx = __sync_fetch_and_add(&ring->next_idx, 1u) & (CAP_RING_SIZE - 1u);
 volatile struct cap_entry *e = &ring->entries[slot_idx];
 e->token = 0u;
 __sync_synchronize();
 e->packed = packed;
 __sync_synchronize();
 e->token = token;
}

static int grs_capture_lookup(U token, U *out_crop, U *out_hdf, U *out_film) {
 if (token == 0u) return 0;
 struct cap_ring *ring = (struct cap_ring *)CROP_STATE->cap_ring;
 if (ring && crop_valid_ptr((U)ring)) {
  __sync_synchronize();
  for (U i = 0; i < CAP_RING_SIZE; i++) {
   volatile struct cap_entry *e = &ring->entries[i];
   if (e->token == token) {
    __sync_synchronize();
    U v = e->packed; /* Single atomic 32-bit read: crop, hdf & film_uid can never tear across ABA */
    __sync_synchronize();
    if (e->token == token) {
     U cm = v & 0xffu;
     U hm = (v >> 8u) & 0xffu;
     *out_crop = (cm < CROP_MODE_COUNT) ? cm : 0u;
     *out_hdf = (hm < HDF_MODE_COUNT) ? hm : 0u;
     *out_film = (v >> 16u) & 0xffffu;
     return 1;
    }
   }
  }
 }
 if (HDF_STATE->cap_fb_tok == token) {
  __sync_synchronize();
  U v = HDF_STATE->cap_fb_val;
  __sync_synchronize();
  if (HDF_STATE->cap_fb_tok == token) {
   U cm = v & 0xffu;
   U hm = (v >> 8u) & 0xffu;
   *out_crop = (cm < CROP_MODE_COUNT) ? cm : 0u;
   *out_hdf = (hm < HDF_MODE_COUNT) ? hm : 0u;
   *out_film = (v >> 16u) & 0xffffu;
   return 1;
  }
 }
 return 0;
}

/* --- Shooting Window Lifecycle Tracking --- */

static void grs_hdf_flush_pending(void);

void grs_shoot_enter(void *ctrl) {
 grs_crop_load();
 grs_hdf_load();
 if (!ctrl || !crop_valid_ptr((U)ctrl)) return;
 if (*((uint8_t *)ctrl + 0x2d2) != 0u) {
  CROP_STATE->shoot_ctrl = 0;
  CROP_STATE->shoot_win = 0;
  return;
 }
 CROP_STATE->shoot_ctrl = ctrl;
 CROP_STATE->shoot_win = *(void **)((uint8_t *)ctrl + 0x15c);
 grs_hdf_flush_pending();
}

void grs_shoot_leave(void *ctrl) {
 if (ctrl && CROP_STATE->shoot_ctrl == ctrl) {
  grs_hdf_flush_pending();
  CROP_STATE->shoot_ctrl = 0;
  CROP_STATE->shoot_win = 0;
 }
}

/* --- OSD Liveview Frame Overlay ("See Outside the Frame") --- */

static void grs_rawdev_osd_prepare(void *win);
static void grs_rawdev_osd_draw(void *win, void *surf);
static int grs_rawdev_save_consume(void *config, U *out_crop, U *out_hdf);

void grs_osd_prepare(void *win) {
 if (!win) return;
 if (win == CROP_STATE->shoot_win && grs_crop_mode() != 0u) {
  *((uint8_t *)win + 0xa0) = 1u;
 }
 grs_rawdev_osd_prepare(win);
}

static void osd_fill_mask(U *fb, U stride, U x0, U y0, U x1, U y1, U color) {
 for (U y = y0; y < y1; y++) {
  U *row = fb + y * stride;
  for (U x = x0; x < x1; x++) {
   /* Only shade transparent background pixels so native HUD icons stay crisp. */
   if ((row[x] & 0xff000000u) == 0u) row[x] = color;
  }
 }
}

static void osd_fill_solid(U *fb, U stride, U x0, U y0, U x1, U y1, U color) {
 for (U y = y0; y < y1; y++) {
  U *row = fb + y * stride;
  for (U x = x0; x < x1; x++) row[x] = color;
 }
}

void grs_osd_draw(void *win, void *surf) {
 grs_rawdev_osd_draw(win, surf);
 U mode = grs_crop_mode();
 if (mode == 0u || !win || !surf) return;
 void *ctrl = CROP_STATE->shoot_ctrl;
 void *swin = CROP_STATE->shoot_win;
 if (!ctrl || win != swin) return;
 if (!crop_valid_ptr((U)ctrl) || !crop_valid_ptr((U)win) || !crop_valid_ptr((U)surf)) return;
 if (*((uint8_t *)ctrl + 0x2d2) != 0u) return;
 if (*((uint8_t *)win + 0x9e) == 0u) return;
 /* Require full 720x480 Shooting window. */
 if (*(U *)((uint8_t *)win + 0x20) != 0u || *(U *)((uint8_t *)win + 0x24) != 0u) return;
 if (*(U *)((uint8_t *)win + 0x28) != 720u || *(U *)((uint8_t *)win + 0x2c) != 480u) return;
 /* Require 32-bit RGBA surface of 720x480. */
 if (*((uint8_t *)surf + 2) != 5u) return;
 U vis_w = *(uint16_t *)((uint8_t *)surf + 28);
 U vis_h = *(uint16_t *)((uint8_t *)surf + 30);
 U stride = *(uint16_t *)((uint8_t *)surf + 24);
 U sh = *(uint16_t *)((uint8_t *)surf + 26);
 U fb_addr = *(U *)((uint8_t *)surf + 8);
 U buf_bytes = *(U *)((uint8_t *)surf + 4);
 if (vis_w != 720u || vis_h != 480u || sh != 480u || stride < 720u || stride > 1024u) return;
 if (!crop_valid_ptr(fb_addr) || (fb_addr & 3u) != 0u || buf_bytes < stride * 480u * 4u) return;

 U ox = 0u, oy = 0u, cw = 0u, ch = 0u;
 if (!crop_compute_rect(mode, 720u, 480u, 2u, &ox, &oy, &cw, &ch)) return;
 U x1 = ox + cw;
 U y1 = oy + ch;
 U *fb = (U *)fb_addr;
 const U mask_rgba = 0x78000000u; /* ~47% dark translucent mask */
 const U line_rgba = 0xffffffffu; /* solid bold 2px white frame line */

 if (oy > 0u) osd_fill_mask(fb, stride, 0u, 0u, 720u, oy, mask_rgba);
 if (y1 < 480u) osd_fill_mask(fb, stride, 0u, y1, 720u, 480u, mask_rgba);
 if (ox > 0u) osd_fill_mask(fb, stride, 0u, oy, ox, y1, mask_rgba);
 if (x1 < 720u) osd_fill_mask(fb, stride, x1, oy, 720u, y1, mask_rgba);

 /* Draw 2px bold white guide lines along cropped boundaries. */
 if (oy >= 2u) osd_fill_solid(fb, stride, ox, oy - 2u, x1, oy, line_rgba);
 if (y1 + 2u <= 480u) osd_fill_solid(fb, stride, ox, y1, x1, y1 + 2u, line_rgba);
 if (ox >= 2u) {
  U ly0 = oy >= 2u ? oy - 2u : oy;
  U ly1 = y1 + 2u <= 480u ? y1 + 2u : y1;
  osd_fill_solid(fb, stride, ox - 2u, ly0, ox, ly1, line_rgba);
 }
 if (x1 + 2u <= 720u) {
  U ry0 = oy >= 2u ? oy - 2u : oy;
  U ry1 = y1 + 2u <= 480u ? y1 + 2u : y1;
  osd_fill_solid(fb, stride, x1, ry0, x1 + 2u, ry1, line_rgba);
 }
}

/* --- Thumbnail (+0x40) & Preview (+0x44) Cropping (Matches LCD Playback/Quick-Review) --- */

static int crop_aux_valid(const uint8_t *d, const uint8_t *main_d, U main_y, U main_uv, U main_bytes, U mode,
                          U *ow, U *oh, U *osw, U *oy, U *ouv, U *ospan) {
 if (!d || d == main_d || !crop_valid_ptr((U)d) || (((U)d) & 3u) != 0u) return 0;
 if (d[0] != 1u) return 0;
 U w = *(const uint16_t *)(d + 16);
 U h = *(const uint16_t *)(d + 18);
 U sw = *(const uint16_t *)(d + 20);
 U sh = *(const uint16_t *)(d + 22);
 if (w < 120u || w > 1600u || (w & 1u) != 0u || h < 80u || h > 1200u || (h & 1u) != 0u) return 0;
 if (sw < w || sw > 2048u || sh < h || sh > 1280u) return 0;
 U yp = *(const U *)(d + 4);
 U uvp = *(const U *)(d + 8);
 if (!crop_valid_ptr(yp) || !crop_valid_ptr(uvp) || ((yp | uvp) & 3u) != 0u) return 0;
 U span = (h - 1u) * sw + w;
 if (span == 0u || span > (0xc0000000u - yp) || span > (0xc0000000u - uvp)) return 0;
 /* Verify crop rectangle fits this preview's active area before allocating or replacing it. */
 U act_y0 = (w == 160u && h == 120u) ? 8u : 0u;
 U act_h = (w == 160u && h == 120u) ? 104u : h;
 U rox = 0u, roy = 0u, rcw = 0u, rch = 0u;
 if (!crop_compute_rect(mode, w, act_h, 2u, &rox, &roy, &rcw, &rch)) return 0;
 rox &= ~1u;
 rcw &= ~1u;
 if (rcw < 2u || rch < 2u || rox + rcw > w || act_y0 + roy + rch > h) return 0;
 /* Never replace an aux descriptor whose memory aliases main Y/UV so HDF overlap guard stays intact. */
 if (crop_ranges_overlap(yp, span, main_y, main_bytes) ||
     crop_ranges_overlap(yp, span, main_uv, main_bytes) ||
     crop_ranges_overlap(uvp, span, main_y, main_bytes) ||
     crop_ranges_overlap(uvp, span, main_uv, main_bytes)) return 0;
 *ow = w; *oh = h; *osw = sw; *oy = yp; *ouv = uvp; *ospan = span;
 return 1;
}

static void crop_aux_render(const uint8_t *src_d, uint8_t *dst_d, uint8_t *dst_y, uint8_t *dst_uv,
                            U w, U h, U sw, U src_y_addr, U src_uv_addr, U src_span, U mode, void *cobj) {
 crop_cache_invalidate(cobj, src_y_addr, src_span);
 crop_cache_invalidate(cobj, src_uv_addr, src_span);

 for (U i = 0; i < 32u; i++) dst_d[i] = src_d[i];
 *(U *)(dst_d + 4) = (U)dst_y;
 *(U *)(dst_d + 8) = (U)dst_uv;
 *(U *)(dst_d + 16) = (w & 0xffffu) | ((h & 0xffffu) << 16);
 *(U *)(dst_d + 20) = (w & 0xffffu) | ((h & 0xffffu) << 16);
 *(U *)(dst_d + 24) = 0u;

 U n = w * h;
 for (U i = 0; i < n; i++) {
  dst_y[i] = 16u;
  dst_uv[i] = 128u;
 }

 /* 160x120 EXIF thumbnail embeds 160x104 3:2 active area with 8px top/bottom bars. */
 U act_y0 = (w == 160u && h == 120u) ? 8u : 0u;
 U act_h = (w == 160u && h == 120u) ? 104u : h;
 U rox = 0u, roy = 0u, rcw = 0u, rch = 0u;
 if (crop_compute_rect(mode, w, act_h, 2u, &rox, &roy, &rcw, &rch)) {
  rox &= ~1u;
  rcw &= ~1u;
  const uint8_t *sy_base = (const uint8_t *)src_y_addr;
  const uint8_t *suv_base = (const uint8_t *)src_uv_addr;
  if (mode == 1u && rcw >= 2u && rch >= 2u) {
   /* 40mm (7/10 scale): zoom cropped 3:2 center back to full active preview area (division-free). */
   for (U dy = 0; dy < act_h; dy++) {
    U sy_rel = (dy * 45875u) >> 16u;
    if (sy_rel >= rch) sy_rel = rch - 1u;
    U sy = act_y0 + roy + sy_rel;
    const uint8_t *syr = sy_base + sy * sw;
    const uint8_t *suvr = suv_base + sy * sw;
    uint8_t *dyr = dst_y + (act_y0 + dy) * w;
    uint8_t *duvr = dst_uv + (act_y0 + dy) * w;
    for (U dx = 0; dx + 1u < w; dx += 2u) {
     U sx0 = (dx * 45875u) >> 16u;
     if (sx0 + 1u >= rcw) sx0 = rcw - 2u;
     sx0 &= ~1u;
     U sx = rox + sx0;
     dyr[dx] = syr[sx];
     dyr[dx + 1u] = syr[sx + 1u];
     duvr[dx] = suvr[sx];
     duvr[dx + 1u] = suvr[sx + 1u];
    }
   }
  } else if (rcw >= 2u && rch >= 2u && rox + rcw <= w && act_y0 + roy + rch <= h) {
   /* 4:3, 65:24, 1:1: 1:1 centered copy on black letterbox/pillarbox canvas. */
   for (U dy = 0; dy < rch; dy++) {
    U sy = act_y0 + roy + dy;
    const uint8_t *syr = sy_base + sy * sw + rox;
    const uint8_t *suvr = suv_base + sy * sw + rox;
    uint8_t *dyr = dst_y + sy * w + rox;
    uint8_t *duvr = dst_uv + sy * w + rox;
    for (U dx = 0; dx < rcw; dx++) {
     dyr[dx] = syr[dx];
     duvr[dx] = suvr[dx];
    }
   }
  }
 }
 crop_cache_clean(dst_d, 32u);
 crop_cache_clean(dst_y, n);
 crop_cache_clean(dst_uv, n);
}

static void crop_aux_previews(void *config, struct jpeg_crop_backup *bk, const uint8_t *main_d,
                              U main_y, U main_uv, U main_bytes, U mode) {
 const uint8_t *t = *(const uint8_t **)((uint8_t *)config + 0x40);
 const uint8_t *p = *(const uint8_t **)((uint8_t *)config + 0x44);
 U tw = 0u, th = 0u, tsw = 0u, ty = 0u, tuv = 0u, tspan = 0u;
 U pw = 0u, ph = 0u, psw = 0u, py = 0u, puv = 0u, pspan = 0u;
 int ok_t = crop_aux_valid(t, main_d, main_y, main_uv, main_bytes, mode, &tw, &th, &tsw, &ty, &tuv, &tspan);
 int ok_p = crop_aux_valid(p, main_d, main_y, main_uv, main_bytes, mode, &pw, &ph, &psw, &py, &puv, &pspan);
 if (!ok_t && !ok_p) return;

 void *(*get_cache)(void) = (void *(*)(void))0x536bbc30u;
 void *cobj = get_cache();
 if (!cobj) return;

 U t_plane = ok_t ? ((tw * th + 63u) & ~63u) : 0u;
 U p_plane = ok_p ? ((pw * ph + 63u) & ~63u) : 0u;
 U total = 64u + 128u + t_plane * 2u + p_plane * 2u;
 void *(*heap_alloc)(U) = (void *(*)(U))0x536af2a8u;
 void *raw = heap_alloc(total);
 if (!raw) return; /* Silent safe fallback on OOM */

 U cur = (((U)raw) + 63u) & ~63u;
 uint8_t *t_desc = (uint8_t *)cur; cur += 64u;
 uint8_t *p_desc = (uint8_t *)cur; cur += 64u;
 bk->orig_thumb = (void *)t;
 bk->orig_prev = (void *)p;
 bk->aux_buf = raw;
 bk->config = config;

 if (ok_t) {
  uint8_t *dy = (uint8_t *)cur; cur += t_plane;
  uint8_t *duv = (uint8_t *)cur; cur += t_plane;
  crop_aux_render(t, t_desc, dy, duv, tw, th, tsw, ty, tuv, tspan, mode, cobj);
  *(void **)((uint8_t *)config + 0x40) = t_desc;
 }
 if (ok_p) {
  uint8_t *dy = (uint8_t *)cur; cur += p_plane;
  uint8_t *duv = (uint8_t *)cur; cur += p_plane;
  crop_aux_render(p, p_desc, dy, duv, pw, ph, psw, py, puv, pspan, mode, cobj);
  *(void **)((uint8_t *)config + 0x44) = p_desc;
 }
 crop_cache_clean((const uint8_t *)config + 0x3c, 76u);
}

/* --- JPEG-Only Center Crop (Shooting token or matching RAW development config) --- */

void grs_jpeg_pre_crop(void *config, struct jpeg_crop_backup *bk) {
 if (!bk) return;
 bk->desc = 0;
 bk->config = 0;
 bk->aux_buf = 0;
 bk->orig_thumb = 0;
 bk->orig_prev = 0;
 bk->cap_valid = 0u;
 bk->hdf_mode = 0u;
 bk->applied_crop = 0u;
 bk->applied_filter = 0u;
 if (!config || !crop_valid_ptr((U)config) || (((U)config) & 3u) != 0u) return;

 U token = *(U *)((uint8_t *)config + 0x34);
 U mode = 0u, hdf_mode = 0u, film_uid = 0u;
 /* Check Shooting's synchronous capture-token ring FIRST; only if missed, consume an armed
  * RAW Development StoreRawDevelopFile (recipe_type==12) job. */
 if (!grs_capture_lookup(token, &mode, &hdf_mode, &film_uid)) {
  if (!grs_rawdev_save_consume(config, &mode, &hdf_mode)) return;
 }
 /* Record the single atomic lookup result for grs_jpeg_apply_hdf_shot so Crop and HDF
  * can never observe two different shots even if the token is recycled mid-encode. */
 bk->cap_valid = 1u;
 bk->hdf_mode = hdf_mode;
 bk->applied_crop = (film_uid & 0xffffu) << 16u;
 if (mode == 0u) return;

 uint8_t *d = *(uint8_t **)((uint8_t *)config + 0x3c);
 if (!d || !crop_valid_ptr((U)d) || (((U)d) & 3u) != 0u) return;
 if (d[0] != 1u) return;
 U w = *(uint16_t *)(d + 16);
 U h = *(uint16_t *)(d + 18);
 U sw = *(uint16_t *)(d + 20);
 U sh = *(uint16_t *)(d + 22);
 U cx = *(uint16_t *)(d + 24);
 U cy = *(uint16_t *)(d + 26);
 if (w < 1920u || w > 8192u || h < 1280u || h > 8192u || (w * 2u != h * 3u)) return;
 if (sw < w || sw > 8192u || sh < h || sh > 8192u || cx != 0u || cy != 0u) return;

 /* Full-plane bounds check (sw, sh <= 8192 => plane_bytes <= 64MB, no 32-bit overflow). */
 U plane_bytes = sw * sh;
 U y_ptr = *(U *)(d + 4);
 U uv_ptr = *(U *)(d + 8);
 if (!crop_valid_ptr(y_ptr) || !crop_valid_ptr(uv_ptr) || ((y_ptr | uv_ptr) & 3u) != 0u) return;
 if (plane_bytes == 0u || plane_bytes > (0xc0000000u - y_ptr) || plane_bytes > (0xc0000000u - uv_ptr)) return;

 U ox = 0u, oy = 0u, cw = 0u, ch = 0u;
 if (!crop_compute_rect(mode, w, h, 8u, &ox, &oy, &cw, &ch)) return;
 U ox_aligned = ox & ~3u;
 if (ox_aligned + cw > sw || oy + ch > sh) return;
 U byte_off = oy * sw + ox_aligned;
 U last_off = (oy + ch - 1u) * sw + ox_aligned + cw;
 if (byte_off >= plane_bytes || last_off > plane_bytes) return;

 /* Backup ONLY the three fields we modify so concurrent/native updates to other fields survive. */
 bk->orig_y = y_ptr;
 bk->orig_uv = uv_ptr;
 bk->orig_wh = *(U *)(d + 16);
 bk->desc = d;

 *(U *)(d + 4) = y_ptr + byte_off;
 *(U *)(d + 8) = uv_ptr + byte_off;
 *(U *)(d + 16) = (cw & 0xffffu) | ((ch & 0xffffu) << 16);
 crop_cache_clean(d, 32u);
 bk->applied_crop = (mode & 0xffu) | ((film_uid & 0xffffu) << 16u);

 /* Also crop/letterbox embedded EXIF thumbnail (+0x40) and screennail preview (+0x44). */
 crop_aux_previews(config, bk, d, y_ptr, uv_ptr, plane_bytes, mode);
}

void grs_jpeg_post_restore(struct jpeg_crop_backup *bk) {
 if (!bk) return;
 if (bk->desc) {
  uint8_t *d = (uint8_t *)bk->desc;
  *(U *)(d + 4) = bk->orig_y;
  *(U *)(d + 8) = bk->orig_uv;
  *(U *)(d + 16) = bk->orig_wh;
  crop_cache_clean(d, 32u);
  bk->desc = 0;
 }
 if (bk->aux_buf) {
  if (bk->config) {
   *(void **)((uint8_t *)bk->config + 0x40) = bk->orig_thumb;
   *(void **)((uint8_t *)bk->config + 0x44) = bk->orig_prev;
   crop_cache_clean((const uint8_t *)bk->config + 0x3c, 76u);
  }
  void (*heap_free)(void *) = (void (*)(void *))0x536af2e4u;
  heap_free(bk->aux_buf);
  bk->aux_buf = 0;
  bk->config = 0;
 }
}
