#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""GR III 2.10 container, static and ARM replay checks. Stock comparison is optional."""

import argparse
import os
import subprocess
import ctypes
import json
from pathlib import Path
import struct
import sys
import time
import zlib

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / "scripts", ROOT / "studio-lite"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import container_codec as codec
from native_profile import sha256
from native_registry import ROM_BASE

BASE = ROM_BASE
OFFICIAL_GR3_210_SHA256 = "d6a3c9c288d784080e7b283222ecdd8752adfeed6faa36dab44f73115354bfd4"

BOOT_ENTRY = 0x5324B42C
BOOT_RESUME = 0x540C125C
DOMAIN_STORE_GET = 0x53828014
DOMAIN_SIZE = 0x53825834
DOMAIN_READ = 0x53825648
DOMAIN_WRITE = 0x53825FA8
HEAP_ALLOC = 0x536AF2A8
HEAP_FREE = 0x536AF2E4
CACHE_CLEAN = 0x5383C870
CACHE_GET = 0x536BBC30
CACHE_INV = 0x536BBCC0
WIN_INVALIDATE = 0x533AD308

CROP_STATE_ADDR = 0x5503A080
HEAP_GUARD_ADDR = 0x558043C0
HEAP_GUARD_SIZE = 0x80

ENTRY_P4_ASSIGNMENT = 0x540F498C
ENTRY_P4_LOOKUP = 0x540F4A50
ENTRY_P4_COUNT = 0x540F4A80
ENTRY_P4_TEXT = 0x540F539C
ENTRY_P4_ICON = 0x540F53F4
ENTRY_GRS_MENU_KEY = 0x540F5128

HOOK_SPECS = {
    0x53510800: (False, 0x53510804, "recipe_init"),
    0x5350C21C: (True, 0x5350AFEC, "photo_store"),
    0x53603898: (True, 0x536036A8, "photo_wrap"),
    0x534EB454: (True, 0x534ECAA0, "photo_begin"),
    0x535F0B60: (True, 0x535F028C, "photo_ifd"),
    0x535EFB80: (False, 0x535EFB84, "photo_entry"),
    0x534EB480: (True, 0x534EAE74, "photo_commit"),
    0x53179EB8: (True,  0x53390EF8, "playback_line"),
    0x5317681C: (False, 0x53176820, "shoot_enter"),
    0x53176DE4: (False, 0x53176DE8, "shoot_leave1"),
    0x53170B50: (False, 0x53170B54, "shoot_leave2"),
    0x53391B14: (False, 0x53391B18, "osd_prepare"),
    0x53391BE0: (True,  0x53393D28, "osd_draw"),
    0x5346AFEC: (False, 0x5346AFF0, "capture_submit"),
    0x535047D4: (False, 0x535047D8, "jpeg_execute"),
    0x5323F274: (False, 0x5323F278, "settings_commit"),
}

ADJ_CROP_TABLE = {
    "draw":       0x53B39E54 + 0x18,
    "is_current": 0x53B39E54 + 0x20,
    "set":        0x53B39E54 + 0x28,
    "count":      0x53B39E54 + 0x30,
}


def decode_arm_branch(src_addr: int, word: int):
    top = (word >> 24) & 0xFF
    if top not in (0xEA, 0xEB):
        return None
    imm24 = word & 0xFFFFFF
    if imm24 & 0x800000:
        imm24 -= 0x1000000
    return (top == 0xEB, src_addr + 8 + imm24 * 4)


def find_addr_refs(rtos: bytes, scan_lo: int, scan_hi: int, target_hi16: int, target_lo_min: int, target_lo_max: int):
    hits = []
    movt_expected = 0x03400000 | ((target_hi16 & 0xF000) << 4) | (target_hi16 & 0x0FFF)
    full_min = (target_hi16 << 16) | target_lo_min
    full_max = (target_hi16 << 16) | target_lo_max
    limit = min(scan_hi, len(rtos) - 4)
    for off in range(scan_lo, limit, 4):
        w = struct.unpack_from("<I", rtos, off)[0]
        if full_min <= w <= full_max:
            hits.append((BASE + off, "LIT", w))
        if (w & 0x0FFF0FFF) == movt_expected:
            rd = (w >> 12) & 0xF
            for d in (-16, -12, -8, -4, 4, 8):
                if 0 <= off + d < len(rtos) - 4:
                    w2 = struct.unpack_from("<I", rtos, off + d)[0]
                    if (w2 & 0x0FF00000) == 0x03000000 and ((w2 >> 12) & 0xF) == rd:
                        lo16 = ((w2 >> 4) & 0xF000) | (w2 & 0x0FFF)
                        if target_lo_min <= lo16 <= target_lo_max:
                            hits.append((BASE + off, f"MOV r{rd}", (target_hi16 << 16) | lo16))
                        break
    return hits


def detect_module_start(rtos: bytes) -> int:
    targets = []
    for addr in (0x540F46A0, ENTRY_P4_ASSIGNMENT, ENTRY_P4_COUNT, ENTRY_GRS_MENU_KEY, ENTRY_P4_TEXT, ENTRY_P4_ICON):
        w = struct.unpack_from("<I", rtos, addr - BASE)[0]
        br = decode_arm_branch(addr, w)
        if br:
            targets.append(br[1])
    if not targets:
        return 0x541F0A40
    return max(0x541E8000, min(targets) & ~0x3FF)


