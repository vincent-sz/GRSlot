# SPDX-License-Identifier: GPL-2.0-only
"""OwnFit V2 perceptual fit and preview for the GR III continuous forward model."""

import colorsys
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import random
import re
import sys

import numpy as np
from scipy.interpolate import CubicSpline
from scipy.optimize import least_squares
from PIL import Image, ImageCms, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from native_profile import NATIVE_B, encode_profile, json_bytes, sha256
from studio_contract import MAX_CUBE_BYTES

# Measured GR III 2.10 neutral Base256 table used by the OwnFit V2 reference.
BASE = np.array([
    0, 1398, 2640, 3755, 4776, 5693, 6457, 7107, 7670, 8166, 8605, 9000, 9359, 9687, 9988, 10268,
    10528, 10770, 10999, 11213, 11416, 11608, 11791, 11965, 12131, 12289, 12440, 12587, 12726, 12861, 12990, 13113,
    13230, 13340, 13445, 13544, 13640, 13730, 13816, 13899, 13977, 14052, 14124, 14194, 14261, 14324, 14386, 14444,
    14500, 14555, 14608, 14658, 14707, 14754, 14800, 14844, 14886, 14927, 14967, 15005, 15042, 15078, 15113, 15146,
    15180, 15211, 15242, 15272, 15302, 15329, 15357, 15384, 15409, 15435, 15459, 15484, 15507, 15529, 15552, 15573,
    15594, 15615, 15634, 15653, 15672, 15691, 15709, 15726, 15744, 15760, 15776, 15792, 15808, 15823, 15838, 15852,
    15866, 15881, 15894, 15907, 15920, 15933, 15946, 15958, 15969, 15981, 15992, 16004, 16014, 16025, 16035, 16045,
    16055, 16066, 16075, 16084, 16094, 16102, 16111, 16120, 16129, 16137, 16145, 16153, 16161, 16168, 16176, 16183,
    16191, 16198, 16205, 16212, 16218, 16225, 16231, 16238, 16244, 16250, 16257, 16262, 16268, 16274, 16279, 16285,
    16290, 16295, 16300, 16305, 16310, 16315, 16321, 16325, 16330, 16334, 16339, 16343, 16347, 16352, 16356, 16360,
    16364, 16368, 16371, 16375, 16379, 16382, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384,
    16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384,
    16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384,
    16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384,
    16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384,
    16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384, 16384,
])
K = 7.8 / .18
GAMMA_X = np.arange(256)
OFF_DIAGONAL = ~np.eye(3, dtype=bool)
CSP = np.array(NATIVE_B)
CSP_INVERSE = np.linalg.inv(CSP)
LAB_XYZ = np.array([[.4124564, .3575761, .1804375],
                    [.2126729, .7151522, .0721750],
                    [.0193339, .1191920, .9503041]])
FILES = {'m1': 'M1_Q13_s16.bin', 'curves': 'RGB_GAMMA_u16.bin',
         'm2': 'M2_NATIVE_CSP_Q13_s32.bin'}
SKIN = ((.93, .78, .69), (.85, .67, .56), (.76, .57, .45), (.58, .40, .30))


