# SPDX-License-Identifier: LicenseRef-MITNC-1.0
import base64
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from io import BytesIO
import http.client
import json
import os
from pathlib import Path
import struct
from types import SimpleNamespace
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from app import DEFAULT_LIBRARY, ROOT, Studio, make_server, rgba_png
from build_firmware import CAMERA_TESTED_BUNDLE_SHA256, verify_container
from container_codec import repack_official_rtos
from filminfo_runtime import ASSETS, ROM_BASE, ROM_END, build_runtime, pack_notes
from lut_fitter import CubeValidationError, fit_srgb_cube, render_comparison_preview, validate_cube_srgb
from lut_jobs import LutJobs
from native_profile import sha256


def synthetic_cube(size=17, transform=lambda rgb: rgb):
    lines = ['TITLE "Synthetic sRGB"', f'LUT_3D_SIZE {size}', 'DOMAIN_MIN 0 0 0', 'DOMAIN_MAX 1 1 1']
    axis = np.linspace(0, 1, size)
    lines.extend(' '.join(f'{v:.8f}' for v in transform((r, g, b))) for b in axis for g in axis for r in axis)
    return '\n'.join(lines)


@lru_cache(maxsize=1)
def fitted_fixture():
    cube = validate_cube_srgb(synthetic_cube(transform=lambda rgb: tuple(.02 + .90 * v**.85 for v in rgb)))
    progress = []
    return cube, progress, fit_srgb_cube(cube, progress.append)


class FitterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cube, cls.progress, cls.fit = fitted_fixture()

    def test_quantized_fit_metrics_and_output(self):
        result = self.fit
        self.assertEqual(self.progress, sorted(self.progress))
        self.assertEqual((self.progress[0], self.progress[-1]), (0, 100))
        self.assertEqual(len(result['files']['M1_Q13_s16.bin']), 18)
        self.assertEqual(len(result['files']['RGB_GAMMA_u16.bin']), 1536)
        self.assertEqual(len(result['files']['M2_NATIVE_CSP_Q13_s32.bin']), 36)
        self.assertEqual(json.loads(result['files']['profile.json']), result['profile'])
        expected = {'mean_de00', 'p95_de00', 'max_de00', 'black_l_err', 'midgray_l_err', 'sat_c_err', 'rating'}
        self.assertLessEqual(expected, result['metrics'].keys())
        self.assertLess(result['metrics']['mean_de00'], 1.2)
        self.assertLess(result['metrics']['p95_de00'], 2.8)

    def test_sample_and_photo_rendering(self):
        with Image.open(ROOT / 'web/assets/sample-preview.jpg') as sample:
            self.assertEqual(max(sample.size), 1200)
            sample_size = sample.size
            self.assertFalse(sample.getexif())
            self.assertFalse(set(sample.info) - {'jfif', 'jfif_version', 'jfif_unit', 'jfif_density'})
        photo = BytesIO()
        Image.new('RGB', (48, 36), (80, 130, 210)).save(photo, 'PNG')
        for image, expected_size in ((None, sample_size), (photo.getvalue(), (48, 36))):
            previews = render_comparison_preview(self.cube, self.fit['profile'], image)
            self.assertEqual(set(previews), {'source', 'original', 'fitted'})
            for data in previews.values():
                with Image.open(BytesIO(data)) as rendered:
                    self.assertEqual(rendered.format, 'JPEG')
                    self.assertFalse(rendered.getexif())
                    self.assertEqual(rendered.size, expected_size)
            if image is not None:
                with Image.open(BytesIO(previews['source'])) as rendered:
                    actual = rendered.getpixel((20, 16))
                    self.assertTrue(all(abs(a - b) <= 2 for a, b in zip(actual, (80, 130, 210))))
                self.assertNotEqual(previews['source'], previews['original'])


