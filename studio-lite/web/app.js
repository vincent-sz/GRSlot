'use strict';
const $ = id => document.getElementById(id);
const themeKey = 'grslot-studio-theme';
const darkMode = $('darkMode');
function setDarkMode(enabled) {
  document.documentElement.dataset.theme = enabled ? 'dark' : 'light';
  darkMode.setAttribute('aria-pressed', String(enabled));
}
try { setDarkMode(localStorage.getItem(themeKey) === 'dark'); } catch {}
darkMode.addEventListener('click', () => {
  const enabled = darkMode.getAttribute('aria-pressed') !== 'true';
  setDarkMode(enabled);
  try { localStorage.setItem(themeKey, enabled ? 'dark' : 'light'); } catch {}
});
const copy = value => JSON.parse(JSON.stringify(value));
const escapeHtml = value => String(value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let catalog, project, savedProject, currentUid, category = 'all', saving = false, hasSaved = false, toastTimer;
let selectedFirmware = null, detectedModel = null, building = false, lastRevealUrl = null, lastBuiltSnapshot = null;
let ignoreUnsaved = false;
const filmById = new Map();
let projectId = new URLSearchParams(location.search).get('project_id') || 'default';
function projectUrl(path) { return path + '?project_id=' + encodeURIComponent(projectId); }
function film(uid) { return {...filmById.get(uid), ...(project.overrides[uid] || {})}; }
function icon(uid) { return film(uid).icon || projectUrl('/api/icon/' + uid); }
function selected(uid) { return project.selected.includes(uid); }
function dirty() { return JSON.stringify(project) !== JSON.stringify(savedProject); }
function validName(value) { return value === value.trim() && /^[\x20-\x7e]{1,32}$/.test(value); }
function validateName() {
  const name = $('filmName').value;
  $('filmName').setCustomValidity(name === filmById.get(currentUid).name || validName(name) ? '' : '请输入 1–32 个英文、数字或常用英文符号，首尾不留空格。');
}
function toast(message) {
  $('toast').textContent = message;
  $('toast').hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $('toast').hidden = true; }, 4500);
}
function updateStatus() {
  const total = catalog.films.length;
  const count = project.selected.length;
  const pickedText = count === total ? '已全部选中' : `已选 ${count} 款`;
  $('capacity').textContent = `胶片库共 ${total} 款 · ${pickedText}（固件最多可装 ${catalog.max_selected} 款，可导入 .cube 扩充）`;
  $('saveStatus').textContent = saving ? '正在保存…' : dirty() ? '有未保存更改' : hasSaved ? '已保存到本机' : '尚未保存';
  $('savedLocation').hidden = !hasSaved;
  $('save').disabled = saving || addingFits || (hasSaved && !dirty());
  $('discard').disabled = saving || addingFits || !dirty();
  $('openBuild').disabled = saving || addingFits;
}
function counts() {
  const result = {};
  for (const item of catalog.films) {
    const key = film(item.uid).category;
    result[key] = (result[key] || 0) + 1;
  }
  return result;
}
function renderCategories() {
  const total = counts();
  if (category !== 'all' && !total[category]) category = 'all';
  const entries = [['all', '全部胶片', catalog.films.length], ...Object.entries(catalog.categories).filter(([key]) => total[key]).map(([key, label]) => [key, label, total[key]])];
  $('categories').innerHTML = entries.map(([key, label, count]) => `<button class="category ${key === category ? 'active' : ''}" data-category="${escapeHtml(key)}">${escapeHtml(label)}<span>${count}</span></button>`).join('');
}
function visibleFilms() {
  const search = $('search').value.trim().toLowerCase();
  const group = $('groupFilter').value;
  return catalog.films.filter(original => {
    const item = film(original.uid);
    return (category === 'all' || item.category === category) && (!group || item.group === group) && (!$('selectedOnly').checked || selected(item.uid)) && (!search || [item.name, original.name, item.full_name, item.author, catalog.groups[item.group] || item.group].join(' ').toLowerCase().includes(search));
  });
}
function renderCards() {
  const items = visibleFilms();
  $('libraryTitle').textContent = category === 'all' ? '全部胶片' : catalog.categories[category];
  $('libraryCount').textContent = `${catalog.films.length} 款胶片 · 已勾选 ${project.selected.length} 款` + (items.length !== catalog.films.length ? ` · 当前显示 ${items.length} 款` : '');
  $('filmGrid').innerHTML = items.map(original => {
    const item = film(original.uid);
    const slots = project.slots.map((uid, index) => uid === item.uid ? index + 1 : null).filter(Boolean);
    return `<article class="film-card ${item.uid === currentUid ? 'current' : ''} ${selected(item.uid) ? '' : 'off'}" data-uid="${item.uid}" tabindex="0" role="button" aria-label="编辑 ${escapeHtml(item.name)}" aria-pressed="${item.uid === currentUid}"><label class="card-check"><input type="checkbox" data-toggle="${item.uid}" aria-label="纳入 ${escapeHtml(item.name)}" ${selected(item.uid) ? 'checked' : ''}></label><div class="card-art"><img src="${escapeHtml(icon(item.uid))}" alt="${escapeHtml(item.name)}" loading="lazy"></div><h3>${escapeHtml(item.name)}</h3><p>${escapeHtml(catalog.groups[item.group] || item.group)}</p><div class="card-slot">${slots.length ? 'Slot ' + slots.join(' · ') : '&nbsp;'}</div></article>`;
  }).join('');
  $('empty').hidden = items.length > 0;
}
function optionHtml(ids, chosen) {
  return ids.map(uid => `<option value="${uid}" ${uid === chosen ? 'selected' : ''}>${escapeHtml(film(uid).name)}</option>`).join('');
}
function renderSlots() {
  $('defaultSlots').innerHTML = project.slots.map((uid, index) => `
    <button type="button" class="default-slot" data-uid="${uid}">
      <span class="default-slot-label">Slot ${index + 1}</span>
      <img src="${escapeHtml(icon(uid))}" width="40" height="40" alt="">
      <span>${escapeHtml(film(uid).name)}</span>
    </button>`).join('');
  $('slots').innerHTML = project.slots.map((uid, index) => `<label class="slot-row"><span class="slot-no">0${index + 1}</span><img src="${escapeHtml(icon(uid))}" alt=""><select data-slot="${index}" aria-label="Slot ${index + 1} 默认胶片">${optionHtml(project.selected, uid)}</select></label>`).join('');
}
function renderDetails() {
  const item = film(currentUid);
  $('filmUid').textContent = 'UID ' + currentUid;
  $('detailIcon').src = icon(currentUid);
  $('detailIcon').alt = item.name;
  $('filmName').value = item.name;
  validateName();
  $('filmCategory').value = item.category;
  $('filmSource').textContent = catalog.groups[item.group] || item.group;
  $('filmAuthor').textContent = item.author;
  $('filmNotes').value = item.notes ?? '';
  $('detailSelected').checked = selected(currentUid);
}
function render() { renderCategories(); renderCards(); renderSlots(); renderDetails(); updateStatus(); }
function changed() { renderCategories(); renderCards(); renderSlots(); updateStatus(); }
function override(key, value) {
  const values = project.overrides[currentUid] || {};
  const original = filmById.get(currentUid);
  const required = project.custom_films?.[currentUid] && (key === 'name' || key === 'category');
  if (!required && (value === original[key] || (key === 'icon' && !value))) delete values[key];
  else values[key] = value;
  if (Object.keys(values).length) project.overrides[currentUid] = values;
  else delete project.overrides[currentUid];
  if (key === 'notes') updateStatus();
  else changed();
}
function toggleFilm(uid, include) {
  if (include) {
    if (!selected(uid) && project.selected.length >= catalog.max_selected) {
      render();
      toast(`最多可选择 ${catalog.max_selected} 款胶片。`);
      return;
    }
    if (!selected(uid)) project.selected.push(uid);
    project.selected.sort((a, b) => catalog.films.findIndex(f => f.uid === a) - catalog.films.findIndex(f => f.uid === b));
    render();
    return;
  }
  const affected = project.slots.map((value, index) => value === uid ? index : null).filter(value => value !== null);
  if (!affected.length) {
    project.selected = project.selected.filter(value => value !== uid);
    render();
    return;
  }
  const alternatives = project.selected.filter(value => value !== uid);
  render();
  if (!alternatives.length) { toast('请至少保留一款胶片供六槽使用。'); return; }
  $('replacementText').textContent = `${film(uid).name} 正用于 ${affected.length} 个默认槽位。替换后可取消勾选，原始胶片资料继续保存在本机。`;
  $('replacementSlots').innerHTML = affected.map(index => `<label class="replacement-row">Slot ${index + 1}<select data-replace-slot="${index}" aria-label="替换 Slot ${index + 1}">${optionHtml(alternatives, alternatives[0])}</select></label>`).join('');
  $('replacement').dataset.uid = uid;
  $('replacement').returnValue = '';
  $('replacement').showModal();
}
async function request(url, options) {
  const response = await fetch(url, options);
  const result = await response.json();
  if (!response.ok) throw Object.assign(new Error(result.error || '操作失败。'), {status: response.status, code: result.code});
  return result;
}
function postJson(url, payload) {
  return request(url, {method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-GRSlot-Client': 'studio-lite'},
    body: JSON.stringify(payload)});
}

