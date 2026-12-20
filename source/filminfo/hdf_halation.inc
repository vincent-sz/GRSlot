/* SPDX-License-Identifier: LicenseRef-MITNC-1.0 */
/* GRSlot Software Highlight Simulation: White HDF + Red 800T Halation.
 * Runs in Shooting-only JPEG encode path (after center crop, before HW encode),
 * gated by synchronous capture-token lookup (0x5346afec -> *(config + 0x34)).
 * Persistence: independent single-key DomainData GRS4A_HFM (decoupled from Crop
 * GRS4A_CFM so neither can ever overwrite the other) with 0x5323f274 commit hook.
 * Optical curve & per-level radii: CAMERA-ACCEPTED in Round 3 (DO NOT ALTER).
 * Zero GRMod code, zero ICONBIN edits, zero RAW pipeline edits.
 * Modes: 0=Off, 1=White HDF Weak, 2=White HDF Med, 3=White HDF Strong,
 *        4=Red 800T Weak, 5=Red 800T Med, 6=Red 800T Strong. */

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

static U hdf_sample_bilinear(const uint8_t *grid, U gw, U gh, U px, U py) {
 int32_t sx = (int32_t)px - 8;
 int32_t sy = (int32_t)py - 8;
 if (sx < 0) sx = 0;
 if (sy < 0) sy = 0;
 U gx = (U)sx >> 4u;
 U gy = (U)sy >> 4u;
 if (gx >= gw) gx = gw - 1u;
 if (gy >= gh) gy = gh - 1u;
 U gx1 = (gx + 1u < gw) ? (gx + 1u) : (gw - 1u);
 U gy1 = (gy + 1u < gh) ? (gy + 1u) : (gh - 1u);
 U fx = (U)sx & 15u;
 U fy = (U)sy & 15u;
 const uint8_t *r0 = grid + gy * gw;
 const uint8_t *r1 = grid + gy1 * gw;
 U top = (U)r0[gx] * (16u - fx) + (U)r0[gx1] * fx;
 U bot = (U)r1[gx] * (16u - fx) + (U)r1[gx1] * fx;
 return (top * (16u - fy) + bot * fy + 128u) >> 8u;
}

static uint8_t hdf_clamp_u8(int32_t v) {
 if (v < 0) return 0u;
 if (v > 255) return 255u;
 return (uint8_t)v;
}

/* Shooting-only, JPG-only highlight diffusion (White HDF / Red 800T).
 * Runs right after grs_jpeg_pre_crop and before native_jpeg_exec.
 * In the trampoline path, grs_jpeg_apply_hdf_shot consumes the single atomic token
 * snapshot recorded by grs_jpeg_pre_crop so Crop and HDF always share one shot's modes. */
