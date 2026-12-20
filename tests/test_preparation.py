# SPDX-License-Identifier: LicenseRef-MITNC-1.0
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from native_profile import encode_profile, read_json
from cube_reader import parse_cube, FilmLutError
from prepare_library import prepare
from container_codec import resolve_firmware_path
from check_firmware import inspect_firmware
from verify_assets import verify_assets


class PreparationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.profile = read_json(ROOT / "assets/presets/c200/profile.json")

    def test_verified_export(self):
        folder = self.folder / "local"
        slots = [5, 8, 9] * 2
        receipt = prepare(folder, [5, 8, 9], slots)
        self.assertEqual(receipt["selected"], 3)
        self.assertEqual(read_json(folder / "library.json")["defaults"], slots)
        with self.assertRaises(ValueError):
            prepare(folder)
        (folder / "assets/presets/c200/M1_Q13_s16.bin").write_bytes(b"invalid")
        with self.assertRaises(ValueError):
            verify_assets(folder)

    def test_invalid_selection(self):
        for selected in ([5], [5, 5], [999], []):
            with self.assertRaises(ValueError):
                prepare(self.folder / "bad", selected, [8]*6)
            self.assertFalse((self.folder / "bad").exists())
        with self.assertRaises(ValueError):
            prepare(ROOT / "private-test")

    def test_cube_domain_size_and_numbers(self):
        grid = b"LUT_3D_SIZE 2\n" + b"0 0 1\n"*8
        self.assertEqual(parse_cube(grid), ("", 2, [(0, 0, 1)]*8))
        for bad in (grid[:-3], grid + grid, b"DOMAIN_MAX 2 1 1\n"+grid,
                    grid.replace(b"0", b"nan"), grid.replace(b"0", b"2"), b""):
            with self.assertRaises(FilmLutError):
                parse_cube(bad)

    def test_all_curated_assets_encode_exactly(self):
        self.assertEqual(verify_assets()["films"], 59)

    def test_bool_in_integer_matrix_rejected(self):
        self.profile["look_matrix_q13"][0][0] = True
        with self.assertRaises(ValueError):
            encode_profile(self.profile)

    def test_nonfinite_and_duplicate_json_rejected(self):
        for content in ('{"a": NaN}', '{"a": 1e999}', '{"a": 1, "a": 2}'):
            file = self.folder / "bad.json"
            file.write_text(content)
            with self.assertRaises(ValueError):
                read_json(file)

    def test_invalid_firmware_rejected(self):
        file = self.folder / "fwdc239b.bin"
        file.write_bytes(b"modified or wrong model")
        with self.assertRaisesRegex(ValueError, "exact official"):
            inspect_firmware(file)

    def test_native_overflow_rejected(self):
        self.profile["post_matrix_q512"] = [[32767, -32255, 0]] * 3
        with self.assertRaises(ValueError):
            encode_profile(self.profile)

    @unittest.skipUnless(os.environ.get("GRSLOT_OFFICIAL_FIRMWARE"), "Set official input for container integration")
    def test_real_official_container(self):
        receipt = inspect_firmware(Path(os.environ["GRSLOT_OFFICIAL_FIRMWARE"]))
        self.assertEqual(receipt["status"], "PASS_OFFICIAL_INPUT_ONLY")
        self.assertEqual(receipt["model"], "GR III")
        self.assertEqual(receipt["output_filename"], "fwdc239b.bin")

    @unittest.skipUnless(os.environ.get("GRSLOT_OFFICIAL_GR3X_FIRMWARE"), "Set GR3X official input for container integration")
    def test_real_gr3x_official_container(self):
        receipt = inspect_firmware(Path(os.environ["GRSLOT_OFFICIAL_GR3X_FIRMWARE"]))
        self.assertEqual(receipt["status"], "PASS_OFFICIAL_INPUT_ONLY")
        self.assertEqual(receipt["model"], "GR IIIx")
        self.assertEqual(receipt["firmware"], "1.60")
        self.assertEqual(receipt["output_filename"], "fwdc243b.bin")

    def test_resolve_firmware_path_handles_models_and_conflicts(self):
        empty = self.folder / "empty"
        empty.mkdir()
        self.assertEqual(resolve_firmware_path(empty), empty / "fwdc239b.bin")

        gr3_dir = self.folder / "gr3"
        gr3_dir.mkdir()
        (gr3_dir / "fwdc239b.bin").write_bytes(b"a")
        self.assertEqual(resolve_firmware_path(gr3_dir), gr3_dir / "fwdc239b.bin")

        gr3x_dir = self.folder / "gr3x"
        gr3x_dir.mkdir()
        (gr3x_dir / "fwdc243b.bin").write_bytes(b"b")
        self.assertEqual(resolve_firmware_path(gr3x_dir), gr3x_dir / "fwdc243b.bin")

        both_dir = self.folder / "both"
        both_dir.mkdir()
        (both_dir / "fwdc239b.bin").write_bytes(b"a")
        (both_dir / "fwdc243b.bin").write_bytes(b"b")
        with self.assertRaisesRegex(ValueError, "both"):
            resolve_firmware_path(both_dir)


if __name__ == "__main__":
    unittest.main()
