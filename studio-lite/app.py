# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""GRSlot Studio Lite — local Film Library and six-slot project editor."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import base64
from contextlib import contextmanager
import fcntl
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
import re
from pathlib import Path
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time
from uuid import uuid4
from urllib.parse import parse_qs, urlsplit
from urllib.request import ProxyHandler, build_opener
import webbrowser
import zlib

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "scripts"))
from container_codec import OFFICIAL_MODELS, identify_official
from native_profile import encode_profile, parse_json
from native_library import (library_digest, project_title,
                            validate_native_library, validate_project_id)
from studio_contract import (FIRST_CUSTOM_UID, MAX_CUSTOM_UID, MAX_ISOLATED_FILMS, MAX_NOTES_UNITS,
                             MAX_SELECTED_FILMS, ProjectError, require)
DEFAULT_LIBRARY = ROOT.parent / "assets/library.json"
DEFAULT_ICON = ROOT.parent / "assets/icons/ui/category-all/icon.rgba"
INSTANCE_ID = hashlib.sha256(os.fsencode(ROOT)).hexdigest()
FINGERPRINT_FILES = (
    'app.py',
    'build_firmware.py',
    'web/app.js',
    'web/index.html',
    'web/style.css',
)


def _studio_code_fingerprint():
    digest = hashlib.sha256()
    for rel in FINGERPRINT_FILES:
        file_path = ROOT / rel
        if file_path.is_file():
            digest.update(rel.encode('utf-8'))
            digest.update(b'\0')
            digest.update(file_path.read_bytes())
            digest.update(b'\0')
    return digest.hexdigest()[:16]


CODE_FINGERPRINT = _studio_code_fingerprint()
CATEGORIES = {'kodak': 'Kodak', 'fujifilm': 'Fujifilm', 'digital': 'Digital', 'bw': '黑白', 'other': '其他', 'my-luts': '自定义'}
GROUPS = {'spk': 'Spektrafilm', 'spec': 'Spectral', 'additional': '补充预设', 'user-import': '自定义'}
FIT_INSTALL_COMMAND = 'pip install -r studio-lite/requirements-fit.txt'
FIT_MODULES = ('numpy', 'scipy', 'PIL')
PRE_FACTORY_LIBRARY = '79cedfc750151b9a1bc6be2c7140c4c2c3958f64b1c15b888eb01789620985cd'
PREVIOUS_PUBLIC_LIBRARY = '7016e980f4030954e5343889689e23bb56f0c55f729cc45226f5b6d412c10719'


def _can_import_unicorn(python_executable):
    if not python_executable:
        return False
    candidate = Path(python_executable)
    if not candidate.exists():
        return False
    try:
        # A venv and its base Python can share a binary but have different site-packages.
        result = subprocess.run(
            [str(candidate.absolute()), '-B', '-c',
             "import sys, unicorn; from unicorn import Uc, arm_const; "
             "sys.exit(unicorn.__version__ != '2.1.4')"],
            cwd=ROOT,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def detect_build_environment():
    has_clang = False
    try:
        has_clang = subprocess.run(
            ["xcrun", "--find", "clang"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
        ).returncode == 0
    except (OSError, subprocess.SubprocessError):
        has_clang = False

    candidates = [
        os.environ.get("GRSLOT_PYTHON"),
        sys.executable,
        str(ROOT.parent / ".venv/bin/python"),
        shutil.which("python3"),
    ]
    seen = set()
    builder_python = None
    for candidate in candidates:
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        if _can_import_unicorn(candidate):
            builder_python = str(Path(candidate).absolute())
            break

    return {
        "ready": bool(builder_python and has_clang),
        "has_unicorn": bool(builder_python),
        "has_clang": has_clang,
        "python": builder_python,
    }


def png_chunk(kind, data):
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))


def rgba_png(raw):
    require(len(raw) == 6400, '胶片图标必须是 40×40 RGBA。')
    rows = b''.join(b'\0' + raw[y * 160:(y + 1) * 160] for y in range(40))
    return b'\x89PNG\r\n\x1a\n' + png_chunk(b'IHDR', struct.pack('>IIBBBBB', 40, 40, 8, 6, 0, 0, 0)) + png_chunk(b'IDAT', zlib.compress(rows)) + png_chunk(b'IEND', b'')


