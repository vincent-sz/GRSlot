# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""GRSlot GR III 2.10 Aspect Frame Overlay + JPEG-only Center Crop + White HDF / Red 800T hooks.

Zero GRMod code, zero ICONBIN edits, zero RAW pipeline edits.
Applied only to standard GR III official 2.10 builds; GR IIIx 1.60 is untouched.
"""

import struct

from native_profile import require
from native_registry import ROM_BASE

STOCK_HOOKS = {
    0x5317681C: (bytes.fromhex("0dc0a0e1"), "tramp_shoot_enter", False, "shoot_enter"),
    0x53176DE4: (bytes.fromhex("0dc0a0e1"), "tramp_shoot_leave1", False, "shoot_leave1"),
    0x53170B50: (bytes.fromhex("0dc0a0e1"), "tramp_shoot_leave2", False, "shoot_leave2"),
    0x53391B14: (bytes.fromhex("0dc0a0e1"), "tramp_osd_prepare", False, "osd_prepare"),
    0x53391BE0: (bytes.fromhex("500800eb"), "tramp_osd_draw", True, "osd_draw"),
    0x5346AFEC: (bytes.fromhex("0dc0a0e1"), "tramp_capture_submit", False, "capture_submit"),
    0x535047D4: (bytes.fromhex("0dc0a0e1"), "tramp_jpeg_execute", False, "jpeg_execute"),
    0x5323F274: (bytes.fromhex("0dc0a0e1"), "tramp_settings_commit", False, "settings_commit"),
}

STOCK_ADJ_CROP = {
    0x53B39E54 + 0x18: (0x531A3468, "grs_crop_adj_draw", "adj_crop_draw"),
    0x53B39E54 + 0x20: (0x531A1250, "grs_crop_adj_is_current", "adj_crop_is_current"),
    0x53B39E54 + 0x28: (0x531A0E08, "grs_crop_adj_set", "adj_crop_set"),
    0x53B39E54 + 0x30: (0x5319FEA8, "grs_crop_adj_count", "adj_crop_count"),
}


def branch_instruction(src, dst, *, link=False):
    delta = dst - src - 8
    require(src % 4 == 0 and dst % 4 == 0 and -(1 << 25) <= delta < (1 << 25),
            f"ARM branch out of range: {src:#x} -> {dst:#x}")
    opcode = 0xEB000000 if link else 0xEA000000
    return opcode | ((delta // 4) & 0xFFFFFF)


def trampoline_asm(ui_symbols):
    """Build position-exact ARM assembly trampolines targeting the linked UI symbols."""
    required = (
        "grs_shoot_enter",
        "grs_shoot_leave",
        "grs_osd_prepare",
        "grs_osd_draw",
        "grs_capture_register",
        "grs_jpeg_pre_crop",
        "grs_jpeg_apply_hdf_shot",
        "grs_jpeg_post_restore",
        "grs_settings_commit",
    )
    for name in required:
        require(name in ui_symbols, f"Missing required UI symbol: {name}")

    def mov32(reg, val):
        return f" movw {reg}, #{val & 0xFFFF}\n movt {reg}, #{(val >> 16) & 0xFFFF}"

    def jump_abs(target):
        return f" ldr pc, [pc, #-4]\n .word 0x{target:08x}"

    return f"""
.syntax unified
.arm
.text
.balign 4

.global tramp_shoot_enter
.type tramp_shoot_enter, %function
tramp_shoot_enter:
 push {{r0, r1, r2, r3, r12, lr}}
 mrs r12, apsr
 push {{r4, r12}}
{mov32('r12', ui_symbols['grs_shoot_enter'])}
 blx r12
 pop {{r4, r12}}
 msr apsr_nzcvq, r12
 pop {{r0, r1, r2, r3, r12, lr}}
 mov r12, sp
{jump_abs(0x53176820)}

.global tramp_shoot_leave1
.type tramp_shoot_leave1, %function
tramp_shoot_leave1:
 push {{r0, r1, r2, r3, r12, lr}}
 mrs r12, apsr
 push {{r4, r12}}
{mov32('r12', ui_symbols['grs_shoot_leave'])}
 blx r12
 pop {{r4, r12}}
 msr apsr_nzcvq, r12
 pop {{r0, r1, r2, r3, r12, lr}}
 mov r12, sp
{jump_abs(0x53176DE8)}

