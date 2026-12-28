# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Rebuild the FilmInfo runtime in its original ROM layout."""

import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import unicodedata
import zlib

from app import DEFAULT_ICON, DEFAULT_LIBRARY, icon_rgba
from arm_link import link_arm_object
from aspect_frame import aspect_patches, outer_submenu_patches, trampoline_asm
from container_codec import blocks, identify_official, verify_package
from native_profile import encode_profile, require, sha256
from native_registry import COLOUR_FILES, ROM_BASE, NATIVE_AUX, NATIVE_M2
from native_library import native_bytes
from studio_contract import FIRST_CUSTOM_NATIVE_UID, FIRST_CUSTOM_UID, MAX_CUSTOM_FILMS, MAX_ISOLATED_FILMS, MAX_NOTES_UNITS, MAX_SELECTED_FILMS


ROOT = DEFAULT_LIBRARY.parents[1]
ASSETS = ROOT / "assets/runtime"
SOURCE = ROOT / "source/filminfo"
WORD = struct.Struct("<I")
SPAN = struct.Struct("<II")
ROM_END = 0x55000000
STOCK_ICON_COUNT = 84
DESC = 0x541e7cd8
PIXELS = 0x541e7f78
CURVES = 0x541e80c8
CATEGORIES = {"kodak": 2, "fujifilm": 3, "bw": 4, "digital": 5, "other": 6, "my-luts": 7}
# Existing bound and literal words in the SHA-verified FilmInfo foundation.
GAMMA_BOUNDS = {0x540d4c38: 0xe3a02054, 0x540d4c94: 0xe3a06054}
GAMMA_TABLES = (0x540d4c78, 0x540d4ce4)
BRIDGE_BOUND = 0x541f09ec
BRIDGE_DESC = 0x541f0a20
BRIDGE_PIXELS = 0x541f0a24


def load_delta(path, digest):
    compressed = path.read_bytes()
    require(sha256(compressed) == digest, f"{path.name} failed SHA-256 validation")
    return zlib.decompress(compressed)


def restore_foundation(stock, layout, *, model_key="gr3"):
    models = layout.get("models", {})
    if model_key in models:
        expected_stock = models[model_key]["factory_rtos_sha256"]
        expected_foundation = models[model_key]["runtime_foundation_sha256"]
    elif model_key == "gr3":
        expected_stock = layout["factory_rtos_sha256"]
        expected_foundation = layout["runtime_foundation_sha256"]
    else:
        raise ValueError(f"Unsupported FilmInfo model key: {model_key}")
    require(sha256(stock) == expected_stock, "Unexpected original RTOS")
    image = bytearray(stock)
    image.extend(bytes(layout["rtos_size"] - len(image)))
    delta = load_delta(ASSETS / "filminfo-rtos.zlib", layout["runtime_delta_sha256"])
    cursor = previous = 0
    while cursor < len(delta):
        require(cursor + SPAN.size <= len(delta), "Truncated RTOS edit header")
        offset, size = SPAN.unpack_from(delta, cursor)
        cursor += SPAN.size
        require(size > 0 and previous <= offset <= len(image) - size and cursor + size <= len(delta),
                "Invalid FilmInfo RTOS edit range")
        image[offset:offset + size] = delta[cursor:cursor + size]
        cursor += size
        previous = offset + size
    for dst, src, size in layout.get("factory_copies", ()):
        require(size > 0 and 0 <= src <= len(stock) - size and len(stock) <= dst <= len(image) - size,
                "Invalid FilmInfo factory copy range")
        image[dst:dst + size] = stock[src:src + size]
    require(sha256(image) == expected_foundation, "FilmInfo RTOS restoration mismatch")
    return image


