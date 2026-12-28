# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Check FilmInfo's real boot hook, assignment lookup and display aliases."""

import ctypes
import struct
import sys
import zlib

from native_profile import require, sha256
from native_registry import ROM_BASE, NATIVE_AUX, NATIVE_M2
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM, Uc, UcError
from unicorn import arm_const as arm


BOOT_ENTRY = 0x5324B42C
BOOT_RESUME = 0x540C125C
DOMAIN_STORE_GET = 0x53828014
DOMAIN_SIZE = 0x53825834
DOMAIN_READ = 0x53825648
DOMAIN_WRITE = 0x53825FA8
BOOT_BSS_START_ADDR = 0x5300045C
CROP_STATE_ADDR = 0x5503A080
HEAP_GUARD_ADDR = 0x558043C0
HEAP_GUARD_SIZE = 0x80


def verify_native_entry_points(image, build):
    if sys.platform == "darwin":
        cache_line = ctypes.c_long()
        size = ctypes.c_size_t(ctypes.sizeof(cache_line))
        query = ctypes.CDLL(None).sysctlbyname
        require(query(b"hw.cachelinesize", ctypes.byref(cache_line), ctypes.byref(size), None, 0) == 0,
                "Unicorn needs permission to read the macOS CPU cache line size")
    stack, stop = 0x5600E000, 0x5600F000
    engine, link, store = 0x56000000, 0x56000020, 0x56000040
    machine = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    machine.mem_map(ROM_BASE, (len(image) + 4095) & ~4095)
    machine.mem_write(ROM_BASE, image)
    machine.mem_map(0x5503A000, 0x1000)
    machine.mem_map(0x55804000, 0x1000)
    machine.mem_map(0x56000000, 0x10000)
    machine.mem_write(engine + 8, struct.pack("<I", link))
    machine.mem_write(link, struct.pack("<I", store))
    registers = tuple(getattr(arm, f"UC_ARM_REG_R{index}") for index in range(13))
    calls = []
    expected = build["native_slots"]
    journal_ids = list(reversed(expected))
    header = struct.pack("<IHHI6HI", 0x31415347, 1, 32, 4, *journal_ids, 0)
    journal = header + struct.pack("<I", zlib.crc32(header))
    stored = {}

    def service(uc, address, _size, _context):
        calls.append(address)
        if address == DOMAIN_STORE_GET:
            result = engine
        else:
            require(uc.reg_read(arm.UC_ARM_REG_R0) == store, "FilmInfo journal used the wrong DomainData owner")
            key = bytes(uc.mem_read(uc.reg_read(arm.UC_ARM_REG_R1), 16)).split(b"\x00")[0]
            record = stored.get(key, b"")
            if address == DOMAIN_SIZE:
                result = len(record)
            elif address == DOMAIN_WRITE:
                size = uc.reg_read(arm.UC_ARM_REG_R2)
                buf = bytes(uc.mem_read(uc.reg_read(arm.UC_ARM_REG_R3), size))
                stored[key] = buf
                result = 1
            else:
                size = uc.reg_read(arm.UC_ARM_REG_R2)
                if len(record) != size:
                    result = 0
                else:
                    uc.mem_write(uc.reg_read(arm.UC_ARM_REG_R3), record)
                    result = 1
        uc.reg_write(arm.UC_ARM_REG_R0, result)
        uc.reg_write(arm.UC_ARM_REG_PC, uc.reg_read(arm.UC_ARM_REG_LR))

    for address in (DOMAIN_STORE_GET, DOMAIN_SIZE, DOMAIN_READ, DOMAIN_WRITE):
        machine.hook_add(UC_HOOK_CODE, service, begin=address, end=address)

    def call(name, value=0):
        machine.reg_write(arm.UC_ARM_REG_SP, stack)
        machine.reg_write(arm.UC_ARM_REG_LR, stop)
        machine.reg_write(arm.UC_ARM_REG_R0, value)
        machine.emu_start(build["symbols"][name], stop, count=200000)
        require(machine.reg_read(arm.UC_ARM_REG_PC) == stop, f"FilmInfo {name} did not return")
        return machine.reg_read(arm.UC_ARM_REG_R0)

    try:
        for expected_ids in (expected, journal_ids):
            if expected_ids is journal_ids:
                stored[b"GRS4A_ASG0"] = journal
            machine.mem_write(0x55804384, bytes(0xBC))
            calls.clear()
            flags = 0x60000013
            machine.reg_write(arm.UC_ARM_REG_CPSR, flags)
            machine.reg_write(arm.UC_ARM_REG_SP, stack)
            inputs = [0x12340000 + index for index in range(13)]
            for register, value in zip(registers, inputs):
                machine.reg_write(register, value)
            machine.emu_start(BOOT_ENTRY, BOOT_RESUME, count=200000)
            require(machine.reg_read(arm.UC_ARM_REG_PC) == BOOT_RESUME
                    and machine.reg_read(arm.UC_ARM_REG_CPSR) & 0xF8000000 == flags & 0xF8000000
                    and [machine.reg_read(reg) for reg in registers] == inputs
                    and machine.reg_read(arm.UC_ARM_REG_SP) == stack,
                    "FilmInfo boot did not resume with its native ABI")
            require(calls == ([DOMAIN_STORE_GET, DOMAIN_SIZE, DOMAIN_READ, DOMAIN_SIZE] if stored
                              else [DOMAIN_STORE_GET, DOMAIN_SIZE, DOMAIN_SIZE]),
                    "FilmInfo boot journal access differed from the reference")
            require([call("p4_assignment", slot) for slot in range(6)] == expected_ids,
                    "FilmInfo boot assignments differ")
        selected = build["native_selected"]
        require(call("p4_count") == len(selected), "FilmInfo registered count differs")
        require([uid for uid in range(1, build["native_uid_limit"] + 1) if call("p4_lookup", uid)] == selected,
                "FilmInfo ARM lookup contains an unselected or missing preset")
        from filminfo_runtime import GAMMA_TABLES, CURVES
        curve_base = build["custom_data"].get("curve-pointers", {}).get("address", CURVES)
        for uid, (basis, m1, digest) in build["factory_graphs"].items():
            pointer = call("p4_lookup", int(uid))
            require(pointer and struct.unpack("<5I", machine.mem_read(pointer + 16, 20))
                    == (basis, NATIVE_AUX, m1, 0, NATIVE_M2)
                    and machine.mem_read(basis + 4, 4) == struct.pack("<I", m1)
                    and sha256(machine.mem_read(m1, 18)) == digest
                    and all(machine.mem_read(addr, 4) == struct.pack("<I", curve_base) for addr in GAMMA_TABLES)
                    and machine.mem_read(curve_base + 16 * (int(uid) - 1), 16) == bytes(16),
                    f"Invalid linked factory curve for native film {uid}")
        for slot in range(6):
            require(call("p4_icon", 677 + slot) and call("p4_text", 925 + slot),
                    f"FilmInfo slot {slot + 1} lost its native display aliases")
        if build.get("aspect_hdf_enabled"):
            heap_guard_pattern = bytes([0xA5] * HEAP_GUARD_SIZE)
            machine.mem_write(HEAP_GUARD_ADDR, heap_guard_pattern)
            bss_start, = struct.unpack_from("<I", image, BOOT_BSS_START_ADDR - ROM_BASE)
            require(bss_start == CROP_STATE_ADDR,
                    f"Unexpected Core-0 boot BSS start: {bss_start:#x}")
            require(call("grs_crop_adj_count", 0) == 5, "Aspect Frame ADJ count must be 5")
            for rid in range(931, 936):
                require(call("p4_text", rid) != 0, f"Missing Aspect Frame text descriptor {rid}")
            require(call("p4_text", 936) == 0, "Unexpected Aspect Frame text descriptor 936")
            machine.mem_write(0x5503A080, bytes(0x80))
            require(call("grs_crop_set", 1) == 1 and call("grs_crop_mode") == 1,
                    "Aspect Frame mode 40mm persistence failed")
            require(call("grs_hdf_set", 5) == 1 and call("grs_hdf_mode") == 5,
                    "Red 800T Med persistence failed")
            require(b"GRS4A_CFM" in stored and b"GRS4A_HFM" in stored,
                    "Aspect Frame and HDF must persist to independent DomainData keys")
            machine.mem_write(0x5503A080, bytes(0x80))
            require(call("grs_crop_load") == 1 and call("grs_crop_mode") == 1,
                    "Aspect Frame failed to reload after reboot")
            require(call("grs_hdf_load") == 1 and call("grs_hdf_mode") == 5,
                    "HDF failed to reload after reboot")
            require(bytes(machine.mem_read(HEAP_GUARD_ADDR, HEAP_GUARD_SIZE)) == heap_guard_pattern,
                    "GRSlot runtime state touched stock 24MB main heap guard region")
        # Real-camera UI regression guard: verify Film Info note pages render with >=40px font box,
        # full-width lines (>=500px), valid pagination (1/N..N/N), and within 480px screen bounds.
        note_entries = [
            (int(k.split("-", 1)[1]), v["address"])
            for k, v in build.get("custom_data", {}).items()
            if k.startswith("note-") and k.split("-", 1)[1].isdigit()
        ]
        if note_entries and "grs_draw" in build.get("symbols", {}):
            # Pick a multi-page note if present, otherwise first note entry.
            note_entries.sort(key=lambda item: -struct.unpack_from("<I", image, item[1] - ROM_BASE)[0])
            pub_uid, note_addr = note_entries[0]
            test_uid = build.get("note_native_uids", {}).get(pub_uid, pub_uid)
            page_count = struct.unpack_from("<I", image, note_addr - ROM_BASE)[0]
            if page_count >= 1:
                ui_state = 0x56001000
                canvas = 0x56008000
                drawn = []

                def ui_stub(uc, address, _size, _ctx):
                    if address == 0x540C5A58:  # active()
                        uc.reg_write(arm.UC_ARM_REG_R0, 1)
                    elif address == 0x5320804C:  # font mgr
                        uc.reg_write(arm.UC_ARM_REG_R0, 0x56000200)
                    elif address == 0x53208224:  # font get
                        uc.reg_write(arm.UC_ARM_REG_R0, 0x56000210)
                    elif address == 0x5320AD88:  # get_ap
                        uc.reg_write(arm.UC_ARM_REG_R0, 0x56000300)
                    elif address == 0x5320B31C:  # get_user_data
                        uc.mem_write(0x56000320, struct.pack("<II", 1, 1))
                        uc.reg_write(arm.UC_ARM_REG_R0, 0x56000320)
                    elif address == 0x532465DC:  # read_setting (zh-CN = 19)
                        uc.reg_write(arm.UC_ARM_REG_R0, 19)
                    elif address == 0x533963F8:  # map_language
                        uc.reg_write(arm.UC_ARM_REG_R0, uc.reg_read(arm.UC_ARM_REG_R0))
                    elif address == 0x53208D7C:  # text_width(extent_out, font, cmd)
                        out_ptr = uc.reg_read(arm.UC_ARM_REG_R0)
                        cmd_ptr = uc.reg_read(arm.UC_ARM_REG_R2)
                        wstr_ptr = struct.unpack_from("<I", uc.mem_read(cmd_ptr + 48, 4))[0]
                        raw = bytes(uc.mem_read(wstr_ptr, 128))
                        px_w = 0
                        for off in range(0, 128, 2):
                            ch = struct.unpack_from("<H", raw, off)[0]
                            if ch == 0:
                                break
                            px_w += 24 if ch > 0x7F else 14
                        uc.mem_write(out_ptr, struct.pack("<II", px_w, 34))
                        uc.reg_write(arm.UC_ARM_REG_R0, 0)
                    elif address == 0x532090C4:  # font draw
                        cmd_ptr = uc.reg_read(arm.UC_ARM_REG_R1)
                        cmd = struct.unpack("<9I", uc.mem_read(cmd_ptr, 36))
                        require(cmd[4] >= 40 and cmd[8] >= 40,
                                f"Film Info text box height < 40px breaks camera font engine: {cmd}")
                        wstr_ptr = struct.unpack_from("<I", uc.mem_read(cmd_ptr + 48, 4))[0]
                        raw = bytes(uc.mem_read(wstr_ptr, 128))
                        chars = []
                        for off in range(0, 128, 2):
                            ch = struct.unpack_from("<H", raw, off)[0]
                            if ch == 0:
                                break
                            chars.append(chr(ch))
                        drawn.append((cmd[1], cmd[2], cmd[3], cmd[4], "".join(chars)))
                        uc.reg_write(arm.UC_ARM_REG_R0, 0)
                    else:
                        uc.reg_write(arm.UC_ARM_REG_R0, 0)
                    uc.reg_write(arm.UC_ARM_REG_PC, uc.reg_read(arm.UC_ARM_REG_LR))

                ui_hooks = []
                for addr in (0x540C5A58, 0x540C6C90, 0x5320A020, 0x5320804C, 0x53208224,
                             0x53208D7C, 0x532090C4, 0x5320AD88, 0x5320B31C, 0x532465DC, 0x533963F8):
                    ui_hooks.append(machine.hook_add(UC_HOOK_CODE, ui_stub, begin=addr, end=addr))
                try:
                    machine.mem_write(ui_state, bytes(27504 + 64))
                    # struct canvas: screen, surface, layer, state, x=0, y=64, width=640, height=344
                    machine.mem_write(canvas, struct.pack("<8I", 0x56000400, 0x56000410, 0x56000420,
                                                          ui_state, 0, 64, 640, 344))
                    for pg in range(page_count):
                        # struct p5nav at ui_state + 27504: magic=0x354C4942, view=7(INFO), ..., pending=test_uid, ..., info_page=pg
                        nav_bytes = struct.pack("<14I", 0x354C4942, 7, 0, 0, 0, test_uid, 0, 0, 0, pg, 0, 0, 0, 0)
                        machine.mem_write(ui_state + 27504, nav_bytes)
                        drawn.clear()
                        call("grs_draw", canvas)
                        require(len(drawn) >= 2, f"Film Info page {pg + 1}/{page_count} rendered empty")
                        require(all(y + h <= 480 for _, y, _, h, _ in drawn),
                                f"Film Info text clipped past 480px screen bottom: {drawn}")
                        if page_count > 1:
                            expected_label = f"{pg + 1}/{page_count}"
                            require(any(text == expected_label for _, _, _, _, text in drawn),
                                    f"Missing Film Info page label {expected_label}: {drawn}")
                        body_widths = [w for _, y, w, _, text in drawn if y >= 150 and text]
                        require(body_widths and all(w >= 500 for w in body_widths),
                                f"Film Info note body not full-width (>=500px): {drawn}")
                finally:
                    for hk in ui_hooks:
                        machine.hook_del(hk)
    except UcError as error:
        raise ValueError(f"FilmInfo ARM verification failed: {error}") from error
