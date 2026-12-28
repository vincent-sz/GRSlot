/* SPDX-License-Identifier: LicenseRef-MITNC-1.0 */
/* GRSlot In-Camera RAW Development Post-Processing (Plan A: Left-Docked Fn Panel + Live Preview + RAW Save).
 *
 * GR III 2.10 only. StoreRawDevelopFile uses the recipe's embedded step-6
 * config. The separate step-11 YUV set is not an encoder identity.
 */

#define RAWDEV_STATE_ADDR 0x5503a0d8u /* 0x5503a0d8..0x5503a0ff (40B in Core-0 BSS-zeroed gap) */

struct rawdev_state {
 U active;       /* 1 = inside RawDevelopmentTopController */
 U panel_open;   /* 1 = Fn GRSlot post overlay panel visible */
 U focus;        /* 0 = Crop row, 1 = Filter row */
 U crop_mode;    /* 0..4 */
 U hdf_mode;     /* 0..9 */
 void *ctrl;     /* RawDevelopmentTopController* */
 void *win;      /* Owned fullscreen 720x480 Window* */
 U owner; /* cancelled before clearing the exclusive pair */
 unsigned long long save; /* aligned at 0x5503a0f8: config address and frozen settings */
};

#define RAWDEV_STATE ((volatile struct rawdev_state *)RAWDEV_STATE_ADDR)
_Static_assert(HDF_STATE_ADDR + sizeof(struct hdf_state) <= RAWDEV_STATE_ADDR, "hdf_state fits before rawdev_state");
_Static_assert(RAWDEV_STATE_ADDR + sizeof(struct rawdev_state) <= 0x5503a100u, "rawdev_state fits in 128B BSS gap");

/* A single exclusive transaction publishes or consumes both words. No lock
 * owner can be preempted and leave cleanup spinning. ARMv7, little endian. */
typedef unsigned long long rd_pair;
static rd_pair rd_load_exclusive(void) {
 rd_pair old;
 __asm__ volatile("ldrexd %Q0, %R0, [%1]" : "=&r"(old) : "r"(&RAWDEV_STATE->save) : "memory");
 return old;
}

static U rd_store_exclusive(rd_pair next) {
 U failed;
 __asm__ volatile("strexd %0, %Q2, %R2, [%1]" : "=&r"(failed)
                  : "r"(&RAWDEV_STATE->save), "r"(next) : "memory");
 return failed;
}

static void grs_rawdev_clear_save(void) {
 __sync_synchronize();
 RAWDEV_STATE->owner = 0;
 __sync_synchronize();
 for (U tries = 0; tries < 64u; ++tries) {
  (void)rd_load_exclusive();
  if (!rd_store_exclusive(0)) break;
 }
 __sync_synchronize();
}

static int grs_rawdev_ctrl_ready(void *ctrl) {
 if (!ctrl || !crop_valid_ptr((U)ctrl) || (((U)ctrl) & 3u) != 0u) return 0;
 if (*((uint8_t *)ctrl + 0x18c) != 2u) return 0;
 if (*((uint8_t *)ctrl + 0x199) == 0u) return 0;
 return 1;
}

static int grs_rawdev_win_is_fullscreen(void *win) {
 if (!win || !crop_valid_ptr((U)win) || (((U)win) & 3u) != 0u) return 0;
 if (*(U *)((uint8_t *)win + 0x20) != 0u || *(U *)((uint8_t *)win + 0x24) != 0u) return 0;
 if (*(U *)((uint8_t *)win + 0x28) != 720u || *(U *)((uint8_t *)win + 0x2c) != 480u) return 0;
 return 1;
}

static int grs_rawdev_win_belongs_to_ctrl(void *ctrl, void *win) {
 if (!ctrl || !win || !crop_valid_ptr((U)ctrl) || !crop_valid_ptr((U)win)) return 0;
 static const U offs[5] = {0x15cu, 0x178u, 0x180u, 0x184u, 0x188u};
 for (U i = 0; i < 5u; i++) {
  void *w = *(void **)((uint8_t *)ctrl + offs[i]);
  if (w == win) return 1;
 }
 return 0;
}

