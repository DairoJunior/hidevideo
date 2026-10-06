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