.global tramp_shoot_leave2
.type tramp_shoot_leave2, %function
tramp_shoot_leave2:
 push {{r0, r1, r2, r3, r12, lr}}
 mrs r12, apsr
 push {{r4, r12}}
{mov32('r12', ui_symbols['grs_shoot_leave'])}
 blx r12
 pop {{r4, r12}}
 msr apsr_nzcvq, r12
 pop {{r0, r1, r2, r3, r12, lr}}
 mov r12, sp
{jump_abs(0x53170B54)}

.global tramp_osd_prepare
.type tramp_osd_prepare, %function
tramp_osd_prepare:
 push {{r0, r1, r2, r3, r12, lr}}
 mrs r12, apsr
 push {{r4, r12}}
{mov32('r12', ui_symbols['grs_osd_prepare'])}
 blx r12
 pop {{r4, r12}}
 msr apsr_nzcvq, r12
 pop {{r0, r1, r2, r3, r12, lr}}
 mov r12, sp
{jump_abs(0x53391B18)}

.global tramp_osd_draw
.type tramp_osd_draw, %function
tramp_osd_draw:
 push {{r0, r1, r2, r3, r12, lr}}
 mrs r12, apsr
 push {{r4, r12}}
{mov32('r12', ui_symbols['grs_osd_draw'])}
 blx r12
 pop {{r4, r12}}
 msr apsr_nzcvq, r12
 pop {{r0, r1, r2, r3, r12, lr}}
{jump_abs(0x53393D28)}

.global tramp_capture_submit
.type tramp_capture_submit, %function
tramp_capture_submit:
 push {{r0, r1, r2, r3, r12, lr}}
 mrs r12, apsr
 push {{r4, r12}}
 mov r0, r1
{mov32('r12', ui_symbols['grs_capture_register'])}
 blx r12
 pop {{r4, r12}}
 msr apsr_nzcvq, r12
 pop {{r0, r1, r2, r3, r12, lr}}
 mov r12, sp
{jump_abs(0x5346AFF0)}

.global native_settings_commit
.type native_settings_commit, %function
native_settings_commit:
 mov r12, sp
{jump_abs(0x5323F278)}

.global tramp_settings_commit
.type tramp_settings_commit, %function
tramp_settings_commit:
 push {{r4, lr}}
 bl native_settings_commit
 push {{r0, r1, r2, r3, r12, lr}}
 mrs r12, apsr
 push {{r4, r12}}
{mov32('r12', ui_symbols['grs_settings_commit'])}
 blx r12
 pop {{r4, r12}}
 msr apsr_nzcvq, r12
 pop {{r0, r1, r2, r3, r12, lr}}
 pop {{r4, pc}}

.global native_jpeg_exec
.type native_jpeg_exec, %function
native_jpeg_exec:
 mov r12, sp
{jump_abs(0x535047D8)}