static void grs_rawdev_invalidate_ui(void) {
 void (*inv)(void *) = (void (*)(void *))0x533ad308u;
 void *win = RAWDEV_STATE->win;
 if (win && crop_valid_ptr((U)win)) inv(win);
 void *ctrl = RAWDEV_STATE->ctrl;
 if (ctrl && crop_valid_ptr((U)ctrl)) {
  void *list_win = *(void **)((uint8_t *)ctrl + 0x178);
  if (list_win && list_win != win && crop_valid_ptr((U)list_win)) inv(list_win);
 }
}

static void grs_rawdev_trigger_preview(void) {
 void *ctrl = RAWDEV_STATE->ctrl;
 if (!grs_rawdev_ctrl_ready(ctrl)) return;
 /* Stock RawDevelopmentTopController preview trigger (0x5318649c), invoked on the UI event thread
  * under the same ctrl+0x18c==2 && ctrl+0x199!=0 guard used by stock key handlers (0x531861d8). */
 /* Preview asserts model+4 == 1 at 53280170..1b0. Use the stock
  * readiness predicate used at 531875d8 before dispatching. */
 void *app = ((void *(*)(void))0x5320ad88u)();
 if (!app) return;
 void *model = ((void *(*)(void *))0x5320b37cu)(app);
 if (!model) return;
 if (!((U (*)(void *))0x5327baf0u)(model)) return;
 void (*trigger)(void *) = (void (*)(void *))0x5318649cu;
 trigger(ctrl);
}

/* --- Lifecycle Hooks: OnEnter (0x53187570) & OnLeave (0x531855c0) --- */

void grs_rawdev_enter(void *ctrl) {
 if (!ctrl || !crop_valid_ptr((U)ctrl)) return;
 grs_rawdev_clear_save();
 RAWDEV_STATE->panel_open = 0u;
 RAWDEV_STATE->focus = 0u;
 RAWDEV_STATE->crop_mode = 0u;
 RAWDEV_STATE->hdf_mode = 0u;
 RAWDEV_STATE->ctrl = ctrl;
 void *cand = *(void **)((uint8_t *)ctrl + 0x15c);
 RAWDEV_STATE->win = grs_rawdev_win_is_fullscreen(cand) ? cand : 0;
 __sync_synchronize();
 RAWDEV_STATE->active = 1u;
 __sync_synchronize();
}

void grs_rawdev_leave(void *ctrl) {
 if (!ctrl || RAWDEV_STATE->ctrl == ctrl) {
  RAWDEV_STATE->active = 0u;
  RAWDEV_STATE->panel_open = 0u;
  RAWDEV_STATE->focus = 0u;
  RAWDEV_STATE->crop_mode = 0u;
  RAWDEV_STATE->hdf_mode = 0u;
  RAWDEV_STATE->ctrl = 0;
  RAWDEV_STATE->win = 0;
  grs_rawdev_clear_save();
 }
}

/* --- RAW Save Lifecycle Hooks: RecipeInit (0x53510800) & NotifyEvent25 (0x5351fab4) --- */

/* 53512938: recipe 12 schedules step 6. 5351eb74..94 prepares the
 * config and puts the 5350e1d0 result (2480+8) into message+8.
 * 5350ea50..a4 sets main/thumb/preview to recipe+176/+208/+240. */
#define RD_JPEG_OFFSET 2488u
void grs_rawdev_recipe_init(void *recipe, U recipe_type) {
 if (recipe_type != 12u || !crop_valid_ptr((U)recipe) || ((U)recipe & 3u) ||
     (U)recipe > 0xc0000000u - RD_JPEG_OFFSET - 92u) {
  grs_rawdev_clear_save();
  return;
 }
 RAWDEV_STATE->owner = (U)recipe;
 __sync_synchronize();
 for (U tries = 0; tries < 64u; ++tries) {
  (void)rd_load_exclusive();
  U cm = RAWDEV_STATE->crop_mode, hm = RAWDEV_STATE->hdf_mode;
  if (RAWDEV_STATE->owner != (U)recipe) {
   __asm__ volatile("clrex" ::: "memory");
   return;
  }
  rd_pair next = ((rd_pair)(cm | (hm << 8)) << 32) | ((U)recipe + RD_JPEG_OFFSET);
  if (!RAWDEV_STATE->active || cm >= CROP_MODE_COUNT || hm >= HDF_MODE_COUNT || !(cm | hm)) {
   __asm__ volatile("clrex" ::: "memory");
   grs_rawdev_clear_save();
   return;
  }
  if (!rd_store_exclusive(next)) { __sync_synchronize(); return; }
 }
 grs_rawdev_clear_save();
}

