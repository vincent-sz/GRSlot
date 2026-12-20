# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Export a verified local selection and six slot defaults."""
import argparse
from pathlib import Path
import tempfile

from native_profile import json_bytes, read_json, require, sha256
from verify_assets import ROOT, validate_selection, verify_assets


def prepare(output, selected=None, slots=None):
    output = Path(output).resolve()
    require(not output.is_relative_to(ROOT) and not output.exists(), "Choose a new directory outside the repository")
    verify_assets()
    library = read_json(ROOT / "assets/library.json")
    if selected is not None:
        library["selected"] = selected
    if slots is not None:
        library["defaults"] = slots
    validate_selection(library)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        stage = Path(folder) / "export"
        stage.mkdir()
        for film in library["films"]:
            profile = Path(film["profile"])
            paths = [profile.with_name(name) for name in film["files"]]
            for relative in paths + [Path(film["icon"])]:
                require((ROOT / relative).resolve().is_relative_to(ROOT / "assets")
                        and not relative.is_absolute() and ".." not in relative.parts, "Invalid export path")
                target = stage / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((ROOT / relative).read_bytes())
        manifest = json_bytes(library)
        (stage / "library.json").write_bytes(manifest)
        receipt = verify_assets(stage)
        receipt["library_sha256"] = sha256(manifest)
        stage.rename(output)
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--select", nargs="+", type=int)
    parser.add_argument("--slots", nargs=6, type=int)
    args = parser.parse_args()
    try:
        print(json_bytes(prepare(args.output, args.select, args.slots)).decode(), end="")
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
