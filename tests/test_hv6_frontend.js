const assert = require('node:assert/strict');
const path = require('node:path');

const HV6 = require(path.join(__dirname, '..', 'frontend', 'js', 'hv6.js'));

const fields = HV6.buildHV6Fields({
  strategy: 'hybrid', strength: 'balanced', faceEnabled: true,
  facePolicy: 'strict',
  ocrEnabled: true, contentEnabled: true, hashEnabled: true,
  visualEnabled: true, visualType: 'uniform', visualIntensity: 30,
  audioEnabled: true, audioMode: 'combined', audioIntensity: 35,
  metadataEnabled: true, metadataMode: 'strip',
});
assert.equal(HV6.validateHV6Config(fields), null);
assert.equal(HV6.validateHV6Config({
  ...fields,
  hv6_audio_mode: 'noise,jitter,pitch',
}), null);
assert.match(HV6.validateHV6Config({
  ...fields,
  hv6_audio_mode: 'noise,unknown',
}), /áudio/i);
assert.equal(fields.hv6_face_policy, 'strict');
assert.deepEqual(HV6.buildHV6Request('video-1', 'local', fields), {
  video_id: 'video-1', hide_mode: 'hide_video_6', execution_route: 'local',
  ...fields,
});
assert.match(HV6.validateHV6Config({ ...fields, hv6_strategy: 'unknown' }), /estratégia/i);
assert.match(HV6.validateHV6Config({ ...fields, hv6_face_policy: 'unknown' }), /política facial/i);
assert.match(HV6.validateHV6Config({ ...fields, hv6_face_enabled: false, hv6_ocr_enabled: false, hv6_content_enabled: false, hv6_hash_enabled: false }), /proteção/i);

const directed = HV6.estimateHV6Time({
  totalFrames: 300,
  durationSec: 10,
  batchCount: 1,
  config: { ...fields, hv6_strategy: 'face_track', hv6_strength: 'light', hv6_visual_enabled: false, hv6_audio_enabled: false },
});
const hybrid = HV6.estimateHV6Time({
  totalFrames: 300,
  durationSec: 10,
  batchCount: 1,
  config: { ...fields, hv6_strategy: 'hybrid', hv6_strength: 'balanced' },
});
const integral = HV6.estimateHV6Time({
  totalFrames: 300,
  durationSec: 10,
  batchCount: 2,
  config: { ...fields, hv6_strategy: 'full_frame', hv6_strength: 'intense', hv6_audio_mode: 'all' },
});
assert.ok(directed.minSec > 0 && directed.maxSec > directed.minSec);
assert.ok(hybrid.perVideoSec > directed.perVideoSec);
assert.ok(integral.perVideoSec > hybrid.perVideoSec);
assert.equal(integral.batchCount, 2);
assert.ok(integral.audioTime > 0);
