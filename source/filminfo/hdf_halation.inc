/* SPDX-License-Identifier: LicenseRef-MITNC-1.0 */
/* GRSlot Software Highlight Simulation: White HDF + Red 800T Halation + Black Mist (v2.1).
 * Runs in Shooting-only JPEG encode path (after center crop, before HW encode),
 * gated by synchronous capture-token lookup (0x5346afec -> *(config + 0x34)).
 * Persistence: independent single-key DomainData GRS4A_HFM (decoupled from Crop
 * GRS4A_CFM so neither can ever overwrite the other) with 0x5323f274 commit hook.
 * Optical curve & per-level radii for White HDF / Red 800T: CAMERA-ACCEPTED in Round 3 (DO NOT ALTER).
 * Zero GRMod code, zero ICONBIN edits, zero RAW pipeline edits.
 * Modes: 0=Off, 1=White HDF Weak, 2=White HDF Med, 3=White HDF Strong,
 *        4=Red 800T Weak, 5=Red 800T Med, 6=Red 800T Strong,
 *        7=Black Mist 1/8 (Weak), 8=Black Mist 1/4 (Med), 9=Black Mist 1/2 (Strong). */

int grs_hdf_load(void) {
 if (HDF_STATE->ready == 1u) return 1;
 if (!__sync_bool_compare_and_swap(&HDF_STATE->busy, 0u, 1u)) return 0;
 if (HDF_STATE->ready == 1u) { HDF_STATE->busy = 0u; return 1; }
 void *s = store();
 if (!s) { HDF_STATE->busy = 0u; return 0; }

 U disk_hdf = 0u;
 int found = dd_mode_read(s, hfm_key, HFM_MAGIC, HDF_MODE_COUNT, &disk_hdf);
 if (HDF_STATE->ready != 2u) {
  HDF_STATE->mode = disk_hdf;
  HDF_STATE->saved_mode = found ? disk_hdf : 0u;
 }
 if (found) {
  __sync_synchronize();
  HDF_STATE->ready = 1u;
  __sync_synchronize();
 }
 HDF_STATE->busy = 0u;
 return 1;
}

U grs_hdf_mode(void) {
 if (HDF_STATE->ready == 0u) return 0u;
 U m = HDF_STATE->mode;
 return m < HDF_MODE_COUNT ? m : 0u;
}

U grs_hdf_unsaved(void) {
 return HDF_STATE->ready != 0u && HDF_STATE->saved_mode != HDF_STATE->mode ? 1u : 0u;
}

static void grs_hdf_commit_if_needed(void) {
 if (HDF_STATE->ready == 0u) return;
 if (!__sync_bool_compare_and_swap(&HDF_STATE->busy, 0u, 1u)) return;
 void *s = store();
 if (s) {
  U cur_hdf = (HDF_STATE->mode < HDF_MODE_COUNT) ? HDF_STATE->mode : 0u;
  U disk_hdf = 0u;
  int same = dd_mode_read(s, hfm_key, HFM_MAGIC, HDF_MODE_COUNT, &disk_hdf) && disk_hdf == cur_hdf;
  if (same) {
   HDF_STATE->saved_mode = cur_hdf;
   __sync_synchronize();
   HDF_STATE->ready = 1u;
   __sync_synchronize();
  } else if (cur_hdf != 0u || HDF_STATE->saved_mode != cur_hdf) {
   if (dd_mode_write_verify(s, hfm_key, HFM_MAGIC, HDF_MODE_COUNT, cur_hdf)) {
    HDF_STATE->saved_mode = cur_hdf;
    __sync_synchronize();
    HDF_STATE->ready = 1u;
    __sync_synchronize();
   }
  }
 }
 HDF_STATE->busy = 0u;
}