def icon_scanlines(value):
    require(type(value) is str and value.startswith('data:image/png;base64,'), '请使用 PNG 图标。')
    try:
        data = base64.b64decode(value.split(',', 1)[1], validate=True)
    except (ValueError, base64.binascii.Error):
        raise ProjectError('图标数据无效。') from None
    require(len(data) <= 20000 and data[:8] == b'\x89PNG\r\n\x1a\n', '图标数据无效或过大。')
    position, kinds, compressed = 8, [], bytearray()
    while position < len(data):
        require(position + 12 <= len(data), 'PNG 图标不完整。')
        length = struct.unpack_from('>I', data, position)[0]
        end = position + 12 + length
        require(end <= len(data), 'PNG 图标不完整。')
        kind, content = data[position + 4:position + 8], data[position + 8:end - 4]
        require(kind in (b'IHDR', b'IDAT', b'IEND') and zlib.crc32(kind + content) == struct.unpack_from('>I', data, end - 4)[0], 'PNG 图标格式无效。')
        if kind == b'IHDR':
            require(not kinds and content == struct.pack('>IIBBBBB', 40, 40, 8, 6, 0, 0, 0), '请使用 40×40 RGBA 图标。')
        if kind == b'IDAT':
            require(kinds and kinds[-1] in (b'IHDR', b'IDAT'), 'PNG 图标顺序无效。')
            compressed.extend(content)
        kinds.append(kind)
        position = end
        if kind == b'IEND':
            require(length == 0 and end == len(data), 'PNG 图标结尾无效。')
            break
    require(kinds and kinds[0] == b'IHDR' and kinds[-1] == b'IEND' and b'IDAT' in kinds, 'PNG 图标缺少内容。')
    try:
        decoder = zlib.decompressobj()
        raw = decoder.decompress(compressed, 6441)
    except zlib.error:
        raise ProjectError('PNG 图标压缩数据无效。') from None
    require(len(raw) == 6440 and decoder.eof and not decoder.unused_data and all(raw[y * 161] <= 4 for y in range(40)), 'PNG 图标像素数据无效。')
    return raw


def icon_rgba(value):
    scanlines = icon_scanlines(value)
    pixels = bytearray()
    above = bytes(160)
    for start in range(0, len(scanlines), 161):
        mode = scanlines[start]
        row = bytearray(scanlines[start + 1:start + 161])
        if mode:
            for index, value in enumerate(row):
                left = row[index - 4] if index >= 4 else 0
                top = above[index]
                if mode == 1:
                    predictor = left
                elif mode == 2:
                    predictor = top
                elif mode == 3:
                    predictor = (left + top) // 2
                else:
                    upper_left = above[index - 4] if index >= 4 else 0
                    estimate = left + top - upper_left
                    predictor = min((left, top, upper_left), key=lambda pixel: abs(estimate - pixel))
                row[index] = (value + predictor) & 255
        pixels.extend(row)
        above = row
    return bytes(pixels)