function showConflict(error) {
  if (error.status !== 409 || error.code !== 'revision_conflict') return false;
  const dialog = $('revisionConflict');
  if (!dialog.open) dialog.showModal();
  return true;
}

async function save() {
  if (saving) return;
  const invalid = catalog.films.find(item => {
    const name = project.overrides[item.uid]?.name;
    return name !== undefined && !validName(name);
  });
  if (invalid) {
    currentUid = invalid.uid;
    renderCards();
    renderDetails();
    $('filmName').reportValidity();
    return;
  }
  const snapshot = copy(project);
  saving = true;
  updateStatus();
  try {
    const result = await postJson(projectUrl('/api/project'), snapshot);
    project.revision = result.project.revision;
    savedProject = copy(result.project);
    hasSaved = true;
    toast(dirty() ? '已保存提交时的配置，后续更改仍待保存。' : '项目已保存到本机。');
    return true;
  } catch (error) {
    if (!showConflict(error)) toast(error.message);
    return false;
  } finally { saving = false; updateStatus(); }
}
async function replaceIcon(file) {
  if (!file) return;
  if (file.size > 5 * 1024 * 1024) { toast('请选择 5MB 以内的图片。'); return; }
  const editingUid = currentUid;
  const url = URL.createObjectURL(file);
  const image = new Image();
  try {
    image.src = url;
    await image.decode();
    if (image.width * image.height > 25000000) throw new Error('图片尺寸过大，请使用较小图片。');
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 40;
    const context = canvas.getContext('2d', {alpha:true});
    const side = Math.min(image.width, image.height);
    context.drawImage(image, (image.width - side) / 2, (image.height - side) / 2, side, side, 0, 0, 40, 40);
    const png = canvas.toDataURL('image/png');
    const values = {...(project.overrides[editingUid] || {}), icon:png};
    delete values.icon_design;
    project.overrides[editingUid] = values;
    changed();
    if (currentUid === editingUid) renderDetails();
  } catch (error) { toast(error.message || '这张图片无法读取。'); }
  finally { URL.revokeObjectURL(url); $('iconFile').value = ''; }
}
$('search').addEventListener('input', renderCards);
$('selectedOnly').addEventListener('change', renderCards);
$('groupFilter').addEventListener('change', renderCards);
$('categories').addEventListener('click', event => {
  const button = event.target.closest('[data-category]');
  if (button) { category = button.dataset.category; renderCategories(); renderCards(); }
});
function selectFilm(uid) {
  currentUid = uid;
  renderCards();
  renderDetails();
}
$('defaultSlots').addEventListener('click', event => {
  const card = event.target.closest('[data-uid]');
  if (!card) return;
  selectFilm(Number(card.dataset.uid));
  $('film-editor').scrollIntoView({block: 'nearest'});
});
$('filmGrid').addEventListener('click', event => {
  if (event.target.closest('.card-check')) return;
  const card = event.target.closest('[data-uid]');
  if (card) selectFilm(Number(card.dataset.uid));
});
$('filmGrid').addEventListener('keydown', event => {
  const card = event.target;
  if (!card.matches('.film-card') || !['Enter', ' '].includes(event.key)) return;
  event.preventDefault();
  card.click();
  $('filmGrid').querySelector(`.film-card[data-uid="${currentUid}"]`)?.focus();
});
$('filmGrid').addEventListener('change', event => {
  if (event.target.matches('[data-toggle]')) toggleFilm(Number(event.target.dataset.toggle), event.target.checked);
});
$('detailSelected').addEventListener('change', event => toggleFilm(currentUid, event.target.checked));
$('filmName').addEventListener('input', event => {
  const value = event.target.value;
  validateName();
  override('name', value);
});
$('filmNotes').addEventListener('input', event => override('notes', event.target.value));
$('filmCategory').addEventListener('change', event => override('category', event.target.value));
$('details').addEventListener('submit', event => { event.preventDefault(); save(); });
$('restoreDetails').addEventListener('click', () => {
  const original = filmById.get(currentUid);
  if (project.custom_films?.[currentUid]) {
    project.overrides[currentUid] = {name: original.name, category: original.category};
  } else {
    delete project.overrides[currentUid];
  }
  render();
});
$('slots').addEventListener('change', event => {
  if (event.target.matches('[data-slot]')) { project.slots[Number(event.target.dataset.slot)] = Number(event.target.value); changed(); }
});
$('replacement').addEventListener('close', () => {
  if ($('replacement').returnValue !== 'replace') return;
  for (const choice of $('replacementSlots').querySelectorAll('select')) project.slots[Number(choice.dataset.replaceSlot)] = Number(choice.value);
  project.selected = project.selected.filter(uid => uid !== Number($('replacement').dataset.uid));
  render();
});
const iconEditor = $('iconEditor');
const iconForm = $('iconForm');
const iconCanvas = $('iconPreview');
const defaultIconDesign = {
  brand: 'FILM', small: '', main: '400',
  topInk: '#882d24', topFill: '#fac744',
  smallInk: '#ffffff', mainInk: '#ffffff', bodyFill: '#07539c',
  divider: false, dividerFill: '#e7bf42', strip: false, stripFill: '#6b507f',
};
let iconFontReady = false;