static void grs_hdf_flush_pending(void) {
 if (CROP_STATE->ready != 0u && CROP_STATE->saved_mode != CROP_STATE->mode) {
  if (__sync_bool_compare_and_swap(&CROP_STATE->busy, 0u, 1u)) {
   void *s = store();
   U cur_crop = (CROP_STATE->mode < CROP_MODE_COUNT) ? CROP_STATE->mode : 0u;
   if (s && CROP_STATE->saved_mode != cur_crop) {
    if (dd_mode_write_verify(s, cfm_key, CFM_MAGIC, CROP_MODE_COUNT, cur_crop)) {
     CROP_STATE->saved_mode = cur_crop;
     __sync_synchronize();
     CROP_STATE->ready = 1u;
     __sync_synchronize();
    }
   }
   CROP_STATE->busy = 0u;
  }
 }
 if (HDF_STATE->ready != 0u && HDF_STATE->saved_mode != HDF_STATE->mode) {
  if (__sync_bool_compare_and_swap(&HDF_STATE->busy, 0u, 1u)) {
   void *s = store();
   U cur_hdf = (HDF_STATE->mode < HDF_MODE_COUNT) ? HDF_STATE->mode : 0u;
   if (s && HDF_STATE->saved_mode != cur_hdf) {
    if (dd_mode_write_verify(s, hfm_key, HFM_MAGIC, HDF_MODE_COUNT, cur_hdf)) {
     HDF_STATE->saved_mode = cur_hdf;
     __sync_synchronize();
     HDF_STATE->ready = 1u;
     __sync_synchronize();
    }
   }
   HDF_STATE->busy = 0u;
  }
 }
}

int grs_hdf_set(U mode) {
 if (mode >= HDF_MODE_COUNT) mode = 0u;
 if (!__sync_bool_compare_and_swap(&HDF_STATE->busy, 0u, 1u)) return 0;
 void *s = store();
 if (!s) {
  HDF_STATE->saved_mode = 0xffffffffu;
  __sync_synchronize();
  HDF_STATE->mode = mode;
  if (HDF_STATE->ready != 1u) HDF_STATE->ready = 2u;
  __sync_synchronize();
  HDF_STATE->busy = 0u;
  return 0;
 }
 if (HDF_STATE->ready == 1u && HDF_STATE->mode == mode && HDF_STATE->saved_mode == mode) {
  HDF_STATE->busy = 0u;
  return 1;
 }
 int ok = dd_mode_write_verify(s, hfm_key, HFM_MAGIC, HDF_MODE_COUNT, mode);
 HDF_STATE->saved_mode = ok ? mode : 0xffffffffu;
 __sync_synchronize();
 HDF_STATE->mode = mode;
 HDF_STATE->ready = ok ? 1u : (HDF_STATE->ready == 1u ? 1u : 2u);
 __sync_synchronize();
 HDF_STATE->busy = 0u;
 return ok;
}

static int hdf_ranges_overlap(U a0, U alen, U b0, U blen) {
 if (alen == 0u || blen == 0u) return 0;
 if (alen > 0xffffffffu - a0 || blen > 0xffffffffu - b0) return 1;
 return (a0 < b0 + blen) && (b0 < a0 + alen);
}

static int hdf_desc_overlaps_main(const uint8_t *other, U main_y, U main_uv, U main_span) {
 if (!other || !crop_valid_ptr((U)other) || (((U)other) & 3u) != 0u) return 0;
 if (other[0] != 1u) return 0;
 U ow = *(const uint16_t *)(other + 16);
 U oh = *(const uint16_t *)(other + 18);
 U osw = *(const uint16_t *)(other + 20);
 U osh = *(const uint16_t *)(other + 22);
 if (ow == 0u || oh == 0u || osw < ow || osw > 16384u || osh < oh || osh > 8192u) return 0;
 U ospan = (oh - 1u) * osw + ow;
 U oy = *(const U *)(other + 4);
 U ouv = *(const U *)(other + 8);
 if (crop_valid_ptr(oy) && (hdf_ranges_overlap(oy, ospan, main_y, main_span) ||
                            hdf_ranges_overlap(oy, ospan, main_uv, main_span))) return 1;
 if (crop_valid_ptr(ouv) && (hdf_ranges_overlap(ouv, ospan, main_y, main_span) ||
                             hdf_ranges_overlap(ouv, ospan, main_uv, main_span))) return 1;
 return 0;
}

