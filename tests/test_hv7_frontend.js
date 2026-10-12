const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');

const HV7 = require('../frontend/js/hv7.js');

test('HV7 identifies its estimate as a local CPU approximation', () => {
  const html = fs.readFileSync('frontend/index.html', 'utf8');
  assert.match(html, /Estimativa de CPU local \(faixa aproximada\)/);
  assert.match(html, /id="hv7-audio-modes" value="noise,jitter,psycho"/);
});

test('HV7 exposes CPU-only audio fields and no visual fields', () => {
  const fields = HV7.buildHV7Fields({ profile: 'balanced', intensity: 35, seed: 9 });
  assert.equal('hide_mode' in fields, false, 'mode belongs to the request envelope, not shared form state');
  assert.equal('execution_device' in fields, false, 'execution device is server-owned');
  assert.equal(Object.keys(fields).some(key => key.includes('visual')), false);
  assert.equal(fields.hv7_audio_intensity, 0.35);
});

test('HV7 request contains only its closed backend contract', () => {
  const fields = HV7.buildHV7Fields({
    profile: 'gentle', intensity: 20, abEnabled: true,
    abLayout: 'stereo_split', metadataMode: 'simulate_iphone',
  });
  const request = HV7.buildHV7Request('audio-1', 'local', fields);
  assert.equal(request.video_id, 'audio-1');
  assert.equal(request.execution_route, 'local');
  assert.equal(request.hv7_ab_layout, 'stereo_split');
  assert.equal('execution_device' in request, false);
});

test('HV7 estimate increases for complete profile and A/B output', () => {
  const gentle = HV7.estimateHV7Time({ durationSec: 30, profile: 'gentle', modes: 'psycho', abEnabled: false });
  const complete = HV7.estimateHV7Time({ durationSec: 30, profile: 'complete', modes: 'noise,jitter,psycho,pitch,formant,notch,room', abEnabled: true });
  assert.ok(gentle.minSec > 0);
  assert.ok(complete.maxSec > gentle.maxSec);
});

test('HV7 estimate is calibrated to the observed local CPU execution', () => {
  const estimate = HV7.estimateHV7Time({
    durationSec: 91.5,
    profile: 'balanced',
    modes: 'noise,jitter,psycho',
    abEnabled: true,
  });

  assert.ok(estimate.minSec <= 4, `lower bound ${estimate.minSec}s excludes the observed 4s`);
  assert.ok(estimate.maxSec >= 4, `upper bound ${estimate.maxSec}s excludes the observed 4s`);
  assert.ok(estimate.maxSec <= 15, `upper bound ${estimate.maxSec}s remains excessively pessimistic`);
  assert.equal(estimate.transformCount, 3);
});

test('HV7 estimate counts custom transforms and A/B packaging independently', () => {
  const single = HV7.estimateHV7Time({ durationSec: 120, profile: 'custom', modes: 'noise', abEnabled: false });
  const multiple = HV7.estimateHV7Time({ durationSec: 120, profile: 'custom', modes: 'noise,jitter,pitch,room', abEnabled: false });
  const withAB = HV7.estimateHV7Time({ durationSec: 120, profile: 'custom', modes: 'noise,jitter,pitch,room', abEnabled: true });

  assert.ok(multiple.perMediaSec > single.perMediaSec);
  assert.ok(withAB.perMediaSec > multiple.perMediaSec);
});