function readIconDesign() {
  return Object.fromEntries([...iconForm.elements].filter(input => input.name).map(input => [
    input.name, input.type === 'checkbox' ? input.checked : input.value.trim(),
  ]));
}

function writeIconDesign(settings) {
  for (const [key, value] of Object.entries(settings)) {
    const input = iconForm.elements.namedItem(key);
    if (input.type === 'checkbox') input.checked = value;
    else input.value = value;
  }
}

function validateIconDesign(design) {
  const keys = Object.keys(defaultIconDesign);
  if (!design || typeof design !== 'object' || Object.keys(design).length !== keys.length ||
      !keys.every(key => Object.hasOwn(design, key))) throw new Error('图标模板字段不完整或格式有误。');
  for (const [key, limit] of [['brand', 10], ['small', 10], ['main', 6]]) {
    const value = design[key];
    if (typeof value !== 'string' || value !== value.trim() ||
        (key !== 'small' && !value) || value.length > limit || /[^A-Za-z0-9 .&+-]/.test(value)) {
      throw new Error('请检查图标文字，只能使用英文字母、数字、空格及 . & + -，并遵守字符上限。');
    }
  }
  for (const key of keys) {
    if (typeof defaultIconDesign[key] === 'boolean' && typeof design[key] !== 'boolean') {
      throw new Error('图标色条开关格式有误。');
    }
    if (typeof defaultIconDesign[key] === 'string' && defaultIconDesign[key].startsWith('#') &&
        (typeof design[key] !== 'string' || !/^#[0-9a-f]{6}$/i.test(design[key]))) {
      throw new Error('图标颜色格式有误。');
    }
  }
}

function paintIcon(design) {
  const context = iconCanvas.getContext('2d');
  context.clearRect(0, 0, 40, 40);
  function rect(color, x, y, width, height) {
    context.fillStyle = color;
    context.fillRect(x, y, width, height);
  }
  function line(text, color, center, maxHeight, minHeight) {
    context.font = '100px "GRSlot Icon Lettering"';
    const size = context.measureText(text);
    const scale = Math.min(32 / (size.actualBoundingBoxLeft + size.actualBoundingBoxRight),
      maxHeight / (size.actualBoundingBoxAscent + size.actualBoundingBoxDescent));
    if ((size.actualBoundingBoxAscent + size.actualBoundingBoxDescent) * scale < minHeight) {
      throw new Error('「' + text + '」太宽，请缩短文字。');
    }
    context.save();
    context.translate(20, center);
    context.scale(scale, scale);
    context.fillStyle = color;
    context.fillText(text, (size.actualBoundingBoxLeft - size.actualBoundingBoxRight) / 2,
      (size.actualBoundingBoxAscent - size.actualBoundingBoxDescent) / 2);
    context.restore();
  }

  rect('#101214', 1, 1, 38, 38);
  rect(design.topFill, 2, 2, 36, 10);
  rect(design.bodyFill, 2, 12, 36, 26);
  if (design.divider) rect(design.dividerFill, 2, 12, 36, 2);
  if (design.strip) rect(design.stripFill, 2, 36, 36, 2);
  const top = design.divider ? 14 : 12;
  const bottom = design.strip ? 36 : 38;
  line(design.brand, design.topInk, 7, 6, 4);
  if (design.small) {
    line(design.small, design.smallInk, top + 5, 6, 4);
    line(design.main, design.mainInk, (top + 10 + bottom) / 2, 11.5, 7);
  } else {
    line(design.main, design.mainInk, (top + bottom) / 2, 13, 7);
  }
}

function previewIcon() {
  const design = readIconDesign();
  const actual = $('iconActual').getContext('2d');
  try {
    if (!iconFontReady) throw new Error('正在加载图标字体…');
    validateIconDesign(design);
    paintIcon(design);
    actual.clearRect(0, 0, 40, 40);
    actual.drawImage(iconCanvas, 0, 0);
    $('iconError').textContent = '';
    $('applyIcon').disabled = false;
    $('saveIconDesign').disabled = false;
    return design;
  } catch (error) {
    iconCanvas.getContext('2d').clearRect(0, 0, 40, 40);
    actual.clearRect(0, 0, 40, 40);
    $('iconError').textContent = error.message;
    $('applyIcon').disabled = true;
    $('saveIconDesign').disabled = true;
  }
}

$('editIcon').addEventListener('click', async () => {
  const settings = film(currentUid).icon_design || defaultIconDesign;
  writeIconDesign(settings);
  iconEditor.showModal();
  previewIcon();
  try {
    const fonts = await document.fonts.load('100px "GRSlot Icon Lettering"');
    if (!fonts.length) throw new Error();
    iconFontReady = true;
    if (iconEditor.open) previewIcon();
  } catch {
    if (iconEditor.open) $('iconError').textContent = '图标字体无法加载，请刷新页面后重试。';
  }
});
$('saveIconDesign').addEventListener('click', async () => {
  const design = previewIcon();
  if (!design) return;
  const filename = film(currentUid).name.replace(/[^A-Za-z0-9_-]+/g, '-').slice(0, 60) + '.grslot-icon.json';
  const blob = new Blob([JSON.stringify({version: 1, design}, null, 2)], {type: 'application/json'});
  try {
    if (window.showSaveFilePicker) {
      const handle = await window.showSaveFilePicker({
        suggestedName: filename,
        types: [{description: 'GRSlot 图标模板', accept: {'application/json': ['.json']}}],
      });
      const writer = await handle.createWritable();
      await writer.write(blob);
      await writer.close();
    } else {
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = filename;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
  } catch (error) {
    if (error.name !== 'AbortError') $('iconError').textContent = '无法另存图标模板。';
  }
});
const iconDesignFile = $('iconDesignFile');
$('loadIconDesign').addEventListener('click', () => iconDesignFile.click());
iconDesignFile.addEventListener('change', async () => {
  const file = iconDesignFile.files[0];
  if (!file) return;
  try {
    if (file.size > 4096) throw new Error('图标模板文件过大。');
    const {version, design} = JSON.parse(await file.text()) ?? {};
    if (!iconEditor.open || iconDesignFile.files[0] !== file) return;
    if (version !== 1) throw new Error('请选择 Studio 另存的图标模板。');
    validateIconDesign(design);
    if (!iconFontReady) throw new Error('字体正在加载，请稍后再试。');
    paintIcon(design);
    writeIconDesign(design);
    previewIcon();
  } catch (error) {
    if (iconEditor.open && iconDesignFile.files[0] === file) {
      previewIcon();
      $('iconError').textContent = error instanceof SyntaxError ? '图标模板不是有效的 JSON 文件。' : error.message;
    }
  } finally {
    if (iconDesignFile.files[0] === file) iconDesignFile.value = '';
  }
});
iconEditor.addEventListener('close', () => { iconDesignFile.value = ''; });
iconForm.addEventListener('input', previewIcon);
$('cancelIcon').addEventListener('click', () => iconEditor.close());
iconForm.addEventListener('submit', event => {
  event.preventDefault();
  const design = previewIcon();
  if (!design) return;
  project.overrides[currentUid] = {
    ...(project.overrides[currentUid] || {}),
    icon: iconCanvas.toDataURL('image/png'),
    icon_design: design,
  };
  iconEditor.close();
  changed();
  renderDetails();
});

$('changeIcon').addEventListener('click', () => $('iconFile').click());
$('iconFile').addEventListener('change', event => replaceIcon(event.target.files[0]));
$('save').addEventListener('click', save);

const buildDialog = $('buildDialog');
function isDefaultBundle() {
  if (!catalog || !project || catalog.isolated) return false;
  return JSON.stringify(project.selected) === JSON.stringify(catalog.films.map(item => item.uid)) &&
    JSON.stringify(project.slots) === JSON.stringify(catalog.defaults) &&
    Object.keys(project.overrides || {}).length === 0;
}

function updateBuildButton() {
  const envOk = Boolean(catalog?.bundled && catalog?.build_environment?.ready);
  $('startBuild').disabled = building || !envOk || !selectedFirmware || !detectedModel;
  $('buildSaveNote').hidden = !(project && (dirty() || !hasSaved));
}

function renderBuildEnvNotice() {
  const notice = $('buildEnvNotice');
  if (!catalog) { notice.hidden = true; return; }
  if (!catalog.bundled) {
    notice.textContent = '当前打开的是自定义胶片库，暂不支持在页面内直接生成，请改用命令行工具构建。';
    notice.hidden = false;
    return;
  }
  const env = catalog.build_environment || {};
  const missing = [];
  if (!env.has_clang) missing.push('Apple Clang（请运行 xcode-select --install）');
  if (!env.has_unicorn) missing.push('Unicorn 2.1.4（请在仓库根目录运行 python3 -m venv .venv && .venv/bin/python -m pip install unicorn==2.1.4）');
  if (missing.length) {
    notice.textContent = '本机尚缺构建依赖，暂不能生成固件：' + missing.join('；');
    notice.hidden = false;
  } else {
    notice.textContent = '';
    notice.hidden = true;
  }
}

async function sha256Hex(buffer) {
  const digest = await crypto.subtle.digest('SHA-256', buffer);
  return [...new Uint8Array(digest)].map(b => b.toString(16).padStart(2, '0')).join('');
}

async function inspectSelectedFirmware(file) {
  selectedFirmware = null;
  detectedModel = null;
  $('buildResult').hidden = true;
  $('buildStatus').textContent = '';
  $('firmwareMatch').hidden = true;
  $('firmwareRisk').hidden = true;
  if (!file) {
    $('firmwareFileName').textContent = '将官方原厂固件 .bin 拖到这里，或点击下方按钮选择';
    updateBuildButton();
    return;
  }
  $('firmwareFileName').textContent = `已选择：${file.name}（${(file.size / 1024 / 1024).toFixed(2)} MB）`;
  if (file.size > 35 * 1024 * 1024) {
    $('firmwareMatch').textContent = '文件过大，不是受支持的 GR III 2.10 或 GR IIIx 1.60 官方固件。';
    $('firmwareMatch').className = 'build-badge error';
    $('firmwareMatch').hidden = false;
    updateBuildButton();
    return;
  }
  $('firmwareMatch').textContent = '正在核对原厂固件校验码…';
  $('firmwareMatch').className = 'build-badge';
  $('firmwareMatch').hidden = false;
  try {
    const buffer = await file.arrayBuffer();
    const digest = await sha256Hex(buffer);
    const match = (catalog.supported_models || []).find(item => item.sha256 === digest && item.size === buffer.byteLength);
    if (!match) {
      $('firmwareMatch').textContent = '未识别：只支持原版未改动的 GR III 2.10（fwdc239b.bin）或 GR IIIx 1.60（fwdc243b.bin）。';
      $('firmwareMatch').className = 'build-badge error';
      updateBuildButton();
      return;
    }
    selectedFirmware = file;
    detectedModel = match;
    $('firmwareMatch').textContent = `已识别：${match.model} 官方 ${match.firmware}（输出 ${match.filename}）`;
    $('firmwareMatch').className = 'build-badge ok';
    const risk = $('firmwareRisk');
    if (match.key === 'gr3x') {
      risk.textContent = '实验性支持提示：GR IIIx 1.60 已通过本机容器、字节核对与 ARM 启动模拟，但作者尚未在真机上刷机实测；请仅用于当前已是官方 1.60 的 GR IIIx（已升至 1.71 的机身无法降级，切勿使用）。';
      risk.hidden = false;
    } else if (!isDefaultBundle()) {
      risk.textContent = '当前项目使用自定义胶片或配置（GR III 2.10 已包含五档画幅框、白色 HDF / 红色 800T、黑柔风格 1/8·1/4·1/2 及 RAW 处理机内后期实时预览与保存）。生成结果仅代表本机校验通过，需要单独进行实机验证。';
      risk.hidden = false;
    } else {
      risk.textContent = '提示：标准 GR III 2.10 已升级集成五档画幅框、白色 HDF / 红色 800T、黑柔风格 1/8·1/4·1/2 及 RAW 处理机内后期实时预览与保存（同源运行时已通过作者实机验收），当前公开 56 款（含 LinksLumi 400）新打包固件已通过本机容器与 ARM 校验，待实机确认。';
      risk.hidden = false;
    }
  } catch (error) {
    $('firmwareMatch').textContent = '读取固件失败：' + (error.message || '未知错误');
    $('firmwareMatch').className = 'build-badge error';
  }
  updateBuildButton();
}

function renderBuildConfigPreview() {
  if (!project || !catalog) return;
  const slotSummary = project.slots.map((uid, idx) => `Slot ${idx + 1}: ${film(uid).name}`).join(' · ');
  $('buildConfigPreview').textContent = `本次打包配置：已选 ${project.selected.length} 款胶片 ｜ ${slotSummary}`;
}

$('keepSlotsOnly').addEventListener('click', () => {
  const uniqueSlots = [];
  for (const uid of project.slots) {
    if (!uniqueSlots.includes(uid)) uniqueSlots.push(uid);
  }
  project.selected = uniqueSlots;
  render();
  toast(`已精简为当前 6 槽所用 ${uniqueSlots.length} 款胶片。`);
});

$('selectAllFilms').addEventListener('click', () => {
  const allIds = catalog.films.map(item => item.uid);
  if (allIds.length > catalog.max_selected) {
    toast(`当前库有 ${allIds.length} 款，超过固件上限 ${catalog.max_selected} 款，请筛选后勾选。`);
    return;
  }
  project.selected = allIds;
  render();
  toast(`已全选 ${allIds.length} 款胶片。`);
});

$('selectVisibleFilms').addEventListener('click', () => {
  const visibleIds = visibleFilms().map(item => item.uid);
  const merged = [...project.selected];
  let added = 0;
  for (const uid of visibleIds) {
    if (!merged.includes(uid)) {
      if (merged.length >= catalog.max_selected) {
        toast(`已达到上限 ${catalog.max_selected} 款，本次新增 ${added} 款，其余未勾选。`);
        project.selected = merged;
        render();
        return;
      }
      merged.push(uid);
      added += 1;
    }
  }
  project.selected = merged;
  render();
  toast(added ? `已将当前筛选的 ${added} 款胶片加入选片。` : '当前筛选结果已全部在选片中。');
});

let buildEnvRequest = 0;
$('openBuild').addEventListener('click', async () => {
  if (!project || !catalog) return;
  if (lastBuiltSnapshot && JSON.stringify(project) !== lastBuiltSnapshot) {
    $('buildResult').hidden = true;
    $('buildCopyWarning').hidden = true;
    $('buildStatus').textContent = '';
    lastRevealUrl = null;
    $('revealFirmware').hidden = true;
  }
  renderBuildConfigPreview();
  const current = catalog;
  const id = ++buildEnvRequest;
  current.build_environment = null;
  const notice = $('buildEnvNotice');
  notice.hidden = false;
  notice.textContent = '正在检查构建依赖…';
  updateBuildButton();
  buildDialog.showModal();
  try {
    const env = await request('/api/build-environment');
    if (id !== buildEnvRequest || current !== catalog) return;
    current.build_environment = env;
    renderBuildEnvNotice();
    updateBuildButton();
  } catch (error) {
    if (id === buildEnvRequest && current === catalog)
      notice.textContent = '检查构建依赖失败，请重新打开弹窗。' + error.message;
  }
});
$('closeBuild').addEventListener('click', () => { if (!building) buildDialog.close(); });
$('pickFirmware').addEventListener('click', () => $('firmwareFile').click());
$('firmwareFile').addEventListener('change', event => inspectSelectedFirmware(event.target.files[0]));
$('firmwareDrop').addEventListener('dragover', event => {
  event.preventDefault();
  $('firmwareDrop').classList.add('dragover');
});
$('firmwareDrop').addEventListener('dragleave', () => $('firmwareDrop').classList.remove('dragover'));
$('firmwareDrop').addEventListener('drop', event => {
  event.preventDefault();
  $('firmwareDrop').classList.remove('dragover');
  const file = event.dataTransfer?.files?.[0];
  if (file) inspectSelectedFirmware(file);
});

$('startBuild').addEventListener('click', async () => {
  if (building || !selectedFirmware || !detectedModel) return;
  building = true;
  $('buildResult').hidden = true;
  $('closeBuild').disabled = true;
  updateBuildButton();
  try {
    if (dirty() || !hasSaved) {
      $('buildStatus').textContent = '正在保存当前配置…';
      if (!await save()) {
        $('buildStatus').textContent = '项目保存未完成。';
        return;
      }
      if (dirty() || !hasSaved) throw new Error('项目保存未完成，请先保存后再试。');
    }
    $('buildStatus').textContent = '正在本机生成并校验固件（大约需要 10–30 秒）…';
    const result = await request(projectUrl('/api/build'), {
      method: 'POST',
      headers: {'Content-Type': 'application/octet-stream', 'X-GRSlot-Client': 'studio-lite', 'X-GRSlot-Revision': String(project.revision)},
      body: selectedFirmware,
    });
    const receipt = result.receipt || {};
    const cameraText = receipt.camera_status === 'CAMERA_PROVEN_SAME_SHA'
      ? '与已实机验证通过的 GR III 2.10 构建逐字节一致'
      : (receipt.model === 'GR IIIx'
        ? '实验版，尚未在真实 GR IIIx 机身实测'
        : (isDefaultBundle()
          ? '升级画幅与 HDF 后的公开 59 款新构建，已通过本机校验，尚未在真机实测'
          : '自定义配置，已通过本机校验，尚未在真机实测'));
    $('buildResultSummary').textContent = `${receipt.model || ''} ${receipt.firmware_version || ''} 生成成功（已通过本机容器与模拟校验；实机状态：${cameraText}）。输出文件：${receipt.output_filename || ''}`;
    $('buildOutputDir').value = result.firmware_path || result.output_dir || '';
    $('downloadFirmware').href = result.download_url || '#';
    $('downloadFirmware').download = receipt.output_filename || 'firmware.bin';
    lastRevealUrl = result.reveal_url || null;
    lastBuiltSnapshot = JSON.stringify(project);
    $('revealFirmware').hidden = !lastRevealUrl;
    const expectedName = receipt.output_filename || 'fwdc239b.bin';
    $('buildCopyWarning').textContent = `拷入 SD 卡根目录时，文件名必须保持为 ${expectedName}（不能带 (1)、日期或其他后缀）。点「在访达中显示固件」可直接定位标准原名文件。`;
    $('buildCopyWarning').hidden = false;
    $('buildResult').hidden = false;
    $('buildStatus').textContent = '固件已在你电脑本地生成完毕，可直接点「在访达中显示固件」拷到 SD 卡根目录。';
  } catch (error) {
    if (!showConflict(error)) $('buildStatus').textContent = '生成失败：' + (error.message || '未知错误');
  } finally {
    building = false;
    $('closeBuild').disabled = false;
    updateBuildButton();
  }
});

$('revealFirmware').addEventListener('click', async () => {
  if (!lastRevealUrl) return;
  try {
    const res = await request(lastRevealUrl, {
      method: 'POST',
      headers: {'X-GRSlot-Client': 'studio-lite'},
    });
    toast(res.revealed ? '已在访达中定位到标准原名固件。' : '请从上方路径目录中复制固件文件。');
  } catch (error) {
    toast('打开访达失败：' + (error.message || '未知错误'));
  }
});

$('copyBuildDir').addEventListener('click', async () => {
  const field = $('buildOutputDir');
  try {
    await navigator.clipboard.writeText(field.value);
    toast('已复制固件文件路径。');
  } catch {
    field.focus();
    field.select();
    toast('路径已选中，请按 Command-C 复制。');
  }
});
$('copyPath').addEventListener('click', async () => {
  const field = $('projectPath');
  try {
    await navigator.clipboard.writeText(field.value);
    toast('已复制项目 JSON 路径。');
  } catch {
    field.focus();
    field.select();
    toast('路径已选中，请按 Command-C 复制。');
  }
});
$('discard').addEventListener('click', () => { project = copy(savedProject); render(); });
window.addEventListener('beforeunload', event => { if (!ignoreUnsaved && project && dirty()) { event.preventDefault(); event.returnValue = ''; } });
function setProject(data, focusUid) {
  catalog = data;
  project = copy(data.project);
  savedProject = copy(data.project);
  hasSaved = data.saved;
  $('projectPath').value = data.project_path;
  filmById.clear();
  for (const item of data.films) filmById.set(item.uid, item);
  currentUid = filmById.has(focusUid) ? focusUid : data.films[0].uid;
  $('groupFilter').innerHTML = '<option value="">全部版本</option>' + [...new Set(data.films.map(f => f.group))].map(group => `<option value="${escapeHtml(group)}">${escapeHtml(data.groups[group] || group)}</option>`).join('');
  const options = Object.entries(data.categories).map(([key, label]) => `<option value="${escapeHtml(key)}">${escapeHtml(label)}</option>`).join('');
  $('filmCategory').innerHTML = options;
  $('fitCategory').innerHTML = options;
  $('workspace').hidden = false;
  $('lutPanel').hidden = !data.bundled;
  render();
}

function openProject(id) {
  location.assign(id === 'default' ? '/' : '/?project_id=' + encodeURIComponent(id));
}

$('projectPicker').addEventListener('change', event => {
  const id = event.target.value;
  event.target.value = projectId;
  openProject(id);
});
$('newProject').addEventListener('click', () => {
  $('newProjectForm').reset();
  $('newProjectError').textContent = '';
  $('newProjectDialog').showModal();
});
$('cancelNewProject').addEventListener('click', () => $('newProjectDialog').close());
$('newProjectForm').addEventListener('submit', async event => {
  event.preventDefault();
  $('createProject').disabled = true;
  try {
    const created = await postJson('/api/projects', {name: $('newProjectName').value});
    $('newProjectDialog').close();
    openProject(created.project_id);
  } catch (error) {
    $('newProjectError').textContent = error.message;
  } finally {
    $('createProject').disabled = false;
  }
});
$('keepEditing').addEventListener('click', () => $('revisionConflict').close());
$('reloadProject').addEventListener('click', () => {
  ignoreUnsaved = true;
  location.reload();
});

async function initializeProject() {
  const url = new URL(location.href);
  const [initial, list] = await Promise.all([
    request(projectUrl('/api/project')).catch(error => {
      if (error.status !== 404 || !url.searchParams.has('project_id')) throw error;
      return error;
    }),
    request('/api/projects'),
  ]);
  let data = initial;
  if (initial instanceof Error) {
    const alternatives = ['default', ...list.projects.map(item => item.project_id).filter(id => id !== 'default')];
    for (const id of alternatives) {
      if (id === projectId) continue;
      try {
        data = await request('/api/project?project_id=' + encodeURIComponent(id));
      } catch (error) {
        if (error.status !== 404) throw error;
        continue;
      }
      projectId = id;
      if (id === 'default') url.searchParams.delete('project_id');
      else url.searchParams.set('project_id', id);
      history.replaceState(history.state, '', url);
      break;
    }
    if (data === initial) throw initial;
  }
  setProject(data);
  for (const item of list.projects) {
    const label = item.project_id === 'default' ? '开源默认项目' : `本地私用 · ${item.name}`;
    $('projectPicker').add(new Option(label, item.project_id));
  }
  $('projectPicker').value = projectId;
  $('newProject').disabled = !list.can_create;
  $('projectBar').hidden = false;
  if (data !== initial) {
    toast(projectId === 'default' ? '原项目不存在，已自动切换到默认项目。' : '原项目不存在，已自动切换到可用项目。');
  }
  if (data.bundled) refreshQueue();
}

initializeProject().catch(error => {
  $('fatal').textContent = error.message;
  $('fatal').hidden = false;
  $('saveStatus').textContent = '读取失败';
});

let fitJobs = [], activeFit = null, pollingFits = false, fitTimer;
let addingFits = false, uploadingLuts = false, uploadingPhoto = false;
const fitDrafts = new Map();
const removingFits = new Set();
let queueRemovalVersion = 0;
const jobsUrl = '/api/lut/jobs';
const comparison = $('fitComparison');
const comparisonFrame = $('comparisonFrame');
const comparisonSlider = $('comparisonSlider');
const showBaseline = $('showBaseline');
const comparisonImages = {source: 'sourcePreview', original: 'originalPreview', fitted: 'fittedPreview'};
let comparisonSource = 'source', comparisonMode = 'split', requestedPreview;
let splitPointer = null, baselinePress = null, heldBaselineClick = false, baselineKeyDown = false;

function renderComparisonMode() {
  const mode = baselinePress || baselineKeyDown ? 'baseline' : comparisonMode;
  comparisonFrame.dataset.source = comparisonSource;
  comparisonFrame.dataset.mode = mode;
  comparisonSlider.hidden = comparisonMode !== 'split';
  const label = comparisonSource === 'source' ? '原图' : '原 LUT';
  $('comparisonLabel').textContent = label;
  showBaseline.textContent = '仅看' + label;
  for (const button of $('comparisonSources').querySelectorAll('[data-source]')) {
    button.setAttribute('aria-pressed', button.dataset.source === comparisonSource);
  }
  for (const button of $('comparisonModes').querySelectorAll('[data-mode]')) {
    button.setAttribute('aria-pressed', button.dataset.mode === mode);
  }
}

async function renderComparisonImages(job) {
  const entries = Object.entries(comparisonImages);
  const version = job?.previews.source;
  if (!version || !entries.every(([name]) => job.previews[name])) {
    requestedPreview = undefined;
    comparison.hidden = true;
    return;
  }
  if (requestedPreview === version) return;
  requestedPreview = version;
  if ($('sourcePreview').getAttribute('src')?.split('?')[0] !== version.split('?')[0]) {
    comparison.hidden = true;
  }
  try {
    const images = await Promise.all(entries.map(async ([name, id]) => {
      const image = $(id).cloneNode(false);
      image.src = job.previews[name];
      await image.decode();
      return image;
    }));
    if (requestedPreview !== version) return;
    const {naturalWidth, naturalHeight} = images[0];
    comparisonFrame.style.setProperty('--ratio', naturalWidth / naturalHeight);
    for (const image of images) $(image.id).replaceWith(image);
    comparison.hidden = false;
  } catch {
    if (requestedPreview === version) $('previewStatus').textContent = '无法加载对比预览。';
  }
}

function moveComparison(event) {
  const {left, width} = comparisonFrame.getBoundingClientRect();
  comparisonSlider.value = Math.max(0, Math.min(100, 100 * (event.clientX - left) / width));
  comparisonFrame.style.setProperty('--split', comparisonSlider.value + '%');
}

$('comparisonSources').addEventListener('click', event => {
  const button = event.target.closest('[data-source]');
  if (!button) return;
  comparisonSource = button.dataset.source;
  renderComparisonMode();
});
$('comparisonModes').addEventListener('click', event => {
  const button = event.target.closest('[data-mode]');
  if (!button || (button === showBaseline && event.detail && heldBaselineClick)) return;
  comparisonMode = button.dataset.mode;
  renderComparisonMode();
});
comparisonSlider.addEventListener('input', () => {
  comparisonFrame.style.setProperty('--split', comparisonSlider.value + '%');
});
comparisonFrame.addEventListener('pointerdown', event => {
  if (event.button !== 0 || splitPointer !== null || comparisonFrame.dataset.mode !== 'split') return;
  splitPointer = event.pointerId;
  comparisonFrame.setPointerCapture(splitPointer);
  moveComparison(event);
});
comparisonFrame.addEventListener('pointermove', event => {
  if (event.pointerId === splitPointer && comparisonFrame.dataset.mode === 'split') moveComparison(event);
});
comparisonFrame.addEventListener('lostpointercapture', event => {
  if (event.pointerId === splitPointer) splitPointer = null;
});
showBaseline.addEventListener('pointerdown', event => {
  if (event.button !== 0 || baselinePress) return;
  heldBaselineClick = false;
  baselinePress = {id: event.pointerId, started: event.timeStamp};
  showBaseline.setPointerCapture(event.pointerId);
  renderComparisonMode();
});
showBaseline.addEventListener('pointerup', event => {
  if (event.pointerId !== baselinePress?.id) return;
  heldBaselineClick = event.timeStamp - baselinePress.started >= 250;
  baselinePress = null;
  renderComparisonMode();
});
showBaseline.addEventListener('lostpointercapture', event => {
  if (event.pointerId !== baselinePress?.id) return;
  baselinePress = null;
  renderComparisonMode();
});
window.addEventListener('keydown', event => {
  if (event.key !== '\\' || event.isComposing || event.ctrlKey || event.metaKey || event.altKey ||
      comparison.hidden || $('fitDetails').hidden || !$('lutPanel').open || $('lutPanel').hidden ||
      document.querySelector('dialog[open]') || event.target.isContentEditable ||
      event.target.matches?.('input:not([type="range"]), textarea, select')) return;
  event.preventDefault();
  baselineKeyDown = true;
  renderComparisonMode();
});
window.addEventListener('keyup', event => {
  if (event.key !== '\\' || !baselineKeyDown) return;
  baselineKeyDown = false;
  renderComparisonMode();
});
window.addEventListener('blur', () => {
  baselineKeyDown = false;
  heldBaselineClick = Boolean(baselinePress);
  baselinePress = null;
  renderComparisonMode();
});

function fitMessage(message, error = false) {
  const node = $('lutMessage');
  node.textContent = message;
  node.className = error ? 'build-warning' : 'build-note';
  node.hidden = !message;
  const command = catalog?.fit_install_command;
  $('fitInstall').hidden = !command || !message.includes(command);
  if (command) $('fitInstallCommand').value = command;
}

function eligibleFits() {
  return fitJobs.filter(job => job.status === 'complete' && !job.added_uid && !removingFits.has(job.job_id));
}

function draftFor(job) {
  if (!fitDrafts.has(job.job_id)) {
    const name = job.name.replace(/\.cube$/i, '').replace(/[^\x20-\x7e]/g, '').trim().slice(0, 32).trim();
    fitDrafts.set(job.job_id, {name: name || 'Custom LUT', category: 'my-luts', notes: ''});
  }
  return fitDrafts.get(job.job_id);
}

function renderFitQueue() {
  const labels = {queued: '排队中', validating: '校验色域', fitting: '拟合中', complete: '完成', error: '已拦截'};
  $('lutQueue').innerHTML = fitJobs.map(job => {
    const label = job.added_uid ? '已加入项目' : labels[job.status];
    const status = job.status === 'fitting' ? `${label} ${job.progress}%` : label;
    return `<div class="lut-job">
      <button type="button" class="quiet" data-job="${escapeHtml(job.job_id)}" aria-pressed="${job.job_id === activeFit}" ${job.status === 'complete' ? '' : 'disabled'}>${escapeHtml(job.name)}</button>
      <span>${escapeHtml(status)}</span>
      <button type="button" class="quiet lut-remove" data-remove-job="${escapeHtml(job.job_id)}" aria-label="移除 ${escapeHtml(job.name)}" ${removingFits.has(job.job_id) ? 'disabled' : ''}>移除</button>
      ${job.error ? `<p class="build-warning">${escapeHtml(job.error)}</p>` : ''}
    </div>`;
  }).join('');
  $('addAllFits').disabled = addingFits || !eligibleFits().length;
  renderFitDetails();
}

function renderFitDetails() {
  const job = fitJobs.find(item => item.job_id === activeFit && item.status === 'complete');
  $('fitDetails').hidden = !job;
  renderComparisonImages(job);
  if (!job) return;
  $('fitTitle').textContent = job.name;
  const m = job.metrics;
  const rating = m.mean_de00 < 2 && m.p95_de00 < 5 ? '极佳' : m.mean_de00 < 5 ? '良好' : '可用（偏差较大）';
  $('fitMetrics').textContent = `${rating} · 平均 ΔE00 ${m.mean_de00.toFixed(2)} · 黑位 ΔL* ${m.black_l_err.toFixed(2)} · 中灰 ΔL* ${m.midgray_l_err.toFixed(2)} · 饱和度 ΔC* ${m.sat_c_err.toFixed(2)}`;
  $('previewStatus').textContent = job.preview_error ? '预览失败：' + job.preview_error
    : job.preview_pending || uploadingPhoto ? '正在渲染对比图…' : '';
  $('pickPhoto').disabled = uploadingPhoto || job.preview_pending;
  $('fitForm').hidden = Boolean(job.added_uid);
  $('addFit').disabled = addingFits || removingFits.has(job.job_id);
  const draft = draftFor(job);
  $('fitName').value = draft.name;
  $('fitCategory').value = draft.category;
  $('fitNotes').value = draft.notes;
}

async function refreshQueue() {
  if (pollingFits) return;
  pollingFits = true;
  clearTimeout(fitTimer);
  const removalVersion = queueRemovalVersion;
  try {
    const response = await request(projectUrl(jobsUrl));
    if (removalVersion !== queueRemovalVersion || removingFits.size) return;
    if (JSON.stringify(response.jobs) !== JSON.stringify(fitJobs)) {
      fitJobs = response.jobs;
      if (!fitJobs.some(job => job.job_id === activeFit)) {
        activeFit = fitJobs.find(job => job.status === 'complete')?.job_id;
      }
      renderFitQueue();
    }
  } catch (error) {
    fitMessage(error.message, true);
  } finally {
    pollingFits = false;
    if ($('lutPanel').open || fitJobs.some(job => ['queued', 'validating', 'fitting'].includes(job.status) || job.preview_pending)) {
      fitTimer = setTimeout(refreshQueue, 800);
    }
  }
}

async function removeFit(jobId) {
  if (addingFits || removingFits.has(jobId)) return;
  removingFits.add(jobId);
  fitMessage('');
  renderFitQueue();
  try {
    await request(projectUrl(`${jobsUrl}/${jobId}`), {
      method: 'DELETE', headers: {'X-GRSlot-Client': 'studio-lite'},
    });
  } catch (error) {
    if (error.status !== 404) {
      removingFits.delete(jobId);
      fitMessage(error.message, true);
      renderFitQueue();
      return;
    }
  }
  // A poll started before the deletion may still contain this job.
  queueRemovalVersion++;
  const index = fitJobs.findIndex(job => job.job_id === jobId);
  fitJobs = fitJobs.filter(job => job.job_id !== jobId);
  fitDrafts.delete(jobId);
  removingFits.delete(jobId);
  if (activeFit === jobId) {
    const next = [...fitJobs.slice(index), ...fitJobs.slice(0, index)]
      .filter(job => job.status === 'complete' && !removingFits.has(job.job_id));
    activeFit = (next.find(job => job.previews.source) || next[0])?.job_id;
  }
  renderFitQueue();
}

function readBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(',')[1]);
    reader.onerror = () => reject(new Error('文件读取失败：' + file.name));
    reader.readAsDataURL(file);
  });
}