/* Division-free fixed-point reciprocal: floor((65536 + r) / (2*r + 1)).
 * Avoids emitting __aeabi_uidiv in freestanding ARM firmware. */
static U hdf_blur_recip(U r) {
 U num = 65536u + r;
 U den = (r << 1u) | 1u;
 U bit = 1u;
 while ((den << 1u) <= num && (den & 0x80000000u) == 0u) {
  den <<= 1u;
  bit <<= 1u;
 }
 U q = 0u;
 while (bit) {
  if (num >= den) {
   num -= den;
   q |= bit;
  }
  den >>= 1u;
  bit >>= 1u;
 }
 return q;
}

static void hdf_blur_h(const uint8_t *src, uint8_t *dst, U gw, U gh, U r, U recip) {
 for (U y = 0; y < gh; y++) {
  const uint8_t *sr = src + y * gw;
  uint8_t *dr = dst + y * gw;
  U sum = (U)sr[0] * (r + 1u);
  for (U k = 1u; k <= r; k++) sum += sr[k < gw ? k : gw - 1u];
  for (U x = 0; x < gw; x++) {
   U v = (sum * recip + 32768u) >> 16u;
   dr[x] = (uint8_t)(v > 255u ? 255u : v);
   U add_x = x + r + 1u;
   if (add_x >= gw) add_x = gw - 1u;
   U sub_x = (x >= r) ? (x - r) : 0u;
   sum = sum + sr[add_x] - sr[sub_x];
  }
 }
}

static void hdf_blur_v(const uint8_t *src, uint8_t *dst, U gw, U gh, U r, U recip) {
 for (U x = 0; x < gw; x++) {
  U sum = (U)src[x] * (r + 1u);
  for (U k = 1u; k <= r; k++) {
   U ky = k < gh ? k : gh - 1u;
   sum += src[ky * gw + x];
  }
  for (U y = 0; y < gh; y++) {
   U v = (sum * recip + 32768u) >> 16u;
   dst[y * gw + x] = (uint8_t)(v > 255u ? 255u : v);
   U add_y = y + r + 1u;
   if (add_y >= gh) add_y = gh - 1u;
   U sub_y = (y >= r) ? (y - r) : 0u;
   sum = sum + src[add_y * gw + x] - src[sub_y * gw + x];
  }
 }
}

static U hdf_sample_bilinear_s(const uint8_t *grid, U gw, U gh, U px, U py, U shift) {
 U step = 1u << shift;
 U half = step >> 1u;
 U mask = step - 1u;
 int32_t sx = (int32_t)px - (int32_t)half;
 int32_t sy = (int32_t)py - (int32_t)half;
 if (sx < 0) sx = 0;
 if (sy < 0) sy = 0;
 U gx = (U)sx >> shift;
 U gy = (U)sy >> shift;
 if (gx >= gw) gx = gw - 1u;
 if (gy >= gh) gy = gh - 1u;
 U gx1 = (gx + 1u < gw) ? (gx + 1u) : (gw - 1u);
 U gy1 = (gy + 1u < gh) ? (gy + 1u) : (gh - 1u);
 U fx = (U)sx & mask;
 U fy = (U)sy & mask;
 const uint8_t *r0 = grid + gy * gw;
 const uint8_t *r1 = grid + gy1 * gw;
 U top = (U)r0[gx] * (step - fx) + (U)r0[gx1] * fx;
 U bot = (U)r1[gx] * (step - fx) + (U)r1[gx1] * fx;
 U shift2 = shift << 1u;
 return (top * (step - fy) + bot * fy + (1u << (shift2 - 1u))) >> shift2;
}

static uint8_t hdf_clamp_u8(int32_t v) {
 if (v < 0) return 0u;
 if (v > 255) return 255u;
 return (uint8_t)v;
}

/* Black Mist v2.1 LUTs (1/8 Weak, 1/4 Med, 1/2 Strong):
 * Dual-scale glow, shadow-protected (tighter protection at stronger levels), pure chroma preservation. */
