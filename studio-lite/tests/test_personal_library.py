# SPDX-License-Identifier: LicenseRef-MITNC-1.0
import base64
import http.client
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from app import DEFAULT_LIBRARY, ROOT, Studio, make_server, rgba_png
from build_firmware import verify_container
from check_project import load_checked_project
from container_codec import repack_official_rtos
from filminfo_runtime import ROM_BASE, build_runtime
from import_personal_library import import_library
from native_library import native_bytes
from native_profile import sha256
from native_registry import COLOUR_FILES
import test_lut_pipeline


class PersonalLibraryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / 'source'
        self.projects = self.root / 'local-projects'
        self.parameters = self.source / 'parameters' / 'first'
        self.parameters.mkdir(parents=True)
        self.original = {
            'm1': struct.pack('<9h', 8191, 0, 0, 0, 8192, 0, 0, 0, 8192),
            'gamma': struct.pack('<768H', *([0, 63, 62, *range(192, 16384, 64)] * 3)),
            'm2': struct.pack('<9i', 8191, 11, -2, 0, 8192, 0, 0, 0, 8192),
            'icon': bytes([14, 122, 58, 173]) * 1600,
        }
        files = {}
        for field, filename, _ in COLOUR_FILES:
            raw = self.original[field]
            (self.parameters / filename).write_bytes(raw)
            files[filename] = sha256(raw)
        (self.parameters / 'icon.rgba').write_bytes(self.original['icon'])
        self.films = [dict(uid=uid, name=f'Local {uid}', full_name=f'Long local name {uid}',
                           categoryId='kodak' if uid == 1 else 'fujifilm', parameterDir='parameters/first',
                           colourFingerprints=files, defaultSlot=index + 1, notes='原生参数')
                      for index, uid in enumerate((1, 88, 42, 109, 4, 9))]
        self.defaults = [film['uid'] for film in self.films]
        self.manifest = self.source / 'FILM_LIBRARY.json'
        self.write_manifest()

    def write_manifest(self):
        self.manifest.write_text(json.dumps(dict(films=self.films, defaults=self.defaults)), encoding='utf-8')

    def run_import(self, project_id='my-library', **options):
        return import_library(self.source, project_id, '个人库', projects_root=self.projects, **options)

    def test_manifest_import_preserves_metadata_slots_and_native_bytes(self):
        path, project = self.run_import()
        studio = Studio(DEFAULT_LIBRARY, path.parent)
        self.assertEqual(studio.read(), project)
        self.assertEqual(project['slots'], self.defaults)
        self.assertEqual(project['selected'], self.defaults)
        self.assertEqual(studio.catalog(project)[0]['full_name'], 'Long local name 1')
        self.assertEqual(studio.catalog(project)[0]['category'], 'kodak')
        self.assertEqual(studio.catalog(project)[0]['notes'], '原生参数')
        self.assertEqual(native_bytes(project['native_library']['films'][0]['native']), self.original)
        self.assertEqual(studio.icon_bytes(project, 1), self.original['icon'])
        self.assertNotIn(str(self.source), path.read_text())

    def test_addressed_inventory_png_and_absolute_references(self):
        self.manifest.unlink()
        inventory = self.source / 'inventory'
        inventory.mkdir()
        png = self.source / 'icon.png'
        png.write_bytes(rgba_png(self.original['icon']))
        for film in self.films:
            film.update(icon=str(png), parameterDir=str(self.parameters))
        (inventory / 'film-bank-addressed.json').write_text(json.dumps(self.films))
        _, project = self.run_import()
        self.assertEqual(project['slots'], self.defaults)
        self.assertEqual(native_bytes(project['native_library']['films'][0]['native']), self.original)

    def test_missing_invalid_and_over_capacity_fail_before_writing(self):
        for project_id in ('default', '../outside', 'invalid id'):
            with self.subTest(project_id=project_id), self.assertRaises(ValueError):
                self.run_import(project_id)
        previous = list(self.films)
        self.films *= 17
        self.write_manifest()
        with self.assertRaisesRegex(ValueError, '101'):
            self.run_import()
        self.films = previous
        self.defaults = [1] * 5 + [255]
        self.write_manifest()
        with self.assertRaisesRegex(ValueError, '六槽'):
            self.run_import()
        self.defaults = [film['uid'] for film in self.films]
        self.write_manifest()
        (self.parameters / 'icon.rgba').unlink()
        with self.assertRaisesRegex(ValueError, '图标'):
            self.run_import()
        self.assertFalse(self.projects.exists())

    def test_rejects_wrong_lengths_fingerprints_and_unsafe_native_values(self):
        for field, bad, message in (
            ('m1', bytes(17), '18'),
            ('m1', bytes(18), '指纹'),
            ('m1', struct.pack('<9h', *([32767] * 9)), '累加器'),
            ('gamma', struct.pack('<768H', *([32768] * 768)), '14 位'),
            ('m2', struct.pack('<9i', *([1 << 30] * 9)), '累加器'),
            ('m2', struct.pack('<9i', *([30000] * 9)), 'signed9'),
        ):
            with self.subTest(field=field, message=message), self.assertRaisesRegex(ValueError, message):
                filename = next(name for key, name, _ in COLOUR_FILES if key == field)
                path = self.parameters / filename
                path.write_bytes(bad)
                if message != '指纹':
                    self.films[0]['colourFingerprints'][filename] = sha256(bad)
                else:
                    self.films[0]['colourFingerprints'][filename] = sha256(self.original[field])
                self.write_manifest()
                try:
                    self.run_import()
                finally:
                    path.write_bytes(self.original[field])
                    self.films[0]['colourFingerprints'][filename] = sha256(self.original[field])
        self.assertFalse(self.projects.exists())

    def test_overwrite_validates_first_and_invalidates_stale_revision(self):
        path, old = self.run_import()
        before = path.read_bytes()
        with self.assertRaisesRegex(ValueError, '--overwrite'):
            self.run_import()
        icon = self.parameters / 'icon.rgba'
        icon.write_bytes(b'invalid')
        with self.assertRaisesRegex(ValueError, '6400'):
            self.run_import(overwrite=True)
        self.assertEqual(path.read_bytes(), before)
        icon.write_bytes(self.original['icon'])
        _, new = self.run_import(overwrite=True)
        self.assertEqual(new['revision'], old['revision'] + 1)
        studio = Studio(DEFAULT_LIBRARY, path.parent)
        with self.assertRaisesRegex(ValueError, '另一个页面'):
            studio.save(old)
        public = dict(studio.original, revision=new['revision'])
        with self.assertRaisesRegex(ValueError, '不能替换'):
            studio.save(public)

    def test_private_path_is_ignored(self):
        result = subprocess.run(['git', 'check-ignore', 'studio-lite/local-projects/example/project.json'],
                                cwd=ROOT.parent, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_native_bytes_read_back_from_final_gr3_container(self):
        stock = test_lut_pipeline.RuntimeTests.firmware('GRSLOT_OFFICIAL_FIRMWARE')
        factory = self.root / 'fwdc239b.bin'
        factory.write_bytes(stock)
        path, project = self.run_import()
        checked, receipt = load_checked_project(path, factory)
        self.assertEqual(receipt['selected'][0]['icon_sha256'], sha256(self.original['icon']))
        self.assertEqual(checked, project)
        image, icons, build = build_runtime(stock, checked)
        package = repack_official_rtos(stock, image, icon_tail=icons)
        actual = verify_container(stock, package, icons, build)
        self.assertEqual(build['native_slots'], list(range(85, 91)))
        self.assertEqual(len(build['native_selected']), len(self.films))
        for field, expected in self.original.items():
            ptr = build['custom_data'][f'{field}-1']['address'] - ROM_BASE
            self.assertEqual(actual[ptr:ptr + len(expected)], expected)
        m2 = build['custom_data']['m2-1']['address']
        csp = build['custom_data']['csp-1']['address'] - ROM_BASE
        self.assertEqual(struct.unpack_from('<9I', actual, csp), (m2,) * 9)
        project['selected'] = [88]
        project['slots'] = [88] * 6
        _, _, subset = build_runtime(stock, project)
        self.assertEqual(subset['native_slots'], [86] * 6)

    def start_server(self):
        studio = Studio(DEFAULT_LIBRARY, self.projects / 'default')
        server = make_server(studio, 0, self.projects)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_port

    def test_api_isolation_batch_add_conflict_and_missing_dependencies(self):
        self.run_import()
        port = self.start_server()

        def call(method, path, body=None, extra=None):
            headers = {'X-GRSlot-Client': 'studio-lite', **(extra or {})}
            if isinstance(body, dict):
                headers['Content-Type'] = 'application/json'
                body = json.dumps(body)
            connection = http.client.HTTPConnection('127.0.0.1', port, timeout=15)
            try:
                connection.request(method, path, body, headers)
                result = connection.getresponse()
                data = result.read()
                if 'application/json' in result.getheader('Content-Type'):
                    data = json.loads(data)
                return result.status, data
            finally:
                connection.close()

        query = '?project_id=my-library'
        status, projects = call('GET', '/api/projects')
        self.assertEqual(status, 200)
        self.assertIn(dict(project_id='my-library', name='个人库'), projects['projects'])
        self.assertEqual(call('GET', '/api/project?project_id=removed-project')[0], 404)
        public = call('GET', '/api/project')[1]
        private = call('GET', '/api/project' + query)[1]
        self.assertEqual(len(public['films']), 59)
        self.assertEqual(len(private['films']), 6)
        self.assertEqual(private['defaults'], self.defaults)
        self.assertEqual(private['max_selected'], 101)
        self.assertEqual(call('GET', '/api/icon/1' + query)[1], rgba_png(self.original['icon']))
        self.assertNotEqual(call('GET', '/api/icon/1')[1], rgba_png(self.original['icon']))
        source = base64.b64encode(test_lut_pipeline.synthetic_cube(2).encode()).decode()
        batch = dict(files=[dict(name=f'{name}.cube', data=source) for name in ('First', 'Second')])
        queue = '/api/lut/jobs'
        with patch('app.importlib.util.find_spec', return_value=None):
            self.assertEqual(call('GET', '/')[0], 200)
            status, missing = call('POST', queue + query, batch)
        self.assertEqual(status, 503)
        self.assertIn('pip install -r studio-lite/requirements-fit.txt', missing['error'])
        self.assertEqual(call('POST', queue + query, batch)[0], 202)
        deadline = time.monotonic() + 100
        while time.monotonic() < deadline:
            jobs = call('GET', queue + query)[1]['jobs']
            if all(job['status'] == 'complete' for job in jobs):
                break
            self.assertFalse(any(job['status'] == 'error' for job in jobs), jobs)
            time.sleep(.1)
        else:
            self.fail('LUT fitting timed out')
        self.assertEqual(call('GET', queue)[1]['jobs'], [])
        items = [dict(job_id=job['job_id'], name=job['name'], category='my-luts') for job in jobs]
        project = private['project']
        project['overrides']['1'] = dict(notes='新版本')
        status, saved = call('POST', '/api/project' + query, project)
        self.assertEqual(status, 200)
        for route, payload, headers in (
            ('/api/project', project, None),
            (queue + '/add', dict(revision=project['revision'], items=items), None),
            ('/api/build', b'not used', {'Content-Type': 'application/octet-stream', 'X-GRSlot-Revision': '0'}),
        ):
            status, conflict = call('POST', route + query, payload, headers)
            self.assertEqual((status, conflict['code']), (409, 'revision_conflict'))
        revision = saved['project']['revision']
        invalid = [items[0], dict(items[1], name='')]
        self.assertEqual(call('POST', queue + '/add' + query, dict(revision=revision, items=invalid))[0], 400)
        self.assertEqual(call('GET', '/api/project' + query)[1]['project']['revision'], revision)
        removed = queue + '/' + items[0]['job_id']
        self.assertEqual(call('DELETE', removed)[0], 400)
        self.assertEqual(call('DELETE', removed + query, extra={'X-GRSlot-Client': ''})[0], 400)
        self.assertEqual(call('DELETE', removed + query, extra={'Origin': 'https://example.com'})[0], 400)
        self.assertEqual(call('DELETE', removed + '?project_id=default')[0], 404)
        self.assertEqual(call('DELETE', removed + query), (200, dict(job_id=items[0]['job_id'])))
        self.assertEqual(call('DELETE', removed + query)[0], 404)
        self.assertEqual(call('POST', queue + '/add' + query, dict(revision=revision, items=items[::-1]))[0], 404)
        self.assertEqual(call('GET', '/api/project' + query)[1]['project']['revision'], revision)
        remaining = {job['job_id'] for job in call('GET', queue + query)[1]['jobs']}
        self.assertEqual(remaining, {items[1]['job_id']})
        status, added = call('POST', queue + '/add' + query,
                             dict(revision=revision, items=[item for item in items if item['job_id'] in remaining]))
        self.assertEqual(status, 200)
        self.assertEqual(len(added['uids']), 1)
        self.assertEqual(added['project']['revision'], revision + 1)
        self.assertEqual(added['project']['slots'], self.defaults)
        self.assertEqual(len(call('GET', '/api/project' + query)[1]['films']), 7)


class FrontendContractTests(unittest.TestCase):
    def test_default_slot_cards_follow_assignment_and_project(self):
        html = (ROOT / 'web/index.html').read_text()
        self.assertRegex(html, r'id="defaultSlots"[^>]*></div>\s*</section>\s*<div id="filmGrid"')
        result = subprocess.run(['node', '-e', r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const elements = new Map();
const element = id => {
  if (!elements.has(id)) elements.set(id, {
    value: '', handlers: {}, setAttribute() {}, setCustomValidity() {},
    addEventListener(type, handler) { this.handlers[type] = handler; },
    scrollIntoView() { this.scrolled = true; },
  });
  return elements.get(id);
};
const context = vm.createContext({
  URLSearchParams, location: {search: ''}, window: element('window'),
  document: {documentElement: {dataset: {}}, getElementById: element},
  fetch: () => new Promise(() => {}),
});
const run = script => vm.runInContext(script, context);
run(fs.readFileSync(process.argv[1], 'utf8'));
run(`
  const data = {
    films: [1, 2, 3, 4, 5, 6, 7].map(uid => ({uid, name: 'Film ' + uid, category: 'kodak'})),
    project: {selected: [1, 2, 3, 4, 5, 6, 7], slots: [6, 1, 5, 2, 4, 3], overrides: {}},
    categories: {kodak: 'Kodak'}, groups: {}, max_selected: 101,
  };
  setProject(data);
`);
function checkCards(uids) {
  const cards = element('defaultSlots').innerHTML;
  assert.deepEqual([...cards.matchAll(/data-uid="(\d+)"/g)].map(match => +match[1]), uids);
  assert.deepEqual([...cards.matchAll(/>Slot (\d+)</g)].map(match => +match[1]), [1, 2, 3, 4, 5, 6]);
  assert.equal([...cards.matchAll(/width="40" height="40"/g)].length, 6);
  return cards;
}
assert.match(checkCards([6, 1, 5, 2, 4, 3]), /\/api\/icon\/6\?project_id=default/);
element('search').value = 'no match';
element('search').handlers.input();
assert.equal(element('filmGrid').innerHTML, '');
element('defaultSlots').handlers.click({target: {closest: () => ({dataset: {uid: '5'}})}});
assert.equal(element('filmName').value, 'Film 5');
assert.equal(element('film-editor').scrolled, true);
element('slots').handlers.change({target: {matches: () => true, dataset: {slot: '2'}, value: '7'}});
assert.match(checkCards([6, 1, 7, 2, 4, 3]), />Film 7</);
run(`
  projectId = 'another';
  data.project.slots = [7, 7, 3, 4, 5, 6];
  data.project.overrides = {7: {name: 'New & name', icon: 'data:image/png;base64,custom'}};
  setProject(data);
`);
const updated = checkCards([7, 7, 3, 4, 5, 6]);
assert.match(updated, />New &amp; name</);
assert.match(updated, /data:image\/png;base64,custom/);
assert.match(updated, /\/api\/icon\/3\?project_id=another/);
""", str(ROOT / 'web/app.js')], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_startup_recovers_from_missing_url_project(self):
        result = subprocess.run(['node', '-e', r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const app = fs.readFileSync(process.argv[1], 'utf8');

async function start(id, statuses) {
  const elements = new Map();
  const element = key => {
    if (!elements.has(key)) elements.set(key, {
      hidden: true, addEventListener() {}, setAttribute() {}, add() {},
    });
    return elements.get(key);
  };
  const url = new URL('http://localhost/?project_id=' + id + '&keep=1#details');
  const calls = [];
  const replacements = [];
  const context = vm.createContext({
    URL, URLSearchParams, location: url,
    history: {replaceState(_state, _title, next) { replacements.push(next.href); }},
    document: {documentElement: {dataset: {}}, getElementById: element},
    window: element('window'), Option: function() {},
    setTimeout() {}, clearTimeout() {},
    async fetch(path) {
      const request = new URL(path, url);
      const requested = request.searchParams.get('project_id');
      const listing = request.pathname === '/api/projects';
      if (!listing) calls.push(requested);
      const status = listing ? 200 : statuses[requested];
      assert.ok(status, path);
      return {ok: status === 200, status, async json() {
        if (listing) return {projects: ['gone', 'available', 'default'].map(
          project_id => ({project_id, name: project_id}))};
        if (status !== 200) return {error: 'HTTP ' + status};
        return {project: {overrides: {}}, films: [{uid: 1}], categories: {}, groups: {}};
      }};
    },
  });
  vm.runInContext(app + '\nrender = () => {};', context);
  await new Promise(resolve => setImmediate(resolve));
  return {calls, replacements, element, iconPath: vm.runInContext("project && icon(1)", context)};
}

(async () => {
  let result = await start('removed', {removed: 404, default: 200});
  assert.deepEqual(result.calls, ['removed', 'default']);
  assert.deepEqual(result.replacements, ['http://localhost/?keep=1#details']);
  assert.equal(result.element('projectPicker').value, 'default');
  assert.equal(result.iconPath, '/api/icon/1?project_id=default');
  assert.equal(result.element('workspace').hidden, false);
  assert.equal(result.element('fatal').hidden, true);
  assert.match(result.element('toast').textContent, /自动切换到默认项目/);

  result = await start('removed', {removed: 404, default: 404, gone: 404, available: 200});
  assert.deepEqual(result.calls, ['removed', 'default', 'gone', 'available']);
  assert.deepEqual(result.replacements, ['http://localhost/?project_id=available&keep=1#details']);
  assert.equal(result.element('projectPicker').value, 'available');
  assert.equal(result.iconPath, '/api/icon/1?project_id=available');

  result = await start('available', {available: 200});
  assert.deepEqual(result.calls, ['available']);
  assert.deepEqual(result.replacements, []);
  assert.equal(result.element('toast').hidden, true);

  result = await start('broken', {broken: 500});
  assert.deepEqual(result.calls, ['broken']);
  assert.deepEqual(result.replacements, []);
  assert.equal(result.element('fatal').textContent, 'HTTP 500');
  assert.equal(result.element('workspace').hidden, true);
})().catch(error => { console.error(error); process.exitCode = 1; });
""", str(ROOT / 'web/app.js')], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_controls_bind_to_real_markup_and_project_routes(self):
        ids = []

        class Markup(HTMLParser):
            def handle_starttag(self, tag, attrs):
                options = dict(attrs)
                if 'id' in options:
                    ids.append(options['id'])

        html = (ROOT / 'web/index.html').read_text()
        js = (ROOT / 'web/app.js').read_text()
        Markup().feed(html)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertFalse(set(re.findall(r"\$\('([A-Za-z]+)'\)", js)) - set(ids))
        for token in ('开源默认项目', '本地私用', 'revision_conflict', '/api/projects',
                      "'/api/lut/jobs'", 'preview_pending', '校验色域', 'mean_de00', 'sat_c_err'):
            self.assertIn(token, js)
        for control in ('项目已在另一标签页更新', '重新加载最新状态', '一键全部加入',
                        '上传自己的照片预览'):
            self.assertIn(control, html)
        self.assertIn('location.reload()', js)
        self.assertIn('/style.css', html)

    def test_lut_queue_remove_contract(self):
        html = (ROOT / 'web/index.html').read_text()
        js = (ROOT / 'web/app.js').read_text()
        css = (ROOT / 'web/style.css').read_text()
        self.assertIn('id="lutQueue" class="lut-queue" role="group"', html)
        self.assertRegex(js, r'<button type="button" class="quiet lut-remove" data-remove-job="[^"]+"[^>]+>移除</button>')
        self.assertIn(".closest('[data-remove-job]')", js)
        self.assertIn('removeFit(remove.dataset.removeJob)', js)
        self.assertIn("method: 'DELETE', headers: {'X-GRSlot-Client': 'studio-lite'}", js)
        self.assertIn('!removingFits.has(job.job_id)', js)
        self.assertIn("addFits(eligibleFits())", js)
        self.assertIn('.lut-job .lut-remove', css)

    def test_single_frame_comparison_contract(self):
        elements = {}
        frame_images = []

        class Markup(HTMLParser):
            in_frame = False

            def handle_starttag(self, tag, attrs):
                options = dict(attrs)
                if 'id' in options:
                    elements[options['id']] = options
                if options.get('id') == 'comparisonFrame':
                    self.in_frame = True
                if tag == 'img' and self.in_frame:
                    frame_images.append(options['id'])

            def handle_endtag(self, tag):
                if tag == 'figure':
                    self.in_frame = False

        html = (ROOT / 'web/index.html').read_text()
        js = (ROOT / 'web/app.js').read_text()
        css = (ROOT / 'web/style.css').read_text()
        Markup().feed(html)
        self.assertCountEqual(frame_images, ['sourcePreview', 'originalPreview', 'fittedPreview'])
        self.assertEqual(elements['comparisonFrame']['data-source'], 'source')
        self.assertEqual(elements['comparisonFrame']['data-mode'], 'split')
        self.assertEqual(elements['comparisonSlider']['type'], 'range')
        self.assertEqual(elements['comparisonSlider']['value'], '50')
        for label in ('原图 vs 拟合', '原 LUT vs 拟合', '滑动对比', '仅看原图', '仅看拟合效果',
                      '示意图，非相机实拍效果'):
            self.assertIn(label, html)
        for contract in ("comparisonSlider.addEventListener('input'", "comparisonFrame.addEventListener('pointerdown'",
                         "comparisonFrame.addEventListener('pointermove'", 'setPointerCapture',
                         "showBaseline.addEventListener('pointerdown'", "showBaseline.addEventListener('pointerup'",
                         "window.addEventListener('keydown'", "window.addEventListener('keyup'", r"event.key !== '\\'",
                         'image.decode()', 'Promise.all(entries.map'):
            self.assertIn(contract, js)
        self.assertIn('clip-path: inset(0 calc(100% - var(--split)) 0 0)', css)


if __name__ == '__main__':
    unittest.main()
