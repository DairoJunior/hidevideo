const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const source = fs.readFileSync(path.join(__dirname, '../frontend/js/app.js'), 'utf8');
const HV2Variations = require('../frontend/js/hv2-variations.js');

test('controller renders mode visibility and accessible pressed state from one state', () => {
  assert.match(source, /function renderHV2VariationControls\(\)/);
  assert.match(source, /panel\.classList\.toggle\('hidden', mode !== 'manual'\)/);
  assert.match(source, /automaticPanel\.classList\.toggle\('hidden', mode !== 'automatic'\)/);
  assert.match(source, /button\.setAttribute\('aria-pressed', String\(active\)\)/);
});

test('sixth manual choice is rejected without changing the selected five', () => {
  let state = HV2Variations.selectMode(HV2Variations.defaultState(), 'manual');
  for (const item of HV2Variations.CATALOG.slice(0, 5)) {
    state = HV2Variations.toggleTemplate(state, item.id);
  }
  const selectedBefore = [...state.templateIds];
  assert.throws(() => HV2Variations.toggleTemplate(state, HV2Variations.CATALOG[5].id), /até 5/);
  assert.deepEqual(state.templateIds, selectedBefore);
});

test('HV2 sync writes current variation fields and validates before processing', () => {
  assert.match(source, /Object\.assign\(APP_STATE\.config, HV2Variations\.buildFields\(hv2VariationState\)\)/);
  assert.match(source, /const hv2VariationError = HV2Variations\.validate\(hv2VariationState\)/);
});

test('batch processing snapshots one immutable variation configuration', () => {
  assert.match(source, /const batchConfig = freezeProcessingConfig\(APP_STATE\.config\)/);
  assert.match(source, /startBatchProcessing\(hideMode, batchConfig\)/);
  assert.match(source, /BatchManifest\.create\(\s*sessionStorage, hideMode, configSnapshot, uploaded/);
  assert.match(source, /processSingleVideo\(\s*entry\.videoId, hideMode, configSnapshot, entry\.requestKey/);
  assert.match(source, /async function processSingleVideo\(videoId, hideMode, configSnapshot = APP_STATE\.config, requestKey = null\)/);
  assert.match(source, /'X-Idempotency-Key': requestKey/);
  assert.match(source, /function resumePendingBatch\(\)/);
});

test('HV2 time estimate uses the conservative robust estimator', () => {
  assert.match(source, /ProcessingEstimates\.estimateHV2\(/);
});

test('controller is initialized once and keeps the existing process handler', () => {
  assert.equal((source.match(/initHV2VariationControls\(\);/g) || []).length, 1);
  assert.doesNotMatch(source, /hv2-variation[^\n]*startProcessing/);
});