static const uint8_t bm_hl_lut[3][256] = {
 /* 1/8 (thr=196, knee=26) */
 {0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,1,2,3,5,6,8,10,12,15,18,20,23,27,30,34,38,42,47,51,56,61,66,72,77,83,88,94,99,105,110,116,121,127,133,138,144,149,155,160,166,171,177,182,188,194,199,205,210,216,221,227,232,238,243,249,255},
 /* 1/4 (thr=188, knee=28) */
 {0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,1,2,3,4,5,6,8,10,12,14,16,19,21,24,27,31,34,37,41,45,49,53,58,62,67,72,76,81,86,91,96,101,105,110,115,120,125,129,134,139,144,149,153,158,163,168,173,178,182,187,192,197,202,206,211,216,221,226,230,235,240,245,250,255},
 /* 1/2 (thr=180, knee=32) */
 {0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,1,1,2,3,4,5,6,8,9,11,13,15,17,19,21,24,27,29,32,35,38,42,45,49,52,56,60,64,69,73,77,82,86,90,95,99,103,108,112,116,121,125,129,133,138,142,146,151,155,159,164,168,172,177,181,185,190,194,198,203,207,211,216,220,224,229,233,237,242,246,250,255},
};

static const uint8_t bm_sh_lut[3][96] = {
 /* 1/8 (floor=116/256) */
 {116,117,118,120,121,123,124,126,127,129,130,132,133,134,136,137,139,140,142,143,145,146,148,149,151,152,153,155,156,158,159,161,162,164,165,167,168,169,171,172,174,175,177,178,180,181,183,184,186,187,188,190,191,193,194,196,197,199,200,202,203,204,206,207,209,210,212,213,215,216,218,219,221,222,223,225,226,228,229,231,232,234,235,237,238,239,241,242,244,245,247,248,250,251,253,254},
 /* 1/4 (floor=100/256) */
 {100,101,103,104,106,108,109,111,113,114,116,117,119,121,122,124,126,127,129,130,132,134,135,137,139,140,142,143,145,147,148,150,152,153,155,156,158,160,161,163,165,166,168,169,171,173,174,176,178,179,181,182,184,186,187,189,191,192,194,195,197,199,200,202,204,205,207,208,210,212,213,215,217,218,220,221,223,225,226,228,230,231,233,234,236,238,239,241,243,244,246,247,249,251,252,254},
 /* 1/2 (floor=84/256) */
 {84,85,87,89,91,92,94,96,98,100,101,103,105,107,109,110,112,114,116,118,119,121,123,125,127,128,130,132,134,135,137,139,141,143,144,146,148,150,152,153,155,157,159,161,162,164,166,168,170,171,173,175,177,178,180,182,184,186,187,189,191,193,195,196,198,200,202,204,205,207,209,211,213,214,216,218,220,221,223,225,227,229,230,232,234,236,238,239,241,243,245,247,248,250,252,254},
};