# Sampling from the Darkslide port by LiorMoment of idontknownihil's
# gr3-film-mods (MIT, see licenses/GR3_FILM_MODS_LICENSE.txt).
def srgb_decode(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _luma(lin):
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def samples(seed=1, randoms=1500):
    """Scene-linear samples and weights: neutrals dominate so greys stay grey."""
    rng = random.Random(seed)
    L, w = [], []
    for i in range(200):
        v = 0.18 * 2.0 ** (-7 + 11.5 * i / 199)
        L.append((v, v, v)); w.append(450.0)
    for h in range(24):
        for s in (0.3, 0.6, 0.9):
            lin = [srgb_decode(c) for c in colorsys.hsv_to_rgb(h / 24, s, 1.0)]
            y = _luma(lin)
            for ev in (-2, -1, 0, 1, 2):
                k = 0.15 * 2.0 ** ev / y
                L.append(tuple(c * k for c in lin)); w.append(8.0)
    for tone in SKIN:
        lin = [srgb_decode(c) for c in tone]
        y = _luma(lin)
        for ev in (-2, -1, 0, 1, 2):
            k = 0.18 * 2.0 ** ev / y
            L.append(tuple(c * k for c in lin)); w.append(30.0)
    for _ in range(randoms):
        k = 2.0 ** rng.uniform(-4, 2) * 0.6
        L.append(tuple(rng.random() ** 2.2 * k for _ in range(3))); w.append(4.0)
    return L, w


def M_from(p):
    """Six off-diagonal terms -> 3x3 with rows summing to 1 (white preserved)."""
    M = [[0.0] * 3 for _ in range(3)]
    for r in range(3):
        o = [j for j in range(3) if j != r]
        M[r][o[0]], M[r][o[1]] = p[2 * r], p[2 * r + 1]
        M[r][r] = 1 - p[2 * r] - p[2 * r + 1]
    return M


def quantize_post_q512(C):
    """Round to Q512 and repair each diagonal so rows sum to exactly 512 (cca1_fit)."""
    Q = [[int(round(v * 512)) for v in row] for row in C]
    for r in range(3):
        Q[r][r] += 512 - sum(Q[r])
    if any(abs(v) >= 2048 for row in Q for v in row):
        raise ValueError("post-curve matrix too large")
    return Q


def packed_params(files):
    m1 = np.frombuffer(files[FILES['m1']], '<i2').reshape(3, 3).astype(np.int64)
    gamma = np.frombuffer(files[FILES['curves']], '<u2').reshape(3, 256).astype(np.int64)
    m2 = np.frombuffer(files[FILES['m2']], '<i4').reshape(3, 3).astype(np.int64)
    coeff = (m2 @ CSP + 4096) // 8192
    return m1, gamma, m2, coeff


def lab(rgb):
    rgb = np.clip(rgb, 0, 1)
    linear = np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)
    xyz = linear @ LAB_XYZ.T / [.95047, 1, 1.08883]
    x, y, z = np.where(xyz > 216 / 24389, np.cbrt(xyz),
                       (24389 / 27 * xyz + 16) / 116).T
    return np.column_stack((116 * y - 16, 500 * (x - y), 200 * (y - z)))


def delta_e(lab_a, lab_b):
    """Vector form of the vendor CIEDE2000 objective."""
    l1, a1, b1 = lab_a.T
    l2, a2, b2 = lab_b.T
    c = (np.hypot(a1, b1) + np.hypot(a2, b2)) / 2
    g = .5 * (1 - np.sqrt(c**7 / (c**7 + 25**7)))
    a1, a2 = a1 * (1 + g), a2 * (1 + g)
    c1, c2 = np.hypot(a1, b1), np.hypot(a2, b2)
    h1 = np.degrees(np.arctan2(b1, a1)) % 360
    h2 = np.degrees(np.arctan2(b2, a2)) % 360
    both = (c1 * c2) != 0
    dh = np.where(both, (h2 - h1 + 180) % 360 - 180, 0)
    dh_term = 2 * np.sqrt(c1 * c2) * np.sin(np.radians(dh / 2))
    hsum = h1 + h2
    hm = np.where(abs(h1 - h2) <= 180, hsum / 2,
                  np.where(hsum < 360, (hsum + 360) / 2, (hsum - 360) / 2))
    hm = np.where(both, hm, hsum)
    t = (1 - .17 * np.cos(np.radians(hm - 30)) + .24 * np.cos(np.radians(2 * hm))
         + .32 * np.cos(np.radians(3 * hm + 6)) - .20 * np.cos(np.radians(4 * hm - 63)))
    lm, cm = (l1 + l2) / 2 - 50, (c1 + c2) / 2
    sl = 1 + .015 * lm**2 / np.sqrt(20 + lm**2)
    sc, sh = 1 + .045 * cm, 1 + .015 * cm * t
    rt = -2 * np.sqrt(cm**7 / (cm**7 + 25**7)) * np.sin(np.radians(60 * np.exp(-((hm - 275) / 25)**2)))
    dl, dc, dh_term = (l2 - l1) / sl, (c2 - c1) / sc, dh_term / sh
    return np.sqrt(np.maximum(0, dl**2 + dc**2 + dh_term**2 + rt * dc * dh_term))