.global tramp_jpeg_execute
.type tramp_jpeg_execute, %function
tramp_jpeg_execute:
 push {{r4, r5, r6, r7, r8, r9, r10, r11, r12, lr}}
 sub sp, sp, #80
 str r0, [sp, #48]
 str r1, [sp, #52]
 str r2, [sp, #56]
 str r3, [sp, #60]
 mrs r12, apsr
 str r12, [sp, #64]
 ldr r0, [r1, #8]
 mov r1, sp
{mov32('r12', ui_symbols['grs_jpeg_pre_crop'])}
 blx r12
 ldr r1, [sp, #52]
 ldr r0, [r1, #8]
 mov r1, sp
{mov32('r12', ui_symbols['grs_jpeg_apply_hdf_shot'])}
 blx r12
 ldr r0, [sp, #48]
 ldr r1, [sp, #52]
 ldr r2, [sp, #56]
 ldr r3, [sp, #60]
 ldr r12, [sp, #64]
 msr apsr_nzcvq, r12
 bl native_jpeg_exec
 str r0, [sp, #48]
 str r1, [sp, #52]
 str r2, [sp, #56]
 str r3, [sp, #60]
 mrs r12, apsr
 str r12, [sp, #64]
 mov r0, sp
{mov32('r12', ui_symbols['grs_jpeg_post_restore'])}
 blx r12
 ldr r0, [sp, #48]
 ldr r1, [sp, #52]
 ldr r2, [sp, #56]
 ldr r3, [sp, #60]
 ldr r12, [sp, #64]
 msr apsr_nzcvq, r12
 add sp, sp, #80
 pop {{r4, r5, r6, r7, r8, r9, r10, r11, r12, pc}}
"""


def aspect_patches(old, ui_symbols, tramp_symbols):
    """Return exact {address: uint32} patches after guarding every stock byte."""
    out = {}
    for addr, (expected_bytes, tramp_name, is_link, label) in STOCK_HOOKS.items():
        off = addr - ROM_BASE
        actual = bytes(old[off:off + 4])
        require(actual == expected_bytes,
                f"Stock byte guard failed at {addr:#x} ({label}): "
                f"expected {expected_bytes.hex()}, got {actual.hex()}")
        require(tramp_name in tramp_symbols, f"Missing trampoline symbol: {tramp_name}")
        out[addr] = branch_instruction(addr, tramp_symbols[tramp_name], link=is_link)

    for addr, (expected_ptr, sym_name, label) in STOCK_ADJ_CROP.items():
        off = addr - ROM_BASE
        actual_ptr, = struct.unpack_from("<I", old, off)
        require(actual_ptr == expected_ptr,
                f"Stock ADJ table guard failed at {addr:#x} ({label}): "
                f"expected {expected_ptr:#x}, got {actual_ptr:#x}")
        require(sym_name in ui_symbols, f"Missing UI handler symbol: {sym_name}")
        out[addr] = ui_symbols[sym_name]

    # Expand p4_text dispatcher range at 0x540e40b8 from 925..930 (cmp r0,#5) to 925..935 (cmp r0,#10)
    disp_addr = 0x540E40B8
    disp_actual, = struct.unpack_from("<I", old, disp_addr - ROM_BASE)
    require(disp_actual == 0xE3500005, f"Unexpected p4_text bound at {disp_addr:#x}: {disp_actual:#x}")
    out[disp_addr] = 0xE350000A

    # Extend Core-0 boot BSS zero-loop start (0x530003a8..0x530003c4) from 0x5503a100 down to 0x5503a080.
    bss_start_addr = 0x5300045C
    bss_actual, = struct.unpack_from("<I", old, bss_start_addr - ROM_BASE)
    require(bss_actual == 0x5503A100, f"Unexpected boot BSS start at {bss_start_addr:#x}: {bss_actual:#x}")
    out[bss_start_addr] = 0x5503A080

    return out


def outer_submenu_patches(old, ui_symbols):
    """Expand the GRSlot+ outer submenu from 1 row (Change Film) to 4 rows (Change Film + Film Recipes + HDF + Restore Defaults)."""
    def read(address, size):
        off = address - ROM_BASE
        return bytes(old[off:off + size])

    rows = bytearray(92)
    struct.pack_into("<H", rows, 0, 908)
    struct.pack_into("<I", rows, 12, 0x02000141)
    struct.pack_into("<I", rows, 32, 540)
    require(read(0x540E8100, 92) == bytes(rows), "Unexpected GRSlot+ submenu descriptor table")
    require(read(0x540E809C, 8).hex() == "0100a0e30400c6e5", "Unexpected GRSlot+ submenu row count opcode")
    require(read(0x53394820, 12).hex() == "110e80e2b000d0e11eff2fe1", "Unexpected native submenu cursor getter")
    require(read(0x531C5D68, 12).hex() == "700190e504b04ce2aa3a07eb", "Unexpected native submenu OK dispatch")
    require(read(0x531C5D9C, 4).hex() == "145092e5", "Unexpected native submenu OK post-check")
    require("grs_submenu_selection" in ui_symbols, "Missing grs_submenu_selection symbol")

    return {
        0x540E809C: 0xE3A00004,
        0x540E8100: 908 | (909 << 16),
        0x540E8104: 910 | (911 << 16),
        0x540E8110: 0x02000141,
        0x540E8114: 0x02000141,
        0x540E8118: 0x02000141,
        0x540E8124: 540,
        0x540E8128: 540,
        0x540E812C: 540,
        0x531C5D70: branch_instruction(0x531C5D70, ui_symbols["grs_submenu_selection"], link=True),
    }
