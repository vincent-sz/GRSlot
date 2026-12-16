#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""GRSlot GR III 2.10 One-Click Preflight Safety Gate (local, 0-token anti-brick audit).

Runs automatically inside studio-lite/build_firmware.py for GR III 2.10 builds and can
also be invoked standalone on any finished GR III 2.10 fwdc239b.bin:
  python3 -B studio-lite/preflight_gate.py /path/to/fwdc239b.bin [--stock /path/to/official.bin]
"""

import argparse
import ctypes
import json
from pathlib import Path
import struct
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / "scripts", ROOT / "studio-lite"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from container_codec import blocks, verify_package
from native_profile import require, sha256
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
ENTRY_P4_COUNT = 0x540F4A80
ENTRY_P4_TEXT = 0x540F539C
ENTRY_P4_ICON = 0x540F53F4
ENTRY_GRS_MENU_KEY = 0x540F5128

HOOK_SPECS = {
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
    """Run static RAM/heap/boot/hook/trampoline scan + hostile Unicorn VM replay on a GR III 2.10 RTOS."""
    t0 = time.monotonic()
    checks, blockers = [], []

    def record(name: str, ok: bool, detail: str):
        checks.append({"name": name, "ok": ok, "detail": detail})
        if not ok:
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
    record("主堆与安全间隙零冲突", (not heap_hits and not gap_hits),
           f"模块起点 {hex(mod_start)}，主堆引用=0，安全间隙冲突=0"
           if (not heap_hits and not gap_hits) else f"heap_hits={len(heap_hits)}, gap_hits={len(gap_hits)}")

    icon_bad = []
    for idx in (672, 673):
        ptr = struct.unpack_from("<I", rtos, (0x540C1DF0 - BASE) + idx * 4)[0]
        if not (BASE <= ptr < BASE + len(rtos)):
            icon_bad.append(f"icon {idx} ptr={hex(ptr)}")
        else:
            w, h = struct.unpack_from("<HH", rtos, ptr - BASE)
            if (w, h) != (40, 40):
                icon_bad.append(f"icon {idx} size={w}x{h}")
    grmod_hits = [m.decode() for m in (b"GRMod", b"grmod", b"GRMOD") if m in rtos]
    record("图标表与零 GRMod 残留", (not icon_bad and not grmod_hits),
           "图标 672/673 完整 (40x40)，零 GRMod 残留"
           if (not icon_bad and not grmod_hits) else f"icon_bad={icon_bad}, grmod={grmod_hits}")

    hook_errors = []
    for haddr, (expect_bl, expect_resume, label) in HOOK_SPECS.items():
        w = struct.unpack_from("<I", rtos, haddr - BASE)[0]
        br = decode_arm_branch(haddr, w)
        if not br or br[0] != expect_bl or not (mod_start <= br[1] < BASE + len(rtos)):
            hook_errors.append(f"{label}@{hex(haddr)} 分支异常 ({hex(w)})")
            continue
        t_addr = br[1]
        scan_len = 220 if label == "jpeg_execute" else 96
        lookback = 16 if label in ("jpeg_execute", "settings_commit") else 0
        movs, jumps = extract_trampoline_targets(rtos, t_addr, scan_len, lookback=lookback)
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
    if sub_rows not in (0xE3A00002, 0xE3A00003, 0xE3A00004) or not sub_bl or not sub_bl[0] or not (mod_start <= sub_bl[1] < BASE + len(rtos)):
        hook_errors.append(f"外层子菜单挂钩异常: rows={hex(sub_rows)}")

    record("8处跳板 + ADJ + 外层菜单结构校验", not hook_errors,
           f"全部 8 处跳板、4 项 ADJ 入口、p4_text 扩展及 {sub_rows & 0xFF} 行外层菜单均指对目标"
           if not hook_errors else "; ".join(hook_errors[:4]))

    if run_vm and not blockers:
        from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM, Uc
        from unicorn import arm_const as arm

        if sys.platform == "darwin":
            cache_line = ctypes.c_long()
            size = ctypes.c_size_t(ctypes.sizeof(cache_line))
            ctypes.CDLL(None).sysctlbyname(b"hw.cachelinesize", ctypes.byref(cache_line), ctypes.byref(size), None, 0)
        try:
            uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
            uc.mem_map(BASE, (len(rtos) + 0xFFF) & ~0xFFF)
            uc.mem_write(BASE, rtos)
            uc.mem_map(0x5503A000, 0x2000)
            uc.mem_map(0x55804000, 0x2000)
            uc.mem_map(0x56000000, 0x200000)

            stack, stop = 0x5601E000, 0x5601F000
            engine, link, store_ptr, cache_obj = 0x56000000, 0x56000020, 0x56000040, 0x56000060
            uc.mem_write(engine + 8, struct.pack("<I", link))
            uc.mem_write(link, struct.pack("<I", store_ptr))

            stored = {}
            heap_cursor = [0x56040000]
            jpeg_state = {"observed": [], "mutate_desc28": False}

            def stub(m, addr, _sz, _ctx):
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
                    m.reg_write(arm.UC_ARM_REG_R0, ptr)
                elif addr in (HEAP_FREE, CACHE_CLEAN, CACHE_INV, WIN_INVALIDATE, 0x5346AFF0):
                    m.reg_write(arm.UC_ARM_REG_R0, 0)
                elif addr == CACHE_GET:
                    m.reg_write(arm.UC_ARM_REG_R0, cache_obj)
                elif addr == 0x5323F278:
                    m.reg_write(arm.UC_ARM_REG_R0, 1)
                elif addr == 0x535047D8:
                    cfg = struct.unpack("<I", m.mem_read(m.reg_read(arm.UC_ARM_REG_R1) + 8, 4))[0]
                    d_ptr = struct.unpack("<I", m.mem_read(cfg + 0x3C, 4))[0]
                    y_p, uv_p, w, h = struct.unpack("<II4xHH", m.mem_read(d_ptr + 4, 16))
                    jpeg_state["observed"].append((y_p, uv_p, w, h))
                    if jpeg_state["mutate_desc28"]:
                        m.mem_write(d_ptr + 28, struct.pack("<I", 0xAABBCCDD))
                    m.reg_write(arm.UC_ARM_REG_R0, 0)
                m.reg_write(arm.UC_ARM_REG_PC, m.reg_read(arm.UC_ARM_REG_LR))

            for a in (DOMAIN_STORE_GET, DOMAIN_SIZE, DOMAIN_READ, DOMAIN_WRITE,
                      HEAP_ALLOC, HEAP_FREE, CACHE_CLEAN, CACHE_GET, CACHE_INV, WIN_INVALIDATE,
                      0x535047D8, 0x5346AFF0, 0x5323F278):
                uc.hook_add(UC_HOOK_CODE, stub, begin=a, end=a)

            def call_addr(fn_addr, r0=0, r1=0, r2=0, r3=0):
                uc.reg_write(arm.UC_ARM_REG_SP, stack)
                uc.reg_write(arm.UC_ARM_REG_LR, stop)
                uc.reg_write(arm.UC_ARM_REG_R0, r0)
                uc.reg_write(arm.UC_ARM_REG_R1, r1)
                uc.reg_write(arm.UC_ARM_REG_R2, r2)
                uc.reg_write(arm.UC_ARM_REG_R3, r3)
                uc.emu_start(fn_addr, stop, count=2_000_000)
                require(uc.reg_read(arm.UC_ARM_REG_PC) == stop, f"Call {hex(fn_addr)} did not return")
                return uc.reg_read(arm.UC_ARM_REG_R0)

            heap_guard = bytes([0xA5] * HEAP_GUARD_SIZE)
            uc.mem_write(HEAP_GUARD_ADDR, heap_guard)
            uc.mem_write(CROP_STATE_ADDR, bytes(0x80))

            req_addr, cfg_addr, desc_addr = 0x56020000, 0x56020100, 0x56020200
            y_buf, uv_buf = 0x56080000, 0x560A0000
            uc.mem_write(req_addr + 8, struct.pack("<I", cfg_addr))

            def setup_desc(token, w, h, y_p, uv_p):
                uc.mem_write(cfg_addr, bytes(0x50))
                uc.mem_write(cfg_addr + 0x34, struct.pack("<I", token))
                uc.mem_write(cfg_addr + 0x3C, struct.pack("<I", desc_addr))
                uc.mem_write(desc_addr, struct.pack("<B3xII4xHHHHHH4x", 1, y_p, uv_p, w, h, w, h, 0, 0))

            # Unregistered token (RAW-dev / playback) untouched
            call_addr(adj_funcs["set"], 0, 3)
            setup_desc(0xDEAD0001, 2400, 1600, y_buf, uv_buf)
            call_addr(0x535047D4, 0, req_addr)
            require(jpeg_state["observed"][-1] == (y_buf, uv_buf, 2400, 1600), "Unregistered RAW-dev/playback cropped")

            # Hostile OOB Y pointer 0xBFFF0000 rejected
            call_addr(0x5346AFEC, 0, 0xCAFE0001)
            setup_desc(0xCAFE0001, 2400, 1600, 0xBFFF0000, uv_buf)
            call_addr(0x535047D4, 0, req_addr)
            require(jpeg_state["observed"][-1] == (0xBFFF0000, uv_buf, 2400, 1600), "OOB Y pointer not rejected")

            # 5-mode crop, concurrent desc+28 preservation, and clean restore
            expected_dims = {0: (2400, 1600), 1: (1680, 1120), 2: (2136, 1600), 3: (2400, 888), 4: (1600, 1600)}
            for m in range(5):
                call_addr(adj_funcs["set"], 0, m)
                tok = 0xCAFE1000 + m
                call_addr(0x5346AFEC, 0, tok)
                setup_desc(tok, 2400, 1600, y_buf, uv_buf)
                jpeg_state["mutate_desc28"] = True
                call_addr(0x535047D4, 0, req_addr)
                jpeg_state["mutate_desc28"] = False
                obs_y, obs_uv, obs_w, obs_h = jpeg_state["observed"][-1]
                require((obs_w, obs_h) == expected_dims[m], f"Mode {m} crop mismatch")
                ry, ruv, rw, rh = struct.unpack("<II4xHH", uc.mem_read(desc_addr + 4, 16))
                r28 = struct.unpack("<I", uc.mem_read(desc_addr + 28, 4))[0]
                require((ry, ruv, rw, rh) == (y_buf, uv_buf, 2400, 1600) and r28 == 0xAABBCCDD,
                        f"Mode {m} restore or desc+28 preservation failed")

            require(bytes(uc.mem_read(HEAP_GUARD_ADDR, HEAP_GUARD_SIZE)) == heap_guard,
                    "VM hostile test mutated stock heap guard")
            record("虚拟机敌对边界 + RAW 隔离 + 5档画幅往返", True,
                   "未注册任务零裁切、0xBFFF0000 越界拦截、并发字段保留、5档裁切还原、主堆保护区 0 改写")
        except Exception as exc:
            record("Unicorn 虚拟机敌对边界实跑", False, str(exc))

    status = "PASS_GRSLOT_PREFLIGHT_GATE" if not blockers else "FAIL_GRSLOT_PREFLIGHT_GATE"
    return {
        "status": status,
        "rtos_sha256": sha256(rtos),
        "elapsed_sec": round(time.monotonic() - t0, 2),
        "checks": checks,
        "blockers": blockers,
    }


def main():
    parser = argparse.ArgumentParser(description="GRSlot GR III 2.10 One-Click Preflight Safety Gate")
    parser.add_argument("firmware", type=Path, help="Path to generated fwdc239b.bin")
    parser.add_argument("--stock", type=Path, default=None, help="Optional official GR III 2.10 fwdc239b.bin")
    parser.add_argument("--json", action="store_true", help="Print JSON summary only")
    args = parser.parse_args()
    raw = args.firmware.resolve().read_bytes()
    decoded, _ = verify_package(raw)
    blks = blocks(decoded)
    _, start, end, _, _ = blks["RTOS"]
    result = verify_rtos_preflight(decoded[start:end])
    result["firmware_path"] = str(args.firmware.resolve())
    result["firmware_sha256"] = sha256(raw)
    if args.stock and args.stock.is_file():
        stock_raw = args.stock.resolve().read_bytes()
        require(sha256(stock_raw) == OFFICIAL_GR3_210_SHA256, "Stock BIN is not official GR III 2.10")
        stock_dec, _ = verify_package(stock_raw)
        stock_blks = blocks(stock_dec)
        require(raw[:128] == stock_raw[:128] and tuple(blks) == tuple(stock_blks), "Container header/blocks mismatch")
        for bname, (bh, bs, be, bt, bi) in stock_blks.items():
            nh, ns, ne, nt, ni = blks[bname]
            require((nt, ni) == (bt, bi), f"Block {bname} type/id changed")
            if bname not in ("RTOS", "ICONBIN"):
                require(stock_dec[bh:be] == decoded[nh:ne], f"Stock block {bname} modified")
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        badge = "✅ PASS" if result["status"] == "PASS_GRSLOT_PREFLIGHT_GATE" else "❌ FAIL"
        print(f"=== GRSlot 一键安检报告 [{badge}] ({result['elapsed_sec']}s) ===")
        print(f"文件: {result['firmware_path']}")
        print(f"SHA-256: {result['firmware_sha256']}")
        for c in result["checks"]:
            print(f"  {'✅' if c['ok'] else '❌'} {c['name']}: {c['detail']}")
        if result["blockers"]:
            print("阻断项:")
            for b in result["blockers"]:
                print(f"  - {b}")
    sys.exit(0 if result["status"] == "PASS_GRSLOT_PREFLIGHT_GATE" else 1)


if __name__ == "__main__":
    main()
