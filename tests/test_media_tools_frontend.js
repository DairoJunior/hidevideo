const assert = require('node:assert/strict');
const path = require('node:path');

let MediaTools = null;
try {
  MediaTools = require(path.join(__dirname, '..', 'frontend', 'js', 'media-tools.js'));
} catch (_error) {
  // The first RED run should clearly report that the feature module is absent.
}

assert.ok(MediaTools, 'the standalone media-tools frontend module must exist');

assert.equal(MediaTools.supportsMediaKind('video'), true);
assert.equal(MediaTools.supportsMediaKind('image'), true);
assert.equal(MediaTools.supportsMediaKind('audio'), false);

const metadataOnly = MediaTools.estimateSeconds({
  mediaKind: 'video',
  duration: 60,
  visualNoiseEnabled: false,
  metadataEnabled: true,
});
const withNoise = MediaTools.estimateSeconds({
  mediaKind: 'video',
  duration: 60,
  visualNoiseEnabled: true,
  metadataEnabled: true,
});
assert.ok(withNoise.minSec > metadataOnly.minSec);
assert.ok(withNoise.maxSec > withNoise.minSec);

const request = MediaTools.buildRequest('upload-123', 'local', {
  visual_noise_enabled: true,
  visual_noise_type: 'salt_pepper',
  visual_noise_intensity: 0.35,
  metadata_clean: true,
  metadata_mode: 'simulate_iphone',
  metadata_seed: 17,
  metadata_include_location: false,
  target_model: 'both',
  audio_perturb: true,
});

assert.deepEqual(request, {
  video_id: 'upload-123',
  hide_mode: 'media_tools',
  execution_route: 'local',
  visual_noise_enabled: true,
  visual_noise_type: 'salt_pepper',
  visual_noise_intensity: 0.35,
  metadata_clean: true,
  metadata_mode: 'simulate_iphone',
  metadata_seed: 17,
  metadata_include_location: false,
});

assert.equal(
  MediaTools.validate({
    visual_noise_enabled: false,
    metadata_clean: false,
  }),
  'Ative o processamento de metadados, o ruído visual ou ambos.',
);

console.log('Standalone media tools frontend behavior: OK');