async function submitLuts(fileList) {
  const files = [...fileList];
  if (!files.length || uploadingLuts) return;
  const maxFile = 24 * 1024 * 1024;
  if (files.length > 16 || files.some(file => !/\.cube$/i.test(file.name) || !file.size || file.size > maxFile)) {
    fitMessage('每批请选择 1–16 个 .cube 文件，每份不超过 24 MiB。', true);
    return;
  }
  if (files.reduce((size, file) => size + 4 * Math.ceil(file.size / 3), 4096) > 96 * 1024 * 1024) {
    fitMessage('上传批次过大，请分批导入。', true);
    return;
  }
  uploadingLuts = true;
  $('pickLuts').disabled = true;
  fitMessage('正在读取 LUT 文件…');
  try {
    const payload = await Promise.all(files.map(async file => ({name: file.name, data: await readBase64(file)})));
    await postJson(projectUrl(jobsUrl), {files: payload});
    fitMessage('');
  } catch (error) {
    fitMessage(error.message, true);
  } finally {
    uploadingLuts = false;
    $('pickLuts').disabled = false;
    refreshQueue();
  }
}

async function uploadPhoto(file) {
  if (!file || uploadingPhoto || !activeFit) return;
  if (!/\.(jpe?g|png)$/i.test(file.name) || !file.size || file.size > 18 * 1024 * 1024) {
    fitMessage('请选择 18 MiB 以内的 JPG 或 PNG 图像。', true);
    return;
  }
  uploadingPhoto = true;
  renderFitDetails();
  try {
    await request(projectUrl(`${jobsUrl}/${activeFit}/preview`), {method: 'POST',
      headers: {'Content-Type': 'application/octet-stream', 'X-GRSlot-Client': 'studio-lite'}, body: file});
    fitMessage('');
  } catch (error) {
    fitMessage(error.message, true);
  } finally {
    uploadingPhoto = false;
    refreshQueue();
  }
}

