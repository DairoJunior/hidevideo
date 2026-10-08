const test = require('node:test');
const assert = require('node:assert/strict');
const HV7 = require('../frontend/js/hv7.js');
const UploadValidation = require('../frontend/js/upload-validation.js');

const mp3 = { name: 'camada.MP3', type: 'audio/mpeg', size: 100 };
const shared = {
  hv2_robustness: 'dct_qim_ecc', lsb_mode: 'cloak', lsb_intensity: 0.8,
  hv2_variation_mode: 'automatic', hv2_variation_count: 5,
  hv2_variation_template_ids: [], visual_noise_enabled: true,
  audio_perturb: true, audio_mode: 'combined', metadata_mode: 'strip',
};

test('MP3 selection rejects other extensions, empty and oversized files before transport', async () => {
  let uploads = 0;
  const controller = HV7.createUploadController({ uploadFile: async () => { uploads++; } });
  for (const file of [
    { ...mp3, name: 'wrong.wav' }, { ...mp3, size: 0 },
    { ...mp3, size: 301 * 1024 * 1024 },
  ]) await assert.rejects(controller.selectFile(file));
  assert.equal(uploads, 0);
  assert.match(HV7.validate(controller.getState()), /MP3/);
});

test('secondary upload moves through uploading, available, replacement and removal', async () => {
  let finish;
  const observed = [];
  const controller = HV7.createUploadController({
    uploadFile: () => new Promise(resolve => { finish = resolve; }),
    onChange: state => observed.push(state),
  });
  const first = controller.selectFile(mp3);
  assert.equal(controller.getState().upload.status, 'uploading');
  assert.match(HV7.validate(controller.getState()), /Aguarde/);
  finish({ videoId: 'audio-one' });
  await first;
  assert.equal(HV7.validate(controller.getState()), null);
  const replacement = controller.selectFile({ ...mp3, name: 'outra.mp3' });
  assert.equal(controller.getState().upload.uploadId, '');
  finish({ videoId: 'audio-two' });
  await replacement;
  assert.equal(controller.getState().upload.uploadId, 'audio-two');
  assert.equal(observed[1].upload.uploadId, 'audio-one', 'previous snapshots stay unchanged');
  controller.remove();
  assert.equal(controller.getState().upload, null);
  assert.match(HV7.validate(controller.getState()), /MP3/);
});

test('removed or replaced uploads cannot be resurrected by an old completion', async () => {
  const pending = [];
  const controller = HV7.createUploadController({ uploadFile: () => new Promise(resolve => pending.push(resolve)) });
  const first = controller.selectFile(mp3);
  const second = controller.selectFile({ ...mp3, name: 'second.mp3' });
  pending[1]({ videoId: 'audio-two' });
  await second;
  pending[0]({ videoId: 'audio-one' });
  await first;
  assert.equal(controller.getState().upload.uploadId, 'audio-two');
  const third = controller.selectFile(mp3);
  controller.remove();
  pending[2]({ videoId: 'audio-three' });
  await third;
  assert.equal(controller.getState().upload, null);
});

test('failed upload blocks processing and allows retry', async () => {
  const controller = HV7.createUploadController({ uploadFile: async () => { throw new Error('Sem conexão'); } });
  await assert.rejects(controller.selectFile(mp3), /Sem conexão/);
  assert.equal(controller.getState().upload.status, 'failed');
  assert.notEqual(HV7.validate(controller.getState()), null);
});

test('gain is admin-only and one secondary id is reused by every video in the batch', () => {
  const state = HV7.setAudioUpload({ ...HV7.createState(), gainMode: 'original' }, {
    uploadId: 'owned-mp3', filename: 'camada.mp3', status: 'available',
  });
  const userFields = HV7.buildHV7Fields(state, shared, false);
  assert.equal(userFields.hv7_lfe_gain_mode, 'attenuated');
  assert.equal(HV7.buildHV7Fields(state, shared, true).hv7_lfe_gain_mode, 'original');
  const payloads = ['video-one', 'video-two'].map(id => HV7.buildHV7Request(id, 'local', {
    ...userFields, video_id: 'poisoned', execution_device: 'gpu',
    hv7_audio_profile: 'balanced', _hv7_audio_path: '/private/audio.mp3',
    hide_editor_enabled: true, unrelated: true,
  }));
  assert.deepEqual(payloads.map(item => item.video_id), ['video-one', 'video-two']);
  for (const payload of payloads) {
    assert.equal(payload.hv7_audio_upload_id, 'owned-mp3');
    assert.equal(payload.hv2_variation_count, 5);
    assert.equal(payload.hv2_robustness, 'dct_qim_ecc');
    assert.equal(payload.audio_perturb, true);
    assert.equal(payload.visual_noise_enabled, true);
    for (const key of ['execution_device', 'hv7_audio_profile', '_hv7_audio_path', 'hide_editor_enabled', 'unrelated']) {
      assert.equal(key in payload, false, key);
    }
  }
});

test('HV7 accepts silent primary video and rejects primary audio or image', () => {
  assert.equal(UploadValidation.moduleAvailabilityForMedia('video', 'hide_video_7', { has_audio: false }).compatible, true);
  assert.equal(UploadValidation.moduleAvailabilityForMedia('audio', 'hide_video_7').compatible, false);
  assert.equal(UploadValidation.moduleAvailabilityForMedia('image', 'hide_video_7').compatible, false);
});

test('compact result includes base and only successful variation downloads with escaped labels', () => {
  const html = HV7.renderResult('job/one', {
    variations: [
      { state: 'completed', artifact_id: 'artifact/one', filename: '<script>.mp4' },
      { state: 'failed', artifact_id: 'bad', filename: 'failed.mp4' },
    ], variation_summary: { bundle_state: 'completed' },
  });
  assert.match(html, /href="\/api\/export\/job%2Fone"/);
  assert.match(html, /job%2Fone\/variations\/artifact%2Fone/);
  assert.match(html, /job%2Fone\/variations.zip/);
  assert.match(html, /&lt;script&gt;.mp4/);
  assert.doesNotMatch(html, /variations\/bad|<script>/);
  assert.doesNotMatch(HV7.renderResult('job', {}), /variations.zip/);
});