def predict(base, m1, gamma, post, linear):
    index = np.interp(K * (linear @ m1.T), GAMMA_X, base) / 64
    rgb = np.column_stack([np.interp(x, GAMMA_X, curve) for x, curve in zip(index.T, gamma)])
    return np.clip(rgb @ post.T, 0, 1)


def optimize(base, target, m1, gamma, post, controls, neutral_weight, tail_weight):
    # The spline only parameterizes the correction. Firmware stores every resulting sample.
    control_x = np.linspace(0, 1, controls) ** 1.65 * 255
    spline = CubicSpline(control_x, np.eye(controls), bc_type='natural')(GAMMA_X)
    linear, weights = samples(seed=1, randoms=1100)
    levels = np.r_[0, np.geomspace(.0001, .018, 24), np.linspace(.65, 1.25, 24)]
    linear = np.vstack((linear, np.repeat(levels[:, None], 3, axis=1)))
    weights = np.r_[np.array(weights[:200]) * neutral_weight / 450,
                    weights[200:], np.full(len(levels), neutral_weight)]
    goal = lab(target(linear))
    critical = np.repeat(np.array([0, .002, .01, .02, .18, .60, .85, 1.])[:, None], 3, axis=1)
    critical_goal = lab(target(critical))
    rich = slice(200, 560)
    target_chroma = np.linalg.norm(goal[rich, 1:], axis=1)
    scale = np.sqrt(weights)

    def unpack(values):
        first = np.array(M_from(values[:6]))
        second = np.array(M_from(values[6:12]))
        curve = gamma + values[12:].reshape(3, controls) @ spline.T
        curve = np.maximum.accumulate(np.clip(curve, 0, 16383 / 16384), axis=1)
        return first, curve, second

    def residual(values):
        first, curve, second = unpack(values)
        rgb = predict(base, first, curve, second, linear)
        # Penalize curvature changes and enforce a margin below the signed9 CSP limit.
        csp = CSP @ second
        excess = np.maximum(np.abs(csp) - 253, 0)
        actual = lab(rgb)
        critical_lab = lab(predict(base, first, curve, second, critical))
        chroma = np.linalg.norm(actual[rich, 1:], axis=1)
        errors = delta_e(actual, goal)
        return np.r_[scale * errors,
                     tail_weight * np.maximum(errors - 6, 0),
                     (critical_lab - critical_goal).ravel() * 2.2,
                     .35 * (chroma - target_chroma),
                     160 * np.diff(curve, n=2, axis=1).ravel(), 100 * excess.ravel(),
                     100 * np.maximum(np.abs(first).sum(axis=1) - 3.99, 0)]

    initial = np.r_[m1[OFF_DIAGONAL], post[OFF_DIAGONAL], np.zeros(3 * controls)]
    limit = np.r_[np.full(12, 1.3), np.full(3 * controls, .65)]
    result = least_squares(residual, initial, bounds=(-limit, limit), diff_step=1e-5,
                           max_nfev=65, ftol=2e-6, loss='soft_l1', f_scale=2)
    return unpack(result.x)


def safety(m1, gamma, m2, coeff):
    # Signed 32-bit worst-case MAC for all three unsigned16 M1 operands.
    m1_mac = np.abs(m1).sum(axis=1) * 65535 + 4096
    csp_mac = np.abs(m2).sum(axis=1) * 150 + 4096
    steps = np.diff(gamma, axis=1)
    return dict(m1_s16=bool(np.all((-32768 <= m1) & (m1 <= 32767))),
                m1_q13_row_sums=m1.sum(axis=1).tolist(),
                m1_u16_input_max_mac=int(m1_mac.max()), m1_accumulator_s32=bool(np.all(m1_mac < 2**31)),
                gamma_u14=bool(np.all((0 <= gamma) & (gamma <= 16383))),
                gamma_monotone=bool(np.all(steps >= 0)),
                gamma_max_step=int(steps.max()),
                gamma_max_step_change=int(np.abs(np.diff(steps, axis=1)).max()),
                csp_s9=bool(np.all((-256 <= coeff) & (coeff <= 255))),
                csp_max_mac=int(csp_mac.max()), csp_accumulator_s32=bool(np.all(csp_mac < 2**31)))