static U grs_jpeg_apply_black_mist_y(U y_ptr, U span, U w, U h, U sw, U gw, U gh, U cells, U level, U cell_shift) {
 if (level < 1u || level > 3u) return 0u;
 void *(*heap_alloc)(U) = (void *(*)(U))0x536af2a8u;
 void (*heap_free)(void *) = (void (*)(void *))0x536af2e4u;
 uint8_t *work = (uint8_t *)heap_alloc(cells * 3u);
 if (!work) return 0u; /* Silent safe fallback on OOM */

 void *(*get_cache)(void) = (void *(*)(void))0x536bbc30u;
 void *cobj = get_cache();
 if (!cobj) { heap_free(work); return 0u; }

 /* Black Mist touches Y plane only; Cb/Cr stays untouched (zero desaturation). */
 crop_cache_invalidate(cobj, y_ptr, span);

 uint8_t *buf_near = work;
 uint8_t *buf_far = work + cells;
 uint8_t *buf_tmp = work + (cells * 2u);
 const U li = level - 1u;
 const uint8_t *hl_lut = bm_hl_lut[li];
 const uint8_t *sh_lut = bm_sh_lut[li];
 const U step = 1u << cell_shift;
 const U area_shift = cell_shift << 1u;

 uint8_t *y_base = (uint8_t *)y_ptr;
 U any_hl = 0u;
 for (U gy = 0; gy < gh; gy++) {
  U y0 = gy << cell_shift;
  U y1 = y0 + step;
  if (y1 > h) y1 = h;
  for (U gx = 0; gx < gw; gx++) {
   U x0 = gx << cell_shift;
   U x1 = x0 + step;
   if (x1 > w) x1 = w;
   U sum = 0u, mx = 0u;
   for (U py = y0; py < y1; py++) {
    const uint8_t *row = y_base + py * sw;
    for (U px = x0; px < x1; px++) {
     U e = hl_lut[row[px]];
     sum += e;
     if (e > mx) mx = e;
    }
   }
   U energy = (mx * 5u + (sum >> area_shift) * 3u) >> 2u;
   if (energy > 255u) energy = 255u;
   buf_near[gy * gw + gx] = (uint8_t)energy;
   any_hl |= energy;
  }
 }

 if (any_hl == 0u) {
  heap_free(work);
  return 0u;
 }

 /* Dual-scale 3-pass separable box blur: near halo -> chained far halo. */
 U w_eff = (cell_shift < 4u) ? (w << (4u - cell_shift)) : w;
 U r_near, r_far;
 if (level == 1u) {
  r_near = (w_eff + 15u) >> 12u;
  r_far = ((w_eff + 15u) * 5u) >> 13u;
 } else if (level == 2u) {
  r_near = (w_eff + 15u) >> 11u;
  r_far = ((w_eff + 15u) * 11u) >> 14u;
 } else {
  r_near = (w_eff + 15u) >> 11u;
  r_far = ((w_eff + 15u) * 15u) >> 14u;
 }
 if (r_near < 1u) r_near = 1u;
 if (r_far < 1u) r_far = 1u;

 U recip_near = hdf_blur_recip(r_near);
 for (U pass = 0; pass < 3u; pass++) {
  hdf_blur_h(buf_near, buf_tmp, gw, gh, r_near, recip_near);
  hdf_blur_v(buf_tmp, buf_near, gw, gh, r_near, recip_near);
 }

 for (U i = 0; i < cells; i++) buf_far[i] = buf_near[i];
 U recip_far = hdf_blur_recip(r_far);
 for (U pass = 0; pass < 3u; pass++) {
  hdf_blur_h(buf_far, buf_tmp, gw, gh, r_far, recip_far);
  hdf_blur_v(buf_tmp, buf_far, gw, gh, r_far, recip_far);
 }

 static const uint8_t bm_w_near[3] = {160u, 132u, 104u};
 static const uint16_t bm_gains[3] = {108u, 160u, 224u};
 static const uint8_t bm_caps[3] = {72u, 104u, 136u};
 const U wn = bm_w_near[li];
 const U wf = 256u - wn;
 for (U i = 0; i < cells; i++) {
  buf_near[i] = (uint8_t)(((U)buf_near[i] * wn + (U)buf_far[i] * wf + 128u) >> 8u);
 }

 const U gain = bm_gains[li];
 const U lift_cap = bm_caps[li];
 for (U py = 0; py < h; py++) {
  uint8_t *y_row = y_base + py * sw;
  for (U px = 0; px < w; px++) {
   U g = hdf_sample_bilinear_s(buf_near, gw, gh, px, py, cell_shift);
   if (g == 0u) continue;
   U lift = (g * gain) >> 8u;
   if (lift > lift_cap) lift = lift_cap;
   if (lift == 0u) continue;
   U yv = y_row[px];
   U sw_val = (yv < 96u) ? (U)sh_lut[yv] : 256u;
   U d = (((lift * (255u - yv)) >> 8u) * sw_val) >> 8u;
   U ny = yv + d;
   y_row[px] = (uint8_t)(ny > 255u ? 255u : ny);
  }
 }

 crop_cache_clean((const void *)y_ptr, span);
 heap_free(work);
 return level + 6u;
}