void grs_rawdev_save_done(U notify_ev) {
 if (notify_ev == 25u) grs_rawdev_clear_save();
}

static int grs_rawdev_save_consume(void *config, U *out_crop, U *out_hdf) {
 for (U tries = 0; tries < 64u; ++tries) {
  rd_pair old = rd_load_exclusive();
  if ((U)old != (U)config || RAWDEV_STATE->owner != (U)config - RD_JPEG_OFFSET || !RAWDEV_STATE->active) {
   __asm__ volatile("clrex" ::: "memory");
   return 0;
  }
  if (rd_store_exclusive(0)) continue;
  __sync_synchronize();
  *out_crop = (U)(old >> 32) & 255u;
  *out_hdf = (U)(old >> 40) & 255u;
  return *out_crop < CROP_MODE_COUNT && *out_hdf < HDF_MODE_COUNT;
 }
 return 0;
}

/* --- Global Key Interception inside grs_menu_key (Fn = 22 press / 23 release) --- */

static int grs_rawdev_handle_key(U event, U *out_event) {
 if (!RAWDEV_STATE->active) return 0;
 void *ctrl = RAWDEV_STATE->ctrl;
 if (!grs_rawdev_ctrl_ready(ctrl)) {
  if (RAWDEV_STATE->panel_open) {
   RAWDEV_STATE->panel_open = 0u;
   grs_rawdev_invalidate_ui();
  }
  return 0;
 }

 if (!RAWDEV_STATE->panel_open) {
  if (event == 22u) { /* Fn press */
   RAWDEV_STATE->panel_open = 1u;
   grs_rawdev_invalidate_ui();
   *out_event = 0u;
   return 1;
  }
  if (event == 23u) { /* Fn release */
   *out_event = 0u;
   return 1;
  }
  return 0;
 }

 /* Panel is open: ONLY intercept explicit panel keys. System events (Power, S1/S2 shutter,
  * Play, USB, HDMI, Card Door, etc.) auto-close the panel and pass through to stock firmware. */
 if (event == 22u || event == 57u || event == 50u || event == 14u) {
  /* Fn / MENU / OK / ADJ-P closes panel */
  RAWDEV_STATE->panel_open = 0u;
  grs_rawdev_invalidate_ui();
  *out_event = 0u;
  return 1;
 }
 if (event == 23u || event == 28u || event == 31u || event == 34u || event == 37u ||
     event == 13u || event == 18u || event == 27u || event == 30u || event == 33u || event == 36u) {
  /* Swallow button release and key-repeat events while panel is open (prevents preview flood). */
  *out_event = 0u;
  return 1;
 }
 if (event == 26u || event == 29u) {
  /* Up / Down press toggles between Crop row (0) and Filter row (1) */
  RAWDEV_STATE->focus ^= 1u;
  grs_rawdev_invalidate_ui();
  *out_event = 0u;
  return 1;
 }
 int delta = 0;
 if (event == 32u || event == 11u || event == 10u || event == 25u) delta = -1;
 else if (event == 35u || event == 16u || event == 9u || event == 24u) delta = 1;

 if (delta != 0) {
  if (RAWDEV_STATE->focus == 0u) {
   U m = RAWDEV_STATE->crop_mode;
   if (delta > 0) m = (m + 1u < CROP_MODE_COUNT) ? (m + 1u) : 0u;
   else m = (m > 0u) ? (m - 1u) : (CROP_MODE_COUNT - 1u);
   RAWDEV_STATE->crop_mode = m;
  } else {
   U m = RAWDEV_STATE->hdf_mode;
   if (delta > 0) m = (m + 1u < HDF_MODE_COUNT) ? (m + 1u) : 0u;
   else m = (m > 0u) ? (m - 1u) : (HDF_MODE_COUNT - 1u);
   RAWDEV_STATE->hdf_mode = m;
  }
  grs_rawdev_invalidate_ui();
  grs_rawdev_trigger_preview();
  *out_event = 0u;
  return 1;
 }

 /* Any non-panel / system event: close overlay cleanly and let stock firmware handle it. */
 RAWDEV_STATE->panel_open = 0u;
 grs_rawdev_invalidate_ui();
 return 0;
}

