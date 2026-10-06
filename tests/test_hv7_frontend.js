const test = require('node:test');
const assert = require('node:assert/strict');

const HV7 = require('../frontend/js/hv7.js');


function variationFields() {
  return {
    hv2_robustness: 'classic',
    lsb_mode: 'cloak',
    lsb_intensity: 0.8,
    lsb_affect_bits: 1,
    hv2_variation_mode: 'automatic',
    hv2_variation_template_ids: [],
    hv2_variation_count: 5,
  };
}


test('ordinary users cannot submit original gain', () => {
  let state = HV7.createState();
  state = HV7.setAudioUpload(state, {
    uploadId: 'audio-1', filename: 'layer.mp3', status: 'available',
  });
  state.gainMode = 'original';

  const fields = HV7.buildHV7Fields(state, variationFields(), false);

  assert.equal(fields.hv7_audio_upload_id, 'audio-1');
  assert.equal(fields.hv7_lfe_gain_mode, 'attenuated');
});


test('administrator may submit original gain', () => {
  let state = HV7.createState();
  state = HV7.setAudioUpload(state, {
    uploadId: 'audio-1', filename: 'layer.mp3', status: 'available',
  });
  state.gainMode = 'original';

  assert.equal(
    HV7.buildHV7Fields(state, variationFields(), true).hv7_lfe_gain_mode,
    'original',
  );
});


test('HV7 request carries one MP3 and shared HV2 variation snapshot', () => {
  const request = HV7.buildHV7Request('video-1', 'auto', {
    hv7_audio_upload_id: 'audio-1',
    hv7_lfe_gain_mode: 'attenuated',
    ...variationFields(),
  });

  assert.equal(request.video_id, 'video-1');
  assert.equal(request.hide_mode, 'hide_video_7');
  assert.equal(request.hv2_variation_mode, 'automatic');
  assert.deepEqual(request.hv2_variation_template_ids, []);
  assert.equal(request.hv2_variation_count, 5);
  assert.equal('execution_device' in request, false);
});


test('HV7 validation requires a completed MP3 upload', () => {
  assert.match(HV7.validate(HV7.createState()), /MP3/);
  const uploading = { ...HV7.createState(), upload: { uploadId: 'audio-1', status: 'uploading' } };
  assert.match(HV7.validate(uploading), /concluir/);
  const ready = HV7.setAudioUpload(HV7.createState(), {
    uploadId: 'audio-1', filename: 'layer.mp3', status: 'available',
  });
  assert.equal(HV7.validate(ready), null);
});


test('audio replacement keeps explicit upload state for the status card', () => {
  let state = HV7.setAudioUpload(HV7.createState(), {
    uploadId: '', filename: 'layer.mp3', status: 'uploading',
  });
  assert.equal(state.upload.status, 'uploading');
  state = HV7.setAudioUpload(state, {
    uploadId: 'audio-2', filename: '<layer>.mp3', status: 'available',
  });
  assert.equal(state.upload.uploadId, 'audio-2');
  assert.equal(state.upload.filename, '<layer>.mp3');
});


test('batch controller freezes one HV7 audio id before iterating ten videos', () => {
  const fs = require('node:fs');
  const path = require('node:path');
  const source = fs.readFileSync(path.join(__dirname, '../frontend/js/app.js'), 'utf8');
  assert.match(source, /const batchConfig = freezeProcessingConfig\(APP_STATE\.config\)/);
  assert.match(source, /processSingleVideo\(entry\.videoId, hideMode, configSnapshot\)/);
  assert.match(source, /hv7_audio_upload_id/);
});


test('HV7 exposes and synchronizes the shared HV2 visual-noise controls', () => {
  const fs = require('node:fs');
  const path = require('node:path');
  const source = fs.readFileSync(path.join(__dirname, '../frontend/js/app.js'), 'utf8');
  const mountStart = source.indexOf('function mountVisualNoisePanel(mode)');
  const mountEnd = source.indexOf('function mountMetadataPanel(mode)');
  const syncStart = source.indexOf('function _syncModeConfig(hideMode)');
  const syncEnd = source.indexOf('// HV7 reuses the exact HV2 visual protection', syncStart);
  const mountSource = source.slice(mountStart, mountEnd);
  const syncSource = source.slice(syncStart, syncEnd);

  assert.doesNotMatch(mountSource, /hide_video_7['"]\)\s*\{/);
  assert.match(mountSource, /mode === ['"]hide_video_7['"] \? ['"]hv2['"]/);
  assert.doesNotMatch(syncSource, /hideMode !== ['"]hide_video_7['"]/);
});


test('HV7 result shows success and downloads without comparison clutter', () => {
  const html = HV7.renderResult('job-1', {
    hide_mode: 'hide_video_7',
    variations: [{
      artifact_id: 'var01', state: 'completed',
      filename: 'approved_sale-hv7-var01.mp4',
    }],
    variation_summary: { bundle_state: 'completed' },
  });
  assert.match(html, /Vídeo processado com sucesso/);
  assert.match(html, /Baixar vídeo/);
  assert.match(html, /Baixar todos/);
  assert.match(html, /approved_sale-hv7-var01\.mp4/);
  assert.doesNotMatch(html, /Humano vs\. IA|JSON|original.*processado/i);
});


test('HV7 result escapes filenames and renders concise failed rows', () => {
  const html = HV7.renderResult('job/1', {
    variations: [
      { artifact_id: 'var01', state: 'failed', label: '<script>', error: 'falhou' },
    ],
    variation_summary: { bundle_state: 'failed' },
  });
  assert.doesNotMatch(html, /<script>/);
  assert.match(html, /&lt;script&gt;/);
  assert.match(html, /Não concluída/);
  assert.doesNotMatch(html, /Baixar todos/);
});