def initialize_headers(work, selected, defaults, edits=None, custom=None, tables=None, notes=None, names=None):
    edits, custom, notes, names = edits or {}, custom or {}, notes or {}, names or {}

    def name_macros(uid):
        ascii_address, utf16_address, descriptor = names[uid]
        return (f"#define film_label_{uid} ((const char*){ascii_address:#x}u)\n"
                f"#define film_name_{uid} ((const uint16_t*){utf16_address:#x}u)\n"
                f"#define film_text_{uid} ((const U*){descriptor:#x}u)")
    def replace(path, replacement):
        original = path.read_text(encoding="utf-8")
        path.write_text(replacement(original), encoding="utf-8")

    def update_bank(source):
        source = re.sub(r'^.*\bfilm_(?:text|name)_(\d+)\b.*\n',
                        lambda row: row[0] if int(row[1]) in selected else "", source, flags=re.M)
        for uid in sorted(names.keys() - custom.keys()):
            source, replaced = re.subn(rf'^static const uint16_t film_name_{uid}\[\].*\n'
                                       rf'^static const U film_text_{uid}\[2\].*$',
                                       lambda _: name_macros(uid), source, flags=re.M)
            require(replaced == 1, f"Missing bundled film name {uid}")
            source = re.sub(rf'^(\{{{uid},)"(?:[^"\\]|\\.)*",',
                            lambda match: match[1] + f'film_label_{uid},', source, flags=re.M)
        if custom:
            definitions, rows = [], []
            for uid, addresses in custom.items():
                definitions.append(name_macros(uid))
                graph = ",".join(f"(const void*){address:#x}u" for address in addresses)
                rows.append(f'{{{uid},film_label_{uid},film_text_{uid},{0x10000 + uid - 1},{graph}}},')
            marker = "static const struct film films[]={"
            source = source.replace(marker, "\n".join(definitions) + "\n" + marker)
            source = source.replace("};\nstatic const U defaults", "\n".join(rows) + "\n};\nstatic const U defaults")
        return re.sub(r"(defaults\[6\]=)\{[^}]+\}",
                      lambda row: row[1] + "{" + ",".join(map(str, defaults)) + "}", source)

    def update_library(source):
        metadata = re.search(r"(metadata\[\]=)\{(.*?)\};", source)
        rows = [(int(cat), int(favorite), int(uid)) for cat, favorite, uid in
                re.findall(r"\{(\d+)u,(\d+)u,film_name_(\d+)\}", metadata[2]) if int(uid) in selected]
        rows.extend((7, 0, uid) for uid in custom)
        rows = [(CATEGORIES[edits[uid]["category"]] if "category" in edits.get(uid, {}) else cat, favorite, uid)
                for cat, favorite, uid in rows]
        require({uid for _, _, uid in rows} == selected, "Incomplete FilmInfo library metadata")
        source = source[:metadata.start(2)] + ",".join(
            f"{{{cat}u,{favorite}u,film_name_{uid}}}" for cat, favorite, uid in rows
        ) + source[metadata.end(2):]
        counts = [len(rows), sum(favorite for _, favorite, _ in rows)]
        counts.extend(sum(cat == index for cat, _, _ in rows) for index in range(2, 8))
        for name, values in (("film_order", range(len(rows))), ("category_counts", counts)):
            source = re.sub(rf"({name}\[\]=)\{{[^}}]+\}}",
                            lambda row: row[1] + "{" + ",".join(map(str, values)) + "}", source)
        if tables:
            for variable, value in zip(("P5_DESC_BASE", "P5_PIXELS"), tables[:2]):
                source = re.sub(rf"(?m)^#define {variable} .*", f"#define {variable} {value:#x}u", source)
            source += f"\n#define STUDIO_ICON_COUNT {tables[2]}u\n"
        if notes:
            source += "\n#define STUDIO_NOTE_PAGES 1\nstatic const U studio_note_addresses[] = {"
            source += ",".join(f"[{uid}]={address:#x}u" for uid, address in notes.items()) + "};\n"
        return source

    def update_families(source):
        # Compact each family so its menu can index variants consecutively.
        families = re.search(r"(family_variants[^=]+=)\{(.*?)\};", source)
        rows = re.findall(r"\{([\d,]*)\}", families[2])
        # Names and brands edited in Studio get their own family in the
        # brand menus, while untouched presets retain the original families.
        moved = {uid for uid, fields in edits.items() if {"name", "category"} & fields.keys()}
        variants = []
        for row in rows:
            chosen = [uid for uid in map(int, filter(None, row.split(","))) if uid in selected and uid not in moved]
            variants.append("{" + ",".join(map(str, chosen or [0])) + "}")
        if not moved:
            return source[:families.start(2)] + ",".join(variants) + source[families.end(2):]
        lookup = re.search(r'(uid_family\[\]=)\{([^}]+)\}', source)
        mapping = list(map(int, lookup[2].split(',')))
        mapping.extend([255] * max(0, max(selected) + 1 - len(mapping)))
        names = []
        for uid in sorted(moved):
            mapping[uid] = len(variants)
            variants.append("{" + str(uid) + "}")
            names.append(f"film_name_{uid}")
        source = source[:families.start(2)] + ",".join(variants) + source[families.end(2):]
        source = re.sub(r'(uid_family\[\]=)\{[^}]+\}',
                        lambda match: match[1] + "{" + ",".join(map(str, mapping)) + "}", source)
        source = source.replace("};\nstatic const uint8_t uid_family", "," + ",".join(names) +
                                "};\nstatic const uint8_t uid_family")
        return re.sub(r"#define FAMILY_COUNT \d+u", f"#define FAMILY_COUNT {len(variants)}u", source)

    replace(work / "film_bank.h", update_bank)
    replace(work / "library_data.h", update_library)
    replace(work / "families.h", update_families)


