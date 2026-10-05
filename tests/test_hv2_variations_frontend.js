const test = require('node:test');
const assert = require('node:assert/strict');
const HV2Variations = require('../frontend/js/hv2-variations.js');

test('manual selection keeps order and refuses a sixth item', () => {
  let state = HV2Variations.selectMode(HV2Variations.defaultState(), 'manual');
  for (const id of HV2Variations.CATALOG.slice(0, 5).map(item => item.id)) {
    state = HV2Variations.toggleTemplate(state, id);
  }
  assert.throws(
    () => HV2Variations.toggleTemplate(state, HV2Variations.CATALOG[5].id),
    /até 5/i,
  );
  assert.deepEqual(HV2Variations.buildFields(state).hv2_variation_template_ids,
    HV2Variations.CATALOG.slice(0, 5).map(item => item.id));
});

test('automatic mode accepts only one through five', () => {
  let state = HV2Variations.selectMode(HV2Variations.defaultState(), 'automatic');
  state = HV2Variations.setAutomaticCount(state, 5);
  assert.equal(HV2Variations.buildFields(state).hv2_variation_count, 5);
  assert.throws(() => HV2Variations.setAutomaticCount(state, 6));
});

test('catalog contains all stable backend profile ids in order', () => {
  assert.deepEqual(HV2Variations.CATALOG.map(item => item.id), [
    'sutil_clean', 'warm_crop', 'cool_cinematic', 'vibrant_boost', 'muted_fade',
    'zoom_quente', 'cinza_suave', 'reframe_lateral', 'sepia_leve', 'neon_pop',
    'foco_central', 'gelo', 'dark_moody', 'retro_vhs', 'limpo_pro',
    'capa_estatica', 'blur_entrada',
  ]);
});
