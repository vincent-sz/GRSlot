# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Read bounded, display-referred RGB grids in file order."""
import re

MAX_CUBE = 8 << 20
USER_ID = re.compile(r"user_lut_[0-9a-f]{12}\Z")


class FilmLutError(ValueError):
    """Malformed or unsupported grid."""


def parse_cube(data):
    if not isinstance(data, bytes) or not 1 <= len(data) <= MAX_CUBE:
        raise FilmLutError("Expected 1 byte to 8 MiB of CUBE data")
    try:
        lines = data.decode("utf-8-sig").splitlines()
    except UnicodeDecodeError as exc:
        raise FilmLutError("Expected UTF-8 CUBE text") from exc
    title = ""
    edge = 0
    grid = []
    limits = {"DOMAIN_MIN": 0, "DOMAIN_MAX": 1}
    for index, line in enumerate(lines, 1):
        fields = line.partition("#")[0].split()
        if not fields:
            continue
        keyword = fields[0].upper()
        if keyword == "TITLE":
            title = line.strip()[5:].strip().strip('"')[:80]
            continue
        if keyword == "LUT_3D_SIZE":
            if edge or len(fields) != 2 or not re.fullmatch(r"[0-9]{1,3}", fields[1]):
                raise FilmLutError(f"Invalid grid declaration at line {index}")
            edge = int(fields[1])
            if not 2 <= edge <= 65:
                raise FilmLutError("Grid edge outside 2..65")
            continue
        try:
            rgb = tuple(map(float, fields[1:] if keyword in limits else fields))
        except ValueError as exc:
            raise FilmLutError(f"Unsupported CUBE record at line {index}") from exc
        if keyword in limits:
            if rgb != (limits[keyword],) * 3:
                raise FilmLutError("Expected unit RGB domain")
        elif len(rgb) == 3 and all(-.5 <= channel <= 1.5 for channel in rgb) and len(grid) < 65**3:
            grid.append(rgb)
        else:
            raise FilmLutError(f"Invalid RGB sample at line {index}")
    if not edge or len(grid) != edge**3:
        raise FilmLutError("Grid dimensions disagree with sample count")
    return title, edge, grid
