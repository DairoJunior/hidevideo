const test = require('node:test');
const assert = require('node:assert/strict');

let ProcessRequest = null;
try {
  ProcessRequest = require('../frontend/js/process-request.js');
} catch (_error) {
  // RED: the shared request-envelope builder does not exist yet.
}

test('selected legacy module cannot be overwritten by stale HV7 form state', () => {
  assert.ok(ProcessRequest, 'process-request frontend module must exist');
  const request = ProcessRequest.buildLegacyRequest('upload-1', 'hide_video_2', 'local', {
    hide_mode: 'hide_video_7',
    execution_route: 'cloud',
    execution_device: 'cpu',
    lsb_mode: 'cloak',
    lsb_intensity: 0.8,
  });

  assert.equal(request.video_id, 'upload-1');
  assert.equal(request.hide_mode, 'hide_video_2');
  assert.equal(request.execution_route, 'local');
  assert.equal('execution_device' in request, false);
  assert.equal(request.lsb_mode, 'cloak');
});

test('non-finite stale values are omitted instead of becoming JSON null', () => {
  assert.ok(ProcessRequest, 'process-request frontend module must exist');
  const request = ProcessRequest.buildLegacyRequest('upload-2', 'hide_image_1', 'auto', {
    visual_noise_intensity: Number.NaN,
    eps: 4 / 255,
  });

  assert.equal('visual_noise_intensity' in request, false);
  assert.equal(request.eps, 4 / 255);
});

test('HV2 variation fields survive the HV2 and HV7 request envelopes', () => {
  const variationFields = {
    hv2_variation_mode: 'automatic',
    hv2_variation_template_ids: [],
    hv2_variation_count: 5,
  };
  const hv2 = ProcessRequest.buildLegacyRequest('upload-2', 'hide_video_2', 'auto', variationFields);
  assert.equal(hv2.hv2_variation_mode, 'automatic');
  assert.equal(hv2.hv2_variation_count, 5);

  const hv7 = ProcessRequest.buildLegacyRequest('upload-7', 'hide_video_7', 'auto', variationFields);
  assert.equal(hv7.hv2_variation_mode, 'automatic');
  assert.equal(hv7.hv2_variation_count, 5);

  for (const mode of ['hide_video_1', 'hide_video_3', 'hide_image_1', 'media_tools']) {
    const request = ProcessRequest.buildLegacyRequest('upload-other', mode, 'auto', variationFields);
    assert.equal('hv2_variation_mode' in request, false);
    assert.equal('hv2_variation_template_ids' in request, false);
    assert.equal('hv2_variation_count' in request, false);
  }
});

test('independent face validation is sent only with HV2 and HV7', () => {
  for (const mode of ['hide_video_2', 'hide_video_7']) {
    const request = ProcessRequest.buildLegacyRequest('upload', mode, 'auto', { face_validation: true });
    assert.equal(request.face_validation, true);
  }
  for (const mode of ['hide_video_1', 'hide_video_3', 'hide_video_4', 'hide_video_5', 'hide_video_6', 'hide_image_1']) {
    const request = ProcessRequest.buildLegacyRequest('upload', mode, 'auto', { face_validation: true });
    assert.equal('face_validation' in request, false);
  }
});

test('switching from HV7 to a legacy module omits the stale secondary input', () => {
  const request = ProcessRequest.buildLegacyRequest('video', 'hide_video_2', 'local', {
    hv7_audio_upload_id: 'audio', hv7_lfe_gain_mode: 'original', hv2_variation_count: 0,
  });
  assert.equal('hv7_audio_upload_id' in request, false);
  assert.equal('hv7_lfe_gain_mode' in request, false);
});