def extract_trampoline_targets(rtos: bytes, tramp_addr: int, scan_bytes: int = 200, lookback: int = 0):
    mov_targets, abs_jumps = [], []
    cur = max(0, tramp_addr - BASE - lookback)
    end = min(len(rtos) - 8, tramp_addr - BASE + scan_bytes)
    while cur < end:
        w = struct.unpack_from("<I", rtos, cur)[0]
        if (w & 0x0FF0F000) == 0x0300C000:
            w2 = struct.unpack_from("<I", rtos, cur + 4)[0]
            if (w2 & 0x0FF0F000) == 0x0340C000:
                lo = ((w >> 4) & 0xF000) | (w & 0x0FFF)
                hi = ((w2 >> 4) & 0xF000) | (w2 & 0x0FFF)
                mov_targets.append((hi << 16) | lo)
        if w == 0xE51FF004:
            abs_jumps.append(struct.unpack_from("<I", rtos, cur + 4)[0])
        cur += 4
    return mov_targets, abs_jumps


def verify_rtos_preflight(rtos: bytes, *, module_start: int = None, run_vm: bool = True):
    """Studio Lite API. Static-only results cannot authorize a firmware build."""
    return _verify_rtos(rtos, module_start, run_vm, 1)


def _verify_rtos(rtos, module_start, run_vm, min_presets):
    t0 = time.monotonic()
    checks, blockers = [], []

    def record(name: str, ok: bool, detail: str):
        checks.append({"name": name, "ok": ok, "detail": detail})
        if ok is False:
            blockers.append(f"{name}: {detail}")

    mod_start = module_start if module_start is not None else detect_module_start(rtos)
    mod_off = mod_start - BASE

    data_src, data_dst, data_sz, bss_start, bss_end = struct.unpack_from("<5I", rtos, 0x450)
    boot_ok = (data_src == 0x5407B540 and data_dst == 0x55000000 and
               data_sz == 0x0003A080 and bss_start == 0x5503A080 and bss_end == 0x55804440)
    record("开机内存初始化表", boot_ok,
           f"data_sz={hex(data_sz)}, bss_start={hex(bss_start)}, bss_end={hex(bss_end)}"
           if boot_ok else f"异常: data_sz={hex(data_sz)} bss_start={hex(bss_start)} (期望 0x5503a080)")

    heap_hits = find_addr_refs(rtos, mod_off, len(rtos), 0x5580, 0x43C0, 0x443F)
    gap_hits = [h for h in find_addr_refs(rtos, 0, mod_off, 0x5503, 0xA080, 0xA0FF) if h[0] != 0x5300045C]
    record("主堆与安全间隙静态地址扫描", (not heap_hits and not gap_hits),
           f"模块起点 {hex(mod_start)}，主堆直接引用=0，安全间隙直接引用冲突=0"
           if (not heap_hits and not gap_hits) else f"heap_hits={len(heap_hits)}, gap_hits={len(gap_hits)}")

    icon_bad = []
    for idx in (672, 673):
        ptr = struct.unpack_from("<I", rtos, (0x540C1DF0 - BASE) + idx * 4)[0]
        if not (BASE <= ptr <= BASE + len(rtos) - 4):
            icon_bad.append(f"icon {idx} ptr={hex(ptr)}")
        else:
            w, h = struct.unpack_from("<HH", rtos, ptr - BASE)
            if (w, h) != (40, 40):
                icon_bad.append(f"icon {idx} size={w}x{h}")
    grmod_hits = [m.decode() for m in (b"GRMod", b"grmod", b"GRMOD") if m in rtos]
    record("图标表与零 GRMod 残留", (not icon_bad and not grmod_hits),
           "图标 672/673 完整 (40x40)，零 GRMod 残留"
           if (not icon_bad and not grmod_hits) else f"icon_bad={icon_bad}, grmod={grmod_hits}")

    from aspect_frame import verify_playback_layout
    hook_errors = []
    try:
        verify_playback_layout(rtos)
    except ValueError as exc:
        hook_errors.append(str(exc))
    for haddr, (expect_bl, expect_resume, label) in HOOK_SPECS.items():
        w = struct.unpack_from("<I", rtos, haddr - BASE)[0]
        br = decode_arm_branch(haddr, w)
        if not br or br[0] != expect_bl or not (mod_start <= br[1] < BASE + len(rtos)):
            hook_errors.append(f"{label}@{hex(haddr)} 分支异常 ({hex(w)})")
            continue
        t_addr = br[1]
        # Do not accept calls or resume literals from the next trampoline.
        scan_len = {"photo_store": 32, "photo_wrap": 56, "photo_begin": 32,
                    "photo_ifd": 28, "photo_entry": 32, "photo_commit": 28,
                    "recipe_init": 68, "jpeg_execute": 200}.get(label, 96)
        if label == "playback_line":
            scan_len = 36
            words = struct.unpack_from("<9I", rtos, t_addr - BASE)
            if (words[0] != 0xE92D4013 or words[3:] !=
                    (0xE12FFF3C, 0xE3500000, 0xE8BD4013, 0x112FFF1E, 0xE51FF004, 0x53390EF8)):
                hook_errors.append("Playback Page 1 跳板指令异常")
        lookback = 16 if label in ("jpeg_execute", "settings_commit") else 0
        movs, jumps = extract_trampoline_targets(rtos, t_addr, scan_len, lookback=lookback)
        if label.startswith("photo_") and (len(movs) != 1 or jumps != [expect_resume]):
            hook_errors.append(f"{label} EXIF 跳板边界异常")
        if label == "photo_wrap" and decode_arm_branch(t_addr + 4, struct.unpack_from(
                "<I", rtos, t_addr + 4 - BASE)[0]) != (True, t_addr + 48):
            hook_errors.append("APP1 原厂调用异常")
        if label == "photo_entry" and struct.unpack_from("<I", rtos, t_addr + 20 - BASE)[0] != 0xE1A02001:
            hook_errors.append("IFD0 原厂指令未恢复")
        if label in ("recipe_init", "jpeg_execute") and len(movs) != (2 if label == "recipe_init" else 4):
            hook_errors.append(f"{label} 缺少照片绑定调用")
        if not movs or any(not (mod_start <= m < t_addr) for m in movs):
            hook_errors.append(f"{label} 跳板目标异常")
        if expect_resume not in jumps:
            hook_errors.append(f"{label} 跳板未正确返回 {hex(expect_resume)}")

    adj_funcs = {}
    for k, addr in ADJ_CROP_TABLE.items():
        ptr = struct.unpack_from("<I", rtos, addr - BASE)[0]
        if not (mod_start <= ptr < BASE + len(rtos)):
            hook_errors.append(f"ADJ_{k}@{hex(addr)} 指针异常 {hex(ptr)}")
        else:
            adj_funcs[k] = ptr

    p4_bound = struct.unpack_from("<I", rtos, 0x540E40B8 - BASE)[0]
    if p4_bound != 0xE350000A:
        hook_errors.append(f"p4_text 上界异常: {hex(p4_bound)}")

    sub_rows = struct.unpack_from("<I", rtos, 0x540E809C - BASE)[0]
    sub_bl = decode_arm_branch(0x531C5D70, struct.unpack_from("<I", rtos, 0x531C5D70 - BASE)[0])
    if sub_rows not in (0xE3A00002, 0xE3A00003, 0xE3A00004, 0xE3A00005) or not sub_bl or not sub_bl[0] or not (mod_start <= sub_bl[1] < BASE + len(rtos)):
        hook_errors.append(f"外层子菜单挂钩异常: rows={hex(sub_rows)}")
    elif sub_rows == 0xE3A00005:
        d5_id = struct.unpack_from("<H", rtos, 0x540E8108 - BASE)[0]
        d5_act = struct.unpack_from("<I", rtos, 0x540E811C - BASE)[0]
        d5_val = struct.unpack_from("<I", rtos, 0x540E8130 - BASE)[0]
        if (d5_id, d5_act, d5_val) != (912, 0x02000141, 540):
            hook_errors.append(f"5行外层菜单第5项描述符异常: {(d5_id, hex(d5_act), d5_val)}")

    record(f"{len(HOOK_SPECS)}处跳板 + ADJ + 外层菜单结构校验", not hook_errors,
           f"全部 {len(HOOK_SPECS)} 处跳板、4 项 ADJ 入口、p4_text 扩展及 {sub_rows & 0xFF} 行外层菜单均指对目标"
           if not hook_errors else "; ".join(hook_errors[:4]))

    has_black_mist = (sub_rows == 0xE3A00005)
    if not run_vm or blockers:
        record("ARM 动态检查", None, "未执行，" + ("静态检查失败" if blockers else "run_vm=False"))
    else:
        try:
            run_vm_checks(rtos, adj_funcs, record, min_presets, has_black_mist=has_black_mist)
        except Exception as exc:
            record("ARM 虚拟机", False, f"{type(exc).__name__}: {exc}，后续动态检查未执行")

    status = "FAIL_GRSLOT_PREFLIGHT_GATE" if blockers else (
        "PASS_GRSLOT_PREFLIGHT_GATE" if run_vm else "STATIC_ONLY_GRSLOT_PREFLIGHT_GATE")
    return {
        "status": status,
        "rtos_sha256": sha256(rtos),
        "elapsed_sec": round(time.monotonic() - t0, 2),
        "checks": checks,
        "blockers": blockers,
    }


