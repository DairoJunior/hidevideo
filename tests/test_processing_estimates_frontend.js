const test = require('node:test');
const assert = require('node:assert/strict');

const Estimates = require('../frontend/js/processing-estimates.js');
const HV7 = require('../frontend/js/hv7.js');

test('robust HV2 estimate is slower than classic and scales with five variations and ten videos', () => {
  const base = { totalFrames: 1800, durationSec: 60, batchCount: 1, config: {
    hv2_robustness: 'classic', hv2_variation_mode: 'none', hv2_variation_count: 0,
    hv2_variation_template_ids: [], audio_perturb: false, metadata_clean: true,
  }};
  const classic = Estimates.estimateHV2(base);
  const robust = Estimates.estimateHV2({ ...base, config: { ...base.config, hv2_robustness: 'dct_qim_ecc' }});
  const batch = Estimates.estimateHV2({ ...base, batchCount: 10, config: {
    ...base.config, hv2_robustness: 'dct_qim_ecc', hv2_variation_mode: 'automatic', hv2_variation_count: 5,
  }});

  assert.ok(robust.minSec > classic.minSec);
  assert.ok(batch.minSec >= robust.minSec * 40);
  assert.equal(batch.variationCount, 5);
  assert.equal(batch.batchCount, 10);
  assert.ok(batch.maxSec > batch.minSec);
});

test('HV7 estimate includes robust visual processing, LFE mux and every variation', () => {
  const base = HV7.estimateHV7Time({ durationSec: 60, variationCount: 0 });
  const varied = HV7.estimateHV7Time({ durationSec: 60, variationCount: 5 });
  assert.ok(base.minSec >= 60);
  assert.ok(varied.minSec >= base.minSec * 4);
  assert.ok(varied.maxSec > varied.minSec);
});
