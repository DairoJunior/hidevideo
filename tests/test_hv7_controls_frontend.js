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
    'hv7-audio-input', 'hv7-audio-replace', 'hv7-audio-remove', 'hv7-lfe-gain-db',
    'hv7-lfe-gain-value', 'hv7-gain-control', 'hv7-audio-dropzone', 'hv7-audio-status', 'hv7-audio-state',
    'hv7-audio-filename', 'hv7-audio-error', 'hv7-review-summary', 'btn-process-hv2',
    'hv7-compact-result', 'user-compact-result', 'results-section', 'results-mode-badge', 'media-result-report',
    'processing-time-info', 'summary-container', 'visual-noise-toggle',
    'hide-editor-enabled', 'hv2-variation-count', 'hv2-face-validation-toggle',
  ].map(id => [id, makeNode()]));
  nodes.get('hv7-lfe-gain-db').value = '-18';
  const alerts = [];
  const storage = new Map();
  const context = vm.createContext({
    window: { CURRENT_USER: { role } },
    document: {
      addEventListener() {}, getElementById: id => nodes.get(id) || null,
      querySelector: () => null, querySelectorAll: () => [], createElement: makeNode,
    },
    console: { log() {}, error() {} }, alert: text => alerts.push(text),
    sessionStorage: {
      setItem: (key, value) => storage.set(key, value),
      getItem: key => storage.get(key) || null,
      removeItem: key => storage.delete(key),
    },
    HV7: require('../frontend/js/hv7.js'),
    AudioProfiles: require('../frontend/js/audio-profiles.js'),
    HV2Variations: require('../frontend/js/hv2-variations.js'),
    BatchManifest: require('../frontend/js/batch-manifest.js'),
    ProcessingEstimates: require('../frontend/js/processing-estimates.js'),
    ProcessRequest: require('../frontend/js/process-request.js'),
    PublicModeAvailability: require('../frontend/js/public-mode-availability.js'),
    ExecutionRouting: { routing: { requestedRoute: 'local' }, apiErrorMessage: data => data.detail },
    connectProgress() {},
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
  assert.equal(app.nodes.get('btn-process-hv2').disabled, true);
  const upload = app.nodes.get('hv7-audio-dropzone').emit('drop', {
    dataTransfer: { files: [{ name: 'faixa.mp3', size: 100 }] },
  });
  assert.equal(app.nodes.get('btn-process-hv2').disabled, true);
  complete({ videoId: 'secondary-mp3' });
  await upload;
  assert.equal(app.nodes.get('btn-process-hv2').disabled, false);
  assert.equal(app.run('APP_STATE.videoId'), 'primary-video');
  assert.match(app.nodes.get('hv7-audio-filename').textContent, /faixa.mp3/);
  assert.match(app.nodes.get('hv7-review-summary').textContent, /faixa.mp3/);
  app.nodes.get('hv7-audio-remove').emit('click');
  assert.equal(app.nodes.get('btn-process-hv2').disabled, true);
  assert.equal(app.run('APP_STATE.videoId'), 'primary-video');
});

test('missing secondary MP3 prevents request submission and gain slider stays visible', async () => {
  const app = loadApp();
  app.run('initHV7Controls()');
  assert.equal(app.nodes.get('hv7-gain-control').classList.contains('hidden'), false);
  assert.equal(app.nodes.get('hv7-lfe-gain-db').value, '-18');
  assert.equal(app.nodes.get('hv7-lfe-gain-value').textContent, '-18 dB');
  await app.run("startProcessing('hide_video_7')");
  assert.match(app.alerts[0], /MP3/);
});

test('HV7 slider sends a clamped numeric dB value for every role', () => {
  const HV7 = require('../frontend/js/hv7.js');
  const controller = HV7.createUploadController({ uploadFile: async () => ({ videoId: 'audio' }) });
  controller.setGain(-7);
  const fields = HV7.buildHV7Fields(controller.getState(), {}, false);
  assert.equal(fields.hv7_lfe_gain_db, -7);
  assert.equal(HV7.buildHV7Request('video', 'auto', fields).hv7_lfe_gain_db, -7);
  controller.setGain(-100);
  assert.equal(HV7.buildHV7Fields(controller.getState(), {}, false).hv7_lfe_gain_db, -48);
  controller.setGain(3);
  assert.equal(HV7.buildHV7Fields(controller.getState(), {}, true).hv7_lfe_gain_db, 0);
});

test('HV7 reads current HV2 editor selections and snapshots the same secondary id for batch requests', async () => {
  const app = loadApp('admin');
  app.run('initHV7Controls()');
  app.nodes.get('hv7-audio-input').files = [{ name: 'faixa.mp3', size: 100 }];
  await app.nodes.get('hv7-audio-input').emit('change');
  app.nodes.get('visual-noise-toggle').checked = true;
  app.nodes.get('hv2-face-validation-toggle').checked = true;
  app.nodes.get('hv2-variation-count').value = '5';
  app.context.document.querySelector = selector => selector === '[data-hv2-variation-mode].active'
    ? { dataset: { hv2VariationMode: 'automatic' } } : null;
  app.run("APP_STATE.config.hide_editor_enabled = true; _syncModeConfig('hide_video_7');");
  assert.equal(app.run('APP_STATE.config.hv2_variation_count'), 5);
  assert.equal(app.run('APP_STATE.config.visual_noise_enabled'), true);
  assert.equal(app.run('APP_STATE.config.face_validation'), true);
  assert.equal(app.run('APP_STATE.config.hv7_audio_upload_id'), 'owned-audio');
  app.run('globalThis.snapshot = freezeProcessingConfig(APP_STATE.config)');
  app.nodes.get('hv7-audio-remove').emit('click');
  assert.equal(app.run("HV7.buildHV7Request('next-video', 'local', snapshot).hv7_audio_upload_id"), 'owned-audio');
  assert.equal(app.run("HV7.buildHV7Request('next-video', 'local', snapshot).face_validation"), true);
});

