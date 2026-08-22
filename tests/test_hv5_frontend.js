'use strict';

const assert = require('node:assert/strict');
const { buildHV5Fields, buildHV5Request, buildHV5Summary, validateHV5Config } = require('../frontend/js/hv5.js');

const fields = buildHV5Fields({
    lsbMode: 'cloak',
    lsbIntensity: '60',
    lsbBits: '1',
    diversityIntensity: '30',
    compressionRobust: true,
    ensembleEnabled: true,
    ensembleProfile: 'balanced',
});

assert.equal(fields.lsb_intensity, 0.6);
assert.equal(fields.hv5_diversity_intensity, 0.3);
assert.equal(fields.hv5_compression_robust, true);
assert.equal(validateHV5Config(fields), null);
assert.deepEqual(buildHV5Request('video-1', 'local', {
    ...fields,
    metadata_clean: true,
    metadata_mode: 'strip',
    clip_target_text: 'must-not-leak',
    ensemble_models: Array(100).fill('must-not-leak'),
}), {
    video_id: 'video-1',
    hide_mode: 'hide_video_5',
    execution_route: 'local',
    lsb_mode: 'cloak',
    lsb_intensity: 0.6,
    lsb_affect_bits: 1,
    hv5_diversity_intensity: 0.3,
    hv5_compression_robust: true,
    hv5_compression_quality_min: 65,
    hv5_compression_quality_max: 90,
    hv5_ensemble_enabled: true,
    hv5_ensemble_profile: 'balanced',
    metadata_clean: true,
    metadata_mode: 'strip',
});
assert.match(validateHV5Config({ ...fields, lsb_affect_bits: 4 }), /bits/i);
assert.deepEqual(buildHV5Summary({ content_screening: { status: 'allowed' }, streaming: true }), [
    { label: 'Triagem defensiva', value: 'Concluída', tone: 'success' },
    { label: 'Processamento', value: 'Streaming', tone: 'success' },
]);

console.log('HV5 frontend behavior: OK');
