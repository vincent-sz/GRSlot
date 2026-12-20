# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Read-only identification of the exact supported official input."""
import argparse
import struct
from pathlib import Path

from container_codec import blocks, identify_official, resolve_firmware_path, verify_package
from native_profile import NATIVE_B, json_bytes, require, sha256


def inspect_firmware(path):
    return inspect_firmware_bytes(resolve_firmware_path(path).read_bytes())


def inspect_firmware_bytes(data):
    spec = identify_official(data)
    decoded, frames = verify_package(data, expected_product=spec["product"])
    require(sha256(decoded) == spec["decoded_sha256"], "Decoded official input does not match")
    entries = blocks(decoded)
    _, start, end, _, _ = entries["RTOS"]
    matrix_at = start + 0x53dc1444 - 0x53000000
    require(struct.unpack_from("<9i", decoded, matrix_at) == tuple(sum(NATIVE_B, [])),
            "Native CSP basis differs from the verified ABI")
    return {"status": "PASS_OFFICIAL_INPUT_ONLY", "model": spec["model"], "firmware": spec["firmware"],
            "output_filename": spec["filename"],
            "sha256": spec["sha256"], "bytes": len(data), "decoded_sha256": sha256(decoded),
            "rtos_bytes": end - start, "compressed_frames": len(frames),
            "camera_installed_firmware": "REQUIRES_USER_CONFIRMATION",
            "firmware_generated": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("firmware", type=Path)
    args = parser.parse_args()
    try:
        print(json_bytes(inspect_firmware(args.firmware)).decode(), end="")
    except (OSError, ValueError, KeyError, struct.error) as error:
        parser.exit(2, str(error) + "\n")


if __name__ == "__main__":
    main()
