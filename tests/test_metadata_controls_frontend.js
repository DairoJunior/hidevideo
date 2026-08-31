const assert = require('node:assert/strict');
const {
  buildMetadataPresentation,
  buildMetadataFields,
  normalizeMetadataMode,
} = require('../frontend/js/metadata-controls.js');

assert.equal(normalizeMetadataMode('spoof'), 'simulate_mobile');
assert.equal(normalizeMetadataMode('simulate_iphone'), 'simulate_iphone');

const iphone = buildMetadataPresentation('hide_video_6', 'simulate_iphone');
assert.match(iphone.hint, /iPhone simulado/i);
assert.doesNotMatch(iphone.hint, /falso|falsificar|autêntic/i);

const stripped = buildMetadataPresentation('hide_video_6', 'strip');
assert.match(stripped.hint, /remove/i);

assert.deepEqual(buildMetadataFields({ enabled: true, mode: 'simulate_iphone', seed: 7 }), {
  metadata_clean: true,
  metadata_mode: 'simulate_iphone',
  metadata_seed: 7,
  metadata_include_location: true,
});
assert.equal(buildMetadataFields({ mode: 'simulate_mobile', includeLocation: false }).metadata_include_location, false);
assert.equal(buildMetadataFields({ mode: 'strip' }).metadata_include_location, false);
assert.match(iphone.hint, /remove primeiro/i);

console.log('Metadata controls frontend behavior: OK');