/* --- Real-Time Preview Rendering Hook (0x534ada90 -> DisplayWorkBuffer) --- */

/* 534bd8c8..d4 writes the display info at job+12. The descriptors
 * initialized by 534bd090 are in a separate stack object (534bd8f8).
 * Never scan arbitrary job words as zoom-plane addresses. */
static void rawdev_preview_crop(U y_ptr, U uv_ptr, U w, U h, U sw, U mode, U uv_vshift) {
 U ox = 0u, oy = 0u, cw = 0u, ch = 0u;
 if (!crop_compute_rect(mode, w, h, 2u, &ox, &oy, &cw, &ch)) return;
 ox &= ~1u;
 cw &= ~1u;
 if (uv_vshift) { oy &= ~1u; ch &= ~1u; }
 U uv_h = h >> uv_vshift;
 if (cw < 2u || ch < 2u || ox + cw > w || oy + ch > h) return;

 uint8_t *yb = (uint8_t *)y_ptr;
 uint8_t *uvb = (uint8_t *)uv_ptr;

 if (mode == 1u) {
  /* 40mm (7/10 scale): zoom cropped center back to full preview dimensions using temp buffer. */
  void *(*heap_alloc)(U) = (void *(*)(U))0x536af2a8u;
  void (*heap_free)(void *) = (void (*)(void *))0x536af2e4u;
  U n = w * h;
  uint8_t *tmp = (uint8_t *)heap_alloc(n + w * uv_h);
  if (tmp && crop_valid_ptr((U)tmp)) {
   /* Scale complete 2x1 or 2x2 blocks so luma and chroma share a source sample. */
   for (U dy = 0; dy < uv_h; dy++) {
    U sy = (dy * 45875u) >> 16u;
    if (sy >= (ch >> uv_vshift)) sy = (ch >> uv_vshift) - 1u;
    sy += oy >> uv_vshift;
    for (U dx = 0; dx < w; dx += 2u) {
     U sx = (dx * 45875u) >> 16u;
     if (sx + 1u >= cw) sx = cw - 2u;
     sx = ox + (sx & ~1u);
     U src = sy * sw + sx, dst = dy * w + dx;
     tmp[n + dst] = uvb[src];
     tmp[n + dst + 1u] = uvb[src + 1u];
     for (U row = 0; row < (1u << uv_vshift); row++) {
      U ys = ((sy << uv_vshift) + row) * sw + sx;
      U yd = ((dy << uv_vshift) + row) * w + dx;
      tmp[yd] = yb[ys];
      tmp[yd + 1u] = yb[ys + 1u];
     }
    }
   }
   for (U dy = 0; dy < h; dy++) {
    for (U dx = 0; dx < w; dx++) yb[dy * sw + dx] = tmp[dy * w + dx];
    if (dy < uv_h)
     for (U dx = 0; dx < w; dx++) uvb[dy * sw + dx] = tmp[n + dy * w + dx];
   }
   heap_free(tmp);
   return;
  }
  if (tmp) heap_free(tmp);
 }

 /* 4:3, 65:24 XPan, 1:1 (or 40mm OOM fallback): black bars outside crop rectangle. */
 for (U plane = 0; plane < 2u; plane++) {
  U shift = plane ? uv_vshift : 0u;
  U top = oy >> shift, bottom = (oy + ch) >> shift;
  uint8_t fill = plane ? 128u : 16u;
  for (U py = 0; py < (h >> shift); py++) {
   uint8_t *row = (plane ? uvb : yb) + py * sw;
   U left = (py < top || py >= bottom) ? w : ox;
   for (U px = 0; px < left; px++) row[px] = fill;
   for (U px = left == w ? w : ox + cw; px < w; px++) row[px] = fill;
  }
 }
}