def evaluation_samples(target):
    linear, _ = samples(seed=7, randoms=800)
    linear = np.asarray(linear)
    neutral = np.array([0, .002, .01, .02, .18, .60, .85, 1., 2.])
    sat = linear[200:560].reshape(24, 3, 5, 3)[:, -1].reshape(-1, 3)
    blocks = (linear, np.repeat(neutral[:, None], 3, axis=1), sat)
    return neutral, [(x, target(x)) for x in blocks]


def metrics(base, files, samples):
    m1, gamma, m2, coeff = packed_params(files)
    levels, blocks = samples
    predicted = [(predict(base, m1 / 8192, gamma / 16384, CSP_INVERSE @ coeff, x), y)
                 for x, y in blocks]
    (rgb, goal), (neutral_rgb, neutral_goal), (saturated, saturated_goal) = predicted
    linear_lab, goal_lab = lab(rgb), lab(goal)
    neutral_labs, neutral_goal_labs = lab(neutral_rgb), lab(neutral_goal)
    saturation, saturation_goal = lab(saturated), lab(saturated_goal)
    errors = delta_e(linear_lab, goal_lab)
    chroma = np.linalg.norm(saturation[:, 1:], axis=1)
    target_chroma = np.linalg.norm(saturation_goal[:, 1:], axis=1)
    neutral_de = delta_e(neutral_labs, neutral_goal_labs)
    neutral = [dict(linear_input=float(level), rgb=actual.tolist(), cube_rgb=expected.tolist(),
                    lstar=float(actual_l[0]), target_lstar=float(expected_l[0]), de00=float(de))
               for level, actual, expected, actual_l, expected_l, de in
               zip(levels, neutral_rgb, neutral_goal, neutral_labs, neutral_goal_labs, neutral_de)]
    tone = {}
    for name, low, high in [('shadow', 0, 3), ('highlight', 5, 7)]:
        actual = neutral_labs[high, 0] - neutral_labs[low, 0]
        expected = neutral_goal_labs[high, 0] - neutral_goal_labs[low, 0]
        tone[name] = dict(lstar_span=float(actual), target_lstar_span=float(expected),
                          absolute_error=float(abs(actual - expected)))
    return dict(de_mean=float(errors.mean()), de_p95=float(np.quantile(errors, .95)),
                de_max=float(errors.max()), grey_de_mean=float(errors[:200].mean()),
                lstar_mean_abs_error=float(np.abs(linear_lab[:, 0] - goal_lab[:, 0]).mean()),
                sat_chroma_mean=float(chroma.mean()), sat_target_chroma_mean=float(target_chroma.mean()),
                sat_chroma_mae=float(np.abs(chroma - target_chroma).mean()),
                sat_chroma_bias=float((chroma - target_chroma).mean()),
                sat_de_mean=float(delta_e(saturation, saturation_goal).mean()),
                neutral_samples=neutral, tone_spans=tone, safety=safety(m1, gamma, m2, coeff))


def quantized_profile(m1, gamma, post, provenance, uid):
    look = np.rint(m1 * 8192).astype(np.int64)
    look[np.diag_indices(3)] += 8192 - look.sum(axis=1)
    return dict(schema=1, id=f'own-fit-{uid}', model='GR III', firmware='2.10',
                look_matrix_q13=look.tolist(), curves_u14=np.rint(gamma * 16384).astype(int).tolist(),
                post_matrix_q512=quantize_post_q512(post), provenance=provenance,
                native_effect_verified=False)


class CubeValidationError(ValueError):
    pass


