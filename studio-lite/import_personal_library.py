# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Import a local GRSlot parameter library into a private Studio Lite project."""
import argparse
import base64
from io import BytesIO
from pathlib import Path

from app import CATEGORIES, DEFAULT_LIBRARY, FIT_INSTALL_COMMAND, ROOT, Studio, icon_rgba
from native_library import library_digest, project_title, validate_project_id
from native_profile import parse_json, sha256
from native_registry import COLOUR_FILES
from studio_contract import MAX_SELECTED_FILMS, require

PROJECTS_ROOT = ROOT / 'local-projects'


def read_manifest(source):
    main = source / 'FILM_LIBRARY.json'
    manifest = main if main.is_file() else source / 'inventory/film-bank-addressed.json'
    data = parse_json(manifest.read_text(encoding='utf-8'))
    require(type(data) in (list, dict), '胶片清单必须是列表或包含 films 的对象。')
    films = data if type(data) is list else data.get('films')
    require(type(films) is list and 1 <= len(films) <= MAX_SELECTED_FILMS,
            f'胶片清单须有 1–{MAX_SELECTED_FILMS} 款胶片。')
    require(all(type(film) is dict and type(film.get('uid')) is int for film in films), '胶片清单缺少有效 UID。')
    defaults = None if type(data) is list else data.get('defaults')
    if defaults is None:
        by_slot = {}
        for film in films:
            slot = film.get('defaultSlot')
            if slot is None or slot == 0:
                continue
            require(type(slot) is int and 1 <= slot <= 6 and slot not in by_slot, '原始清单的默认槽位无效或重复。')
            by_slot[slot] = film['uid']
        require(len(by_slot) == 6, '原始清单须提供 defaults 或完整的 defaultSlot 六槽分配。')
        defaults = [by_slot[slot] for slot in range(1, 7)]
    return films, defaults


def find_asset(source, value, locations):
    """Prefer the manifest reference, then look in conventional portable locations."""
    if value is None:
        return None
    require(type(value) is str and bool(value), '源文件路径无效。')
    path = Path(value)
    return next((candidate for candidate in (source / path, *(directory / path.name for directory in locations))
                 if candidate.exists()), None)


def read_icon(path):
    if path.suffix.lower() == '.rgba':
        with path.open('rb') as stream:
            return stream.read(6401)
    require(path.suffix.lower() == '.png' and path.stat().st_size <= 1024 * 1024, '图标须为 40×40 的 RGBA 或 PNG。')
    png = path.read_bytes()
    try:
        return icon_rgba('data:image/png;base64,' + base64.b64encode(png).decode('ascii'))
    except ValueError:
        try:
            from PIL import Image
        except ImportError:
            raise ValueError(f'读取此类 PNG 图标需要 Pillow，请运行 {FIT_INSTALL_COMMAND}。') from None
        with Image.open(BytesIO(png)) as image:
            require(image.format == 'PNG' and image.size == (40, 40), 'PNG 图标须为 40×40。')
            return image.convert('RGBA').tobytes()


def read_film(source, entry):
    uid = entry['uid']
    roots = [source / 'parameters', source / 'FITTED_PARAMETERS', source]
    parameter_dir = find_asset(source, entry.get('parameterDir'), roots)
    if parameter_dir is None and entry.get('parameterDir') is None:
        parameter_dir = next((root / str(uid) for root in roots if (root / str(uid)).is_dir()), None)
    require(parameter_dir is not None and parameter_dir.is_dir(), f'UID {uid} 缺少参数目录。')
    icon = find_asset(source, entry.get('icon'), [source / 'icons', parameter_dir])
    if icon is None and entry.get('icon') is None:
        icon = next((path for path in (
            parameter_dir / 'icon.rgba', parameter_dir / 'icon.png',
            source / 'icons' / f'{uid}.rgba', source / 'icons' / f'{uid}.png',
        ) if path.is_file()), None)
    require(icon is not None and icon.is_file(), f'UID {uid} 缺少图标。')
    fingerprints = entry.get('colourFingerprints')
    require(fingerprints is None or type(fingerprints) is dict, f'UID {uid} 参数指纹无效。')
    native = {'icon': read_icon(icon)}
    for field, filename, size in COLOUR_FILES:
        with (parameter_dir / filename).open('rb') as stream:
            native[field] = stream.read(size + 1)
        require(len(native[field]) == size, f'UID {uid} 的 {filename} 必须为 {size} 字节。')
        require(fingerprints is None or fingerprints.get(filename) == sha256(native[field]),
                f'UID {uid} 的 {filename} 与清单指纹不一致。')
    full_name = entry.get('full_name', entry.get('name', entry.get('display_short_name')))
    name = entry.get('display_short_name', entry.get('name', full_name))
    raw_category = entry.get('categoryId', entry.get('category')) or 'other'
    require(type(raw_category) is str, f'UID {uid} 的分类无效。')
    aliases = {label.casefold(): key for key, label in CATEGORIES.items()}
    category = aliases.get(raw_category.casefold(), raw_category.casefold())
    require(category in CATEGORIES, f'UID {uid} 的分类不受支持：{raw_category}。')
    return dict(uid=uid, name=name, full_name=full_name, category=category,
                author=entry.get('author') or 'Unknown', notes=entry.get('notes') or '',
                native={field: base64.b64encode(raw).decode('ascii') for field, raw in native.items()})


def import_library(source, project_id, title, *, overwrite=False, projects_root=None):
    project_id = validate_project_id(project_id)
    require(project_id != 'default', 'default 保留给开源默认项目。')
    title = project_title(title)
    source = Path(source).resolve(strict=True)
    rows, defaults = read_manifest(source)
    library = dict(title=title, films=[read_film(source, row) for row in rows], defaults=defaults)
    root = PROJECTS_ROOT if projects_root is None else Path(projects_root)
    directory = root / project_id
    require(not directory.is_symlink(), '本地项目目录不得是符号链接。')
    studio = Studio(DEFAULT_LIBRARY, directory, project_id)
    project = studio.validate(dict(schema=1, library_id=library_digest(library), native_library=library,
                                   selected=[row['uid'] for row in rows], overrides={}, slots=defaults, revision=0))
    with studio.write_lock():
        if studio.project_path.exists():
            require(overwrite, '项目已存在。请换一个 ID，或使用 --overwrite 替换。')
            project['revision'] = studio.read()['revision'] + 1
        studio.write_project(project)
    return studio.project_path, project


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--project-id', required=True)
    parser.add_argument('--title', required=True)
    parser.add_argument('--overwrite', action='store_true')
    args = parser.parse_args()
    try:
        path, project = import_library(args.source, args.project_id, args.title, overwrite=args.overwrite)
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(2, f'导入停止：{error}\n')
    print(f'已导入 {len(project["selected"])} 款胶片，默认六槽 {project["slots"]}。\n{path}')


if __name__ == '__main__':
    main()
