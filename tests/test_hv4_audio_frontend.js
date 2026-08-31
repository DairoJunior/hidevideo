const assert = require('node:assert/strict');
const {
  HV4_AUDIO_MODES,
  buildHV4AudioFields,
  normalizeHV4AudioModes,
} = require('../frontend/js/hv4-audio.js');

assert.deepStrictEqual(HV4_AUDIO_MODES, [
  'noise', 'jitter', 'psycho', 'pitch', 'formant', 'notch', 'room',
]);
assert.strictEqual(normalizeHV4AudioModes('combined'), 'noise,jitter');
assert.strictEqual(normalizeHV4AudioModes('all'), HV4_AUDIO_MODES.join(','));
assert.strictEqual(normalizeHV4AudioModes('noise,noise,pitch'), 'noise,pitch');
assert.throws(() => normalizeHV4AudioModes('unknown'), /unsupported_hv4_audio_mode/);

assert.deepStrictEqual(buildHV4AudioFields({
  enabled: true,
  mode: 'all',
  intensity: '45',
  seed: '19',
}), {
  hv4_audio_enabled: true,
  hv4_audio_mode: HV4_AUDIO_MODES.join(','),
  hv4_audio_intensity: 0.45,
  hv4_audio_seed: 19,
});

console.log('HV4 audio frontend behavior: OK');