static void grs_jpeg_apply_hdf_mode(void *config, U mode) {
 if (mode == 0u || mode >= HDF_MODE_COUNT) return;
 if (!config || !crop_valid_ptr((U)config) || (((U)config) & 3u) != 0u) return;

 const uint8_t *d = *(const uint8_t **)((uint8_t *)config + 0x3c);
 if (!d || !crop_valid_ptr((U)d) || (((U)d) & 3u) != 0u) return;
 if (d[0] != 1u) return;
 U w = *(const uint16_t *)(d + 16);
 U h = *(const uint16_t *)(d + 18);
 U sw = *(const uint16_t *)(d + 20);
 U sh = *(const uint16_t *)(d + 22);
 if (w < 32u || w > 8192u || (w & 1u) != 0u || h < 32u || h > 8192u) return;
 if (sw < w || sw > 16384u || sh < h || sh > 8192u) return;

 /* Exact cropped span: (h - 1) * sw + w stays strictly inside original buffer even after crop. */
 U span = (h - 1u) * sw + w;
 U y_ptr = *(const U *)(d + 4);
 U uv_ptr = *(const U *)(d + 8);
 if (!crop_valid_ptr(y_ptr) || !crop_valid_ptr(uv_ptr) || ((y_ptr | uv_ptr) & 3u) != 0u) return;
 if (span == 0u || span > (0xc0000000u - y_ptr) || span > (0xc0000000u - uv_ptr)) return;
 if (hdf_ranges_overlap(y_ptr, span, uv_ptr, span)) return;

 /* Reject if thumbnail (+0x40) or quick-review (+0x44) shares descriptor or memory with main image. */
 const uint8_t *thumb = *(const uint8_t **)((uint8_t *)config + 0x40);
 const uint8_t *prev = *(const uint8_t **)((uint8_t *)config + 0x44);
 if (thumb == d || prev == d) return;
 if (thumb && hdf_desc_overlaps_main(thumb, y_ptr, uv_ptr, span)) return;
 if (prev && hdf_desc_overlaps_main(prev, y_ptr, uv_ptr, span)) return;

 U gw = (w + 15u) >> 4u;
 U gh = (h + 15u) >> 4u;
 U cells = gw * gh;
 if (gw < 2u || gh < 2u || cells > 262144u) return;

 void *(*heap_alloc)(U) = (void *(*)(U))0x536af2a8u;
 void (*heap_free)(void *) = (void (*)(void *))0x536af2e4u;
 uint8_t *work = (uint8_t *)heap_alloc(cells * 2u);
 if (!work) return; /* Silent safe fallback on OOM */

 void *(*get_cache)(void) = (void *(*)(void))0x536bbc30u;
 void *cobj = get_cache();
 if (!cobj) { heap_free(work); return; }

 /* Step 1: Invalidate CPU read cache before reading hardware-written Y/UV planes. */
 crop_cache_invalidate(cobj, y_ptr, span);
 crop_cache_invalidate(cobj, uv_ptr, span);

 uint8_t *buf_a = work;
 uint8_t *buf_b = work + cells;
 const int is_red = (mode >= 4u);
 const U level = is_red ? (mode - 3u) : mode; /* 1=Weak, 2=Med, 3=Strong */

 /* Step 2: 1/16 highlight energy map (threshold Y > 184, aligned with XerFilm). */
 uint8_t *y_base = (uint8_t *)y_ptr;
 uint8_t *uv_base = (uint8_t *)uv_ptr;
 U any_hl = 0u;
 for (U gy = 0; gy < gh; gy++) {
  U y0 = gy << 4u;
  U y1 = y0 + 16u;
  if (y1 > h) y1 = h;
  for (U gx = 0; gx < gw; gx++) {
   U x0 = gx << 4u;
   U x1 = x0 + 16u;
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
   U energy = (mx + (sum >> 8u)) << 1u;
   if (energy > 255u) energy = 255u;
   buf_a[gy * gw + gx] = (uint8_t)energy;
   any_hl |= energy;
  }
 }

 /* Fast exit when frame contains no highlights above threshold. */
 if (any_hl == 0u) {
  heap_free(work);
  return;
 }

 /* Step 3: Three-pass separable box blur with restrained per-level optical radius
  * (6000px: Weak=2, Med=3, Strong=4; clamped to >= 1). */
 U radius;
 if (level == 1u) {
  radius = (w + 15u) >> 11u;
 } else if (level == 2u) {
  radius = ((w + 15u) * 5u) >> 13u;
 } else {
  radius = ((w + 15u) * 11u) >> 14u;
 }
 if (radius < 1u) radius = 1u;
 U recip = hdf_blur_recip(radius);
 for (U pass = 0; pass < 3u; pass++) {
  hdf_blur_h(buf_a, buf_b, gw, gh, radius, recip);
  hdf_blur_v(buf_b, buf_a, gw, gh, radius, recip);
 }

 /* Step 4: Bilinear upsample and blend back into NV16 (Y + interleaved [Cb, Cr]).
  * Camera-accepted restrained progression anchored on Weak=160 with per-level washout caps:
  *   White HDF: Weak=160 (cap 95),  Med=260 (cap 120), Strong=380 (cap 150)
  *   Red 800T:  Weak=160 (cap 110), Med=320 (cap 145), Strong=520 (cap 185) */
 static const uint16_t white_gains[4] = {0u, 160u, 260u, 380u};
 static const uint16_t red_gains[4] = {0u, 160u, 320u, 520u};
 static const uint8_t white_caps[4] = {0u, 95u, 120u, 150u};
 static const uint8_t red_caps[4] = {0u, 110u, 145u, 185u};
 const U gain = is_red ? (U)red_gains[level] : (U)white_gains[level];
 const U lift_cap = is_red ? (U)red_caps[level] : (U)white_caps[level];
 const U red_core_k = level * 3u;

 for (U py = 0; py < h; py++) {
  uint8_t *y_row = y_base + py * sw;
  uint8_t *uv_row = uv_base + py * sw;

  for (U px = 0; px < w; px += 2u) {
   U g0 = hdf_sample_bilinear(buf_a, gw, gh, px, py);
   U g1 = hdf_sample_bilinear(buf_a, gw, gh, px + 1u, py);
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
    /* White HDF: screen-like highlight lift + smooth neutral mist desaturation. */
    y_row[px] = (uint8_t)(y0v + d0);
    y_row[px + 1u] = (uint8_t)(y1v + d1);

    U l_avg = (lift0 + lift1 + 1u) >> 1u;
    int32_t cb = (int32_t)uv_row[px];
    int32_t cr = (int32_t)uv_row[px + 1u];
    cb += ((128 - cb) * (int32_t)l_avg) >> 8;
    cr += ((128 - cr) * (int32_t)l_avg) >> 8;
    uv_row[px] = hdf_clamp_u8(cb);
    uv_row[px + 1u] = hdf_clamp_u8(cr);
   } else {
    /* Red 800T Halation: neutrality-weighted core tint + warm red-orange halo. */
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

 /* Step 5: Clean D-cache so HW JPEG encoder DMA reads updated pixels, then free scratch. */
 crop_cache_clean((const void *)y_ptr, span);
 crop_cache_clean((const void *)uv_ptr, span);
 heap_free(work);
}

void grs_jpeg_apply_hdf_shot(void *config, const struct jpeg_crop_backup *bk) {
 if (!bk || !bk->cap_valid) return;
 grs_jpeg_apply_hdf_mode(config, bk->hdf_mode);
}

void grs_jpeg_apply_hdf(void *config) {
 if (!config || !crop_valid_ptr((U)config) || (((U)config) & 3u) != 0u) return;
 U token = *(U *)((uint8_t *)config + 0x34);
 U crop_mode = 0u, mode = 0u;
 if (!grs_capture_lookup(token, &crop_mode, &mode)) return;
 (void)crop_mode;
 grs_jpeg_apply_hdf_mode(config, mode);
}