def validate_metadata(values):
    require(type(values) is dict and set(values) <= {'name', 'category', 'icon', 'notes', 'icon_design'}, '胶片资料字段无效。')
    if 'name' in values:
        name = values['name']
        require(type(name) is str and name == name.strip() and 1 <= len(name) <= 32 and all(32 <= ord(c) < 127 for c in name), '名称需为 1–32 个英文、数字或常用英文符号。')
    if 'category' in values:
        require(type(values['category']) is str and values['category'] in CATEGORIES, '胶片分类无效。')
    if 'notes' in values:
        notes = values['notes']
        require(type(notes) is str and not any(c == '\0' or 0xD800 <= ord(c) <= 0xDFFF for c in notes) and len(notes.encode('utf-16-le')) // 2 <= MAX_NOTES_UNITS, '备注须为有效文字，最多 4000 字符。')
    if 'icon_design' in values:
        design = values['icon_design']
        colors = {'topInk', 'topFill', 'smallInk', 'mainInk', 'bodyFill', 'dividerFill', 'stripFill'}
        require('icon' in values and type(design) is dict and set(design) == colors | {'brand', 'small', 'main', 'divider', 'strip'}, '自定义图标设置无效。')
        for key, minimum, maximum in [('brand', 1, 10), ('small', 0, 10), ('main', 1, 6)]:
            value = design[key]
            require(type(value) is str and value == value.strip() and minimum <= len(value) <= maximum and re.fullmatch(r'[A-Za-z0-9 .&+\-]*', value), '图标文字格式无效。')
        require(all(type(design[key]) is str and re.fullmatch(r'#[0-9A-Fa-f]{6}', design[key]) for key in colors), '图标颜色无效。')
        require(all(type(design[key]) is bool for key in ('divider', 'strip')), '图标色条设置无效。')
    if 'icon' in values:
        icon_scanlines(values['icon'])


class Studio:
    def __init__(self, library_path, data_dir, project_id="default", legacy_path=None):
        self.library_path = Path(library_path).resolve()
        raw = self.library_path.read_bytes()
        library = json.loads(raw)
        self.library_id = hashlib.sha256(raw).hexdigest()
        self.bundled = self.library_path == DEFAULT_LIBRARY
        self.data_dir = Path(data_dir).resolve()
        self.project_path = self.data_dir / 'project.json'
        self.project_id = project_id
        self.max_selected = MAX_SELECTED_FILMS if self.bundled else len(library['films'])
        self.legacy_path = legacy_path
        self.lock = threading.Lock()
        self.build_lock = threading.Lock()
        self.builds = {}
        self.films, self.icons = [], {}
        package = self.library_path.parent
        if package.name == 'assets':
            package = package.parent
        for source in library['films']:
            uid = source['uid']
            require(type(uid) is int and uid not in self.icons, '胶片库存在重复或无效 UID。')
            icon_name = source.get('icon')
            icon = (package / icon_name).resolve() if icon_name else DEFAULT_ICON
            require(not icon_name or icon.is_relative_to(package), '图标路径超出胶片项目目录。')
            require(icon.is_file(), f'胶片 UID {uid} 缺少图标。')
            self.icons[uid] = icon
            group = {'MIT': 'spec', 'CC-BY-SA-4.0': 'spk',
                     'MAINTAINER_APPROVED_FOR_PUBLIC_DISTRIBUTION': 'additional'}.get(source.get('license'), 'user-import')
            self.films.append(dict(uid=uid, name=source['name'],
                                   category=source.get('category', 'other'), group=group,
                                   author=source.get('author', 'Unknown'),
                                   colour_files=source.get('files', {})))
        self.ids = {f['uid'] for f in self.films}
        self.defaults = library['defaults']
        require(len(self.defaults) == 6 and set(self.defaults) <= self.ids, '胶片库的六槽默认分配无效。')
        self.original = dict(schema=1, library_id=self.library_id, selected=library.get('selected', [f['uid'] for f in self.films]), overrides={}, slots=list(self.defaults), revision=0)
        self.validate(self.original)

    def validate(self, project):
        fields = {'schema', 'library_id', 'selected', 'overrides', 'slots', 'revision'}
        require(type(project) is dict and fields <= project.keys() <= fields | {'custom_films', 'native_library'}, '项目字段无效。')
        isolated = 'native_library' in project
        if isolated:
            require(self.bundled, '本地原生胶片库需要公开版固件底座。')
            source = project['native_library']
            base_ids = validate_native_library(source, validate_metadata)
            library_id = library_digest(source)
        else:
            base_ids, library_id = self.ids, self.library_id
        custom = project.get('custom_films', {})
        require(type(custom) is dict and all(type(uid) is str and re.fullmatch(r'[1-9][0-9]{1,2}', uid)
                and FIRST_CUSTOM_UID <= int(uid) <= MAX_CUSTOM_UID and int(uid) not in base_ids for uid in custom),
                '自定义胶片 UID 无效或已达上限。')
        require(self.bundled or not custom, '自定义拟合胶片需要以随附胶片库为基础。')
        ids = base_ids | {int(uid) for uid in custom}
        if isolated:
            require(len(ids) <= MAX_ISOLATED_FILMS, '本地项目胶片 UID 已达上限。')
        if self.bundled and not isolated and project['library_id'] == PRE_FACTORY_LIBRARY:
            # Same 59 public UIDs and six defaults. Keep local fits and edits intact.
            project = dict(project, library_id=self.library_id)
        legacy = self.bundled and not isolated and project['library_id'] == PREVIOUS_PUBLIC_LIBRARY
        require(type(project['schema']) is int and project['schema'] == 1
                and (legacy or project['library_id'] == library_id), '项目与当前胶片库不匹配。')
        selected, slots, overrides = project['selected'], project['slots'], project['overrides']
        require(type(selected) is list and all(type(uid) is int for uid in selected), '胶片选择无效。')
        require(len(set(selected)) == len(selected) and set(selected) <= ids, '胶片选择包含重复或未知 UID。')
        if self.bundled:
            require(len(selected) <= MAX_SELECTED_FILMS, f'FilmInfo 最多可同时选择 {MAX_SELECTED_FILMS} 款胶片。')
        require(type(slots) is list and len(slots) == 6 and all(type(uid) is int and uid in selected for uid in slots), '六槽必须分配已勾选的胶片。')
        require(type(project['revision']) is int and project['revision'] >= 0, '项目版本无效。')
        require(type(overrides) is dict and set(overrides) <= {str(uid) for uid in ids}, '胶片资料包含未知 UID。')
        for values in overrides.values():
            validate_metadata(values)
        for uid, profile in custom.items():
            require({'name', 'category'} <= overrides.get(uid, {}).keys(), '自定义胶片必须有名称和分类。')
            require(type(profile) is dict and set(profile) <= {
                'schema', 'id', 'model', 'firmware', 'look_matrix_q13', 'curves_u14',
                'post_matrix_q512', 'provenance', 'native_effect_verified'}, '拟合色彩参数无效。')
            encode_profile(profile)
            require(all(curve == sorted(curve) for curve in profile['curves_u14']),
                    '拟合色彩曲线必须为非递减。')
            require(all(sum(abs(x) for x in row) * 65535 + 4096 < 2**31 for row in profile['look_matrix_q13']),
                    '拟合 M1 超出相机累加器范围。')
        if legacy:
            require(all(uid < 85 for uid in selected) and all(int(uid) < 85 for uid in overrides),
                    '旧版项目包含未知 UID。')
            return dict(project, library_id=self.library_id)
        return project

    def read(self):
        path = self.current_path()
        if path is None:
            return json.loads(json.dumps(self.original))
        try:
            return self.validate(parse_json(path.read_text(encoding='utf-8')))
        except (OSError, ValueError) as error:
            raise ProjectError('已保存项目无法读取，请保留文件并检查。' + str(error), 409) from error

    def current_path(self):
        if self.project_path.is_file():
            return self.project_path
        if self.legacy_path and self.legacy_path.is_file():
            return self.legacy_path
        return None

    def catalog(self, project):
        native = project.get('native_library')
        films = self.films if native is None else [
            dict(uid=film['uid'], name=film['name'], full_name=film['full_name'],
                 notes=film['notes'], category=film['category'], author=film['author'],
                 group='user-import', colour_files={})
            for film in native['films']
        ]
        return films + [
            dict(uid=int(uid), name=project['overrides'][uid]['name'],
                 category=project['overrides'][uid]['category'], author='OwnFit V2',
                 group='user-import', colour_files={})
            for uid in project.get('custom_films', {})
        ]

    def icon_bytes(self, project, uid):
        native = project.get('native_library')
        if native is None and uid in self.icons:
            return self.icons[uid].read_bytes()
        if native is not None:
            for film in native['films']:
                if film['uid'] == uid:
                    return base64.b64decode(film['native']['icon'], validate=True)
        require(str(uid) in project.get('custom_films', {}), '图标不存在。', 404)
        return DEFAULT_ICON.read_bytes()

    def add_fits(self, entries, revision):
        current = self.read()
        self.check_revision(current, revision)
        profiles = current.setdefault('custom_films', {})
        library = current.get('native_library')
        occupied = self.ids if library is None else {film['uid'] for film in library['films']}
        available = [uid for uid in range(FIRST_CUSTOM_UID, MAX_CUSTOM_UID + 1)
                     if uid not in occupied and str(uid) not in profiles]
        require(len(entries) <= len(available), '已达自定义胶片上限。')
        uids = available[:len(entries)]
        for uid, (profile, fields) in zip(uids, entries):
            profiles[str(uid)] = profile
            current['overrides'][str(uid)] = fields
            current['selected'].append(uid)
        return self.save(current), uids

    @contextmanager
    def write_lock(self):
        self.data_dir.mkdir(parents=True, exist_ok=True)
        with self.lock, (self.data_dir / 'project.lock').open('a') as lock_file:
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_file, fcntl.LOCK_UN)

    @staticmethod
    def check_revision(current, revision):
        if current['revision'] != revision:
            raise ProjectError('项目已在另一个页面更新。请重新加载最新状态。', 409, code='revision_conflict')

    def write_project(self, project):
        """Atomically publish a validated snapshot while holding write_lock."""
        fd, temporary = tempfile.mkstemp(prefix='.project-', dir=self.data_dir)
        try:
            with os.fdopen(fd, 'w') as output:
                json.dump(project, output, ensure_ascii=False, indent=2)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, self.project_path)
        finally:
            Path(temporary).unlink(missing_ok=True)
        return project

    def save(self, project):
        project = self.validate(project)
        with self.write_lock():
            current = self.read()
            self.check_revision(current, project['revision'])
            require(project.get('native_library') == current.get('native_library'), '保存操作不能替换本地胶片库。')
            return self.write_project(dict(project, revision=current['revision'] + 1))

    def build_local_firmware(self, official_bytes, revision):
        require(self.bundled, '固件构建需要使用随附胶片库。请在默认库项目中导入自定义拟合胶片。')
        with self.write_lock():
            snapshot = self.read()
            self.check_revision(snapshot, revision)
        try:
            spec = identify_official(official_bytes)
        except ValueError:
            raise ProjectError(
                '请传入原版未改动的标准 GR III 2.10（fwdc239b.bin）或 GR IIIx 1.60（fwdc243b.bin）官方固件。'
            ) from None
        env = detect_build_environment()
        require(env['has_clang'], '本机缺少 Apple Clang（Xcode Command Line Tools），请先在终端运行 xcode-select --install。')
        require(env['has_unicorn'], '当前环境缺少 Unicorn 2.1.4，请在仓库根目录运行 python3 -m venv .venv && .venv/bin/python -m pip install unicorn==2.1.4。')
        if not self.build_lock.acquire(blocking=False):
            raise ProjectError('正在生成固件，请等待当前任务完成。', 409)
        try:
            builds_root = self.data_dir / 'builds'
            builds_root.mkdir(parents=True, exist_ok=True)
            build_id = f"{spec['key']}-{time.strftime('%Y%m%d-%H%M%S')}-{hashlib.sha256(os.urandom(8)).hexdigest()[:6]}"
            out_dir = builds_root / build_id
            with tempfile.TemporaryDirectory(prefix='grslot-upload-') as temporary:
                temp_dir = Path(temporary)
                temp_fw = temp_dir / spec['filename']
                temp_fw.write_bytes(official_bytes)
                proj_path = temp_dir / 'project.json'
                proj_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding='utf-8')
                try:
                    result = subprocess.run(
                        [env['python'], '-B', str(ROOT / 'build_firmware.py'),
                         '--project', str(proj_path), '--firmware', str(temp_fw), '--output', str(out_dir)],
                        capture_output=True, text=True, timeout=180,
                    )
                except subprocess.TimeoutExpired:
                    raise ProjectError('生成固件超时，请改用命令行查看详细输出。', 500) from None
                if result.returncode != 0:
                    detail = (result.stderr or result.stdout or '固件构建失败。').strip()
                    raise ProjectError(detail, 400)
                try:
                    receipt = json.loads(result.stdout)
                except ValueError:
                    raise ProjectError('固件构建回执格式无效。', 500) from None
            filename = receipt.get('output_filename')
            built_file = out_dir / filename if filename else None
            require(built_file is not None and built_file.is_file(), '固件输出文件不存在。')
            self.builds[build_id] = (built_file, filename)
            return dict(
                receipt=receipt,
                build_id=build_id,
                output_dir=str(out_dir),
                firmware_path=str(built_file),
                download_url=f"/api/builds/{build_id}/{filename}?project_id={self.project_id}",
                reveal_url=f"/api/builds/{build_id}/reveal?project_id={self.project_id}",
            )
        finally:
            self.build_lock.release()

    def response(self):
        supported = [
            dict(key=spec['key'], model=spec['model'], firmware=spec['firmware'],
                 filename=spec['filename'], sha256=digest, size=spec['size'],
                 camera_tested_default=(spec['key'] == 'gr3'))
            for digest, spec in OFFICIAL_MODELS.items()
        ]
        project = self.read()
        library = project.get('native_library')
        return dict(project_id=self.project_id, films=self.catalog(project), categories=CATEGORIES, groups=GROUPS,
                    defaults=library['defaults'] if library else self.defaults,
                    max_selected=self.max_selected, isolated=library is not None,
                    fit_install_command=FIT_INSTALL_COMMAND,
                    project=project, saved=self.project_path.is_file(),
                    project_path=str(self.project_path), bundled=self.bundled,
                    build_environment=detect_build_environment(), supported_models=supported)


