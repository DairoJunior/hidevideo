const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

function makeNode() {
  const classes = new Set();
  const listeners = {};
  return {
    value: '', checked: false, disabled: false, textContent: '', innerHTML: '', files: [],
    classList: {
      toggle(name, enabled) { if (enabled) classes.add(name); else classes.delete(name); },
      add(name) { classes.add(name); }, remove(name) { classes.delete(name); },
      contains(name) { return classes.has(name); },
    },
    addEventListener(type, callback) { listeners[type] = callback; },
    emit(type, event = {}) { return listeners[type]?.({ preventDefault() {}, stopPropagation() {}, ...event }); },
    setAttribute() {}, click() {}, appendChild() {}, closest() { return null; },
  };
}

function loadApp(role = 'user') {
  const nodes = new Map([
    'hv7-audio-input', 'hv7-audio-replace', 'hv7-audio-remove', 'hv7-lfe-gain-mode',
    'hv7-gain-control', 'hv7-audio-dropzone', 'hv7-audio-status', 'hv7-audio-state',
    'hv7-audio-filename', 'hv7-audio-error', 'hv7-review-summary', 'btn-process-hv7',
    'hv7-compact-result', 'results-section', 'results-mode-badge', 'media-result-report',
    'processing-time-info', 'summary-container', 'visual-noise-toggle',
    'hide-editor-enabled', 'hv2-variation-count',
  ].map(id => [id, makeNode()]));
  nodes.get('hv7-lfe-gain-mode').value = 'original';
  const alerts = [];
  const storage = new Map();
  const context = vm.createContext({
    window: { CURRENT_USER: { role } },
    document: {
      addEventListener() {}, getElementById: id => nodes.get(id) || null,
      querySelector: () => null, querySelectorAll: () => [], createElement: makeNode,
    },
    console: { log() {}, error() {} }, alert: text => alerts.push(text),
    sessionStorage: { setItem: (key, value) => storage.set(key, value), removeItem: key => storage.delete(key) },
    HV7: require('../frontend/js/hv7.js'),
    AudioProfiles: require('../frontend/js/audio-profiles.js'),
    HV2Variations: require('../frontend/js/hv2-variations.js'),
    VisualNoise: require('../frontend/js/visual-noise.js'),
    uploadFileResumable: async () => ({ videoId: 'owned-audio' }),
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../frontend/js/app.js'), 'utf8'), context);
  vm.runInContext("updateTimeEstimate = () => {}; APP_STATE.videoId = 'primary-video'; APP_STATE.hideMode = 'hide_video_7';", context);
  return { context, nodes, alerts, storage, run: source => vm.runInContext(source, context) };
}

test('MP3 dropzone uploads separately, blocks pending work, replaces and removes', async () => {
  const app = loadApp();
  let complete;
  app.context.uploadFileResumable = () => new Promise(resolve => { complete = resolve; });
  app.run('initHV7Controls()');
  assert.equal(app.nodes.get('btn-process-hv7').disabled, true);
  const upload = app.nodes.get('hv7-audio-dropzone').emit('drop', {
    dataTransfer: { files: [{ name: 'faixa.mp3', size: 100 }] },
  });
  assert.equal(app.nodes.get('btn-process-hv7').disabled, true);
  complete({ videoId: 'secondary-mp3' });
  await upload;
  assert.equal(app.nodes.get('btn-process-hv7').disabled, false);
  assert.equal(app.run('APP_STATE.videoId'), 'primary-video');
  assert.match(app.nodes.get('hv7-audio-filename').textContent, /faixa.mp3/);
  assert.match(app.nodes.get('hv7-review-summary').textContent, /faixa.mp3/);
  app.nodes.get('hv7-audio-remove').emit('click');
  assert.equal(app.nodes.get('btn-process-hv7').disabled, true);
  assert.equal(app.run('APP_STATE.videoId'), 'primary-video');
});

test('missing secondary MP3 prevents request submission and gain presentation follows role', async () => {
  const app = loadApp();
  app.run('initHV7Controls()');
  assert.equal(app.nodes.get('hv7-gain-control').classList.contains('hidden'), true);
  assert.equal(app.nodes.get('hv7-lfe-gain-mode').value, 'attenuated');
  await app.run("startProcessing('hide_video_7')");
  assert.match(app.alerts[0], /MP3/);
  app.context.window.CURRENT_USER.role = 'admin';
  app.run('renderHV7AudioState()');
  assert.equal(app.nodes.get('hv7-gain-control').classList.contains('hidden'), false);
});

test('HV7 reads current HV2 editor selections and snapshots the same secondary id for batch requests', async () => {
  const app = loadApp('admin');
  app.run('initHV7Controls()');
  app.nodes.get('hv7-audio-input').files = [{ name: 'faixa.mp3', size: 100 }];
  await app.nodes.get('hv7-audio-input').emit('change');
  app.nodes.get('visual-noise-toggle').checked = true;
  app.nodes.get('hv2-variation-count').value = '5';
  app.context.document.querySelector = selector => selector === '[data-hv2-variation-mode].active'
    ? { dataset: { hv2VariationMode: 'automatic' } } : null;
  app.run("APP_STATE.config.hide_editor_enabled = true; _syncModeConfig('hide_video_7');");
  assert.equal(app.run('APP_STATE.config.hv2_variation_count'), 5);
  assert.equal(app.run('APP_STATE.config.visual_noise_enabled'), true);
  assert.equal(app.run('APP_STATE.config.hv7_audio_upload_id'), 'owned-audio');
  app.run('globalThis.snapshot = freezeProcessingConfig(APP_STATE.config)');
  app.nodes.get('hv7-audio-remove').emit('click');
  assert.equal(app.run("HV7.buildHV7Request('next-video', 'local', snapshot).hv7_audio_upload_id"), 'owned-audio');
});

test('HV7 result recovery retains session job and compact download view', async () => {
  const app = loadApp();
  app.context.fetch = async () => ({ ok: true, json: async () => ({ status: 'completed', results: { hide_mode: 'hide_video_7' } }) });
  await app.run("fetchAndDisplayResults('saved-job')");
  assert.equal(app.storage.get('hidevideo:last-completed-job'), 'saved-job');
  assert.match(app.nodes.get('hv7-compact-result').innerHTML, /\/api\/export\/saved-job/);
  assert.equal(app.nodes.get('summary-container').classList.contains('hidden'), true);
});