@dataclass(frozen=True)
class CubeData:
    size: int
    rows: np.ndarray
    source_sha256: str

    def apply(self, rgb):
        """Vector tetrahedral interpolation, with red changing fastest on disk."""
        scaled = np.clip(rgb, 0, 1) * (self.size - 1)
        floor = np.minimum(scaled.astype(np.intp), self.size - 2)
        fraction = scaled - floor
        axes = np.argsort(-fraction, axis=1, kind='stable')
        weights = np.take_along_axis(fraction, axes, axis=1)
        strides = np.array([1, self.size, self.size**2])
        start = floor @ strides
        offsets = np.cumsum(strides[axes], axis=1)
        vertices = self.rows[start[:, None] + offsets]
        low = self.rows[start]
        return (low + weights[:, :1] * (vertices[:, 0] - low)
                + weights[:, 1:2] * (vertices[:, 1] - vertices[:, 0])
                + weights[:, 2:] * (vertices[:, 2] - vertices[:, 1]))


OTHER_SPACE = re.compile(
    r'(?<![^\W_])(?:ACES(?:cc|cct|cg|2065[-_ ]?1)?|ADX(?:10|16)?|DWG|'
    r'(?:S|F|V|C)[_ -]?Log(?:2C|[123])?|LogC[34]?|DaVinci[_ -]+Wide[_ -]+Gamut|'
    r'ARRI[_ -]+Wide[_ -]+Gamut|Rec[._ -]?20(?:20|2100)|Display[_ -]?P3|'
    r'Cineon|REDLogFilm|Log3G10|N[_ -]?Log|D[_ -]?Log(?:[_ -]?M)?)(?![^\W_])', re.I)
SPACE_FIELDS = re.compile(
    r'["\']?(input|output)[_ -]?(?:colou?r[_ -]?)?space["\']?\s*[:=]?\s*'
    r'(?:"([^"]+)"|\'([^\']+)\'|([^#,;}]+))', re.I)
SRGB_SPACE = re.compile(r'sRGB|IEC\s*61966-2-1|Darkslide[_ -]sRGB', re.I)
SRGB_BAKE = re.compile(
    r'input\s*/\s*output\s*[:=]\s*(?:display-referred\s+)?(?:Darkslide[_ -])?sRGB'
    r'(?:\s*;\s*inverse ACES 2\.0 input baseline)?\.?', re.I)
SOURCE_COMMENT = re.compile(
    r'(?:(?:original\s+)?source(?:[ _-](?:metadata|sha256|interpolation))?\s*:|'
    r'(?:converted|derived) from\b|(?:ACEScc|ACES) source look\b)', re.I)
SIZE_FIELDS = {'LUT_3D_SIZE', 'DOMAIN_MIN', 'DOMAIN_MAX', 'LUT_3D_INPUT_RANGE'}


def invalid_cube(detail):
    return CubeValidationError(
        f'{detail}。请先把 LUT 转换为 sRGB 输入和输出再导入。 '
        'Convert the LUT to sRGB input and output before importing.')


def _cube_bytes(source):
    if isinstance(source, bytes):
        return source
    if isinstance(source, Path) or (
            isinstance(source, str) and '\n' not in source and '\r' not in source
            and source.lower().endswith('.cube')):
        path = Path(source)
        with path.open('rb') as stream:
            return stream.read(MAX_CUBE_BYTES + 1)
    return source.encode('utf-8')


def _check_colorspace(text, source_comment=False):
    for hit in OTHER_SPACE.finditer(text):
        if source_comment and hit[0].lower().startswith('aces'):
            continue
        raise invalid_cube(f'检测到非 sRGB 色彩空间 {hit[0]} / Non-sRGB color space {hit[0]}')
    if not source_comment:
        for match in SPACE_FIELDS.finditer(text):
            name = next(value for value in match.groups()[1:] if value is not None).strip()
            if not SRGB_SPACE.fullmatch(name):
                raise invalid_cube(f'检测到非 sRGB 色彩空间 {name} / Non-sRGB color space')