def compile_menu(selected, defaults, menu_origin, *, max_capacity=None, enable_aspect_hdf=False, **configuration):
    with tempfile.TemporaryDirectory(prefix="grslot-filminfo-") as temp:
        work = Path(temp)
        for path in SOURCE.iterdir():
            if path.suffix in {".c", ".h", ".inc"}:
                shutil.copyfile(path, work / path.name)
        initialize_headers(work, selected, defaults, **configuration)
        obj = work / "menu.o"
        cmd = [
            "xcrun", "clang", "-target", "armv7-none-eabi", "-marm", "-mfloat-abi=soft", "-Os",
            "-ffreestanding", "-fno-builtin", "-fno-stack-protector", "-fno-unwind-tables",
            "-fno-optimize-sibling-calls", "-Wall", "-Wextra", "-Werror",
        ]
        if enable_aspect_hdf:
            cmd.append("-DGRS_ENABLE_ASPECT_HDF")
        cmd.extend(["-c", str(work / "menu.c"), "-o", str(obj)])
        subprocess.run(cmd, check=True)
        object_data = obj.read_bytes()
    code, symbols = link_arm_object(object_data, menu_origin)
    if max_capacity is not None:
        require(len(code) <= max_capacity,
                f'FilmInfo menu needs {len(code):,} bytes; budget is {max_capacity:,}. '
                'Reduce the number of films or shorten their names.')
    return code, symbols, sha256(object_data)


def compile_trampolines(ui_symbols, tramp_origin):
    with tempfile.TemporaryDirectory(prefix="grslot-tramp-") as temp:
        work = Path(temp)
        asm_path = work / "trampolines.S"
        obj_path = work / "trampolines.o"
        asm_path.write_text(trampoline_asm(ui_symbols), encoding="ascii")
        subprocess.run(
            ["xcrun", "clang", "-target", "armv7-none-eabi", "-marm", "-mfloat-abi=soft",
             "-c", str(asm_path), "-o", str(obj_path)],
            check=True,
        )
        obj_data = obj_path.read_bytes()
    code, symbols = link_arm_object(obj_data, tramp_origin)
    return code, symbols, sha256(obj_data)


