'use strict';

const assert = require('node:assert/strict');
const {
    buildHV5Fields,
    buildHV5Request,
    buildHV5Summary,
    estimateHV5Time,
    validateHV5Config,
} = require('../frontend/js/hv5.js');

const fields = buildHV5Fields({
    lsbMode: 'cloak',
    lsbIntensity: '60',
    lsbBits: '1',
    diversityIntensity: '30',
    compressionRobust: true,
    ensembleEnabled: true,
    ensembleProfile: 'balanced',
    visualNoiseEnabled: true,
    visualNoiseType: 'uniform',
    visualNoiseIntensity: '40',
    audioEnabled: true,
    audioMode: 'psycho',
    audioIntensity: '35',
});

assert.equal(fields.lsb_intensity, 0.6);
assert.equal(fields.hv5_diversity_intensity, 0.3);
assert.equal(fields.hv5_compression_robust, true);
assert.equal(fields.hv5_visual_noise_enabled, true);
assert.equal(fields.hv5_visual_noise_type, 'uniform');
assert.equal(fields.hv5_visual_noise_intensity, 0.4);
assert.equal(fields.hv5_audio_perturb, true);
assert.equal(fields.hv5_audio_mode, 'psycho');
assert.equal(fields.hv5_audio_intensity, 0.35);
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
    hv5_visual_noise_enabled: true,
    hv5_visual_noise_type: 'uniform',
    hv5_visual_noise_intensity: 0.4,
    hv5_audio_perturb: true,
    hv5_audio_mode: 'psycho',
    hv5_audio_intensity: 0.35,
    metadata_clean: true,
    metadata_mode: 'strip',
});
assert.match(validateHV5Config({ ...fields, lsb_affect_bits: 4 }), /bits/i);
assert.deepEqual(buildHV5Summary({ content_screening: { status: 'allowed' }, streaming: true }), [
    { label: 'Triagem defensiva', value: 'Concluída', tone: 'success' },
    { label: 'Processamento', value: 'Streaming', tone: 'success' },
]);

assert.deepEqual(estimateHV5Time({
    totalFrames: 300,
    durationSec: 10,
    batchCount: 2,
    config: fields,
}), {
    minSec: 80,
    maxSec: 150,
    perVideoSec: 50,
    batchCount: 2,
});

console.log('HV5 frontend behavior: OK');
