'use strict';

const assert = require('assert');
const { buildHV4Fields, buildHV4Summary, validateHV4Config } = require('../frontend/js/hv4.js');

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
        hv4_model: 'tiny',
        hv4_epsilon: 0.01,
        hv4_steps: 150,
    },
);

assert.strictEqual(validateHV4Config({
    hv4_target_text: '', hv4_language: 'pt', hv4_model: 'tiny',
    hv4_epsilon: 0.01, hv4_steps: 150,
}), 'Informe o Texto B para executar o experimento local.');

assert.strictEqual(validateHV4Config({
    hv4_target_text: 'receitas', hv4_language: 'pt', hv4_model: 'tiny',
    hv4_epsilon: 0.01, hv4_steps: 150,
}), null);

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