def verify_film_parameters(image, uid_map, *, install=False):
    """Bind the retained FilmInfo colour graphs to the public asset hashes."""
    film_bank = (SOURCE / "film_bank.h").read_text(encoding="utf-8")
    graph_addresses = {}
    for line in film_bank.splitlines():
        if re.match(r"^\{\d+,", line):
            uid = int(line[1:].split(",", 1)[0])
            graph_addresses[uid] = [int(addr, 16) for addr in re.findall(r"0x([0-9a-f]+)u", line)]
    library = json.loads(DEFAULT_LIBRARY.read_bytes())
    bundled_static = [film for film in library["films"] if not film.get("bundled_custom")]
    require({film["uid"] for film in bundled_static} <= set(uid_map)
            and set(graph_addresses) == set(uid_map.values()) and len(uid_map) == len(graph_addresses),
            "FilmInfo IDs do not match the public library")
    factory = {}
    for film in bundled_static:
        native = uid_map[film["uid"]]
        basis, aux, *addresses = graph_addresses[native]
        if film.get("uses_factory_curve"):
            m1, gamma, m2 = addresses
            require((aux, gamma, m2) == (NATIVE_AUX, 0, NATIVE_M2)
                    and ROM_BASE <= basis <= ROM_BASE + len(image) - 84
                    and WORD.unpack_from(image, basis - ROM_BASE + 4)[0] == m1
                    and ROM_BASE <= m1 <= ROM_BASE + len(image) - 18
                    and 1 <= native <= STOCK_ICON_COUNT, "Invalid factory film graph")
            slot = CURVES - ROM_BASE + 16 * (native - 1)
            digest = film["files"][COLOUR_FILES[0][1]]
            if install:
                raw = (ROOT / film["profile"]).with_name(COLOUR_FILES[0][1]).read_bytes()
                require(len(raw) == 18 and sha256(raw) == digest, "Factory M1 asset changed")
                image[m1-ROM_BASE:m1-ROM_BASE+18] = raw
                image[slot:slot+16] = bytes(16)
            require(sha256(image[m1-ROM_BASE:m1-ROM_BASE+18]) == digest
                    and image[slot:slot+16] == bytes(16), "Factory curve readback failed")
            factory[native] = (basis, m1, digest)
            continue
        require(len(addresses) == len(COLOUR_FILES), "Incomplete FilmInfo colour graph")
        for address, (_, name, size) in zip(addresses, COLOUR_FILES):
            offset = address - ROM_BASE
            require(0 <= offset <= len(image) - size
                    and sha256(image[offset:offset + size]) == film["files"][name],
                    f"FilmInfo colour graph mismatch for public UID {film['uid']}")
    return factory


