# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Decode, validate and rebuild GR III 2.10 / GR IIIx 1.60 firmware containers."""
from pathlib import Path
import struct, hashlib, json, argparse, os, datetime
FACTORY = 'd6a3c9c288d784080e7b283222ecdd8752adfeed6faa36dab44f73115354bfd4'
DECODED = '53da690797f35ad6dc2c429d8ca1d0de8e333c211ed959816813982cd093b703'
OFFICIAL_MODELS = {
    FACTORY: {
        'key': 'gr3',
        'model': 'GR III',
        'firmware': '2.10',
        'filename': 'fwdc239b.bin',
        'product': 588,
        'version_hex': '020a151b',
        'decoded_sha256': DECODED,
        'size': 30391780,
    },
    '708e79f3b7b96a7e1581b4acf4c412233050a1832718ef7f06c8397db1b431c7': {
        'key': 'gr3x',
        'model': 'GR IIIx',
        'firmware': '1.60',
        'filename': 'fwdc243b.bin',
        'product': 609,
        'version_hex': '013c0b11',
        'decoded_sha256': 'c4bfc09d1148deec2155b21bd3d63be8085cf835cbe5e5cde4832747f519e630',
        'size': 30391788,
    },
}
SUPPORTED_PRODUCTS = {spec['product'] for spec in OFFICIAL_MODELS.values()}
ROOT = Path(__file__).resolve().parents[1]
sha = lambda b: hashlib.sha256(b).hexdigest()
u32 = lambda b, o: struct.unpack_from('<I', b, o)[0]

def need(ok, message):
    if not ok:
        raise ValueError(message)

def identify_official(data):
    digest = sha(data)
    spec = OFFICIAL_MODELS.get(digest)
    need(spec is not None and len(data) == spec['size'],
         'Unsupported input. Require the exact official GR III 2.10 (fwdc239b.bin) or GR IIIx 1.60 (fwdc243b.bin) package.')
    return dict(spec, sha256=digest)

def resolve_firmware_path(path):
    path = Path(path)
    if not path.is_dir():
        return path
    found = [path / name for name in ('fwdc239b.bin', 'fwdc243b.bin') if (path / name).exists()]
    if len(found) == 1:
        return found[0]
    if len(found) > 1:
        raise ValueError('Folder contains both fwdc239b.bin and fwdc243b.bin; specify the exact official file path.')
    return path / 'fwdc239b.bin'

def sum32(b):
    need(len(b) % 4 == 0, 'Unaligned checksum data')
    return sum((v[0] for v in struct.iter_unpack('<I', b))) & 4294967295

def checksum(b):
    b = bytearray(b)
    struct.pack_into('<I', b, len(b) - 4, 0)
    struct.pack_into('<I', b, len(b) - 4, -sum32(b) & 4294967295)
    return bytes(b)