def run_preflight(firmware_path: Path, stock_path: Path = None, min_presets=1):
    start = time.monotonic()
    checks = []
    result = {"firmware_path": str(firmware_path), "firmware_sha256": None,
              "checks": checks, "blockers": [], "status": "FAIL_GRSLOT_PREFLIGHT_GATE"}
    stage = "容器校验"
    try:
        if stock_path is not None and not stock_path.is_file():
            raise ValueError(f"--stock 原厂文件不存在或不是文件: {stock_path}")
        raw = firmware_path.read_bytes()
        result["firmware_sha256"] = sha256(raw)
        decoded, _ = codec.verify_package(raw)
        blks = codec.blocks(decoded)
        _, first, last, _, _ = blks["RTOS"]
        checks.append({"name": stage, "ok": True, "detail": f"内外校验通过，RTOS={last-first:,} 字节"})
        stage = "原厂对照"
        if stock_path is None:
            checks.append({"name": stage, "ok": None, "detail": "未执行，未提供 --stock"})
        else:
            stock_raw = stock_path.read_bytes()
            require_ok(sha256(stock_raw) == OFFICIAL_GR3_210_SHA256, "原厂文件不是标准 GR III 2.10")
            stock_dec, _ = codec.verify_package(stock_raw)
            stock_blks = codec.blocks(stock_dec)
            require_ok(raw[:128] == stock_raw[:128] and tuple(blks) == tuple(stock_blks),
                       "容器头部或分区列表变化")
            for name, (bh, bs, be, bt, bi) in stock_blks.items():
                nh, ns, ne, nt, ni = blks[name]
                require_ok((nt, ni) == (bt, bi), f"{name} 类型或 ID 变化")
                if name not in ("RTOS", "ICONBIN"):
                    require_ok(stock_dec[bh:be] == decoded[nh:ne], f"原厂分区 {name} 被修改")
            checks.append({"name": stage, "ok": True,
                           "detail": f"除 RTOS/ICONBIN 外其余 {len(blks)-2} 个原厂分区逐字节一致"})
        stage = "RTOS 检查"
        result.update(_verify_rtos(decoded[first:last], None, True, min_presets))
        result["checks"] = checks + result["checks"]
    except Exception as exc:
        checks.append({"name": stage, "ok": False, "detail": str(exc)})
        checks.append({"name": "后续检查", "ok": None, "detail": "未执行"})
        result["blockers"].append(f"{stage}: {exc}")
    result["elapsed_sec"] = round(time.monotonic() - start, 2)
    return result