class CubeGateTests(unittest.TestCase):
    def test_srgb_bake_allows_aces_source_comments(self):
        history = ('# Source metadata: {"input_space": "ACEScc", "output_space": "ACEScc"}\n'
                   '# ACEScc source look; ACES 2.0 SDR output; colorimetric sRGB encode.\n')
        for declaration in (
                '# Input/output: display-referred sRGB; inverse ACES 2.0 input baseline.\n',
                '# input_space: sRGB\n# output_space: Darkslide_sRGB\n'):
            with self.subTest(declaration=declaration):
                self.assertEqual(validate_cube_srgb(history + declaration + synthetic_cube(2)).size, 2)

    def test_non_srgb_is_rejected_with_conversion_message(self):
        source = synthetic_cube(2)
        for header in ('# ACEScc', '# input_space: ACEScct', '# input_space: Rec.709',
                       '# F-Log2', '# C-Log2', '# V-Log', '# S-Log3', '# LogC4',
                       '# DaVinci Wide Gamut', '# DWG', '# ADX10', '# output_space: linear'):
            with self.subTest(header=header), self.assertRaisesRegex(
                    CubeValidationError, '转换为 sRGB.*Convert the LUT to sRGB'):
                validate_cube_srgb(header + '\n' + source)
        for header in (
                '# ALCEDO_LUT {"input_space":"ACEScc","output_space":"ACEScc"}\n',
                '# input_space: sRGB\n# Source metadata: {"input_space":"ACEScc"}\n',
                '# Input/output: sRGB\n# input_space: ACEScc\n',
                '# Input/output: sRGB\n# output_space: S-Log3\n',
                '# Input/output: sRGB\n# Source: S-Log3\n'):
            with self.subTest(header=header), self.assertRaisesRegex(
                    CubeValidationError, '转换为 sRGB.*Convert the LUT to sRGB'):
                validate_cube_srgb(header + source)
        for invalid in (source.replace('DOMAIN_MIN 0 0 0', 'DOMAIN_MIN -1 0 0'),
                        source.replace('DOMAIN_MAX 1 1 1', 'DOMAIN_MAX 2 1 1'),
                        source.replace('LUT_3D_SIZE 2', 'LUT_1D_SIZE 2'),
                        source.rsplit('\n', 1)[0], source + '\nNaN 0 0'):
            with self.assertRaisesRegex(CubeValidationError, '转换为 sRGB'):
                validate_cube_srgb(invalid)
        def slog3(rgb):
            return tuple((420 + np.log10((v + .01) / .19) * 261.5) / 1023 for v in rgb)
        with self.assertRaisesRegex(CubeValidationError, 'S-Log3'):
            validate_cube_srgb('# Input/output: sRGB\n' + synthetic_cube(17, slog3))

    def test_supported_grid_and_tetrahedral_order(self):
        rgb = np.array([[.31, .62, .94], [0., 0., 0.], [1., 1., 1.], [.1, .05, .9]])
        for size in (17, 33, 65):
            parsed = validate_cube_srgb('# input_space=sRGB\n' + synthetic_cube(size))
            np.testing.assert_allclose(parsed.apply(rgb), rgb, atol=1e-8)


class ProjectAndJobsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.server = make_server(Studio(DEFAULT_LIBRARY, root / 'default'), 0, root)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, method, path, payload=None, headers=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=10)
        request_headers = {'X-GRSlot-Client': 'studio-lite'}
        if isinstance(payload, dict):
            request_headers['Content-Type'] = 'application/json'
            payload = json.dumps(payload)
        request_headers.update(headers or {})
        try:
            connection.request(method, path, payload, request_headers)
            response = connection.getresponse()
            body = response.read()
            return response.status, json.loads(body) if 'application/json' in response.getheader('Content-Type') else body
        finally:
            connection.close()

    def project(self, name):
        status, response = self.call('POST', '/api/projects', {'name': name})
        self.assertEqual(status, 201)
        return response

    def test_tabs_are_isolated_and_stale_build_returns_conflict(self):
        first, second = self.project('First'), self.project('Second')
        base = '/api/project?project_id='
        one, two = base + first['project_id'], base + second['project_id']
        tab1 = self.call('GET', one)[1]['project']
        tab2 = self.call('GET', one)[1]['project']
        tab1['overrides']['39'] = {'name': 'Project First'}
        self.assertEqual(self.call('POST', one, tab1)[0], 200)
        self.assertEqual(self.call('POST', one, tab2)[0], 409)
        self.assertEqual(self.call('POST', '/api/project', tab1)[0], 400)
        self.assertEqual(self.call('GET', two)[1]['project']['overrides'], {})
        status, result = self.call('POST', '/api/build?project_id=' + first['project_id'], b'unread',
                                   {'Content-Type': 'application/octet-stream',
                                    'X-GRSlot-Revision': str(tab2['revision'])})
        self.assertEqual(status, 409)
        self.assertIn('另一个页面', result['error'])
        self.assertEqual(len(self.call('GET', '/api/projects')[1]['projects']), 3)

    def test_build_uses_snapshot_when_another_tab_saves(self):
        studio = Studio(DEFAULT_LIBRARY, Path(self.temp.name) / 'snapshot')
        saved = studio.save(studio.read())

        def build(arguments, **_):
            project_path = Path(arguments[arguments.index('--project') + 1])
            output = Path(arguments[arguments.index('--output') + 1])
            newer = studio.read()
            newer['overrides']['39'] = {'name': 'Saved while building'}
            studio.save(newer)
            self.assertEqual(json.loads(project_path.read_text()), saved)
            output.mkdir()
            (output / 'test.bin').write_bytes(b'test build')
            return SimpleNamespace(returncode=0, stdout='{"output_filename":"test.bin"}')

        with patch('app.identify_official', return_value={'key': 'gr3', 'filename': 'factory.bin'}), \
                patch('app.detect_build_environment', return_value=dict(has_clang=True, has_unicorn=True, python='python3')), \
                patch('app.subprocess.run', side_effect=build):
            studio.build_local_firmware(b'factory bytes', saved['revision'])
        self.assertEqual(studio.read()['revision'], saved['revision'] + 1)

    def poll(self, url):
        deadline = time.monotonic() + 100
        while time.monotonic() < deadline:
            status, data = self.call('GET', url)
            self.assertEqual(status, 200)
            if data['status'] in ('error', 'complete') and not data['preview_pending']:
                return data
            time.sleep(.1)
        self.fail('Timed out waiting for LUT job')

    def check_previews(self, job, size):
        names = {'source', 'original', 'fitted'}
        self.assertEqual(set(job['previews']), names)
        images = {}
        versions = set()
        for name in names:
            url = job['previews'][name]
            self.assertEqual(job[f'{name}_preview_url'], url)
            self.assertIn(f'/{name}.jpg?project_id={job["project_id"]}&v=', url)
            versions.add(url.rsplit('&v=', 1)[1])
            status, images[name] = self.call('GET', url)
            self.assertEqual(status, 200)
            with Image.open(BytesIO(images[name])) as image:
                self.assertEqual(image.format, 'JPEG')
                self.assertEqual(image.size, size)
                image.load()
        self.assertEqual(len(versions), 1)
        return images

    def test_batch_isolated_preview_and_add(self):
        first, second = self.project('A'), self.project('B')
        query = '?project_id=' + first['project_id']
        root = '/api/lut/jobs'
        source = synthetic_cube(2)
        inputs = [dict(name=name, data=base64.b64encode(text.encode()).decode())
                  for name, text in (('reject.cube', '# input_space: ACEScc\n' + source), ('identity.cube', source))]
        status, response = self.call('POST', root + query, {'files': inputs})
        self.assertEqual(status, 202)
        invalid, valid = [root + '/' + job['job_id'] for job in response['jobs']]
        self.assertEqual(self.call('GET', valid + '?project_id=' + second['project_id'])[0], 404)
        self.assertIn('转换为 sRGB', self.poll(invalid + query)['error'])
        done = self.poll(valid + query)
        self.assertEqual(done['status'], 'complete')
        self.assertEqual(done['progress'], 100)
        self.assertLess(done['metrics']['mean_de00'], 1.0)
        revision = first['project']['revision']
        new = dict(revision=revision, name='Local fit', category='my-luts')
        status, response = self.call('POST', valid + '/add' + query, new)
        self.assertEqual(status, 200)
        self.assertIn(response['uid'], response['project']['selected'])
        self.assertIn(str(response['uid']), response['project']['custom_films'])
        self.assertEqual(self.call('POST', valid + '/add' + query, new)[0], 409)
        with Image.open(ROOT / 'web/assets/sample-preview.jpg') as sample:
            initial = self.check_previews(done, sample.size)
        self.assertEqual(self.call('GET', valid + '/source.jpg?project_id=' + second['project_id'])[0], 404)
        photo = BytesIO()
        Image.new('RGB', (40, 20), (100, 80, 160)).save(photo, 'PNG')
        self.assertEqual(self.call('POST', valid + '/preview' + query, photo.getvalue(),
                                   {'Content-Type': 'application/octet-stream'})[0], 202)
        redone = self.poll(valid + query)
        self.assertIsNone(redone['preview_error'])
        previous = self.check_previews(redone, (40, 20))
        for name in previous:
            self.assertNotEqual(redone['previews'][name], done['previews'][name])
            self.assertNotEqual(previous[name], initial[name])
        self.assertEqual(self.call('POST', valid + '/preview' + query, b'invalid image',
                                   {'Content-Type': 'application/octet-stream'})[0], 202)
        failed = self.poll(valid + query)
        self.assertIsNotNone(failed['preview_error'])
        self.assertEqual(failed['previews'], redone['previews'])
        self.assertEqual(self.check_previews(failed, (40, 20)), previous)

        uploads = Path(self.temp.name) / first['project_id'] / 'uploads'
        paths = {path.read_bytes(): path.parent for path in uploads.glob('*/source.cube')}
        self.assertEqual(len(paths), 2)
        for job, contents in zip((invalid, valid), (text.encode() for text in ('# input_space: ACEScc\n' + source, source))):
            self.assertEqual(self.call('DELETE', job + query)[0], 200)
            self.assertFalse(paths[contents].exists())
            self.assertEqual(self.call('GET', job + query)[0], 404)
        self.assertEqual(self.call('GET', root + query)[1]['jobs'], [])
        self.assertEqual(self.call('GET', valid + '/fitted.jpg' + query)[0], 404)
        self.assertIn(response['uid'], self.call('GET', '/api/project' + query)[1]['project']['selected'])

    def test_delete_queued_and_running_jobs(self):
        for stage in ('validating', 'fitting', 'preview'):
            with self.subTest(stage=stage):
                started, release = threading.Event(), threading.Event()
                studio = Studio(DEFAULT_LIBRARY, Path(self.temp.name) / stage)

                def block():
                    started.set()
                    if not release.wait(5):
                        raise RuntimeError('Timed out waiting for test to release worker')

                def validate(path):
                    if stage == 'validating' and path.read_bytes() == b'active':
                        block()
                    return path.read_bytes()

                def fit(cube, progress):
                    if stage == 'fitting' and cube == b'active':
                        block()
                    return dict(profile={}, metrics={})

                def preview(cube, profile, photo):
                    if stage == 'preview' and cube == b'active':
                        block()
                    return {'source': b'preview'}

                with patch('lut_fitter.validate_cube_srgb', side_effect=validate), \
                        patch('lut_fitter.fit_srgb_cube', side_effect=fit), \
                        patch('lut_fitter.render_comparison_preview', side_effect=preview), \
                        ThreadPoolExecutor(max_workers=1) as executor:
                    jobs = LutJobs(executor)
                    try:
                        jobs.submit(studio, dict(files=[
                            dict(name=f'{name}.cube', data=base64.b64encode(name.encode()).decode())
                            for name in ('active', 'discard', 'keep')
                        ]))
                        self.assertTrue(started.wait(5))
                        active, discard, keep = jobs.jobs.values()
                        self.assertEqual(active.state, 'complete' if stage == 'preview' else stage)
                        self.assertEqual(discard.state, 'queued')
                        self.assertTrue((discard.path / 'source.cube').is_file())
                        discarded_future = discard.future
                        jobs.remove(studio, discard.job_id)
                        self.assertTrue(discarded_future.cancelled())
                        self.assertFalse(discard.path.exists())
                        jobs.remove(studio, active.job_id)
                        self.assertEqual([job['job_id'] for job in jobs.list(studio)], [keep.job_id])
                        self.assertTrue((active.path / 'source.cube').is_file())
                    finally:
                        release.set()
                    # The barrier also waits for the fit and preview completion callbacks.
                    executor.submit(lambda: None).result(timeout=5)
                    self.assertFalse(active.path.exists())
                    self.assertEqual(active.previews, {})
                    if stage != 'preview':
                        self.assertEqual(active.result, {})
                    remaining, = jobs.list(studio)
                    self.assertEqual((remaining['job_id'], remaining['status']), (keep.job_id, 'complete'))
                    self.assertTrue((keep.path / 'source.cube').is_file())
                    jobs.close()


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.studio = Studio(DEFAULT_LIBRARY, Path(self.temp.name))

    def check_build(self, stock, project, verify_bin=False):
        image, icons, build = build_runtime(stock, self.studio.validate(project))
        if verify_bin:
            package = repack_official_rtos(stock, image, icon_tail=icons)
            self.assertEqual(verify_container(stock, package, icons, build), image)
        else:
            package = b''
        return image, build, package

    @staticmethod
    def firmware(env):
        path = os.getenv(env)
        if not path:
            raise unittest.SkipTest(f'Set {env} to run real-input static builds')
        return Path(path).read_bytes()

    recipes = (
        '[Gemini 版]\n5500K M2A8  颗粒:低\n饱和+2 色相-2 影调+3\n对比+1 亮部-2 暗部-1\n锐度0 暗角0 清晰0',
        '[Codex 版]\nAWB 0  颗粒:关\n饱和-1 色相0 影调+1\n对比+1 亮部-2 暗部-1\n锐度0 暗角0 清晰-1',
    )

    def test_note_pages(self):
        raw = pack_notes('\n\n'.join(self.recipes))
        self.assertEqual(raw[:4], struct.pack('<I', 2))
        self.assertEqual(raw[4:].decode('utf-16-le').split('\0'),
                         self.recipes[0].splitlines() + self.recipes[1].splitlines() + [''])
        self.assertEqual(pack_notes('\n' * 4000), bytes(4))
        raw = pack_notes('中' * 16 + 'a\r\n\r\r' + 'b' * 31 + '😀')
        self.assertEqual(raw[4:].decode('utf-16-le').split('\0'),
                         ['中' * 16, 'a', '', '', '', 'b' * 31, '😀', '', '', '', ''])

    def test_arm_info_pages(self):
        stock = self.firmware('GRSLOT_OFFICIAL_FIRMWARE')
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
        from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_PC, UC_ARM_REG_LR, UC_ARM_REG_SP

        # Unicorn can abort the whole runner if macOS denies the cache-line query.
        if os.uname().sysname == 'Darwin':
            import ctypes
            line = ctypes.c_long()
            size = ctypes.c_size_t(ctypes.sizeof(line))
            if ctypes.CDLL(None).sysctlbyname(b'hw.cachelinesize', ctypes.byref(line), ctypes.byref(size), None, 0):
                self.skipTest('Unicorn requires permission to read hw.cachelinesize')

        project = self.studio.read()
        project['overrides'][str(project['slots'][0])] = dict(notes='\n\n'.join(self.recipes))
        image, build, _ = self.check_build(stock, project)
        arm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        arm.mem_map(ROM_BASE, (len(image) + 4095) & ~4095)
        arm.mem_write(ROM_BASE, image)
        canvas, state, stop = 0x5d000000, 0x5d001000, 0x5d00fff0
        arm.mem_map(canvas, 0x10000)
        arm.mem_write(canvas, struct.pack('<8I', 0, 1, 1, state, 0, 0, 640, 340))
        drawn = []

        def native(cpu, address, size, data):
            if address == 0x532090c4:
                cmd = cpu.mem_read(cpu.reg_read(UC_ARM_REG_R1), 56)
                ptr, = struct.unpack_from('<I', cmd, 48)
                text = cpu.mem_read(ptr, 2 * (cmd[46] - 1)).decode('utf-16-le')
                drawn.append((text, *struct.unpack_from('<3I', cmd, 4)))
            # Stub native services, leaving the text adapter's zero extent intact.
            cpu.reg_write(UC_ARM_REG_R0, int(address != 0x5320ad88))
            cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

        for addr in (0x540c5a58, 0x540c6c90, 0x5320804c, 0x53208224, 0x5320ad88, 0x53208d7c, 0x532090c4):
            arm.hook_add(UC_HOOK_CODE, native, begin=addr, end=addr)
        for pg, recipe in enumerate(self.recipes):
            drawn.clear()
            # p5nav prefix through info_page, view=INFO
            arm.mem_write(state + 27504, struct.pack('<10I', 0x354c4942, 7, 0, 0, 0,
                                                     build['native_slots'][0], 0, 0, 0, pg))
            arm.reg_write(UC_ARM_REG_R0, canvas)
            arm.reg_write(UC_ARM_REG_SP, stop)
            arm.reg_write(UC_ARM_REG_LR, stop)
            arm.emu_start(build['symbols']['grs_draw'], stop, count=100000)
            self.assertEqual(arm.reg_read(UC_ARM_REG_PC), stop)
            self.assertEqual(drawn[1][:3], (f'{pg + 1}/2', 580, 6))
            first_y = 98 if len(drawn) == 9 else 52
            self.assertEqual(drawn[-5:], [(line, 20, first_y + i * 46, 600)
                                         for i, line in enumerate(recipe.splitlines())])

    def test_real_gr3_default_and_custom_firmware(self):
        self.check_model('GRSLOT_OFFICIAL_FIRMWARE', 'GR III')

    def test_real_gr3x_default_and_custom_firmware(self):
        self.check_model('GRSLOT_OFFICIAL_GR3X_FIRMWARE', 'GR IIIx')

    def check_model(self, env, model):
        stock = self.firmware(env)
        project = self.studio.read()
        base_image, baseline, package = self.check_build(stock, project, True)
        self.assertEqual(baseline['model'], model)
        self.assertEqual(baseline['native_slots'], [1, 2, 40, 4, 5, 6])
        self.assertEqual(len(baseline['native_selected']), 59)
        self.assertEqual(len(baseline['factory_graphs']), 42)
        for uid, (basis, m1, digest) in baseline['factory_graphs'].items():
            self.assertEqual(sha256(base_image[m1-ROM_BASE:m1-ROM_BASE+18]), digest)
            self.assertEqual(struct.unpack_from('<I', base_image, basis-ROM_BASE+4)[0], m1)
            self.assertIn(struct.pack('<5I', basis, 0x53dc555c, m1, 0, 0x53dc5618), base_image)
            self.assertEqual(struct.unpack_from('<4I', base_image, 0x541e80c8-ROM_BASE+16*(uid-1)), (0,)*4)
        if baseline.get('aspect_hdf_enabled'):
            self.assertGreater(baseline['rtos_data_bytes'], 0)
            self.assertLess(ROM_BASE + len(base_image), ROM_END)
        else:
            self.assertEqual(baseline['rtos_data_bytes'], 0)
        profile = fitted_fixture()[2]['profile']
        icon = 'data:image/png;base64,' + base64.b64encode(rgba_png(bytes([10, 20, 30, 255]) * 1600)).decode()
        project['custom_films'] = {'93': profile}
        project['selected'].append(93)
        project['slots'][5] = 93
        project['overrides'] = {'39': dict(name='Renamed "Film"', category='fujifilm', notes='清晰文本\nSecond line'),
                                '93': dict(name='New Fit', category='kodak', notes='自定义', icon=icon)}
        image, build, _ = self.check_build(stock, project, True)
        self.assertEqual(build['native_slots'][5], 85)
        self.assertEqual(len(build['native_selected']), 60)
        data = build['custom_data']
        for item in data.values():
            address = item['address'] - ROM_BASE
            self.assertEqual(sha256(image[address:address + item['bytes']]), item['sha256'])
        offset = data['utf16-name-39']['address'] - ROM_BASE
        self.assertEqual(image[offset:offset + data['utf16-name-39']['bytes']].decode('utf-16-le').rstrip('\0'),
                         'Renamed "Film"')
        offset = data['note-39']['address'] - ROM_BASE
        self.assertEqual(struct.unpack_from('<I', image, offset)[0], 1)
        self.assertIn('Second line'.encode('utf-16-le'), image[offset:offset + data['note-39']['bytes']])
        menu_start = build['menu_offset']
        menu = image[menu_start:menu_start + build['menu_bytes']]
        # The compiler may strip the local static symbol. Bind the linked
        # category records to both of the freshly allocated name pointers.
        renamed = struct.pack('<III', 3, 0, data['utf16-name-39']['address'])
        added = struct.pack('<III', 2, 0, data['utf16-name-93']['address'])
        index = menu.index(renamed)
        self.assertEqual(menu[index + 59 * 12:index + 60 * 12], added)
        curve_table = data['curve-pointers']['address'] - ROM_BASE
        gamma = data['gamma-93']['address']
        self.assertEqual(struct.unpack_from('<4I', image, curve_table + 84 * 16),
                         (data['aux-93']['address'], gamma, gamma + 512, gamma + 1024))
        pixel_table = data['icon-pointers']['address'] - ROM_BASE
        self.assertEqual(struct.unpack_from('<I', image, pixel_table + 84 * 4)[0], data['icon-93']['address'])
        print(f'{model}: default menu {baseline["menu_bytes"]:,} B, custom menu {build["menu_bytes"]:,} B, '
              f'ROM data {build["rtos_data_bytes"]:,} B, default SHA-256 {sha256(package)}', flush=True)

    def test_capacity_42_with_bundled_and_101_custom_only(self):
        stock = self.firmware('GRSLOT_OFFICIAL_FIRMWARE')
        profile = fitted_fixture()[2]['profile']
        layout = json.loads((ASSETS / 'filminfo-layout.json').read_bytes())
        for bundled, count in ((59, 42), (14, 87), (0, 101)):
            project = self.studio.read()
            custom = list(range(93, 93 + count))
            project['selected'] = project['selected'][:bundled] + custom
            project['slots'] = [custom[0]] * 6
            project['custom_films'] = {str(uid): profile for uid in custom}
            project['overrides'] = {str(uid): dict(name=str(uid).ljust(32, 'X'), category='kodak', notes='\n' * 4000)
                                    for uid in project['selected']}
            image, build, _ = self.check_build(stock, project, verify_bin=(count == 101))
            if build.get('aspect_hdf_enabled'):
                self.assertGreater(build['menu_bytes'], 0)
            else:
                self.assertLessEqual(build['menu_bytes'], layout['menu_capacity'])
            self.assertLess(ROM_BASE + len(image), ROM_END)
            self.assertEqual(len(build['native_selected']), 101)
            print(f'{bundled}+{count}: menu {build["menu_bytes"]:,} B, ROM data {build["rtos_data_bytes"]:,} B',
                  flush=True)
        project['selected'].append(39)
        with self.assertRaisesRegex(ValueError, '101'):
            self.studio.validate(project)


if __name__ == '__main__':
    unittest.main()