void grs_rawdev_preview_apply(void *disp_mgr, U caller_lr, U disp_mode) {
 if (!RAWDEV_STATE->active) return;
 U cm = RAWDEV_STATE->crop_mode;
 U hm = RAWDEV_STATE->hdf_mode;
 if (cm >= CROP_MODE_COUNT) cm = 0u;
 if (hm >= HDF_MODE_COUNT) hm = 0u;
 if (cm == 0u && hm == 0u) return;
 if (caller_lr != 0x534c122cu) return;
 if (disp_mode > 2u || !crop_valid_ptr((U)disp_mgr)) return;
 U b1 = *((uint8_t *)disp_mgr + 1);
 if (b1 == 0u) return; /* No back buffer allocated */

 _Alignas(4) uint8_t desc[32];
 for (U i = 0; i < 32u; i++) desc[i] = 0;
 /* 534ada78 finished rendering. Rebuild the full display surface as at 534aa180,
  * not the offset destination rectangle used by the scaler. */
 void (*build_desc)(void *, void *, U) = (void (*)(void *, void *, U))0x534a9ad8u;
 build_desc(desc, disp_mgr, disp_mode);

 /* Stock 5369b234..29c uses the same packed chroma word and stride,
  * halving only height and vertical offset for type 2. */
 if ((desc[0] != 1u && desc[0] != 2u) || desc[28] != 2u) return;
 U uv_vshift = desc[0] == 2u ? 1u : 0u;
 U w = *(const uint16_t *)(desc + 16);
 U h = *(const uint16_t *)(desc + 18);
 U sw = *(const uint16_t *)(desc + 20);
 U sh = *(const uint16_t *)(desc + 22);
 if (w < 160u || w > 2048u || (w & 1u) != 0u || h < 120u || h > 1536u) return;
 if (sw < w || sw > 2048u || sh < h || sh > 1536u) return;

 U y_ptr = *(const U *)(desc + 4);
 U uv_ptr = *(const U *)(desc + 8);
 if (uv_vshift && (h & 1u)) return;
 U uv_h = h >> uv_vshift;
 U uv_span = (uv_h - 1u) * sw + w;
 U y_span = (h - 1u) * sw + w;
 if (!crop_valid_ptr(y_ptr) || !crop_valid_ptr(uv_ptr) || ((y_ptr | uv_ptr) & 3u) != 0u) return;
 if (y_span > (0xc0000000u - y_ptr) || uv_span > (0xc0000000u - uv_ptr)) return;
 if (hdf_ranges_overlap(y_ptr, y_span, uv_ptr, uv_span)) return;


 void *(*get_cache)(void) = (void *(*)(void))0x536bbc30u;
 void *cobj = get_cache();
 if (!cobj) return;

 /* Unconditional Y & UV D-cache invalidation before any filter or crop reads pixels. */
 crop_cache_invalidate(cobj, y_ptr, y_span);
 crop_cache_invalidate(cobj, uv_ptr, uv_span);

 if (hm != 0u) {
  grs_nv16_apply_hdf_core(y_ptr, uv_ptr, y_span, w, h, sw, hm, 2u, uv_vshift);
 }
 if (cm != 0u) {
  rawdev_preview_crop(y_ptr, uv_ptr, w, h, sw, cm, uv_vshift);
  crop_cache_clean((const void *)y_ptr, y_span);
  crop_cache_clean((const void *)uv_ptr, uv_span);
 }
}

/* --- Left-Docked OSD Overlay Panel & Stacked Status Badge (x=12..384, clears right stock menu) --- */