static U grs_nv16_apply_hdf_core(U y_ptr, U uv_ptr, U span, U w, U h, U sw, U mode, U cell_shift, U uv_vshift) {
 if (mode == 0u || mode >= HDF_MODE_COUNT) return 0u;
 if (cell_shift != 2u && cell_shift != 4u) return 0u;
 U step = 1u << cell_shift;
 U gw = (w + step - 1u) >> cell_shift;
 U gh = (h + step - 1u) >> cell_shift;
 U cells = gw * gh;
 if (gw < 2u || gh < 2u || cells > 262144u) return 0u;

 /* Dispatch Black Mist (modes 7..9) before White HDF / Red 800T (modes 1..6). */
 if (mode >= 7u) {
  return grs_jpeg_apply_black_mist_y(y_ptr, span, w, h, sw, gw, gh, cells, mode - 6u, cell_shift);
 }

 void *(*heap_alloc)(U) = (void *(*)(U))0x536af2a8u;
 void (*heap_free)(void *) = (void (*)(void *))0x536af2e4u;
 uint8_t *work = (uint8_t *)heap_alloc(cells * 2u);
 if (!work) return 0u; /* Silent safe fallback on OOM */

 void *(*get_cache)(void) = (void *(*)(void))0x536bbc30u;
 void *cobj = get_cache();
 if (!cobj) { heap_free(work); return 0u; }

 /* Step 1: Invalidate CPU read cache before reading hardware-written Y/UV planes. */
 U uv_span = ((h >> uv_vshift) - 1u) * sw + w;
 crop_cache_invalidate(cobj, y_ptr, span);
 crop_cache_invalidate(cobj, uv_ptr, uv_span);

 uint8_t *buf_a = work;
 uint8_t *buf_b = work + cells;
 const int is_red = (mode >= 4u);
 const U level = is_red ? (mode - 3u) : mode; /* 1=Weak, 2=Med, 3=Strong */
 const U area_shift = cell_shift << 1u;

 /* Step 2: Downsampled highlight energy map (threshold Y > 184, aligned with XerFilm). */
 uint8_t *y_base = (uint8_t *)y_ptr;
 uint8_t *uv_base = (uint8_t *)uv_ptr;
 U any_hl = 0u;
 for (U gy = 0; gy < gh; gy++) {
  U y0 = gy << cell_shift;
  U y1 = y0 + step;
  if (y1 > h) y1 = h;
  for (U gx = 0; gx < gw; gx++) {
   U x0 = gx << cell_shift;
   U x1 = x0 + step;
   if (x1 > w) x1 = w;
   U sum = 0u, mx = 0u;
   for (U py = y0; py < y1; py++) {
    const uint8_t *row = y_base + py * sw;
    for (U px = x0; px < x1; px++) {
     U v = row[px];
     U e = (v > 184u) ? (v - 184u) : 0u;
     sum += e;
     if (e > mx) mx = e;
    }
   }
   U energy = (mx + (sum >> area_shift)) << 1u;
   if (energy > 255u) energy = 255u;
   buf_a[gy * gw + gx] = (uint8_t)energy;
   any_hl |= energy;
  }
 }

 /* Fast exit when frame contains no highlights above threshold. */
 if (any_hl == 0u) {
  heap_free(work);
  return 0u;
 }

 /* Step 3: Three-pass separable box blur with restrained per-level optical radius. */
 U w_eff = (cell_shift < 4u) ? (w << (4u - cell_shift)) : w;
 U radius;
 if (level == 1u) {
  radius = (w_eff + 15u) >> 11u;
 } else if (level == 2u) {
  radius = ((w_eff + 15u) * 5u) >> 13u;
 } else {
  radius = ((w_eff + 15u) * 11u) >> 14u;
 }
 if (radius < 1u) radius = 1u;
 U recip = hdf_blur_recip(radius);
 for (U pass = 0; pass < 3u; pass++) {
  hdf_blur_h(buf_a, buf_b, gw, gh, radius, recip);
  hdf_blur_v(buf_b, buf_a, gw, gh, radius, recip);
 }

 static const uint16_t white_gains[4] = {0u, 160u, 260u, 380u};
 static const uint16_t red_gains[4] = {0u, 160u, 320u, 520u};
 static const uint8_t white_caps[4] = {0u, 95u, 120u, 150u};
 static const uint8_t red_caps[4] = {0u, 110u, 145u, 185u};
 const U gain = is_red ? (U)red_gains[level] : (U)white_gains[level];
 const U lift_cap = is_red ? (U)red_caps[level] : (U)white_caps[level];
 const U red_core_k = level * 3u;

 for (U py = 0; py < h; py++) {
  uint8_t *y_row = y_base + py * sw;
  uint8_t *uv_row = uv_base + (py >> uv_vshift) * sw;

  for (U px = 0; px < w; px += 2u) {
   U g0 = hdf_sample_bilinear_s(buf_a, gw, gh, px, py, cell_shift);
   U g1 = hdf_sample_bilinear_s(buf_a, gw, gh, px + 1u, py, cell_shift);
   if ((g0 | g1) == 0u) continue;

   U lift0 = (g0 * gain) >> 8u;
   if (lift0 > lift_cap) lift0 = lift_cap;
   U lift1 = (g1 * gain) >> 8u;
   if (lift1 > lift_cap) lift1 = lift_cap;
   if ((lift0 | lift1) == 0u) continue;

   U y0v = y_row[px];
   U y1v = y_row[px + 1u];
   U d0 = (lift0 * (255u - y0v)) >> 8u;
   U d1 = (lift1 * (255u - y1v)) >> 8u;

   if (!is_red) {
    y_row[px] = (uint8_t)(y0v + d0);
    y_row[px + 1u] = (uint8_t)(y1v + d1);

    if (uv_vshift && !(py & 1u)) continue; /* Update shared UV only on the second row. */
    U l_avg = (lift0 + lift1 + 1u) >> 1u;
    int32_t cb = (int32_t)uv_row[px];
    int32_t cr = (int32_t)uv_row[px + 1u];
    cb += ((128 - cb) * (int32_t)l_avg) >> 8;
    cr += ((128 - cr) * (int32_t)l_avg) >> 8;
    uv_row[px] = hdf_clamp_u8(cb);
    uv_row[px + 1u] = hdf_clamp_u8(cr);
   } else {
    int32_t cb0 = (int32_t)uv_row[px];
    int32_t cr0 = (int32_t)uv_row[px + 1u];
    int32_t dc_b = cb0 - 128; if (dc_b < 0) dc_b = -dc_b;
    int32_t dc_r = cr0 - 128; if (dc_r < 0) dc_r = -dc_r;
    U sat4 = (U)(dc_b + dc_r) << 2u;
    U neutral = (sat4 < 256u) ? (256u - sat4) : 0u;

    U g2_0 = g0 << 1u; if (g2_0 > 255u) g2_0 = 255u;
    U g2_1 = g1 << 1u; if (g2_1 > 255u) g2_1 = 255u;

    U yw0 = 80u | ((g2_0 * 3u) >> 6u);
    U core0 = (y0v > 224u) ? (((y0v - 224u) * red_core_k * g2_0) >> 13u) : 0u;
    U sub0 = (neutral * core0) >> 8u;
    int32_t ny0 = (int32_t)y0v + (int32_t)((d0 * yw0) >> 8u) - (int32_t)sub0;
    y_row[px] = hdf_clamp_u8(ny0);

    U yw1 = 80u | ((g2_1 * 3u) >> 6u);
    U core1 = (y1v > 224u) ? (((y1v - 224u) * red_core_k * g2_1) >> 13u) : 0u;
    U sub1 = (neutral * core1) >> 8u;
    int32_t ny1 = (int32_t)y1v + (int32_t)((d1 * yw1) >> 8u) - (int32_t)sub1;
    y_row[px + 1u] = hdf_clamp_u8(ny1);

    if (uv_vshift && !(py & 1u)) continue;
    U g2_avg = (g2_0 + g2_1 + 1u) >> 1u;
    U d_avg = (d0 + d1 + 1u) >> 1u;
    U sub_avg = (sub0 + sub1 + 1u) >> 1u;
    U cb_drop = ((d_avg * (50u + (g2_avg >> 6u))) >> 8u) + ((sub_avg * 300u) >> 8u);
    U cr_push = ((d_avg * (140u - (g2_avg >> 5u))) >> 8u) + ((sub_avg * 170u) >> 8u);
    uv_row[px] = hdf_clamp_u8(cb0 - (int32_t)cb_drop);
    uv_row[px + 1u] = hdf_clamp_u8(cr0 + (int32_t)cr_push);
   }
  }
 }

 /* Step 5: Clean D-cache so HW DMA reads updated pixels, then free scratch. */
 crop_cache_clean((const void *)y_ptr, span);
 crop_cache_clean((const void *)uv_ptr, uv_span);
 heap_free(work);
 return mode;
}