test('HV7 result recovery retains session job and compact download view', async () => {
  const app = loadApp();
  app.context.fetch = async () => ({ ok: true, json: async () => ({ status: 'completed', results: { hide_mode: 'hide_video_7' } }) });
  await app.run("fetchAndDisplayResults('saved-job')");
  assert.equal(app.storage.get('hidevideo:last-completed-job'), 'saved-job');
  assert.match(app.nodes.get('user-compact-result').innerHTML, /\/api\/export\/saved-job/);
  assert.match(app.nodes.get('user-compact-result').innerHTML, /Vídeo processado/);
});

test('HV7 gain changes and completed replacement cannot unlock an in-flight single job or submit twice', async () => {
  const app = loadApp('admin');
  app.run('initHV7Controls()');
  app.nodes.get('hv7-audio-input').files = [{ name: 'first.mp3', size: 100 }];
  await app.nodes.get('hv7-audio-input').emit('change');
  const requests = [];
  let accept;
  app.context.fetch = (url, options) => {
    if (url !== '/api/process') return Promise.resolve({ ok: true, json: async () => ({ status: 'completed', results: { hide_mode: 'hide_video_7' } }) });
    requests.push(JSON.parse(options.body));
    return new Promise(resolve => { accept = resolve; });
  };
  const started = app.run("startProcessing('hide_video_7')");
  assert.equal(requests.length, 1);
  app.nodes.get('hv7-lfe-gain-db').value = '-7';
  app.nodes.get('hv7-lfe-gain-db').emit('input');
  assert.equal(app.nodes.get('btn-process-hv2').disabled, true, 'pending request stays locked after gain change');
  await app.run("startProcessing('hide_video_7')");
  assert.equal(requests.length, 1, 'programmatic reentry is rejected as well as button clicks');
  accept({ ok: true, json: async () => ({ job_id: 'running-job' }) });
  await started;
  let finishUpload;
  app.context.uploadFileResumable = () => new Promise(resolve => { finishUpload = resolve; });
  app.nodes.get('hv7-audio-input').files = [{ name: 'replacement.mp3', size: 100 }];
  const replacement = app.nodes.get('hv7-audio-input').emit('change');
  assert.equal(app.nodes.get('btn-process-hv2').disabled, true);
  finishUpload({ videoId: 'replacement-audio' });
  await replacement;
  assert.equal(app.nodes.get('btn-process-hv2').disabled, true, 'running job stays locked after replacement completes');
  await app.run("startProcessing('hide_video_7')");
  assert.equal(requests.length, 1);
  app.run("onProcessingComplete('running-job')");
  assert.equal(app.nodes.get('btn-process-hv2').disabled, false, 'completion permits a new job with the new MP3');
});

test('HV7 failed submission releases processing lock but still requires a ready MP3', async () => {
  const app = loadApp();
  app.run('initHV7Controls()');
  app.nodes.get('hv7-audio-input').files = [{ name: 'first.mp3', size: 100 }];
  await app.nodes.get('hv7-audio-input').emit('change');
  let rejectRequest;
  let requests = 0;
  app.context.fetch = () => { requests++; return new Promise((_resolve, reject) => { rejectRequest = reject; }); };
  const started = app.run("startProcessing('hide_video_7')");
  app.nodes.get('hv7-audio-remove').emit('click');
  rejectRequest(new Error('Network failure'));
  await started;
  assert.equal(app.nodes.get('btn-process-hv2').disabled, true);
  await app.nodes.get('hv7-audio-input').emit('change');
  assert.equal(app.nodes.get('btn-process-hv2').disabled, false);
  const retry = app.run("startProcessing('hide_video_7')");
  assert.equal(requests, 2);
  rejectRequest(new Error('Network failure'));
  await retry;
});

test('HV7 batch stays locked across MP3 changes and releases on batch completion', async () => {
  const app = loadApp('admin');
  app.context.BATCH_STATE = { isBatch: true, files: [{ videoId: 'video-one', status: 'uploaded', name: 'one.mp4' }] };
  app.run('initHV7Controls()');
  app.nodes.get('hv7-audio-input').files = [{ name: 'first.mp3', size: 100 }];
  await app.nodes.get('hv7-audio-input').emit('change');
  let accept;
  let finishJob;
  let requests = 0;
  app.context.fetch = url => {
    if (url !== '/api/process') return Promise.resolve({ ok: true, json: async () => ({ status: 'completed', results: {} }) });
    requests++;
    return new Promise(resolve => { accept = resolve; });
  };
  app.context.watchJobProgress = () => new Promise(resolve => { finishJob = resolve; });
  const started = app.run("startProcessing('hide_video_7')");
  assert.equal(requests, 1);
  app.nodes.get('hv7-lfe-gain-db').value = '-7';
  app.nodes.get('hv7-lfe-gain-db').emit('input');
  assert.equal(app.nodes.get('btn-process-hv2').disabled, true);
  await app.run("startProcessing('hide_video_7')");
  assert.equal(requests, 1);
  accept({ ok: true, json: async () => ({ job_id: 'batch-job' }) });
  await new Promise(resolve => setImmediate(resolve));
  app.nodes.get('hv7-audio-remove').emit('click');
  finishJob();
  await started;
  assert.equal(app.nodes.get('btn-process-hv2').disabled, true, 'missing MP3 remains disabled after batch completion');
  await app.nodes.get('hv7-audio-input').emit('change');
  assert.equal(app.nodes.get('btn-process-hv2').disabled, false);
});