static const uint16_t *const rd_crop_en[CROP_MODE_COUNT] = {
 u"3:2 (Off)", u"40mm", u"4:3", u"65:24 XPan", u"1:1"
};
static const uint16_t *const rd_crop_zh[CROP_MODE_COUNT] = {
 u"3:2 (关)", u"40mm", u"4:3", u"65:24 宽幅", u"1:1"
};

static const uint16_t *const rd_hdf_en[HDF_MODE_COUNT] = {
 u"Off",
 u"White HDF W", u"White HDF M", u"White HDF S",
 u"Red 800T W", u"Red 800T M", u"Red 800T S",
 u"BlackMist 1/8", u"BlackMist 1/4", u"BlackMist 1/2"
};
static const uint16_t *const rd_hdf_zh[HDF_MODE_COUNT] = {
 u"关闭",
 u"白HDF 弱", u"白HDF 中", u"白HDF 强",
 u"红800T 弱", u"红800T 中", u"红800T 强",
 u"黑柔 1/8", u"黑柔 1/4", u"黑柔 1/2"
};

static void rd_draw_text(void *surf, const uint16_t *w, int x, int y, int width) {
 if (!surf || !w || width <= 0) return;
 void *(*get)(void) = (void *(*)(void))0x5320804cu;
 void *(*font_get)(void *) = (void *(*)(void *))0x53208224u;
 void (*draw)(void *, const U *) = (void (*)(void *, const U *))0x532090c4u;
 void *m = get();
 if (!m) return;
 void *f = font_get(m);
 if (!f) return;
 U n = 0u;
 while (n < 32u && w[n]) n++;
 U cmd[14];
 for (U i = 0; i < 14u; i++) cmd[i] = 0;
 cmd[0] = (U)surf;
 cmd[1] = (U)x;
 cmd[2] = (U)y;
 cmd[3] = (U)width;
 cmd[4] = 40u;
 cmd[5] = (U)x;
 cmd[6] = (U)y;
 cmd[7] = (U)width;
 cmd[8] = 40u;
 uint8_t *b = (uint8_t *)cmd;
 b[36] = (uint8_t)grs_language();
 b[37] = 31u;
 b[38] = 34u;
 b[46] = (uint8_t)(n + 1u);
 b[47] = 1u;
 cmd[12] = (U)w;
 draw(f, cmd);
}

static void rd_draw_border(U *fb, U stride, U x0, U y0, U x1, U y1, U thickness, U color) {
 if (x1 <= x0 + thickness * 2u || y1 <= y0 + thickness * 2u) return;
 osd_fill_solid(fb, stride, x0, y0, x1, y0 + thickness, color);
 osd_fill_solid(fb, stride, x0, y1 - thickness, x1, y1, color);
 osd_fill_solid(fb, stride, x0, y0, x0 + thickness, y1, color);
 osd_fill_solid(fb, stride, x1 - thickness, y0, x1, y1, color);
}

static void grs_rawdev_osd_prepare(void *win) {
 if (!RAWDEV_STATE->active || !win) return;
 void *ctrl = RAWDEV_STATE->ctrl;
 if (!grs_rawdev_ctrl_ready(ctrl)) return;
 if (!grs_rawdev_win_is_fullscreen(win) || !grs_rawdev_win_belongs_to_ctrl(ctrl, win)) return;
 *((uint8_t *)win + 0xa0) = 1u;
}