def make_server(studio, port, projects_root=None):
    from lut_jobs import LutJobs

    studios = {'default': studio}
    projects_lock = threading.Lock()
    jobs = LutJobs(ThreadPoolExecutor(max_workers=1, thread_name_prefix='ownfit'))

    def get_project(project_id):
        validate_project_id(project_id)
        with projects_lock:
            if project_id not in studios:
                directory = projects_root / project_id if projects_root is not None else None
                require(directory is not None and not directory.is_symlink()
                        and (directory / 'project.json').is_file(), '项目不存在。', 404)
                studios[project_id] = Studio(studio.library_path, directory, project_id)
            return studios[project_id]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, status, data, content_type='application/json; charset=utf-8', headers=None):
            if isinstance(data, (dict, list)):
                data = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            if headers:
                for key, value in headers.items():
                    self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)

        def read_body(self, mime, max_size):
            content_type = self.headers.get('Content-Type', '').split(';', 1)[0].strip().lower()
            require(content_type == mime, '上传格式无效。')
            length = int(self.headers.get('Content-Length', '0'))
            require(0 < length <= max_size, '上传文件过大或为空。')
            raw = self.rfile.read(length)
            require(len(raw) == length, '上传读取不完整。')
            return raw

        def read_json(self, max_size=8 * 1024 * 1024):
            data = parse_json(self.read_body('application/json', max_size).decode('utf-8'))
            require(type(data) is dict, '请求内容必须是 JSON 对象。')
            return data

        def dispatch(self):
            allowed = {f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'}
            require(self.headers.get('Host') in allowed, '请求来源无效。')
            require(self.headers.get('Origin') in (None, *['http://' + host for host in allowed]), '请求来源无效。')
            url = urlsplit(self.path)
            path = url.path
            query = parse_qs(url.query)
            project_ids = query.get('project_id', [])
            require(len(project_ids) <= 1, '重复的项目 ID。')
            project_id = project_ids[0] if project_ids else 'default'
            if self.command in ('POST', 'DELETE'):
                require(self.headers.get('X-GRSlot-Client') == 'studio-lite', '请求无效。')
            if self.command == 'DELETE':
                require(bool(project_ids), '请求缺少 project_id。')
                match = re.fullmatch(r'/api/lut/jobs/([a-f0-9]{32})', path)
                require(match is not None, '拟合任务不存在。', 404)
                jobs.remove(get_project(project_id), match[1])
                return self.send(200, dict(job_id=match[1]))
            if self.command == 'POST':
                if path == '/api/projects':
                    require(projects_root is not None, '当前模式未启用多项目。')
                    name = project_title(self.read_json().get('name'))
                    project_id = uuid4().hex
                    directory = projects_root / project_id
                    created = Studio(studio.library_path, directory, project_id)
                    directory.mkdir(parents=True)
                    (directory / 'name.txt').write_text(name.strip(), encoding='utf-8')
                    created.save(created.read())
                    return self.send(201, created.response())
                require(bool(project_ids), '请求缺少 project_id。')
                active = get_project(project_id)
                if path == '/api/build':
                    revision = int(self.headers.get('X-GRSlot-Revision', '-1'))
                    require(revision >= 0, '请求缺少项目 revision。')
                    raw = self.read_body('application/octet-stream', 35 * 1024 * 1024)
                    return self.send(200, active.build_local_firmware(raw, revision))
                reveal_match = re.fullmatch(r'/api/builds/([a-z0-9-]+)/reveal', path)
                if reveal_match is not None:
                    entry = active.builds.get(reveal_match[1])
                    if entry is None or not entry[0].is_file():
                        return self.send(404, dict(error='固件不存在。'))
                    built_file = entry[0].resolve()
                    builds_root = (active.data_dir / 'builds').resolve()
                    require(built_file.parent.parent == builds_root, '固件路径无效。', 403)
                    if sys.platform == 'darwin':
                        try:
                            proc = subprocess.run(['open', '-R', str(built_file)], check=False, timeout=5)
                            revealed = proc.returncode == 0
                        except (OSError, subprocess.TimeoutExpired):
                            revealed = False
                        return self.send(200, dict(revealed=revealed, path=str(built_file)))
                    return self.send(200, dict(revealed=False, path=str(built_file)))
                if path == '/api/project':
                    return self.send(200, dict(project_id=project_id, project=active.save(self.read_json())))
                if path == '/api/lut/jobs':
                    require(active.bundled, '自定义拟合胶片需要以随附胶片库为基础。')
                    require(all(importlib.util.find_spec(name) for name in FIT_MODULES),
                            f'当前 Python 缺少 NumPy、SciPy 或 Pillow。请在仓库根目录运行 {FIT_INSTALL_COMMAND}，然后重启 Studio。', 503)
                    return self.send(202, dict(jobs=jobs.submit(active, self.read_json(96 * 1024 * 1024))))
                if path == '/api/lut/jobs/add':
                    data = self.read_json()
                    saved, uids = jobs.add(active, data.get('items'), data.get('revision'))
                    return self.send(200, dict(project_id=project_id, project=saved, uids=uids))
                match = re.fullmatch(r'/api/lut/jobs/([a-f0-9]{32})/(preview|add)', path)
                require(match is not None, '保存请求无效。')
                job_id, action = match.groups()
                if action == 'preview':
                    data = self.read_body('application/octet-stream', 18 * 1024 * 1024)
                    return self.send(202, jobs.rerender(active, job_id, data))
                data = self.read_json()
                saved, uids = jobs.add(active, [dict(data, job_id=job_id)], data.get('revision'))
                return self.send(200, dict(project_id=project_id, project=saved, uid=uids[0]))
            if path == '/api/build-environment':
                return self.send(200, detect_build_environment())
            if path == '/api/health':
                return self.send(200, dict(studio=INSTANCE_ID, code_hash=CODE_FINGERPRINT, pid=os.getpid()))
            if path == '/api/projects':
                items = [dict(project_id='default', name='默认项目')]
                if projects_root and projects_root.is_dir():
                    for directory in sorted(projects_root.iterdir()):
                        if (directory.name == 'default' or directory.is_symlink()
                                or not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}', directory.name)
                                or not (directory / 'project.json').is_file()):
                            continue
                        try:
                            local = get_project(directory.name).read().get('native_library')
                            name = local['title'] if local else (directory / 'name.txt').read_text(encoding='utf-8')
                        except (OSError, ProjectError):
                            name = directory.name
                        items.append(dict(project_id=directory.name, name=name))
                return self.send(200, dict(projects=items, can_create=projects_root is not None))
            if path == '/api/project':
                return self.send(200, get_project(project_id).response())
            if path == '/api/lut/jobs':
                return self.send(200, dict(jobs=jobs.list(get_project(project_id))))
            if path.startswith('/api/lut/jobs/'):
                active = get_project(project_id)
                match = re.fullmatch(r'/api/lut/jobs/([a-f0-9]{32})(?:/(source|original|fitted)\.jpg)?', path)
                require(match is not None, '拟合任务不存在。', 404)
                job_id, preview = match.groups()
                if preview:
                    return self.send(200, jobs.preview(active, job_id, preview), 'image/jpeg')
                return self.send(200, jobs.status(active, job_id))
            if path.startswith('/api/builds/'):
                parts = path.split('/')
                entry = get_project(project_id).builds.get(parts[3]) if len(parts) == 5 else None
                if entry is None or parts[4] != entry[1] or not entry[0].is_file():
                    return self.send(404, dict(error='固件不存在。'))
                return self.send(
                    200, entry[0].read_bytes(), 'application/octet-stream',
                    {'Content-Disposition': f'attachment; filename="{entry[1]}"'},
                )
            if path.startswith('/api/icon/'):
                active = get_project(project_id)
                uid = int(path.removeprefix('/api/icon/'))
                raw = active.icon_bytes(active.read(), uid)
                return self.send(200, rgba_png(raw), 'image/png')
            files = {'/': ('index.html', 'text/html; charset=utf-8'), '/app.js': ('app.js', 'text/javascript; charset=utf-8'), '/style.css': ('style.css', 'text/css; charset=utf-8'), '/icon-lettering.otf': ('icon-lettering.otf', 'font/otf'), '/assets/sample-preview.jpg': ('assets/sample-preview.jpg', 'image/jpeg')}
            if path not in files:
                return self.send(404, dict(error='页面不存在。'))
            name, mime = files[path]
            return self.send(200, (ROOT / 'web' / name).read_bytes(), mime)

        def run_request(self):
            try:
                self.dispatch()
            except (ProjectError, ValueError, TypeError, KeyError) as error:
                payload = dict(error=str(error))
                if getattr(error, 'code', None):
                    payload['code'] = error.code
                self.send(getattr(error, 'status', 400), payload)
            except OSError:
                self.send(500, dict(error='本地文件读写失败，现有项目已保留。'))

        do_GET = run_request
        do_POST = run_request
        do_DELETE = run_request

    class StudioServer(ThreadingHTTPServer):
        def server_close(self):
            super().server_close()
            jobs.close()

    return StudioServer(('127.0.0.1', port), Handler)