/* Shooting & RAW-Dev JPG highlight diffusion (White HDF / Red 800T / Black Mist). */
static U grs_jpeg_apply_hdf_mode(void *config, U mode) {
 if (mode == 0u || mode >= HDF_MODE_COUNT) return 0u;
 if (!config || !crop_valid_ptr((U)config) || (((U)config) & 3u) != 0u) return 0u;

 const uint8_t *d = *(const uint8_t **)((uint8_t *)config + 0x3c);
 if (!d || !crop_valid_ptr((U)d) || (((U)d) & 3u) != 0u) return 0u;
 if (d[0] != 1u) return 0u;
 U w = *(const uint16_t *)(d + 16);
 U h = *(const uint16_t *)(d + 18);
 U sw = *(const uint16_t *)(d + 20);
 U sh = *(const uint16_t *)(d + 22);
 if (w < 32u || w > 8192u || (w & 1u) != 0u || h < 32u || h > 8192u) return 0u;
 if (sw < w || sw > 16384u || sh < h || sh > 8192u) return 0u;

 U span = (h - 1u) * sw + w;
 U y_ptr = *(const U *)(d + 4);
 U uv_ptr = *(const U *)(d + 8);
 if (!crop_valid_ptr(y_ptr) || !crop_valid_ptr(uv_ptr) || ((y_ptr | uv_ptr) & 3u) != 0u) return 0u;
 if (span == 0u || span > (0xc0000000u - y_ptr) || span > (0xc0000000u - uv_ptr)) return 0u;
 if (hdf_ranges_overlap(y_ptr, span, uv_ptr, span)) return 0u;

 const uint8_t *thumb = *(const uint8_t **)((uint8_t *)config + 0x40);
 const uint8_t *prev = *(const uint8_t **)((uint8_t *)config + 0x44);
 if (thumb == d || prev == d) return 0u;
 if (thumb && hdf_desc_overlaps_main(thumb, y_ptr, uv_ptr, span)) return 0u;
 if (prev && hdf_desc_overlaps_main(prev, y_ptr, uv_ptr, span)) return 0u;

 return grs_nv16_apply_hdf_core(y_ptr, uv_ptr, span, w, h, sw, mode, 4u, 0u);
}

void grs_jpeg_apply_hdf_shot(void *config, struct jpeg_crop_backup *bk) {
 if (!bk || !bk->cap_valid) return;
 bk->applied_filter = grs_jpeg_apply_hdf_mode(config, bk->hdf_mode);
}

void grs_jpeg_apply_hdf(void *config) {
 if (!config || !crop_valid_ptr((U)config) || (((U)config) & 3u) != 0u) return;
 U token = *(U *)((uint8_t *)config + 0x34);
 U crop_mode = 0u, mode = 0u, film_uid = 0u;
 if (!grs_capture_lookup(token, &crop_mode, &mode, &film_uid)) return;
 (void)crop_mode;
 grs_jpeg_apply_hdf_mode(config, mode);
}