async function addFits(jobs) {
  if (!jobs.length || addingFits || saving || building) return;
  const items = jobs.map(job => ({job_id: job.job_id, ...draftFor(job)}));
  const invalid = items.find(item => !validName(item.name));
  if (invalid) {
    activeFit = invalid.job_id;
    renderFitQueue();
    $('fitName').focus();
    fitMessage('胶片名称须为 1–32 个英文、数字或英文符号，首尾不能留空格。', true);
    return;
  }
  if (project.selected.length + items.length > catalog.max_selected) {
    fitMessage(`选片上限为 ${catalog.max_selected} 款，请先取消部分勾选。`, true);
    return;
  }
  addingFits = true;
  $('workspace').inert = true;
  updateStatus();
  renderFitQueue();
  try {
    if (dirty() && !await save()) return;
    if (dirty()) return;
    const result = await postJson(projectUrl(jobsUrl + '/add'), {items, revision: project.revision});
    const added = items.map((item, index) => ({
      uid: result.uids[index], name: item.name, category: item.category, group: 'user-import', author: 'OwnFit V2',
    }));
    setProject({...catalog, project: result.project, films: [...catalog.films, ...added], saved: true}, result.uids[0]);
    category = 'all';
    $('search').value = '';
    fitJobs = fitJobs.map(job => {
      const index = items.findIndex(item => item.job_id === job.job_id);
      return index < 0 ? job : {...job, added_uid: result.uids[index]};
    });
    render();
    fitMessage(`已加入 ${items.length} 款胶片，可在 Golden 六槽中选择。`);
  } catch (error) {
    if (!showConflict(error)) fitMessage(error.message, true);
  } finally {
    addingFits = false;
    $('workspace').inert = false;
    updateStatus();
    renderFitQueue();
    refreshQueue();
  }
}