def launch():
    from http.client import HTTPException
    import socket

    opener = build_opener(ProxyHandler({}))
    data = ROOT / '.local-data'
    port_file = data / 'studio-port.txt'

    def health_info(port):
        try:
            with opener.open(f'http://127.0.0.1:{port}/api/health', timeout=0.25) as response:
                payload = json.loads(response.read(1024))
                if isinstance(payload, dict) and payload.get('studio') == INSTANCE_ID:
                    return payload
        except (OSError, ValueError, HTTPException):
            pass
        return None

    def ready(port):
        info = health_info(port)
        return info is not None and info.get('code_hash') == CODE_FINGERPRINT

    def port_available(port):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(('127.0.0.1', port))
                return True
            except OSError:
                return False

    def stop_stale(port, info):
        pid = info.get('pid')
        if not isinstance(pid, int) or pid <= 1 or pid == os.getpid():
            return
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            return
        for _ in range(30):
            if port_available(port):
                return
            time.sleep(0.1)

    def pick_port():
        if port_available(8877):
            return 8877
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(('127.0.0.1', 0))
            return sock.getsockname()[1]

    candidates = [8877]
    if port_file.is_file():
        try:
            saved_port = int(port_file.read_text(encoding='utf-8').strip())
            if saved_port not in candidates and 1024 <= saved_port <= 65535:
                candidates.insert(0, saved_port)
        except (OSError, ValueError):
            pass

    active_port = None
    for port in candidates:
        info = health_info(port)
        if info is None:
            continue
        if info.get('code_hash') == CODE_FINGERPRINT:
            active_port = port
            break
        stop_stale(port, info)
    if active_port is None:
        data.mkdir(exist_ok=True)
        chosen_port = pick_port()
        with (data / 'studio.log').open('ab') as log:
            process = subprocess.Popen(
                [sys.executable, '-B', str(ROOT / 'app.py'), '--no-browser', '--port', str(chosen_port)],
                stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                start_new_session=True,
            )
        for _ in range(50):
            if ready(chosen_port):
                active_port = chosen_port
                break
            if process.poll() is not None:
                if ready(chosen_port):
                    active_port = chosen_port
                    break
                raise SystemExit(f'Studio 启动失败，请查看 {log.name}')
            time.sleep(0.1)
        else:
            raise SystemExit(f'Studio 未能及时启动，请查看 {log.name}')
        try:
            port_file.write_text(str(active_port), encoding='utf-8')
        except OSError:
            pass

    address = f'http://127.0.0.1:{active_port}/'
    if '--no-browser' not in sys.argv:
        webbrowser.open(address)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--library', type=Path, default=DEFAULT_LIBRARY)
    parser.add_argument('--data', type=Path)
    parser.add_argument('--port', type=int, default=8877)
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    try:
        library = args.library.resolve()
        legacy = ROOT / '.local-data/project.json' if args.data is None and library == DEFAULT_LIBRARY else None
        default_data = (ROOT / 'local-projects/default' if library == DEFAULT_LIBRARY else library.parent / '.studio-lite')
        data_dir = args.data or default_data
        projects_root = ROOT / 'local-projects' if legacy is not None else data_dir / 'projects'
        server = make_server(Studio(library, data_dir, legacy_path=legacy), args.port, projects_root)

    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, '启动失败：' + str(error) + '\n')
    address = f'http://127.0.0.1:{server.server_port}/'
    print('GRSlot Studio Lite  ' + address, flush=True)
    if not args.no_browser:
        webbrowser.open(address)
    def _handle_sigterm(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _handle_sigterm)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    if '--launch' in sys.argv:
        launch()
    else:
        main()