def decode(s):
    p = 128
    data = bytearray()
    frames = []
    while True:
        begin = p
        need(p + 2 <= len(s) - 24, 'Missing frame terminator')
        prefix = int.from_bytes(s[p:p + 2], 'big')
        p += 2
        if prefix == 0:
            break
        n = prefix & 32767
        end = p + n
        old = len(data)
        need(end <= len(s) - 24, 'Frame crosses footer')
        if prefix & 32768:
            data.extend(s[p:end])
            p = end
        else:
            while p < end:
                need(p + 2 <= end, 'Truncated flags')
                bits = int.from_bytes(s[p:p + 2], 'big')
                p += 2
                for i in range(16):
                    if p >= end:
                        break
                    if not bits & 1 << 15 - i:
                        data.append(s[p])
                        p += 1
                        continue
                    need(p + 2 <= end, 'Truncated reference')
                    tag, lo = s[p:p + 2]
                    p += 2
                    length = tag & 7
                    offset = (tag & 248) << 5 | lo
                    if length == 7:
                        while True:
                            need(p < end, 'Truncated extended length')
                            ext = s[p]
                            p += 1
                            length += ext
                            if ext != 255:
                                break
                    if offset == 0:
                        p = end
                        break
                    need(offset <= len(data), 'Reference before decoded start')
                    length += 3
                    seq = bytes(data[-offset:])
                    data.extend((seq * ((length + offset - 1) // offset))[:length])
            need(p == end, 'Bad frame length')
        frames.append((begin, end, old, len(data)))
    return (bytes(data), frames, p)

def verify_package(b, *, expected_product=None):
    need(len(b) >= 154 and len(b) % 4 == 0, 'Invalid package size')
    f = b[-24:]
    prod = u32(b, 48)
    allowed = (expected_product,) if expected_product is not None else SUPPORTED_PRODUCTS
    need(prod in allowed and u32(b, 120) == prod | prod << 16, 'Wrong GR III / GR IIIx product marker')
    need(u32(b, 124) == 2774162085 and f[:8] == b[120:128], 'Header/footer magic mismatch')
    need(u32(f, 8) == 2, 'Wrong firmware type')
    need(sum32(b) == 0, 'Encoded checksum mismatch')
    d, frames, p = decode(b)
    need(u32(f, 12) in (p - 128, p - 130), 'Compressed-length mismatch')
    need(0 <= len(b) - 24 - p <= 3 and (not any(b[p:-24])), 'Unexpected footer padding')
    need(len(d) == u32(f, 16), 'Decoded-length mismatch')
    need(sum32(d) == 0, 'Decoded checksum mismatch')
    return (d, frames)

def blocks(d):
    out = {}
    pos = 0
    while True:
        need(pos + 16 <= len(d) - 4, 'Truncated container header')
        name = d[pos:pos + 8].split(b'\x00')[0].decode('ascii')
        typ, ident, n = struct.unpack_from('<HHI', d, pos + 8)
        start = pos + 16
        end = start + n
        if name == 'RES':
            end = start
            for _ in range(n):
                need(end + 36 <= len(d) - 4, 'Truncated resource')
                end += 36 + u32(d, end + 32)
        need(end <= len(d) - 4, 'Block out of bounds')
        need(name not in out, 'Duplicate block')
        out[name] = (pos, start, end, typ, ident)
        if name == 'RES':
            need(end == len(d) - 4, 'Unexpected container tail')
            break
        pos = end
    return out


def repack_official_rtos(factory, rtos, *, icon_tail=b""):
    """Replace stock RTOS and append any explicitly supplied native icon pixels."""
    spec = identify_official(factory)
    need(factory[56:60].hex() == spec['version_hex'] and factory[80:84].hex() == spec['version_hex'],
         'Official firmware version mismatch')
    original, frames = verify_package(factory, expected_product=spec['product'])
    need(sha(original) == spec['decoded_sha256'], 'Unexpected decoded factory input')
    directory = blocks(original)
    header, start, end, _, _ = directory['RTOS']
    icon_header, icon_start, icon_end, _, _ = directory['ICONBIN']
    need(end <= icon_header and len(icon_tail) % 6400 == 0, 'Invalid ICONBIN append')
    need(len(rtos) >= end - start and len(rtos) % 32 == 0, 'Invalid RTOS size or alignment')
    growth = len(rtos) - (end - start)
    candidate = bytearray(original[:start] + rtos + original[end:icon_end] + icon_tail + original[icon_end:])
    struct.pack_into('<I', candidate, header + 12, len(rtos))
    struct.pack_into('<I', candidate, icon_header + growth + 12, icon_end - icon_start + len(icon_tail))
    candidate = checksum(candidate)
    if candidate == original:
        return factory

    # Reuse the original compressed frames when both their contents and
    # possible back-reference history match at the new position.
    out = bytearray(factory[:128])
    for begin, encoded_end, low, high in frames:
        mapped_low = low + (growth if low >= end else 0) + (len(icon_tail) if low >= icon_end else 0)
        mapped_high = high + (growth if high >= end else 0) + (len(icon_tail) if high >= icon_end else 0)
        raw = candidate[mapped_low:mapped_high]
        if (raw == original[low:high]
                and candidate[max(0, mapped_low - 8191):mapped_low] == original[max(0, low - 8191):low]):
            out.extend(factory[begin:encoded_end])
            continue
        for offset in range(0, len(raw), 32752):
            chunk = raw[offset:offset + 32752]
            out.extend(struct.pack('>H', 0x8000 | len(chunk)))
            out.extend(chunk)

    compressed = len(out) - 128
    out.extend(b'\0\0')
    out.extend(bytes(-len(out) % 4))
    footer = bytearray(factory[-24:])
    struct.pack_into('<II', footer, 12, compressed, len(candidate))
    out.extend(footer)
    package = checksum(out)
    need(verify_package(package, expected_product=spec['product'])[0] == candidate, 'Rebuilt container failed readback')
    return package