def _check_cube_colorspace(metadata):
    # Source notes may precede the declarations for the baked LUT.
    srgb_directions = set()
    for line, comment, in_header in metadata:
        if not in_header:
            continue
        if (comment and SRGB_BAKE.fullmatch(line)) or re.fullmatch(
                r'TITLE\s+"(?:.*[ _-])?(?:sRGB display bake|Darkslide[_ -]sRGB)"', line, re.I):
            srgb_directions.update(('input', 'output'))
        field = SPACE_FIELDS.match(line)
        if field:
            name = next(value for value in field.groups()[1:] if value is not None).strip()
            if SRGB_SPACE.fullmatch(name):
                srgb_directions.add(field[1].lower())

    for line, comment, in_header in metadata:
        if comment and in_header and SRGB_BAKE.fullmatch(line):
            continue
        source_comment = (comment and in_header and srgb_directions == {'input', 'output'}
                          and SOURCE_COMMENT.match(line))
        _check_colorspace(line, source_comment)


def _check_log_signature(cube):
    # Only reject a close, neutral match to a published log-encoding shape.
    # Arbitrary creative transforms cannot be assigned a color space by numbers alone.
    if cube.size < 9:
        return
    nodes = np.linspace(0, 1, cube.size)
    x = nodes[nodes >= .025]
    values = cube.apply(np.repeat(x[:, None], 3, axis=1))
    if np.max(np.ptp(values, axis=1)) > .008:
        return
    acescc = (np.log2(x) + 9.72) / 17.52
    slog3 = (420 + np.log10((x + .01) / .19) * 261.5) / 1023
    vlog = .241514 * np.log10(x + .00873) + .598206
    logc3 = .247190 * np.log10(5.555556 * x + .052272) + .385537
    for label, signature in (('ACEScc', acescc), ('S-Log3', slog3),
                             ('V-Log', vlog), ('LogC3', logc3)):
        if np.max(np.abs(values - signature[:, None])) < .012:
            raise invalid_cube(f'检测到典型 {label} 曲线 / Detected {label} encoding curve')


def validate_cube_srgb(cube_path_or_text):
    raw = _cube_bytes(cube_path_or_text)
    if not raw or len(raw) > MAX_CUBE_BYTES:
        raise invalid_cube('CUBE 为空或过大 / Empty or oversized CUBE')
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeError as error:
        raise invalid_cube('文件不是 UTF-8 CUBE 文本 / Expected UTF-8 CUBE text') from error
    size = None
    headers = {}
    metadata = []
    data = []
    for number, line in enumerate(text.splitlines(), 1):
        title = re.fullmatch(r'\s*(TITLE\s+"[^"]*")\s*(?:#(.*))?', line, re.I)
        if title:
            content, comment = title[1], title[2]
        else:
            content, _, comment = line.partition('#')
        tokens = content.split()
        if comment:
            if data:
                _check_colorspace(comment)
            else:
                in_header = (not tokens or tokens[0].upper() in SIZE_FIELDS or title
                             or SPACE_FIELDS.match(content.strip()))
                metadata.append((comment.strip(), True, in_header))
        if not tokens:
            continue
        key = tokens[0].upper()
        if key == 'TITLE':
            if data or key in headers or not re.fullmatch(r'TITLE\s+"[^"]*"', content.strip(), re.I):
                raise invalid_cube(f'第 {number} 行 TITLE 无效 / Invalid TITLE on line {number}')
            metadata.append((content.strip(), False, True))
            headers[key] = None
            continue
        if key in SIZE_FIELDS:
            if data or key in headers:
                raise invalid_cube(f'第 {number} 行头部位置或重复项无效 / Invalid or duplicate header')
            try:
                if key == 'LUT_3D_SIZE':
                    if len(tokens) != 2 or not re.fullmatch(r'\d{1,2}', tokens[1]):
                        raise ValueError
                    size = int(tokens[1])
                    if not 2 <= size <= 65:
                        raise ValueError
                    headers[key] = size
                else:
                    values = tuple(map(float, tokens[1:]))
                    expected = {'DOMAIN_MIN': (0.,) * 3, 'DOMAIN_MAX': (1.,) * 3,
                                'LUT_3D_INPUT_RANGE': (0., 1.)}
                    if values != expected[key]:
                        raise ValueError
                    headers[key] = values
            except ValueError as error:
                raise invalid_cube(f'第 {number} 行网格或定义域无效 / Unsupported grid or domain') from error
            continue
        if re.match(r'^(?:INPUT|OUTPUT)[_ -]', key) and SPACE_FIELDS.search(content):
            if data or key in headers:
                raise invalid_cube('色彩空间声明顺序或重复项无效 / Invalid color space declaration')
            metadata.append((content.strip(), False, True))
            headers[key] = None
            continue
        if not data:
            _check_cube_colorspace(metadata)
        if key.startswith('LUT_1D') or size is None or len(tokens) != 3 or len(data) >= size**3:
            raise invalid_cube(f'第 {number} 行不是有效的 3D LUT 数据 / Invalid 3D LUT row')
        try:
            values = tuple(map(float, tokens))
        except ValueError as error:
            raise invalid_cube(f'第 {number} 行数值无效 / Invalid number on line {number}') from error
        if not all(-1e-6 <= value <= 1 + 1e-6 for value in values):
            raise invalid_cube(f'第 {number} 行超出 sRGB 值域 0–1 / Output outside sRGB range 0–1')
        data.append(values)
    if size is None or len(data) != size**3:
        raise invalid_cube('3D LUT 网格缺行 / Incorrect 3D LUT row count')
    if ('DOMAIN_MIN' in headers) != ('DOMAIN_MAX' in headers):
        raise invalid_cube('DOMAIN_MIN 与 DOMAIN_MAX 必须成对 / Incomplete DOMAIN declaration')
    if 'LUT_3D_INPUT_RANGE' in headers and 'DOMAIN_MIN' in headers:
        raise invalid_cube('重复声明定义域 / Duplicate domain declaration')
    rows = np.clip(np.asarray(data), 0, 1)
    rows.flags.writeable = False
    cube = CubeData(size, rows, sha256(raw))
    _check_log_signature(cube)
    return cube


