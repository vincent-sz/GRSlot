# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Self-contained native library data for an isolated Studio project."""
import base64
import json
import re
import struct

from native_profile import NATIVE_B, sha256
from native_registry import COLOUR_FILES
from studio_contract import MAX_SELECTED_FILMS, require

NATIVE_FIELDS = ('m1', 'gamma', 'm2', 'icon')


def validate_project_id(value):
    require(type(value) is str and re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}', value),
            '项目 ID 须为 1–64 个小写字母、数字、连字符或下划线，并以字母或数字开头。')
    return value


def project_title(value):
    require(type(value) is str and 1 <= len(value.strip()) <= 80
            and not any(ord(c) < 32 or 0xd800 <= ord(c) <= 0xdfff for c in value),
            '项目名称无效。')
    return value.strip()


def native_bytes(data):
    require(type(data) is dict and set(data) == set(NATIVE_FIELDS), '原生参数字段不完整。')
    sizes = {field: size for field, _, size in COLOUR_FILES}
    sizes['icon'] = 6400
    result = {}
    for field, size in sizes.items():
        encoded = data[field]
        require(type(encoded) is str and len(encoded) == (size + 2) // 3 * 4,
                f'原生 {field} 必须为 {size} 字节。')
        raw = base64.b64decode(encoded, validate=True)
        require(len(raw) == size, f'原生 {field} 必须为 {size} 字节。')
        result[field] = raw
    for row in struct.iter_unpack('<3h', result['m1']):
        require(sum(map(abs, row)) * 65535 + 4096 < 2**31, '原生 M1 超出相机累加器范围。')
    require(all(value <= 16383 for (value,) in struct.iter_unpack('<H', result['gamma'])),
            '原生曲线超出 14 位存储范围。')
    for row in struct.iter_unpack('<3i', result['m2']):
        require(sum(map(abs, row)) * 150 + 4096 < 2**31, '原生 M2 超出相机累加器范围。')
        coefficients = [(sum(x * y for x, y in zip(row, column)) + 4096) >> 13
                        for column in zip(*NATIVE_B)]
        require(all(-256 <= value <= 255 for value in coefficients), '原生 M2 超出 signed9 系数范围。')
    return result


def validate_native_library(library, validate_metadata):
    require(type(library) is dict and set(library) == {'title', 'films', 'defaults'}, '本地胶片库字段无效。')
    project_title(library['title'])
    films = library['films']
    require(type(films) is list and 1 <= len(films) <= MAX_SELECTED_FILMS,
            f'本地胶片库须有 1–{MAX_SELECTED_FILMS} 款胶片。')
    ids = set()
    for film in films:
        require(type(film) is dict and set(film) == {'uid', 'name', 'full_name', 'category', 'author', 'notes', 'native'},
                '本地胶片资料字段无效。')
        uid = film['uid']
        require(type(uid) is int and 1 <= uid <= 255 and uid not in ids, '本地胶片库存在无效或重复 UID。')
        ids.add(uid)
        validate_metadata({key: film[key] for key in ('name', 'category', 'notes')})
        for key in ('full_name', 'author'):
            value = film[key]
            require(type(value) is str and len(value) <= 4000 and
                    not any(c == '\0' or 0xd800 <= ord(c) <= 0xdfff for c in value), '本地胶片名称或作者无效。')
        native_bytes(film['native'])
    defaults = library['defaults']
    require(type(defaults) is list and len(defaults) == 6 and
            all(type(uid) is int and uid in ids for uid in defaults), '本地胶片库的六槽默认分配无效。')
    return ids


def library_digest(library):
    return sha256(json.dumps(library, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8'))
