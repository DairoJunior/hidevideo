'use strict';

const assert = require('assert');
const {
    buildHV4Fields,
    buildHV4Request,
    buildHV4Rows,
    buildHV4Summary,
    validateHV4Config,
} = require('../frontend/js/hv4.js');

assert.deepStrictEqual(
    buildHV4Fields({
        targetText: '  receitas saudáveis  ',
        language: 'pt',
        model: 'tiny',
        epsilon: '0.01',
        steps: '150',
    }),
    {
        hv4_target_text: 'receitas saudáveis',
        hv4_language: 'pt',
        hv4_model: 'base',
        hv4_primary_asr: 'whisper',
        hv4_validation_asr: ['whisper', 'xlsr'],
        hv4_epsilon: 0.01,
        hv4_steps: 150,
    },
);

assert.strictEqual(validateHV4Config({
    hv4_target_text: '', hv4_language: 'pt', hv4_model: 'base',
    hv4_epsilon: 0.01, hv4_steps: 150,
}), 'Informe o Texto B para executar o experimento local.');

assert.strictEqual(validateHV4Config({
    hv4_target_text: 'receitas', hv4_language: 'pt', hv4_model: 'base',
    hv4_epsilon: 0.01, hv4_steps: 150,
}), null);

assert.deepStrictEqual(buildHV4Request('video-current', 'local', {
    video_id: 'video-stale',
    hide_mode: 'hide_video_7',
    execution_route: 'cloud',
    hv4_target_text: 'receitas',
    hv4_language: 'pt',
    hv4_model: 'base',
    hv4_primary_asr: 'whisper',
    hv4_validation_asr: ['whisper', 'xlsr'],
    hv4_epsilon: 0.01,
    hv4_steps: 150,
    visual_noise_enabled: true,
    visual_noise_type: 'uniform',
    visual_noise_intensity: 0.2,
    metadata_clean: true,
    metadata_mode: 'strip',
    metadata_seed: 23,
    metadata_include_location: false,
    hv4_audio_enabled: true,
    hv4_audio_mode: 'noise,jitter',
    hv4_audio_intensity: 0.4,
    hv4_audio_seed: 17,
}), {
    video_id: 'video-current',
    hide_mode: 'hide_video_4',
    execution_route: 'local',
    hv4_target_text: 'receitas',
    hv4_language: 'pt',
    hv4_model: 'base',
    hv4_primary_asr: 'whisper',
    hv4_validation_asr: ['whisper', 'xlsr'],
    hv4_epsilon: 0.01,
    hv4_steps: 150,
    visual_noise_enabled: true,
    visual_noise_type: 'uniform',
    visual_noise_intensity: 0.2,
    metadata_clean: true,
    metadata_mode: 'strip',
    metadata_seed: 23,
    metadata_include_location: false,
    hv4_audio_enabled: true,
    hv4_audio_mode: 'noise,jitter',
    hv4_audio_intensity: 0.4,
    hv4_audio_seed: 17,
});

assert.deepStrictEqual(HV4.estimateHV4Time({
    durationSec: 45,
    steps: 150,
    audioEnabled: true,
    audioMode: 'noise,jitter',
    validatorCount: 2,
    batchCount: 1,
}), {
    minSec: 146,
    maxSec: 275,
    perturbTime: 90,
    audioTime: 7,
    reconstructTime: 54,
    validationTime: 24,
    overheadTime: 8,
    batchCount: 1,
});

assert.deepStrictEqual(buildHV4Summary({
    target_text: 'receitas',
    original_transcript: 'texto original',
    adversarial_transcript: 'receitas',
    target_matched: true,
    snr_db: 25.4,
    linf: 0.01,
}), [
    { label: 'Texto B', value: 'receitas', tone: '' },
    { label: 'ASR original', value: 'texto original', tone: '' },
    { label: 'ASR processado', value: 'receitas', tone: 'success' },
    { label: 'Alvo local exato', value: 'Sim', tone: 'success' },
    { label: 'SNR', value: '25.4 dB', tone: '' },
    { label: 'L∞', value: '0.01', tone: '' },
]);

console.log('HV4 frontend behavior: OK');

const publicResult = buildHV4Rows({ asr_evaluations: {
    whisper: { status: 'validated', exact: true, similarity: 1 },
    xlsr: { status: 'unsupported' },
}}, false);
assert.deepStrictEqual(publicResult.rows.map(row => row.model), ['Whisper Base', 'Wav2Vec2/XLS-R CTC']);
assert.strictEqual(publicResult.technicalDetails, null);