def _linear(rgb):
    return np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)


def _srgb(linear):
    rgb = np.clip(linear, 0, 1)
    return np.where(rgb <= .0031308, rgb * 12.92, 1.055 * rgb ** (1 / 2.4) - .055)


def _initial_fit(target):
    # Arbitrary CUBEs have no previous Darkslide fit. Start with the sampled
    # neutral response inverted through Base256, then let the joint fit tune it.
    levels = np.linspace(0, 1.25, 4096)
    indices = np.interp(K * levels, GAMMA_X, BASE) / 64
    neutral = target(np.repeat(levels[:, None], 3, axis=1))
    curve = np.array([np.interp(GAMMA_X, indices, channel) for channel in neutral.T])
    curve = np.maximum.accumulate(np.clip(curve, 0, 16383 / 16384), axis=1)
    return np.eye(3), curve, np.eye(3)


def fit_srgb_cube(cube_path_or_text, progress_cb=None):
    """Return a native profile, encoded files, and quantized-model metrics."""
    progress = progress_cb or (lambda _percent: None)
    progress(0)
    cube = (cube_path_or_text if isinstance(cube_path_or_text, CubeData)
            else validate_cube_srgb(cube_path_or_text))
    progress(10)

    def target(linear):
        return cube.apply(_srgb(linear))

    samples_to_check = evaluation_samples(target)
    initial = _initial_fit(target)
    provenance = dict(fitter='grslot-own-fit-v2', kind='own_fit', source_sha256=cube.source_sha256,
                      target_input_encoding='srgb', target_ev=0, absolute_exposure_calibrated=False)
    uid = cube.source_sha256[:20]
    initial_profile = quantized_profile(*initial, provenance, uid)
    initial_files = encode_profile(initial_profile)
    before = metrics(BASE, initial_files, samples_to_check)
    candidates = [(before, initial_profile, initial_files)]

    def fidelity(result):
        neutral = result['neutral_samples']
        return [abs(neutral[i]['lstar'] - neutral[i]['target_lstar']) for i in (0, 4, 7)] + [
            result['tone_spans'][name]['absolute_error'] for name in ('shadow', 'highlight')] + [
            result['sat_chroma_mae'], abs(result['sat_chroma_bias'])]

    baseline_errors = fidelity(before)
    tolerances = (.65, .65, .65, .85, .85, .45, .7)
    schedules = [(17, 35, 0), (25, 70, 0), (31, 130, 0), (17, 60, 1.5), (25, 100, 3)]
    for index, (controls, weight, tail) in enumerate(schedules):
        values = optimize(BASE, target, *initial, controls, weight, tail)
        for fraction in (1, .8, .6, .4, .2):
            mixed = [old + fraction * (new - old) for old, new in zip(initial, values)]
            try:
                profile = quantized_profile(*mixed, provenance, uid)
                files = encode_profile(profile)
            except ValueError:
                continue
            after = metrics(BASE, files, samples_to_check)
            safe = after['safety']
            if all(safe[key] for key in ('m1_s16', 'm1_accumulator_s32', 'gamma_u14',
                                         'gamma_monotone', 'csp_s9', 'csp_accumulator_s32')):
                candidates.append((after, profile, files))
        progress(10 + 16 * (index + 1))
    def score(candidate):
        result = candidate[0]
        errors = fidelity(result)
        penalty = sum(max(0, error - old - tolerance)
                      for error, old, tolerance in zip(errors, baseline_errors, tolerances))
        return (result['de_mean'] + .12 * result['de_p95'] + .10 * result['grey_de_mean']
                + .055 * result['de_max'] + .09 * sum(errors) + .20 * penalty)

    after, profile, files = min(candidates, key=score)
    mean, p95 = after['de_mean'], after['de_p95']
    result = dict(mean_de00=mean, p95_de00=p95, max_de00=after['de_max'],
                  black_l_err=fidelity(after)[0], midgray_l_err=fidelity(after)[1],
                  sat_c_err=after['sat_chroma_mae'],
                  rating='贴近原 LUT' if mean < 2 and p95 < 5 else '有可见偏差' if mean < 5 else '偏差较大',
                  details=after)
    progress(100)
    return dict(profile=profile, files={**files, 'profile.json': json_bytes(profile)}, metrics=result)


