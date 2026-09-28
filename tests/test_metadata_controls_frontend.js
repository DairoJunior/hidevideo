const assert = require('node:assert/strict');
const {
  buildMetadataPresentation,
  normalizeMetadataMode,
} = require('../frontend/js/metadata-controls.js');

assert.equal(normalizeMetadataMode('spoof'), 'simulate_mobile');
assert.equal(normalizeMetadataMode('simulate_iphone'), 'simulate_iphone');

const iphone = buildMetadataPresentation('hide_video_6', 'simulate_iphone');
assert.match(iphone.hint, /iPhone simulado/i);
assert.doesNotMatch(iphone.hint, /falso|falsificar|autêntic/i);

const stripped = buildMetadataPresentation('hide_video_6', 'strip');
assert.match(stripped.hint, /remove/i);

console.log('Metadata controls frontend behavior: OK');
