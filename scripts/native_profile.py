# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""GRSlot native ABI and strict input handling."""
import hashlib
import json
import math
import struct
from fractions import Fraction
from pathlib import Path

FACTORY_SHA256 = "d6a3c9c288d784080e7b283222ecdd8752adfeed6faa36dab44f73115354bfd4"
NATIVE_B = [[77, 150, 29], [-43, -85, 128], [128, -107, -21]]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def parse_json(text):
    def unique(items):
        mapping = dict(items)
        if len(mapping) != len(items):
            raise ValueError("Repeated object member")
        return mapping

    def numeric(token):
        value = float(token)
        if not math.isfinite(value):
            raise ValueError("JSON values must be finite")
        return value

    decoder = json.JSONDecoder(object_pairs_hook=unique, parse_float=numeric, parse_constant=numeric)
    return decoder.decode(text if isinstance(text, str) else text.decode("utf-8-sig"))


def read_json(path):
    return parse_json(Path(path).read_bytes())


def json_bytes(value):
    text = json.dumps(value, indent=2, allow_nan=False, ensure_ascii=False)
    return text.encode() + b"\n"


def validate_profile(profile):
    if type(profile) is not dict:
        raise ValueError("Expected a profile object")
    version = profile.get("schema")
    require(type(version) is int and version == 1 and
            (profile.get("model"), profile.get("firmware")) == ("GR III", "2.10"),
            "Unsupported GRSlot profile version or camera")
    identity = profile.get("id")
    require(isinstance(identity, str) and identity, "Empty profile identifier")

    def table(name, columns, allowed, white=None):
        rows = profile.get(name)
        if type(rows) is not list or len(rows) != 3:
            raise ValueError(f"{name} needs three channels")
        for index, channel in enumerate(rows):
            if (type(channel) is not list or len(channel) != columns or
                    any(type(x) is not int or x not in allowed for x in channel)):
                raise ValueError(f"{name} channel {index} has invalid storage")
            if white is not None and sum(channel) != white:
                raise ValueError(f"{name} channel {index} changes neutral gain")
        return rows

    signed = range(-32768, 32768)
    table("curves_u14", 256, range(16384))
    table("look_matrix_q13", 3, signed, 8192)
    post = table("post_matrix_q512", 3, signed, 512)
    if max(sum(map(abs, column)) for column in zip(*post)) >= 8192:
        raise ValueError("Unsafe post-transform column magnitude")
    json_bytes(profile)
    return profile


def _inverse3(matrix):
    augmented = [[Fraction(x) for x in row] + [Fraction(int(i == j)) for j in range(3)]
                 for i, row in enumerate(matrix)]
    for i in range(3):
        pivot = next(k for k in range(i, 3) if augmented[k][i])
        augmented[i], augmented[pivot] = augmented[pivot], augmented[i]
        scale = augmented[i][i]
        augmented[i] = [v / scale for v in augmented[i]]
        for k in range(3):
            if k != i:
                scale = augmented[k][i]
                augmented[k] = [v - scale * w for v, w in zip(augmented[k], augmented[i])]
    return [row[3:] for row in augmented]


def _multiply(left, right):
    return [[sum(left[i][k] * right[k][j] for k in range(3)) for j in range(3)]
            for i in range(3)]


def encode_profile(profile):
    validate_profile(profile)
    post = profile["post_matrix_q512"]
    desired = [[(v + 256) // 512 for v in row] for row in _multiply(NATIVE_B, post)]
    require(all(-256 <= v <= 255 for row in desired for v in row),
            "Native CSP signed9 coefficient range exceeded")
    source = _multiply(desired, _inverse3(NATIVE_B))
    q13 = [[round(v * 8192) for v in row] for row in source]
    require(all(-(1 << 31) <= v < (1 << 31) for row in q13 for v in row),
            "Native CSP signed32 storage exceeded")
    require(all(sum(abs(v) for v in row) * 150 + 4096 < (1 << 31) for row in q13),
            "Native CSP accumulation bound exceeded")
    actual = [[((v + 4096) & 0xffffffff) >> 13 for v in row]
              for row in _multiply(q13, NATIVE_B)]
    signed = [[v - (1 << 19) if v & (1 << 18) else v for v in row] for row in actual]
    require(signed == desired, "Native CSP integer result does not reproduce requested coefficients")
    files = {
        "M1_Q13_s16.bin": struct.pack("<9h", *sum(profile["look_matrix_q13"], [])),
        "RGB_GAMMA_u16.bin": struct.pack("<768H", *sum(profile["curves_u14"], [])),
        "M2_NATIVE_CSP_Q13_s32.bin": struct.pack("<9i", *sum(q13, [])),
    }
    receipt = {"status": "PASS_NATIVE_ENCODING", "native_B": NATIVE_B,
               "expected_coefficients": desired, "actual_coefficients": signed,
               "native_source_q13": q13, "runtime_math_added": False,
               "files": {name: sha256(data) for name, data in files.items()}}
    files["CSP_ENCODING.json"] = json_bytes(receipt)
    return files