def require_ok(condition, message):
    if not condition:
        raise ValueError(message)


def run_vm_checks(rtos, adj_funcs, record, min_presets, has_black_mist=False):
    from unicorn import (UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM, Uc,
                         UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_READ)
    from unicorn import arm_const as arm

    if sys.platform == "darwin":
        cache_line = ctypes.c_long()
        size = ctypes.c_size_t(ctypes.sizeof(cache_line))
        ctypes.CDLL(None).sysctlbyname(b"hw.cachelinesize", ctypes.byref(cache_line), ctypes.byref(size), None, 0)

    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    uc.mem_map(BASE, (len(rtos) + 0xFFF) & ~0xFFF)
    uc.mem_write(BASE, rtos)
    uc.mem_map(0x5503A000, 0x805000)
    # Native Core-0 clears BSS, including the future heap, before GRSlot starts.
    uc.mem_write(CROP_STATE_ADDR, b"\xCC" * 128)
    uc.emu_start(0x530003A8, 0x530003C8, timeout=3_000_000)
    cleared = bytes(uc.mem_read(CROP_STATE_ADDR, 128))
    require_ok(uc.reg_read(arm.UC_ARM_REG_PC) == 0x530003C8 and cleared == bytes(128),
               "核 0 BSS 清零未完成")

    guard = b"\xA5" * HEAP_GUARD_SIZE
    uc.mem_write(HEAP_GUARD_ADDR, guard)
    accesses = [0, 0]
    examples = []

    def watch_heap(machine, access, address, size, value, context):
        index = 0 if access == UC_MEM_READ else 1
        accesses[index] += 1
        if len(examples) < 6:
            pc = machine.reg_read(arm.UC_ARM_REG_PC)
            examples.append(f"{'读写'[index]} {address:#x}/{size}B PC={pc:#x}")

    uc.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, watch_heap,
                begin=HEAP_GUARD_ADDR, end=HEAP_GUARD_ADDR + HEAP_GUARD_SIZE - 1)
    # Control structures, stack and allocator below 0x56400000. Each NV16
    # plane has a separate 4 MiB mapping for its 3,840,000 bytes.
    y_buf, uv_buf = 0x56400000, 0x56800000
    uc.mem_map(0x56000000, 0x400000)
    uc.mem_map(y_buf, 0x400000)
    uc.mem_map(uv_buf, 0x400000)
    stack = 0x5601E000
    stop = 0x5601F000
    engine, link, store_ptr, cache_obj = 0x56000000, 0x56000020, 0x56000040, 0x56000060
    uc.mem_write(engine + 8, struct.pack("<I", link))
    uc.mem_write(link, struct.pack("<I", store_ptr))

    stored = {}
    heap_cursor = [0x56040000]
    observed = []

    def stub_service(m, addr, _sz, _ctx):
        if addr == DOMAIN_STORE_GET:
            m.reg_write(arm.UC_ARM_REG_R0, engine)
        elif addr == DOMAIN_SIZE:
            key = bytes(m.mem_read(m.reg_read(arm.UC_ARM_REG_R1), 16)).split(b"\x00")[0]
            m.reg_write(arm.UC_ARM_REG_R0, len(stored.get(key, b"")))
        elif addr == DOMAIN_READ:
            key = bytes(m.mem_read(m.reg_read(arm.UC_ARM_REG_R1), 16)).split(b"\x00")[0]
            sz = m.reg_read(arm.UC_ARM_REG_R2)
            rec = stored.get(key, b"")
            if len(rec) == sz:
                m.mem_write(m.reg_read(arm.UC_ARM_REG_R3), rec)
                m.reg_write(arm.UC_ARM_REG_R0, 1)
            else:
                m.reg_write(arm.UC_ARM_REG_R0, 0)
        elif addr == DOMAIN_WRITE:
            key = bytes(m.mem_read(m.reg_read(arm.UC_ARM_REG_R1), 16)).split(b"\x00")[0]
            sz = m.reg_read(arm.UC_ARM_REG_R2)
            stored[key] = bytes(m.mem_read(m.reg_read(arm.UC_ARM_REG_R3), sz))
            m.reg_write(arm.UC_ARM_REG_R0, 1)
        elif addr == HEAP_ALLOC:
            sz = (m.reg_read(arm.UC_ARM_REG_R0) + 63) & ~63
            ptr = heap_cursor[0]
            heap_cursor[0] += max(64, sz)
            require_ok(heap_cursor[0] <= y_buf, "测试工作区耗尽")
            m.reg_write(arm.UC_ARM_REG_R0, ptr)
        elif addr == HEAP_FREE:
            m.reg_write(arm.UC_ARM_REG_R0, 0)
        elif addr == CACHE_GET:
            m.reg_write(arm.UC_ARM_REG_R0, cache_obj)
        elif addr in (CACHE_CLEAN, CACHE_INV, WIN_INVALIDATE):
            m.reg_write(arm.UC_ARM_REG_R0, 0)
        elif addr == 0x535047D8:
            # Native JPEG encode continuation stub: inspect descriptor & optionally mutate desc+28
            cfg = struct.unpack("<I", m.mem_read(m.reg_read(arm.UC_ARM_REG_R1) + 8, 4))[0]
            d_ptr = struct.unpack("<I", m.mem_read(cfg + 0x3C, 4))[0]
            y_p, uv_p, w, h = struct.unpack("<II4xHH", m.mem_read(d_ptr + 4, 16))
            observed.append((y_p, uv_p, w, h))
            m.mem_write(d_ptr + 28, struct.pack("<I", 0xAABBCCDD))
            m.reg_write(arm.UC_ARM_REG_R0, 0)
        elif addr == 0x5346AFF0:
            m.reg_write(arm.UC_ARM_REG_R0, 0)
        elif addr in (0x5323F278, 0x540C5A58):  # commit / active menu
            m.reg_write(arm.UC_ARM_REG_R0, 1)
        m.reg_write(arm.UC_ARM_REG_PC, m.reg_read(arm.UC_ARM_REG_LR))

    for a in (DOMAIN_STORE_GET, DOMAIN_SIZE, DOMAIN_READ, DOMAIN_WRITE,
              HEAP_ALLOC, HEAP_FREE, CACHE_CLEAN, CACHE_GET, CACHE_INV, WIN_INVALIDATE,
              0x535047D8, 0x5346AFF0, 0x5323F278, 0x540C5A58):
        uc.hook_add(UC_HOOK_CODE, stub_service, begin=a, end=a)

    def call_addr(fn_addr, r0=0, r1=0, r2=0, r3=0):
        uc.reg_write(arm.UC_ARM_REG_SP, stack)
        uc.reg_write(arm.UC_ARM_REG_LR, stop)
        uc.reg_write(arm.UC_ARM_REG_R0, r0)
        uc.reg_write(arm.UC_ARM_REG_R1, r1)
        uc.reg_write(arm.UC_ARM_REG_R2, r2)
        uc.reg_write(arm.UC_ARM_REG_R3, r3)
        # Real full-frame HDF executes far more than two million instructions.
        uc.emu_start(fn_addr, stop, timeout=15_000_000 if fn_addr == 0x535047D4 else 1_000_000)
        require_ok(uc.reg_read(arm.UC_ARM_REG_PC) == stop, f"{fn_addr:#x} 未返回")
        return uc.reg_read(arm.UC_ARM_REG_R0)

    def check(name, test):
        try:
            record(name, True, test())
        except Exception as exc:
            record(name, False, f"{type(exc).__name__}: {exc}")

    def boot():
        regs = [getattr(arm, f"UC_ARM_REG_R{i}") for i in range(13)]
        inputs = [0x12340000 + i for i in range(13)]
        uc.reg_write(arm.UC_ARM_REG_CPSR, 0x60000013)
        uc.reg_write(arm.UC_ARM_REG_SP, stack)
        for reg, value in zip(regs, inputs):
            uc.reg_write(reg, value)
        uc.emu_start(BOOT_ENTRY, BOOT_RESUME, timeout=1_000_000)
        require_ok(uc.reg_read(arm.UC_ARM_REG_PC) == BOOT_RESUME, "开机返回地址异常")
        require_ok([uc.reg_read(r) for r in regs] == inputs and uc.reg_read(arm.UC_ARM_REG_SP) == stack,
                   "开机破坏寄存器或栈")
        require_ok(uc.mem_read(0x55804384, 4) == struct.pack("<I", 1), "Assignment 未就绪")
        return "核 0 BSS 清零、开机返回地址、R0–R12、SP 与 Assignment 就绪检查通过"

    def presets():
        count = call_addr(ENTRY_P4_COUNT)
        require_ok(1 <= min_presets <= count <= 101, f"预设 {count} 款，要求 {min_presets}–101 款")
        return f"{count} 款，允许 {min_presets}–101 款"

    def slots():
        ids = [call_addr(ENTRY_P4_ASSIGNMENT, i) for i in range(6)]
        for i, uid in enumerate(ids):
            ptr = call_addr(ENTRY_P4_LOOKUP, uid)
            require_ok(uid and BASE <= ptr <= BASE + len(rtos) - 4 and
                       struct.unpack_from("<I", rtos, ptr - BASE)[0] == uid,
                       f"槽 {i + 1} UID={uid} 查表失败，返回 {ptr:#x}")
            require_ok(call_addr(ENTRY_P4_ICON, 677 + i) and call_addr(ENTRY_P4_TEXT, 925 + i),
                       f"槽 {i + 1} 图标或文本缺失")
        for rid in range(931, 936):
            require_ok(call_addr(ENTRY_P4_TEXT, rid), f"画幅文本 {rid} 缺失")
        require_ok(not call_addr(ENTRY_P4_TEXT, 936), "文本 936 应为空")
        return f"六槽 UID={ids} 均经 p4_lookup 回读，图标及文本正常"

    cfm, hfm = b"GRS4A_CFM", b"GRS4A_HFM"

    def set_crop(mode):
        prior = stored.get(hfm)
        call_addr(adj_funcs["set"], 0, mode)
        require_ok(call_addr(adj_funcs["is_current"], 0, mode) == 1, f"画幅 {mode} 设置失败")
        require_ok(stored.get(hfm) == prior, "画幅设置改写 HFM")

    def set_hdf(mode, via_view=None):
        # Use the actual HDF_MENU (13) or BMM_MENU (15) OK handler, with an active native panel stub.
        ui = call_addr(0x540F4E0C)
        require_ok(ui, "grs_ui_context 失败")
        if via_view is not None:
            view_id, focus_idx = via_view
        elif mode >= 7:
            view_id, focus_idx = 15, mode - 6
        else:
            view_id, focus_idx = 13, mode
        uc.mem_write(ui + 27504, struct.pack("<III", 0x354C4942, view_id, focus_idx))
        prior = stored.get(cfm)
        require_ok(call_addr(ENTRY_GRS_MENU_KEY, 14) == 22, f"菜单 view={view_id} 确认键未处理")
        require_ok(stored.get(cfm) == prior, "高光模式设置改写 CFM")
        if via_view is None:
            header = struct.pack("<4sII", b"HFM1", mode, 0)
            require_ok(stored.get(hfm) == header + struct.pack("<I", zlib.crc32(header)),
                       f"模式 {mode} 独立存档或 CRC 异常")

    def crop_reload():
        require_ok(call_addr(adj_funcs["count"]) == 5, "ADJ 画幅数量异常")
        for mode in (1, 2, 3, 4, 0):
            set_crop(mode)
            uc.mem_write(CROP_STATE_ADDR, cleared)
            require_ok(call_addr(adj_funcs["is_current"], 0, mode) == 1 and cfm in stored,
                       f"画幅 {mode} 重载失败")
        return "ADJ 五档设置与 CFM 清零重载通过"

    req_addr, cfg_addr, desc_addr = 0x56020000, 0x56020100, 0x56020200
    uc.mem_write(req_addr + 8, struct.pack("<I", cfg_addr))
    dims = [(2400, 1600), (1680, 1120), (2136, 1600), (2400, 888), (1600, 1600)]
    # Neutral frame with an 80x80 highlight. Probe the halo 8 px beyond its edge.
    row = bytes([80]) * 2400
    bright = row[:1160] + bytes([245]) * 80 + row[1240:]
    y_input = row * 760 + bright * 80 + row * 760
    uv_input = bytes([128]) * len(y_input)
    probe = 800 * 2400 + 1248

    def encode(token, crop, y=y_buf):
        uc.mem_write(y_buf, y_input)
        uc.mem_write(uv_buf, uv_input)
        uc.mem_write(cfg_addr, bytes(0x90))
        uc.mem_write(cfg_addr + 0x34, struct.pack("<I", token))
        uc.mem_write(cfg_addr + 0x3C, struct.pack("<I", desc_addr))
        desc = struct.pack("<B3xII4xHHHHHH4x", 1, y, uv_buf, 2400, 1600, 2400, 1600, 0, 0)
        uc.mem_write(desc_addr, desc)
        observed.clear()
        call_addr(0x535047D4, 0, req_addr)
        w, h = dims[crop]
        offset = ((1600 - h) // 2 & ~1) * 2400 + ((2400 - w) // 2 & ~3)
        require_ok(observed == [(y + offset, uv_buf + offset, w, h)], f"编码入口裁切异常 {observed}")
        require_ok(uc.mem_read(desc_addr, 32) == desc[:28] + struct.pack("<I", 0xAABBCCDD),
                   "描述符未还原或并发字段 +28 被覆盖")

    def unchanged():
        require_ok(uc.mem_read(y_buf, len(y_input)) == y_input and
                   uc.mem_read(uv_buf, len(uv_input)) == uv_input, "Y 或 UV 平面被改写")

    def unregistered():
        set_crop(3)
        encode(0xDEAD0001, 0)
        unchanged()
        return "未注册 token 无裁切，Y/UV 两平面不变"

    def out_of_bounds():
        set_crop(3)
        call_addr(0x5346AFEC, 0, 0xCAFE0001)
        encode(0xCAFE0001, 0, 0xBFFF0000)
        unchanged()
        return "越界 Y 指针 0xBFFF0000 未触发裁切或像素改写"

    def matrix():
        errors = []
        passed = 0
        mode_count = 10 if has_black_mist else 7
        total = 5 * mode_count
        if has_black_mist:
            set_hdf(7)
            set_hdf(0, via_view=(13, 0))
            h7 = struct.pack("<4sII", b"HFM1", 7, 0)
            require_ok(stored.get(hfm) == h7 + struct.pack("<I", zlib.crc32(h7)), "HDF 菜单点关误关了黑柔")
            set_hdf(2)
            set_hdf(0, via_view=(15, 0))
            h2 = struct.pack("<4sII", b"HFM1", 2, 0)
            require_ok(stored.get(hfm) == h2 + struct.pack("<I", zlib.crc32(h2)), "黑柔菜单点关误关了 HDF")
            set_hdf(0)
        for crop in range(5):
            samples = {}
            for mode in range(mode_count):
                try:
                    set_crop(crop)
                    if mode == 0 and has_black_mist and crop > 0:
                        set_hdf(0, via_view=(15, 0))
                        h0 = struct.pack("<4sII", b"HFM1", 0, 0)
                        require_ok(stored.get(hfm) == h0 + struct.pack("<I", zlib.crc32(h0)), "黑柔菜单关闭失败")
                    else:
                        set_hdf(mode)
                    uc.mem_write(CROP_STATE_ADDR, cleared)
                    token = 0xCAFE1000 + crop * mode_count + mode
                    call_addr(0x5346AFEC, 0, token)
                    for offset, expected in ((0, crop), (64, mode)):
                        state = struct.unpack("<4I", uc.mem_read(CROP_STATE_ADDR + offset, 16))
                        require_ok(state == (1, 0, expected, expected), f"存档重载异常 +{offset}: {state}")
                    encode(token, crop)
                    y = uc.mem_read(y_buf + probe, 1)[0]
                    cb, cr = uc.mem_read(uv_buf + probe, 2)
                    if mode == 0:
                        unchanged()
                    elif mode <= 3:
                        require_ok(y > 80 and cb == cr == 128, f"白光异常 {(y, cb, cr)}")
                    elif mode <= 6:
                        require_ok(y > 80 and cb < 128 < cr, f"红光异常 {(y, cb, cr)}")
                    else:
                        require_ok(y > 80 and uc.mem_read(uv_buf, len(uv_input)) == uv_input,
                                   f"黑柔异常 {(y, cb, cr)}")
                    samples[mode] = (y, cb, cr)
                    passed += 1
                except Exception as exc:
                    errors.append(f"画幅 {crop} 模式 {mode}: {exc}")
            if len(samples) == mode_count:
                if not (samples[1][0] < samples[2][0] < samples[3][0] and
                        samples[4][2] < samples[5][2] < samples[6][2]):
                    errors.append(f"画幅 {crop} HDF 强度未逐级递增: {samples}")
                if has_black_mist and not (samples[7][0] < samples[8][0] < samples[9][0]):
                    errors.append(f"画幅 {crop} 黑柔强度未逐级递增: {samples}")
        require_ok(not errors, f"{passed}/{total} 组完成单档检查，{len(errors)} 项异常: " + " | ".join(errors))
        extra = "，黑柔三档递增且零色度改写、与 HDF 互斥防误关" if has_black_mist else ""
        return (f"{passed}/{total} 组通过，CFM/HFM 独立存档与清零重载、编码裁切与还原、"
                f"并发 +28 保留，关闭档两平面不变，白光亮度和红光 Cr 逐级递增{extra}")

    def p4_changed_dual_owner():
        entry = 0x540F4D30
        owner1, owner2 = 0x56021000, 0x56022000
        require_ok(call_addr(entry, owner1, 30) == 1, "owner1 首次刷新应返回 1")
        require_ok(call_addr(entry, owner1, 30) == 0, "owner1 同槽重复应返回 0")
        require_ok(call_addr(entry, owner2, 31) == 1, "owner2 首次刷新应返回 1")
        require_ok(call_addr(entry, owner2, 31) == 0, "owner2 同槽重复应返回 0")
        require_ok(call_addr(entry, owner2, 32) == 1, "owner2 切槽应返回 1")
        require_ok(call_addr(entry, owner2, 32) == 0, "owner2 切槽重复应返回 0")
        return "双 owner 刷新缓存与切槽语义正常"

    check("开机入口", boot)
    check("预设数量", presets)
    check("默认六槽与显示别名", slots)
    check("双 owner p4_changed 刷新", p4_changed_dual_owner)
    check("ADJ 画幅", crop_reload)
    check("未注册任务隔离", unregistered)
    check("JPEG 越界保护", out_of_bounds)
    check(f"5 档画幅 × {10 if has_black_mist else 7} 档高光", matrix)

    def rawdev_post():
        rawdev_preview_insn = struct.unpack_from("<I", rtos, 0x534ADA90 - BASE)[0]
        if rawdev_preview_insn == 0xEBFFF19A:
            return None
        import rawdev_verification
        res = rawdev_verification.verify_rawdev_post(rtos)
        require_ok(res.get("status") == "PASS_RAWDEV_POST_ROUND4", f"RAW 后期校验异常: {res}")
        require_ok(res["heap_guard_reads"] == 0 and res["heap_guard_writes"] == 0,
                   f"RAW 后期触碰主堆: {res}")
        return (f"2,2 预览格式 {res['preview_matrix_count']}/50 组 + UV 尾哨兵 + "
                f"40px 字框红线 + 左侧安全框 + recipe+0x9B8 保存绑定全通过")

    if struct.unpack_from("<I", rtos, 0x534ADA90 - BASE)[0] != 0xEBFFF19A:
        check("RAW 机内后期（预览 + 40px 字高 + 保存）", rawdev_post)

    def playback_exif():
        if struct.unpack_from("<I", rtos, 0x53179EB8 - BASE)[0] == 0xEB085C0E:
            return None
        import playback_exif_verification
        res = playback_exif_verification.verify_playback_exif(rtos)
        require_ok(res.get("status") == "PASS_PLAYBACK_EXIF_REGRESSION", f"回放/EXIF 校验异常: {res}")
        require_ok(res["heap_guard_reads"] == 0 and res["heap_guard_writes"] == 0,
                   f"回放/EXIF 触碰主堆: {res}")
        return f"回放 DISP 第一页（JPG/RAW+JPG/T4 放行 + RAW/默认隐藏 + 胶片名 EXIF 回读 + writeInfo 布局）{res['cases_passed']} 项全通过"

    if struct.unpack_from("<I", rtos, 0x53179EB8 - BASE)[0] != 0xEB085C0E:
        check("回放 DISP 第一页与 EXIF 0x010E 回归", playback_exif)

    intact = uc.mem_read(HEAP_GUARD_ADDR, HEAP_GUARD_SIZE) == guard
    record("本次 ARM 路径主堆监控（含双 owner 的 p4_changed）", not any(accesses) and intact,
           f"读取 {accesses[0]} 次，写入 {accesses[1]} 次，0xA5 {'完整' if intact else '已变化'}"
           + ("，" + "，".join(examples) if examples else ""))


def ensure_unicorn():
    """CLI only. Never replace a process importing the Studio verification API."""
    try:
        from unicorn import Uc, arm_const
        return
    except (ImportError, OSError):
        pass
    if not os.environ.get("_GRSLOT_PREFLIGHT_REEXEC"):
        candidates = []
        if os.environ.get("GRSLOT_PYTHON"):
            candidates.append(Path(os.environ["GRSLOT_PYTHON"]).expanduser())
        candidates.append(ROOT / ".venv/bin/python")
        for path in candidates:
            if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
                continue
            try:
                probe = subprocess.run([str(path), "-B", "-c", "from unicorn import Uc, arm_const"],
                                       capture_output=True, timeout=5)
                if probe.returncode:
                    continue
                flags = ["-B"] + ["-O"] * sys.flags.optimize
                os.environ["_GRSLOT_PREFLIGHT_REEXEC"] = "1"
                print(f"切换到已安装 Unicorn 的 Python: {path}", file=sys.stderr)
                os.execv(str(path), [str(path), *flags, str(Path(__file__).resolve()), *sys.argv[1:]])
            except (OSError, subprocess.TimeoutExpired):
                continue
    raise SystemExit("找不到能运行 Unicorn 的 Python，安检未执行。请将 GRSLOT_PYTHON 设为已安装 Unicorn 的 Python 绝对路径。")


def main():
    parser = argparse.ArgumentParser(description="GRSlot One-Click Preflight Safety Gate")
    parser.add_argument("firmware", type=Path, help="Path to generated fwdc239b.bin")
    parser.add_argument("--stock", type=Path, default=None, help="Optional official GR III 2.10 fwdc239b.bin")
    parser.add_argument("--json", action="store_true", help="Print JSON summary only")
    parser.add_argument("--min-presets", type=int, default=1, help="最低预设数，默认 1，最多 101")
    args = parser.parse_args()
    if not 1 <= args.min_presets <= 101:
        parser.error("--min-presets 应在 1–101 之间")
    if args.stock is None or args.stock.is_file():
        ensure_unicorn()
    result = run_preflight(args.firmware.resolve(), args.stock.resolve() if args.stock else None, args.min_presets)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        badge = "✅ PASS" if result["status"] == "PASS_GRSLOT_PREFLIGHT_GATE" else "❌ FAIL"
        print(f"=== GRSlot 一键安检报告 [{badge}] ({result['elapsed_sec']}s) ===")
        print(f"文件: {result['firmware_path']}")
        print(f"SHA-256: {result['firmware_sha256']}")
        for c in result["checks"]:
            icon = {True: "✅", False: "❌", None: "⏭"}[c["ok"]]
            print(f"  {icon} {c['name']}: {c['detail']}")
        if result["blockers"]:
            print("阻断项:")
            for b in result["blockers"]:
                print(f"  - {b}")
    sys.exit(0 if result["status"] == "PASS_GRSLOT_PREFLIGHT_GATE" else 1)


if __name__ == "__main__":
    main()