def pack_notes(text):
    """Five NUL-terminated UTF-16 strings per page, with a fresh page per section."""
    rows = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not line.strip():
            rows.extend([""] * (-len(rows) % 5))
            continue
        start = units = columns = 0
        for i, char in enumerate(line):
            size = 2 if ord(char) > 0xffff else 1
            width = 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
            if units + size > 32 or columns + width > 32:
                rows.append(line[start:i])
                start, units, columns = i, 0, 0
            units += size
            columns += width
        rows.append(line[start:])
    rows.extend([""] * (-len(rows) % 5))
    return WORD.pack(len(rows) // 5) + "".join(row + "\0" for row in rows).encode("utf-16-le")


def prepare_project(image, project, uid_map):
    """Append immutable color graphs, artwork, and notes to the verified foundation."""
    chosen = project["selected"]
    profiles = project.get("custom_films", {})
    personal = {film["uid"]: film for film in project.get("native_library", {}).get("films", [])}
    if personal:
        require(len(personal) + len(profiles) <= MAX_ISOLATED_FILMS, "Local FilmInfo UID capacity exceeded")
        # The public graph remains verified in the foundation but is absent
        # from this project's menu. Use the expanded rows for all selections.
        uid_map.clear()
    require(0 < len(chosen) <= MAX_SELECTED_FILMS,
            f"FilmInfo supports at most {MAX_SELECTED_FILMS} selected films (up to "
            f"{MAX_SELECTED_FILMS - len(DEFAULT_UIDS)} additional with bundled films).")
    require(len(profiles) <= MAX_CUSTOM_FILMS, f"FilmInfo supports at most {MAX_CUSTOM_FILMS} custom films.")
    allocations, patched, icon_changes, edits, custom, notes, names = {}, {}, {}, {}, {}, {}, {}

    def get(address, size):
        offset = address - ROM_BASE
        require(0 <= offset <= len(image) - size, "FilmInfo data pointer outside RTOS")
        return bytes(image[offset:offset + size])

    def word(address):
        return WORD.unpack(get(address, 4))[0]

    def put(name, raw):
        address = ROM_BASE + len(image)
        require(address % 4 == 0 and address + ((len(raw) + 31) & ~31) < ROM_END,
                f"FilmInfo ROM budget exceeded at {address:#x}, window ends at {ROM_END:#x}.")
        image.extend(raw)
        image.extend(bytes(-len(image) % 4))
        allocations[name] = dict(address=address, bytes=len(raw), sha256=sha256(raw))
        return address

    def patch(address, old, value):
        require(word(address) == old, f"Unexpected FilmInfo word at {address:#x}")
        WORD.pack_into(image, address - ROM_BASE, value)
        patched[address] = value

    bundled_custom = {}
    if not personal:
        public_lib = json.loads(DEFAULT_LIBRARY.read_bytes())
        bundled_custom = {film["uid"]: film for film in public_lib["films"] if film.get("bundled_custom")}
    bundled_custom_uids = sorted(uid for uid in chosen if uid in bundled_custom)
    user_custom_uids = sorted(uid for uid in chosen if uid in personal or str(uid) in profiles)
    custom_uids = sorted(set(bundled_custom_uids) | set(user_custom_uids))
    local_order = {uid: index for index, uid in enumerate([*personal, *sorted(map(int, profiles))])} if personal else {}
    bundled_order = {uid: index for index, uid in enumerate(bundled_custom_uids)}
    for uid in custom_uids:
        if personal:
            native = FIRST_CUSTOM_NATIVE_UID + local_order[uid]
        elif uid in bundled_order:
            native = FIRST_CUSTOM_NATIVE_UID + bundled_order[uid]
        else:
            native = FIRST_CUSTOM_NATIVE_UID + len(bundled_custom_uids) + (uid - FIRST_CUSTOM_UID)
        require(uid not in uid_map and FIRST_CUSTOM_NATIVE_UID <= native <= 255,
                f"Invalid custom FilmInfo UID {uid}")
        uid_map[uid] = native
    count = max((uid_map[uid] for uid in custom_uids), default=STOCK_ICON_COUNT)
    descriptors = bytearray(get(DESC, STOCK_ICON_COUNT * 8))
    pixels = list(struct.unpack(f"<{STOCK_ICON_COUNT}I", get(PIXELS, STOCK_ICON_COUNT * 4)))
    curves = list(struct.unpack(f"<{STOCK_ICON_COUNT * 4}I", get(CURVES, STOCK_ICON_COUNT * 16)))
    for _ in range(count - STOCK_ICON_COUNT):
        descriptors.extend(descriptors[:8])
        pixels.append(0)
        curves.extend([0] * 4)

    # Use a verified bundled color graph as the ABI template. Its basis
    # retains the factory tuning table. Its auxiliary table owns nine CSPs.
    row = next(row for row in (SOURCE / "film_bank.h").read_text().splitlines() if row.startswith("{1,"))
    basis_addr, aux_addr = [int(address, 16) for address in re.findall(r"0x([0-9a-f]+)u", row)[:2]]
    for uid in chosen:
        imported = personal.get(uid)
        bundled_extra = bundled_custom.get(uid)
        if imported:
            values = {key: imported[key] for key in ("name", "category", "notes") if imported[key]}
        elif bundled_extra:
            values = {key: bundled_extra[key] for key in ("name", "category", "notes") if bundled_extra.get(key)}
        else:
            values = {}
        values.update(project["overrides"].get(str(uid), {}))
        original = native_bytes(imported["native"]) if imported else None
        native = uid_map[uid]
        edits[native] = values
        if "name" in values:
            name = values["name"]
            ascii_address = put(f"ascii-name-{uid}", name.encode("ascii") + b"\0")
            utf16_address = put(f"utf16-name-{uid}", name.encode("utf-16-le") + b"\0\0")
            desc = put(f"text-descriptor-{uid}", SPAN.pack(0x100 | (len(name) + 1), utf16_address))
            names[native] = (ascii_address, utf16_address, desc)
        if "notes" in values:
            text = values["notes"]
            require("\0" not in text and len(text.encode("utf-16-le")) // 2 <= MAX_NOTES_UNITS,
                    f"FilmInfo UID {uid} has invalid or oversized notes.")
            notes[native] = put(f"note-{uid}", pack_notes(text))
        if imported or bundled_extra or str(uid) in profiles:
            require("category" in values and "name" in values, f"Missing custom film name or category for UID {uid}")
            if original is None:
                profile = (json.loads((ROOT / bundled_extra["profile"]).read_bytes())
                           if bundled_extra else profiles[str(uid)])
                look = profile["look_matrix_q13"]
                require(all(sum(abs(v) for v in row) * 65535 + 4096 < 2**31 for row in look),
                        f"FilmInfo UID {uid} exceeds the native M1 accumulator bound.")
                require(all(curve == sorted(curve) for curve in profile["curves_u14"]),
                        f"FilmInfo UID {uid} has nonmonotonic RGB256 curves.")
                encoded = encode_profile(profile)
                colour = {field: encoded[name] for field, name, _ in COLOUR_FILES}
            else:
                colour = original
            m1, gamma, m2 = (put(f"{field}-{uid}", colour[field]) for field, _, _ in COLOUR_FILES)
            csp = put(f"csp-{uid}", struct.pack("<9I", *[m2] * 9))
            basis = bytearray(get(basis_addr, 84))
            aux = bytearray(get(aux_addr, 84))
            WORD.pack_into(basis, 4, m1)
            WORD.pack_into(aux, 0, csp)
            basis = put(f"basis-{uid}", basis)
            aux = put(f"aux-{uid}", aux)
            custom[native] = (basis, aux, m1, gamma, m2)
            curves[(native-1)*4:native*4] = [aux, gamma, gamma + 512, gamma + 1024]
        if "icon" in values or native in custom:
            if "icon" in values:
                rgba = icon_rgba(values["icon"])
            elif bundled_extra is not None:
                rgba = (ROOT / bundled_extra["icon"]).read_bytes()
            else:
                rgba = original["icon"] if original is not None else DEFAULT_ICON.read_bytes()
            require(len(rgba) == 6400, "Invalid FilmInfo artwork size")
            pointer = put(f"icon-{uid}", rgba)
            if count == STOCK_ICON_COUNT:
                old = pixels[native - 1]
                get(old, 6400)
                patch(PIXELS + (native - 1) * 4, old, pointer)
            pixels[native - 1] = pointer
            icon_changes[uid] = {"address": pointer, "sha256": sha256(rgba)}
    tables = None
    if custom:
        # Sparse UID slots must use valid fallbacks at native gamma/icon reads.
        fallback = (next(iter(custom)) if personal else uid_map[DEFAULT_UIDS[0]]) - 1
        for slot in range(STOCK_ICON_COUNT, count):
            if not pixels[slot]:
                pixels[slot] = pixels[fallback]
                curves[slot*4:slot*4+4] = curves[fallback*4:fallback*4+4]
        desc = put("icon-descriptors", descriptors)
        pixel = put("icon-pointers", struct.pack(f"<{count}I", *pixels))
        curve = put("curve-pointers", struct.pack(f"<{len(curves)}I", *curves))
        for address, old in GAMMA_BOUNDS.items():
            patch(address, old, old & ~255 | count)
        for address in GAMMA_TABLES:
            patch(address, CURVES, curve)
        patch(BRIDGE_BOUND, 0xe3a01054, 0xe3a01000 | count)
        patch(BRIDGE_DESC, DESC, desc)
        patch(BRIDGE_PIXELS, PIXELS, pixel)
        tables = (desc, pixel, count)
    image.extend(bytes(-len(image) % 32))
    require(ROM_BASE + len(image) < ROM_END, "FilmInfo exceeds its ROM window")
    require(all(word(address) == value for address, value in patched.items()), "FilmInfo patch readback failed")
    require(all(sha256(get(item["address"], item["bytes"])) == item["sha256"]
                for item in allocations.values()), "FilmInfo ROM data readback failed")
    return dict(edits=edits, custom=custom, tables=tables, notes=notes, names=names), icon_changes, allocations, patched


DEFAULT_UIDS = (18, 12, 88, 9, 5, 86)


def build_runtime(factory, project):
    spec = identify_official(factory)
    require(factory[56:60].hex() == spec["version_hex"] and factory[80:84].hex() == spec["version_hex"],
            "Official firmware version mismatch")
    decoded, _ = verify_package(factory, expected_product=spec["product"])
    require(sha256(decoded) == spec["decoded_sha256"], "Unexpected decoded original firmware")
    directory = blocks(decoded)
    _, start, end, _, _ = directory["RTOS"]
    _, icon_start, icon_end, _, _ = directory["ICONBIN"]
    layout = json.loads((ASSETS / "filminfo-layout.json").read_bytes())
    require(layout["format"] == 1, "Unsupported FilmInfo layout")
    require(sha256(decoded[icon_start:icon_end]) == layout["factory_iconbin_sha256"],
            "Unexpected original ICONBIN")
    image = restore_foundation(decoded[start:end], layout, model_key=spec["key"])
    icon_tail = load_delta(ASSETS / "filminfo-icons.zlib", layout["icon_delta_sha256"])
    require(sha256(decoded[icon_start:icon_end] + icon_tail) == layout["reference_iconbin_sha256"],
            "Original native icon addresses do not reproduce the FilmInfo reference")
    uid_map = {int(key): uid for key, uid in layout["studio_to_native_uid"].items()}
    from verify_assets import verify_assets
    verify_assets(ROOT)
    verify_film_parameters(image, uid_map, install=True)
    factory_graphs = verify_film_parameters(image, uid_map)
    configuration, icon_changes, allocations, patched = prepare_project(image, project, uid_map)
    selected = {uid_map[uid] for uid in project["selected"]}
    defaults = [uid_map[uid] for uid in project["slots"]]
    require(len(defaults) == 6 and set(defaults) <= selected, "Invalid FilmInfo slots")
    aspect_hdf_enabled = spec["key"] == "gr3"
    tramp_offset = None
    tramp_bytes = 0
    tramp_sha256 = None
    verified_patches = {}

    if aspect_hdf_enabled:
        first = len(image)
        menu_origin = ROM_BASE + first
        module, symbols, object_hash = compile_menu(
            selected, defaults, menu_origin, max_capacity=None, enable_aspect_hdf=True, **configuration
        )
        image.extend(module)
        if len(image) % 4:
            image.extend(bytes(4 - (len(image) % 4)))
        tramp_offset = len(image)
        tramp_origin = ROM_BASE + tramp_offset
        tramp_code, tramp_symbols, _ = compile_trampolines(symbols, tramp_origin)
        tramp_bytes = len(tramp_code)
        tramp_sha256 = sha256(tramp_code)
        image.extend(tramp_code)
        if len(image) % 32:
            image.extend(bytes(32 - (len(image) % 32)))
        require(len(image) % 32 == 0 and ROM_BASE + len(image) < ROM_END, "GRSlot exceeds its ROM window")
        patches = {}
        patches.update(aspect_patches(image, symbols, tramp_symbols))
        patches.update(outer_submenu_patches(image, symbols))
        for address, word in patches.items():
            offset = address - ROM_BASE
            require(0 <= offset <= len(image) - 4 and offset % 4 == 0,
                    f"GRSlot patch address out of bounds: {address:#x}")
            WORD.pack_into(image, offset, word)
            verified_patches[address] = word
    else:
        menu_origin = layout["menu_origin"]
        first = menu_origin - ROM_BASE
        module, symbols, object_hash = compile_menu(
            selected, defaults, menu_origin, max_capacity=layout["menu_capacity"], enable_aspect_hdf=False, **configuration
        )
        require(not any(image[first:first + layout["menu_capacity"]]), "FilmInfo menu region is occupied")
        image[first:first + len(module)] = module

    # Verify the actual linked descriptors and the active table (which may
    # have moved when the project includes imported LUTs).
    curve_table = allocations.get("curve-pointers", {}).get("address", CURVES)
    require(all(WORD.unpack_from(image, ptr - ROM_BASE)[0] == curve_table for ptr in GAMMA_TABLES),
            "Linked gamma table pointer changed")
    for native in selected.intersection(factory_graphs):
        basis, m1, digest = factory_graphs[native]
        record = struct.pack("<6I", 0x10000 + native - 1, basis, NATIVE_AUX, m1, 0, NATIVE_M2)
        entry = module.find(record)
        offset = curve_table - ROM_BASE + (native - 1) * 16
        require(entry >= 12 and WORD.unpack_from(module, entry - 12)[0] == native
                and WORD.unpack_from(image, basis - ROM_BASE + 4)[0] == m1
                and sha256(image[m1-ROM_BASE:m1-ROM_BASE+18]) == digest
                and image[offset:offset+16] == bytes(16), f"Linked factory film mismatch {native}")

    routes = {}
    for address, symbol in layout["entries"].items():
        address = int(address, 16)
        target = symbols[symbol]
        offset = address - ROM_BASE
        delta = target - address - 8
        require(0 <= offset <= len(image) - 4 and offset % 4 == 0 and
                not WORD.unpack_from(image, offset)[0] and
                delta % 4 == 0 and -(1 << 25) <= delta < (1 << 25) and
                menu_origin <= target < menu_origin + len(module),
                f"FilmInfo entry {address:#x} differs from its recorded layout")
        instruction = 0xEA000000 | (delta // 4 & 0xFFFFFF)
        WORD.pack_into(image, offset, instruction)
        routes[address] = instruction
    return bytes(image), icon_tail, {
        "model": spec["model"],
        "firmware": spec["firmware"],
        "model_key": spec["key"],
        "output_filename": spec["filename"],
        "product": spec["product"],
        "aspect_hdf_enabled": aspect_hdf_enabled,
        "reference_firmware_sha256": layout["reference_firmware_sha256"],
        "rtos_sha256": sha256(image),
        "object_sha256": object_hash,
        "menu_sha256": sha256(module),
        "menu_offset": first,
        "menu_bytes": len(module),
        "tramp_offset": tramp_offset,
        "tramp_bytes": tramp_bytes,
        "tramp_sha256": tramp_sha256,
        "factory_graphs": {key: value for key, value in factory_graphs.items() if key in selected},
        "native_slots": defaults,
        "native_selected": sorted(selected),
        "note_native_uids": {uid: uid_map[uid] for uid in project["selected"] if uid_map[uid] in configuration["notes"]},
        "icon_overrides": icon_changes,
        "custom_data": allocations,
        "custom_patches": patched,
        "rtos_data_bytes": len(image) - layout["rtos_size"],
        "native_uid_limit": configuration["tables"][2] if configuration["tables"] else STOCK_ICON_COUNT,
        "verified_entries": routes,
        "verified_patches": verified_patches,
        "symbols": symbols,
    }
