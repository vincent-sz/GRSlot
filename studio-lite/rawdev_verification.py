# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Adversarial ARM Unicorn verification for GRSlot RAW Development Post-Processing (Round 4).

Verifies:
  1. Real Core-0 boot BSS zeroing loop (0x530003a8..0x530003c8) + live main heap zero R/W monitor.
  2. Left-centered UI rendering BOTH Crop and Filter
     simultaneously in both open panel and collapsed center-left status card (zh-CN and en-US).
  3. Real-time Preview hook (0x534ada90) passing r2=disp_mode to BuildDispDesc
     (0x534a9ad8), full 5x10=50 mode matrix, Black Mist+40mm & OOM+40mm dual-plane cache sync,
     and unmapped fake pointer 0x60000000 zero Data Abort.
  4. RAW Save lifecycle (RecipeInit r1==12 -> 0x535047d4 with DIFFERENT config pointer than
     [recipe+0x44c4] matching real firmware!), Shooting token priority, and non-12 / NotifyEvent25 /
     OnLeave cleanup preventing cross-task contamination.
"""
import hashlib
import json
import os
import struct
import sys
from pathlib import Path
from unicorn import (
    Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE,
    UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
)
from unicorn.arm_const import *

R = Path(__file__).resolve().parents[1]
BASE = 0x53000000
HEAP_GUARD_ADDR = 0x558043C0
HEAP_GUARD_SIZE = 0x80
RAWDEV_STATE_ADDR = 0x5503A0D8
CROP_STATE_ADDR = 0x5503A080
HDF_STATE_ADDR = 0x5503A0C0
RET_STOP = 0x53000004


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _extract_rtos(path: Path) -> bytes:
    raw = path.read_bytes()
    if len(raw) > 25_000_000:
        scripts_dir = Path(__file__).resolve().parents[1] / "scripts"
        if str(scripts_dir) not in sys.path:
            sys.path.insert(0, str(scripts_dir))
        import container_codec as cc
        d, _ = cc.verify_package(raw)
        _, s, e, _, _ = cc.blocks(d)["RTOS"]
        return d[s:e]
    return raw


def make_uc(rtos: bytes):
    mu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    rom_sz = (len(rtos) + 0xFFFF) & ~0xFFFF
    mu.mem_map(BASE, rom_sz)
    mu.mem_write(BASE, rtos)
    mu.mem_map(0x55000000, 0x01000000)
    mu.mem_map(0x58000000, 0x04000000)
    guard_pattern = bytes([(i * 37 + 0x5A) & 0xFF for i in range(HEAP_GUARD_SIZE)])
    mu.mem_write(HEAP_GUARD_ADDR, guard_pattern)

    heap_access = {"reads": 0, "writes": 0}

    def on_heap_rw(uc, access, address, size, value, ud):
        if access == 16:
            heap_access["reads"] += 1
        else:
            heap_access["writes"] += 1

    mu.hook_add(
        UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,
        on_heap_rw,
        begin=HEAP_GUARD_ADDR,
        end=HEAP_GUARD_ADDR + HEAP_GUARD_SIZE - 1,
    )
    return mu, guard_pattern, heap_access


def run_call(mu, entry, r0=0, r1=0, r2=0, r3=0, stop_addrs=None, hooks=None, max_insns=5000000):
    stop_set = {RET_STOP}
    if stop_addrs:
        stop_set.update(stop_addrs)
    mu.reg_write(UC_ARM_REG_SP, 0x55F00000)
    mu.reg_write(UC_ARM_REG_LR, RET_STOP)
    mu.reg_write(UC_ARM_REG_R0, r0)
    mu.reg_write(UC_ARM_REG_R1, r1)
    mu.reg_write(UC_ARM_REG_R2, r2)
    mu.reg_write(UC_ARM_REG_R3, r3)
    mu.reg_write(UC_ARM_REG_CPSR, 0x13)
    hit = {"addr": None}

    def cb(uc, addr, size, ud):
        if addr in stop_set:
            hit["addr"] = addr
            uc.emu_stop()
            return
        if hooks and addr in hooks:
            hooks[addr](uc)

    h = mu.hook_add(UC_HOOK_CODE, cb)
    try:
        mu.emu_start(entry, RET_STOP, count=max_insns)
    finally:
        mu.hook_del(h)
    final_pc = hit["addr"] if hit["addr"] is not None else mu.reg_read(UC_ARM_REG_PC)
    return mu.reg_read(UC_ARM_REG_R0), final_pc


def verify_rawdev_post(rtos: bytes) -> dict:
    """Run adversarial ARM Unicorn verification for GRSlot RAW Development Post-Processing."""
    rtos_sha = sha(rtos)
    mu, guard_pattern, heap_access = make_uc(rtos)

    heap_ptr = [0x5A000000]
    force_oom = [False]
    calls = {
        "inv_win": [],
        "preview_trigger": 0,
        "disp_workbuf": 0,
        "build_desc_r2": [],
        "cache_inv_addrs": [],
        "cache_clean_addrs": [],
        "native_jpeg": 0,
        "rendered_texts": [],
    }
    cur_lang = [19]

    def ret_val(uc, v):
        uc.reg_write(UC_ARM_REG_R0, v & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def stub_alloc(uc):
        if force_oom[0]:
            ret_val(uc, 0)
            return
        sz = uc.reg_read(UC_ARM_REG_R0)
        p = (heap_ptr[0] + 63) & ~63
        heap_ptr[0] = p + ((sz + 63) & ~63)
        assert heap_ptr[0] < 0x5BF00000, "Test heap OOM"
        ret_val(uc, p)

    def stub_free(uc):
        ret_val(uc, 0)

    def stub_cache_get(uc):
        ret_val(uc, 0x55100000)

    def stub_cache_inv(uc):
        calls["cache_inv_addrs"].append((uc.reg_read(UC_ARM_REG_R1), uc.reg_read(UC_ARM_REG_R2)))
        ret_val(uc, 0)

    def stub_cache_clean(uc):
        calls["cache_clean_addrs"].append((uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)))
        ret_val(uc, 0)

    def stub_win_inv(uc):
        calls["inv_win"].append(uc.reg_read(UC_ARM_REG_R0))
        ret_val(uc, 0)

    def stub_preview_trigger(uc):
        calls["preview_trigger"] += 1
        ret_val(uc, 0)

    def stub_get_ap(uc):
        ret_val(uc, 0x55100100)

    def stub_model(uc):
        ret_val(uc, 0x55100300)

    mu.mem_write(0x55100304, bytes([1]))

    def stub_get_ud(uc):
        mu.mem_write(0x55100120, struct.pack("<II", 1, 1))
        ret_val(uc, 0x55100120)

    def stub_read_setting(uc):
        ret_val(uc, cur_lang[0])

    def stub_map_lang(uc):
        ret_val(uc, uc.reg_read(UC_ARM_REG_R0))

    def stub_font_mgr(uc):
        ret_val(uc, 0x55100200)

    def stub_font_get(uc):
        ret_val(uc, 0x55100210)

    def stub_font_draw(uc):
        cmd_ptr = uc.reg_read(UC_ARM_REG_R1)
        cmd = struct.unpack("<9I", uc.mem_read(cmd_ptr, 36))
        assert cmd[4] == cmd[8] == 40, cmd
        x, y, w = struct.unpack_from("<III", uc.mem_read(cmd_ptr + 4, 12))
        wstr_ptr = struct.unpack_from("<I", uc.mem_read(cmd_ptr + 48, 4))[0]
        raw = bytes(uc.mem_read(wstr_ptr, 64))
        chars = []
        for i in range(0, 64, 2):
            ch = struct.unpack_from("<H", raw, i)[0]
            if ch == 0:
                break
            chars.append(chr(ch))
        calls["rendered_texts"].append((x, y, w, "".join(chars)))
        ret_val(uc, 0)

    def stub_grs_active(uc):
        ret_val(uc, 0)

    common_hooks = {
        0x536AF2A8: stub_alloc,
        0x536AF2E4: stub_free,
        0x536BBC30: stub_cache_get,
        0x536BBCC0: stub_cache_inv,
        0x5383C870: stub_cache_clean,
        0x533AD308: stub_win_inv,
        0x5318649C: stub_preview_trigger,
        0x5320AD88: stub_get_ap,
        0x5320B37C: stub_model,
        0x5320B31C: stub_get_ud,
        0x532465DC: stub_read_setting,
        0x533963F8: stub_map_lang,
        0x5320804C: stub_font_mgr,
        0x53208224: stub_font_get,
        0x532090C4: stub_font_draw,
        0x540C5A58: stub_grs_active,
    }

    # === 1. Real Core-0 Boot BSS Zeroing Loop ===
    mu.mem_write(CROP_STATE_ADDR, b"\xA5" * 0x80)
    boot_done = [False]

    def boot_cb(uc, addr, size, ud):
        if addr == 0x530003C0 and uc.reg_read(UC_ARM_REG_R1) >= 0x5503A100:
            boot_done[0] = True
            uc.emu_stop()

    hb = mu.hook_add(UC_HOOK_CODE, boot_cb)
    try:
        mu.emu_start(0x530003A8, 0x530003C8, count=2000)
    finally:
        mu.hook_del(hb)
    boot_bss_zero_ok = boot_done[0] and (bytes(mu.mem_read(CROP_STATE_ADDR, 0x80)) == b"\x00" * 0x80)
    assert boot_bss_zero_ok

    # Seed Shooting mode Crop=2, HDF=2
    mu.mem_write(CROP_STATE_ADDR, struct.pack("<IIII", 1, 0, 2, 2))
    mu.mem_write(HDF_STATE_ADDR, struct.pack("<IIII", 1, 0, 2, 2))

    # === 2. Fn Key, Left-Docked Panel & Center-Left Stacked Status Badge ===
    CTRL = 0x55200000
    WIN = 0x55201000
    FOREIGN_WIN = 0x55201400
    LIST_WIN = 0x55201200
    SURF = 0x55202000
    FB = 0x58100000
    mu.mem_write(WIN + 0x20, struct.pack("<IIII", 0, 0, 720, 480))
    mu.mem_write(WIN + 0x9E, bytes([1, 0, 0]))
    mu.mem_write(FOREIGN_WIN + 0x20, struct.pack("<IIII", 0, 0, 720, 480))
    mu.mem_write(FOREIGN_WIN + 0x9E, bytes([1, 0, 0]))
    mu.mem_write(CTRL + 0x15C, struct.pack("<I", WIN))
    mu.mem_write(CTRL + 0x178, struct.pack("<I", LIST_WIN))
    mu.mem_write(CTRL + 0x18C, bytes([2]))
    mu.mem_write(CTRL + 0x199, bytes([1]))
    mu.mem_write(SURF + 2, bytes([5]))
    mu.mem_write(SURF + 4, struct.pack("<II", 720 * 480 * 4, FB))
    mu.mem_write(SURF + 24, struct.pack("<HHHH", 720, 480, 720, 480))

    _, stop = run_call(mu, 0x53187570, r0=CTRL, stop_addrs={0x53187574}, hooks=common_hooks)
    assert stop == 0x53187574

    cur_lang[0] = 19
    calls["rendered_texts"].clear()
    run_call(mu, 0x53391BE0, r0=WIN, r1=SURF, stop_addrs={0x53393D28}, hooks=common_hooks)
    assert [t[3] for t in calls["rendered_texts"]] == ["画幅", "3:2 (关)", "滤镜", "关闭"]

    # Open panel, select Crop=3 (65:24), Filter=8 (Black Mist 1/4)
    assert run_call(mu, 0x540F5128, r0=22, hooks=common_hooks)[0] == 0
    # System key pass-through
    for sys_ev in (5, 7, 19):
        mu.mem_write(RAWDEV_STATE_ADDR + 4, struct.pack("<I", 1))
        assert run_call(mu, 0x540F5128, r0=sys_ev, hooks=common_hooks)[0] == sys_ev
        assert struct.unpack_from("<I", mu.mem_read(RAWDEV_STATE_ADDR + 4, 4))[0] == 0
    assert run_call(mu, 0x540F5128, r0=22, hooks=common_hooks)[0] == 0
    prev_before = calls["preview_trigger"]
    assert run_call(mu, 0x540F5128, r0=36, hooks=common_hooks)[0] == 0
    assert calls["preview_trigger"] == prev_before  # Repeat debounced
    for _ in range(3):
        assert run_call(mu, 0x540F5128, r0=35, hooks=common_hooks)[0] == 0
    assert run_call(mu, 0x540F5128, r0=29, hooks=common_hooks)[0] == 0
    for _ in range(8):
        assert run_call(mu, 0x540F5128, r0=35, hooks=common_hooks)[0] == 0
    assert calls["preview_trigger"] == prev_before + 11


    # Foreign window rejected
    calls["rendered_texts"].clear()
    run_call(mu, 0x53391BE0, r0=FOREIGN_WIN, r1=SURF, stop_addrs={0x53393D28}, hooks=common_hooks)
    assert calls["rendered_texts"] == []

    def check_overlay(lang, right, top, bottom, expected):
        cur_lang[0] = lang
        calls["rendered_texts"].clear()
        mu.mem_write(FB, bytes(720 * 480 * 4))
        _, stop = run_call(mu, 0x53391BE0, r0=WIN, r1=SURF, stop_addrs={0x53393D28}, hooks=common_hooks)
        assert stop == 0x53393D28
        texts = calls["rendered_texts"]
        assert [t[3] for t in texts] == expected, texts
        assert (right, top, bottom) in ((384, 132, 348), (340, 196, 284))
        if right == 384:
            assert [t[1] for t in texts[-2:]] == [266, 306]
            assert all(len(t[3]) <= 28 for t in texts[-2:])
        assert all(12 <= x and x + w <= right and top <= y <= bottom - 40 for x, y, w, _ in texts)
        pixels = bytes(mu.mem_read(FB, 720 * 480 * 4))
        for y in range(480):
            row = pixels[y * 2880:(y + 1) * 2880]
            if top <= y < bottom:
                assert not any(row[:48] + row[right * 4:])
                assert all(v for v, in struct.iter_unpack("<I", row[48:right * 4]))
            else:
                assert not any(row)
        return expected

    zh_panel = check_overlay(19, 384, 132, 348, [
        "GRSlot 后期", "画幅", "65:24 宽幅", "滤镜", "黑柔 1/4",
        "上下选项 左右调整", "按 OK 收起"])
    check_overlay(0, 384, 132, 348, ["GRSlot Post", "Crop", "65:24 XPan", "Filter",
        "BlackMist 1/4", "Up/Down: Select", "L/R: Edit  OK: Close"])
    assert run_call(mu, 0x540F5128, r0=50, hooks=common_hooks)[0] == 0
    check_overlay(0, 340, 196, 284, ["Crop", "65:24 XPan", "Filter", "BlackMist 1/4"])
    zh_badge = check_overlay(19, 340, 196, 284, ["画幅", "65:24 宽幅", "滤镜", "黑柔 1/4"])

    # Start at the real BL so stock creates the frame and saves its caller LR.
    DISP_MGR = 0x55203000
    JOB_OBJ = 0x55203100
    SRC_INFO = JOB_OBJ + 12
    ZOOM_SRC_BUF = 0x58300000
    BACK_Y = 0x58400000
    BACK_UV = 0x58480000
    PW, PH, PSW = 240, 160, 256
    mu.mem_write(DISP_MGR, bytes([0, 1, 0, 0]))
    mu.mem_write(JOB_OBJ + 0x3C, bytes([1]))
    mu.mem_write(JOB_OBJ + 0x40, struct.pack("<I", BACK_Y))  # unrelated job word aliases display Y
    mu.mem_write(JOB_OBJ + 0x44, struct.pack("<I", 0x60000000))  # Unmapped fake pointer
    zoom_pattern = bytes([(i * 13 + 7) & 0xFF for i in range(4096)])
    mu.mem_write(ZOOM_SRC_BUF, zoom_pattern)

    base_y = bytearray([40] * (PH * PSW))
    base_uv = bytearray([128] * (PH * PSW))
    for py in range(60, 100):
        for px in range(100, 140):
            base_y[py * PSW + px] = 250

    display = 0x55204000
    mu.mem_write(display + 4, struct.pack("<I", display + 32))
    fmt = [2]
    def surface(uc):
        out = uc.reg_read(UC_ARM_REG_R0)
        data = bytearray(40)
        data[0], data[2], data[12] = 1, fmt[0], 1
        struct.pack_into("<I", data, 8, BACK_Y)
        struct.pack_into("<I", data, 16, BACK_UV)
        struct.pack_into("<6H", data, 24, PSW, PH, PW, PH, PSW, PH)
        uc.mem_write(out, bytes(data))
        ret_val(uc, out)

    def dimensions(uc):
        out = uc.reg_read(UC_ARM_REG_R0)
        uc.mem_write(out, struct.pack("<8H", PW, PH, PSW, PH, 0, 0, 0, 0))
        ret_val(uc, out)

    def observe_desc(uc):
        calls["build_desc_r2"].append(uc.reg_read(UC_ARM_REG_R2))

    def submit(uc):
        assert uc.reg_read(UC_ARM_REG_R0) == DISP_MGR
        assert uc.reg_read(UC_ARM_REG_R1) == uc.reg_read(UC_ARM_REG_R3) == 0
        assert uc.reg_read(UC_ARM_REG_R2) == mu.mem_read(SRC_INFO, 1)[0]
        calls["disp_workbuf"] += 1
        ret_val(uc, 1)

    # Run stock 534a9ad8, 534a99b0, 536c761c and 534a961c. Only the
    # display service, scaler and device-specific geometry are simulated.
    prev_hooks = dict(common_hooks)
    prev_hooks.update({
        0x534A1654: lambda u: ret_val(u, display),
        0x534A17E0: lambda u: ret_val(u, DISP_MGR),
        0x534A9808: lambda u: ret_val(u, 1),
        0x534A1920: lambda u: ret_val(u, display),
        0x534A9AD8: observe_desc,
        0x536C3F9C: lambda u: ret_val(u, display),
        0x536C4168: lambda u: ret_val(u, 1),
        0x536C62DC: surface,
        0x536C476C: lambda u: ret_val(u, 1),
        0x536C664C: lambda u: ret_val(u, 1),
        0x536C65E8: dimensions,
        0x534C8D64: lambda u: ret_val(u, 0),
        0x536B5D30: lambda u: ret_val(u, PW),
        0x536B5D40: lambda u: ret_val(u, PH),
        0x536B53FC: lambda u: ret_val(u, 0),
        0x536B540C: lambda u: ret_val(u, 0),
        0x536B5D1C: lambda u: ret_val(u, 0),
        0x536B53E8: lambda u: ret_val(u, 0),
        0x534C9094: lambda u: ret_val(u, 0),
        0x534AA100: submit,
    })

    def preview(mode, entry=0x534C1228):
        calls["cache_clean_addrs"].clear()
        calls["cache_inv_addrs"].clear()
        mu.mem_write(SRC_INFO, bytes([mode]))
        result, stop = run_call(mu, entry, r1=JOB_OBJ + 0x80, r2=SRC_INFO,
                                stop_addrs={entry + 4}, hooks=prev_hooks, max_insns=15000000)
        assert stop == entry + 4 and result == 0

    mu.mem_write(RAWDEV_STATE_ADDR + 12, struct.pack("<II", 3, 0))
    mu.mem_write(BACK_Y, bytes(base_y))
    mu.mem_write(BACK_UV, bytes(base_uv))
    for other in (0x534C2CA0, 0x534C461C, 0x534C5714, 0x534C631C, 0x534C74DC):
        preview(1, other)
    for fmt[0] in (3, 4):
        preview(1)
    fmt[0] = 1
    assert mu.mem_read(BACK_Y, len(base_y)) == base_y
    assert mu.mem_read(BACK_UV, len(base_uv)) == base_uv

    # NV16 compatibility: XPan clears the bottom row of both full-height planes.
    mu.mem_write(BACK_UV, b"\x60" * len(base_uv))
    preview(1)
    assert mu.mem_read(BACK_Y + (PH - 1) * PSW, PW) == bytes([16]) * PW
    assert mu.mem_read(BACK_UV + (PH - 1) * PSW, PW) == bytes([128]) * PW
    fmt[0] = 2
    uv_span = (PH // 2 - 1) * PSW + PW
    guard = b"\xa5" * (len(base_uv) - uv_span)
    base_uv[:uv_span] = bytes([112, 144]) * (uv_span // 2)
    base_uv[uv_span:] = guard
    # Distinct chroma samples expose row misalignment and Cb/Cr swaps.
    for row in range(PH // 2):
        for x in range(0, PW, 2):
            i = row * PSW + x
            base_uv[i:i+2] = bytes([104 + row % 23, 136 + (x // 2) % 23])

    def check_uv():
        assert mu.mem_read(BACK_UV + uv_span, len(guard)) == guard
        for key in ("cache_inv_addrs", "cache_clean_addrs"):
            for addr, size in calls[key]:
                if addr == BACK_UV:
                    assert size == ((uv_span + 63) & ~63), (key, size)

    # Verify BlackMist+40mm & OOM+40mm cache invalidation with disp_mode=2!
    mu.mem_write(RAWDEV_STATE_ADDR + 12, struct.pack("<II", 1, 8))
    mu.mem_write(BACK_Y, bytes(base_y))
    mu.mem_write(BACK_UV, bytes(base_uv))
    calls["cache_inv_addrs"].clear()
    calls["build_desc_r2"].clear()
    preview(2)
    check_uv()
    assert calls["build_desc_r2"] == [2, 2], f"Wrong 3rd arg passed to 0x534a9ad8: {calls['build_desc_r2']}"
    inv_bases = [a for a, _ in calls["cache_inv_addrs"]]
    assert (BACK_Y & ~63) in inv_bases and (BACK_UV & ~63) in inv_bases

    force_oom[0] = True
    calls["cache_inv_addrs"].clear()
    preview(1)
    check_uv()
    force_oom[0] = False
    inv_bases_oom = [a for a, _ in calls["cache_inv_addrs"]]
    assert (BACK_Y & ~63) in inv_bases_oom and (BACK_UV & ~63) in inv_bases_oom

    # Full 50-mode matrix
    matrix_tested = 0
    unfiltered = {}
    full_frame = {}
    # Expected aligned rectangles for the 240x160 fixture.
    bars = {2: (12, 0, 214, 160), 3: (0, 36, 240, 88), 4: (40, 0, 160, 160)}
    for cm in range(5):
        for hm in range(10):
            mu.mem_write(RAWDEV_STATE_ADDR + 12, struct.pack("<II", cm, hm))
            mu.mem_write(BACK_Y, bytes(base_y))
            mu.mem_write(BACK_UV, bytes(base_uv))
            calls["disp_workbuf"] = 0
            preview(1)
            check_uv()
            assert calls["disp_workbuf"] == 1
            out_y = bytes(mu.mem_read(BACK_Y, PH * PSW))
            out_uv = bytes(mu.mem_read(BACK_UV, PH * PSW))
            if not hm:
                unfiltered[cm] = (out_y, out_uv)
                if not cm:
                    assert (out_y, out_uv) == (base_y, base_uv)
                elif cm == 1:
                    assert out_y[54 * PSW + 96] == 250 and base_y[54 * PSW + 96] == 40
            else:
                assert (out_y, out_uv) != unfiltered[cm], (cm, hm)
            if cm or hm:
                assert (BACK_Y, PH * PSW) in calls["cache_clean_addrs"]
                if cm or hm <= 6:
                    assert (BACK_UV, PH // 2 * PSW) in calls["cache_clean_addrs"]
            if cm == 0:
                full_frame[hm] = (out_y, out_uv)
            elif cm == 1:
                for plane, shift in ((out_y, 0), (out_uv, 1)):
                    src = full_frame[hm][shift]
                    for dy in range(PH >> shift):
                        sy = ((12 + ((dy >> (1 - shift)) * 45875 >> 16)) << (1 - shift))
                        sy += dy & (1 - shift)
                        for dx in (0, 96, 120, 238):
                            sx = 36 + ((dx * 45875 >> 16) & ~1)
                            dst_i, src_i = dy * PSW + dx, sy * PSW + sx
                            assert plane[dst_i:dst_i+2] == src[src_i:src_i+2], (cm, hm, dy, dx)
            else:
                x, y, width, height = bars[cm]
                for plane, shift, fill in ((out_y, 0, 16), (out_uv, 1, 128)):
                    src = full_frame[hm][shift]
                    for row in range(PH >> shift):
                        start = row * PSW
                        expected = bytearray([fill]) * PW
                        if y <= (row << shift) < y + height:
                            expected[x:x+width] = src[start+x:start+x+width]
                        assert plane[start:start+PW] == expected, (cm, hm, shift, row)
            if cm == 0 and hm in (7, 8, 9):
                assert out_y[58 * PSW + 120] > 40 and out_uv == bytes(base_uv)
            matrix_tested += 1
    assert matrix_tested == 50
    # Camera-size smoke test with tightly packed planes.
    PW, PH, PSW = 720, 480, 720
    uv_span = PH // 2 * PSW
    guard = b"\xa5" * uv_span
    mu.mem_write(BACK_Y, bytes([40]) * (PH * PSW))
    mu.mem_write(BACK_UV, bytes([112, 144]) * (uv_span // 2) + guard)
    mu.mem_write(RAWDEV_STATE_ADDR + 12, struct.pack("<II", 3, 0))
    preview(1)
    check_uv()
    assert mu.mem_read(BACK_UV + uv_span - 2, 2) == bytes([128, 128])
    assert mu.mem_read(BACK_UV + uv_span // 2, 2) == bytes([112, 144])
    assert heap_access == {"reads": 0, "writes": 0}
    assert bytes(mu.mem_read(ZOOM_SRC_BUF, 4096)) == zoom_pattern

    # === 4. RAW Save: REAL mismatched pointer between [recipe+0x44c4] and [r1+8] config ===
    RECIPE = 0x55210000
    YUV_SET = 0x55217000       # What [recipe+0x44c4] holds
    JPEG_CFG, stop = run_call(mu, 0x5350E114, r0=RECIPE, r1=6)
    assert stop == RET_STOP and JPEG_CFG == RECIPE + 2488
    WRAP = RECIPE + 944 + 6 * 24
    MAIN_D = RECIPE + 176
    MAIN_Y = 0x59000000
    MAIN_UV = 0x59400000
    MW, MH = 1920, 1280

    mu.mem_write(RECIPE + 0x44C4, struct.pack("<I", YUV_SET))
    mu.mem_write(WRAP + 8, struct.pack("<I", JPEG_CFG))
    _, stop = run_call(mu, 0x5350E624, r0=RECIPE, r1=6)
    assert stop == RET_STOP
    assert struct.unpack("<III", mu.mem_read(JPEG_CFG + 0x3C, 12)) == (MAIN_D, RECIPE + 208, RECIPE + 240)
    for off, width, height, y in ((208, 160, 120, 0x58500000), (240, 720, 480, 0x58600000)):
        aux = bytearray(32)
        aux[0] = 1
        struct.pack_into("<II", aux, 4, y, y + 0x80000)
        struct.pack_into("<HHHH", aux, 16, width, height, width, height)
        mu.mem_write(RECIPE + off, bytes(aux))
        mu.mem_write(y, bytes([80]) * (width * height))

    SHOOT_TOK = 0x12345678
    run_call(mu, 0x5346AFEC, r0=0, r1=SHOOT_TOK, stop_addrs={0x5346AFF0}, hooks=common_hooks)

    def reset_main_desc(tok=0x5525C648):  # Static ShootingInfo addr seen at 0x53518dd8
        mu.mem_write(JPEG_CFG + 0x34, struct.pack("<I", tok))
        d = bytearray(32)
        d[0] = 1
        struct.pack_into("<II", d, 4, MAIN_Y, MAIN_UV)
        struct.pack_into("<HHHH", d, 16, MW, MH, MW, MH)
        mu.mem_write(MAIN_D, bytes(d))
        mu.mem_write(MAIN_Y + 640 * MW + 940, bytes([250] * 32))

    seen_jpeg_wh = []

    def stub_native_jpeg_exec(uc):
        calls["native_jpeg"] += 1
        seen_jpeg_wh.append(struct.unpack_from("<HH", uc.mem_read(MAIN_D + 16, 4)))
        if seen_jpeg_wh[-1] == (1920, 712):
            for off, original in ((64, RECIPE + 208), (68, RECIPE + 240)):
                desc = struct.unpack("<I", uc.mem_read(JPEG_CFG + off, 4))[0]
                assert desc != original
                y = struct.unpack("<I", uc.mem_read(desc + 4, 4))[0]
                assert uc.mem_read(y, 1)[0] == 16
        ret_val(uc, 0)

    save_hooks = dict(common_hooks)
    save_hooks[0x535047D8] = stub_native_jpeg_exec

    # 4a. RAW Save with 65:24 + Black Mist 1/4 succeeds even when JPEG_CFG != YUV_SET!
    mu.mem_write(RAWDEV_STATE_ADDR + 12, struct.pack("<II", 3, 8))
    reset_main_desc()
    run_call(mu, 0x53510800, r0=RECIPE, r1=12, r2=0x55220000, stop_addrs={0x53510804}, hooks=save_hooks)
    foreign_cfg = 0x55218000
    mu.mem_write(foreign_cfg, bytes(mu.mem_read(JPEG_CFG, 92)))
    mu.mem_write(WRAP + 8, struct.pack("<I", foreign_cfg))
    run_call(mu, 0x535047D4, r1=WRAP, hooks=save_hooks)
    assert seen_jpeg_wh == [(1920, 1280)]
    assert struct.unpack("<I", mu.mem_read(RAWDEV_STATE_ADDR + 32, 4))[0] == JPEG_CFG
    mu.mem_write(WRAP + 8, struct.pack("<I", JPEG_CFG))
    seen_jpeg_wh.clear()
    _, stop_j = run_call(mu, 0x535047D4, r0=0x55219000, r1=WRAP, r2=0, r3=0, hooks=save_hooks, max_insns=0)
    assert stop_j == RET_STOP and seen_jpeg_wh == [(1920, 712)], seen_jpeg_wh
    assert struct.unpack_from("<HH", mu.mem_read(MAIN_D + 16, 4)) == (1920, 1280)
    assert struct.unpack_from("<Q", mu.mem_read(RAWDEV_STATE_ADDR + 32, 8))[0] == 0

    assert struct.unpack("<II", mu.mem_read(JPEG_CFG + 64, 8)) == (RECIPE + 208, RECIPE + 240)

    # 4b. Non-12 RecipeInit (Shooting=1, Resize=5, Trimming=8) clears armed RAW Save
    for other_rt in (1, 5, 8):
        mu.mem_write(RAWDEV_STATE_ADDR + 12, struct.pack("<II", 3, 8))
        reset_main_desc()
        run_call(mu, 0x53510800, r0=RECIPE, r1=12, r2=0x55220000, stop_addrs={0x53510804}, hooks=save_hooks)
        run_call(mu, 0x53510800, r0=RECIPE, r1=other_rt, r2=0x55220000, stop_addrs={0x53510804}, hooks=save_hooks)
        assert struct.unpack_from("<Q", mu.mem_read(RAWDEV_STATE_ADDR + 32, 8))[0] == 0
        seen_jpeg_wh.clear()
        run_call(mu, 0x535047D4, r0=0x55219000, r1=WRAP, r2=0, r3=0, hooks=save_hooks)
        assert seen_jpeg_wh == [(1920, 1280)]

    # 4c. Shooting token STILL wins if a Shooting shot runs while RAW Save was somehow armed
    mu.mem_write(RAWDEV_STATE_ADDR + 12, struct.pack("<II", 3, 8))
    reset_main_desc(tok=SHOOT_TOK)
    run_call(mu, 0x53510800, r0=RECIPE, r1=12, r2=0x55220000, stop_addrs={0x53510804}, hooks=save_hooks)
    seen_jpeg_wh.clear()
    _, stop_j = run_call(mu, 0x535047D4, r0=0x55219000, r1=WRAP, r2=0, r3=0, hooks=save_hooks, max_insns=0)
    # Shooting Crop=2 (4:3) -> 1704x1280 (NOT RAW Dev's 65:24 1920x712!)
    assert stop_j == RET_STOP and seen_jpeg_wh == [(1704, 1280)], seen_jpeg_wh

    # 4d. NotifyEvent25 + OnLeave cleanup
    run_call(mu, 0x5351FAB4, r0=0x55219000, r1=25, r2=0, stop_addrs={0x5351FAB8}, hooks=save_hooks)
    assert struct.unpack_from("<Q", mu.mem_read(RAWDEV_STATE_ADDR + 32, 8))[0] == 0
    run_call(mu, 0x531855C0, r0=CTRL, stop_addrs={0x531855C4}, hooks=save_hooks)
    assert bytes(mu.mem_read(RAWDEV_STATE_ADDR, 40)) == b"\x00" * 40
    preview(1)
    assert not calls["cache_clean_addrs"]
    assert heap_access["reads"] == 0 and heap_access["writes"] == 0
    assert bytes(mu.mem_read(HEAP_GUARD_ADDR, HEAP_GUARD_SIZE)) == guard_pattern

    out = {
        "status": "PASS_RAWDEV_POST_ROUND4",
        "rtos_sha256": rtos_sha,
        "heap_guard_reads": heap_access["reads"],
        "heap_guard_writes": heap_access["writes"],
        "zh_panel": zh_panel,
        "zh_badge": zh_badge,
        "preview_disp_mode_arg_verified": True,
        "preview_matrix_count": matrix_tested,
        "raw_save_real_decoupled_cfg_verified": True,
        "shooting_token_priority_verified": True,
    }
    return out


def main():
    if len(sys.argv) < 2:
        raise SystemExit("Usage: rawdev_verification.py <fwdc239b.bin | RTOS.bin>")
    rtos = _extract_rtos(Path(sys.argv[1]).resolve())
    res = verify_rawdev_post(rtos)
    print(res["status"], res["rtos_sha256"],
          f"matrix={res['preview_matrix_count']} heap_rw={{'reads': {res['heap_guard_reads']}, 'writes': {res['heap_guard_writes']}}}")


if __name__ == "__main__":
    main()