$('lutPanel').addEventListener('toggle', () => { if ($('lutPanel').open) refreshQueue(); });
$('copyFitInstall').addEventListener('click', async () => {
  const field = $('fitInstallCommand');
  try {
    await navigator.clipboard.writeText(field.value);
    toast('已复制安装命令。');
  } catch {
    field.focus();
    field.select();
    toast('命令已选中，请按 Command-C 复制。');
  }
});
$('pickLuts').addEventListener('click', () => $('lutFiles').click());
$('lutFiles').addEventListener('change', event => { submitLuts(event.target.files); event.target.value = ''; });
$('lutDrop').addEventListener('dragover', event => { event.preventDefault(); $('lutDrop').classList.add('dragover'); });
$('lutDrop').addEventListener('dragleave', () => $('lutDrop').classList.remove('dragover'));
$('lutDrop').addEventListener('drop', event => {
  event.preventDefault();
  $('lutDrop').classList.remove('dragover');
  submitLuts(event.dataTransfer.files);
});
$('lutQueue').addEventListener('click', event => {
  const remove = event.target.closest('[data-remove-job]');
  if (remove) {
    removeFit(remove.dataset.removeJob);
    return;
  }
  const button = event.target.closest('[data-job]');
  if (!button) return;
  activeFit = button.dataset.job;
  fitMessage('');
  renderFitQueue();
});
$('pickPhoto').addEventListener('click', () => $('previewPhoto').click());
$('previewPhoto').addEventListener('change', event => { uploadPhoto(event.target.files[0]); event.target.value = ''; });
for (const [id, key] of [['fitName', 'name'], ['fitCategory', 'category'], ['fitNotes', 'notes']]) {
  $(id).addEventListener('input', event => {
    const job = fitJobs.find(item => item.job_id === activeFit);
    if (job) draftFor(job)[key] = event.target.value;
  });
}
$('fitForm').addEventListener('submit', event => {
  event.preventDefault();
  addFits(eligibleFits().filter(job => job.job_id === activeFit));
});
$('addAllFits').addEventListener('click', () => addFits(eligibleFits()));