static void grs_rawdev_osd_draw(void *win, void *surf) {
 if (!RAWDEV_STATE->active || !win || !surf) return;
 void *ctrl = RAWDEV_STATE->ctrl;
 if (!grs_rawdev_ctrl_ready(ctrl)) return;
 if (!crop_valid_ptr((U)win) || !crop_valid_ptr((U)surf)) return;
 if (*((uint8_t *)win + 0x9e) == 0u) return;
 if (!grs_rawdev_win_is_fullscreen(win)) return;
 if (!grs_rawdev_win_belongs_to_ctrl(ctrl, win)) return;
 RAWDEV_STATE->win = win;

 if (*((uint8_t *)surf + 2) != 5u) return;
 U vis_w = *(uint16_t *)((uint8_t *)surf + 28);
 U vis_h = *(uint16_t *)((uint8_t *)surf + 30);
 U stride = *(uint16_t *)((uint8_t *)surf + 24);
 U sh = *(uint16_t *)((uint8_t *)surf + 26);
 U fb_addr = *(U *)((uint8_t *)surf + 8);
 U buf_bytes = *(U *)((uint8_t *)surf + 4);
 if (vis_w != 720u || vis_h != 480u || sh != 480u || stride < 720u || stride > 1024u) return;
 U need_bytes = stride * 480u * 4u;
 if (!crop_valid_ptr(fb_addr) || (fb_addr & 3u) != 0u || buf_bytes < need_bytes) return;
 if (need_bytes > (0xc0000000u - fb_addr)) return;

 U cm = RAWDEV_STATE->crop_mode < CROP_MODE_COUNT ? RAWDEV_STATE->crop_mode : 0u;
 U hm = RAWDEV_STATE->hdf_mode < HDF_MODE_COUNT ? RAWDEV_STATE->hdf_mode : 0u;
 U *fb = (U *)fb_addr;
 int zh = (grs_language() == 19u);

 if (!RAWDEV_STATE->panel_open) {
  /* Keep both rows centered between the native status and help bars. */
  osd_fill_solid(fb, stride, 12u, 196u, 340u, 284u, 0xd0161616u);
  rd_draw_border(fb, stride, 12u, 196u, 340u, 284u, 2u, 0xffd0a030u);
  rd_draw_text(surf, zh ? u"画幅" : u"Crop", 22, 200, 84);
  rd_draw_text(surf, zh ? rd_crop_zh[cm] : rd_crop_en[cm], 112, 200, 220);
  rd_draw_text(surf, zh ? u"滤镜" : u"Filter", 22, 240, 84);
  rd_draw_text(surf, zh ? rd_hdf_zh[hm] : rd_hdf_en[hm], 112, 240, 220);
  return;
 }

 osd_fill_solid(fb, stride, 12u, 132u, 384u, 348u, 0xe4161616u);
 rd_draw_border(fb, stride, 12u, 132u, 384u, 348u, 2u, 0xffaaaaaau);
 rd_draw_text(surf, zh ? u"GRSlot 后期" : u"GRSlot Post", 24, 136, 348);

 /* Row 0: Crop */
 U r0_bg = (RAWDEV_STATE->focus == 0u) ? 0xe82d2412u : 0xc8222222u;
 U r0_bd = (RAWDEV_STATE->focus == 0u) ? 0xffe0b040u : 0xff555555u;
 osd_fill_solid(fb, stride, 24u, 176u, 372u, 220u, r0_bg);
 rd_draw_border(fb, stride, 24u, 176u, 372u, 220u, 2u, r0_bd);
 rd_draw_text(surf, zh ? u"画幅" : u"Crop", 34, 178, 92);
 rd_draw_text(surf, zh ? rd_crop_zh[cm] : rd_crop_en[cm], 132, 178, 232);

 /* Row 1: Filter */
 U r1_bg = (RAWDEV_STATE->focus == 1u) ? 0xe82d2412u : 0xc8222222u;
 U r1_bd = (RAWDEV_STATE->focus == 1u) ? 0xffe0b040u : 0xff555555u;
 osd_fill_solid(fb, stride, 24u, 222u, 372u, 266u, r1_bg);
 rd_draw_border(fb, stride, 24u, 222u, 372u, 266u, 2u, r1_bd);
 rd_draw_text(surf, zh ? u"滤镜" : u"Filter", 34, 224, 92);
 rd_draw_text(surf, zh ? rd_hdf_zh[hm] : rd_hdf_en[hm], 132, 224, 232);

 rd_draw_text(surf, zh ? u"上下选项 左右调整" : u"Up/Down: Select", 24, 266, 348);
 rd_draw_text(surf, zh ? u"按 OK 收起" : u"L/R: Edit  OK: Close", 24, 306, 348);
}