def render_comparison_preview(cube_data, fitted_profile, image_bytes=None):
    """Render the source, reference LUT and quantized GR III model at the same size."""
    if image_bytes is None:
        image_bytes = (Path(__file__).parent / 'web/assets/sample-preview.jpg').read_bytes()
    try:
        source = Image.open(BytesIO(image_bytes), formats=('JPEG', 'PNG'))
    except Image.DecompressionBombError as error:
        raise ValueError('JPEG 或 PNG 尺寸过大。') from error
    with source:
        if source.width * source.height > 50_000_000:
            raise ValueError('请选择尺寸不超过 5000 万像素的 JPEG 或 PNG。')
        image = ImageOps.exif_transpose(source)
        icc = image.info.get('icc_profile')
        if icc:
            try:
                image = ImageCms.profileToProfile(image, BytesIO(icc), ImageCms.createProfile('sRGB'),
                                                  outputMode='RGB')
            except ImageCms.PyCMSError as error:
                raise ValueError('图片内嵌色彩配置无法读取。') from error
        else:
            image = image.convert('RGB')
        image.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
        rgb = np.array(image).reshape(-1, 3) / 255
    m1, gamma, _, coeff = packed_params(encode_profile(fitted_profile))
    post = CSP_INVERSE @ coeff
    buffer = BytesIO()
    image.save(buffer, format='JPEG', quality=90, exif=b'')
    outputs = {'source': buffer.getvalue()}
    for name, processor in (
        ('original', cube_data.apply),
        ('fitted', lambda pixels: predict(BASE, m1 / 8192, gamma / 16384, post, _linear(pixels))),
    ):
        chunks = [processor(rgb[start:start + 65536]) for start in range(0, len(rgb), 65536)]
        pixels = np.rint(np.concatenate(chunks) * 255).astype(np.uint8)
        buffer = BytesIO()
        Image.frombytes('RGB', image.size, pixels.tobytes()).save(buffer, format='JPEG', quality=90)
        outputs[name] = buffer.getvalue()
    return outputs
