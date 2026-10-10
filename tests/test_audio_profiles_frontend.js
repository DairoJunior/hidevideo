const test = require('node:test');
const assert = require('node:assert/strict');

const AudioProfiles = require('../frontend/js/audio-profiles.js');

test('shared audio profiles build prefixed, CPU-only fields', () => {
  assert.deepEqual(AudioProfiles.buildFields({
    enabled: true, profile: 'complete', intensity: 45, modes: ['noise', 'room'], seed: 12,
  }, 'hv6'), {
    hv6_audio_enabled: true,
    hv6_audio_profile: 'complete',
    hv6_audio_mode: 'noise,room',
    hv6_audio_intensity: 0.45,
    hv6_audio_seed: 12,
  });
});

test('profile labels separate user language from admin technical names', () => {
  assert.equal(AudioProfiles.PROFILES.balanced.userLabel, 'Equilibrado');
  assert.match(AudioProfiles.PROFILES.balanced.adminDetail, /noise/i);
  assert.deepEqual(AudioProfiles.PROFILES.gentle.modes, ['psycho']);
  assert.deepEqual(AudioProfiles.PROFILES.balanced.modes, ['noise', 'jitter', 'psycho']);
  assert.deepEqual(AudioProfiles.PROFILES.complete.modes, [
    'noise', 'jitter', 'psycho', 'pitch', 'formant', 'notch', 'room',
    'phase', 'quantize', 'dither',
  ]);
});
