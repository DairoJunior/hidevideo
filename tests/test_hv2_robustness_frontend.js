const test = require('node:test');
const assert = require('node:assert/strict');
const { buildLegacyRequest } = require('../frontend/js/process-request.js');
const { render } = require('../frontend/js/media-result-report.js');

test('reports actual signature measurement separately from historical LSB scores', () => {
    const result = { hide_mode: 'hide_video_2', delivery_validation: { effect_status: 'not_retained' },
        hv2_robustness: { profile: 'dct_qim_ecc', payload_exact_match: true, crc_valid: true, encoded_bit_accuracy: 0.95 },
        processing_times_ms: { frame_modules_and_encode: 1200, metadata: 50,
            delivery_validation: 180, signature_validation: 70, total: 1500 } };
    assert.match(render(result, 'admin'), /Assinatura recuperada/);
    assert.match(render(result, 'admin'), /95\.0%/);
    assert.match(render(result, 'admin'), /módulos \+ encode=1\.20 s/);
    assert.match(render(result, 'admin'), /total=1\.50 s/);
    assert.doesNotMatch(render(result, 'user'), /dct_qim_ecc|CRC|95\.0%/);
    result.hv2_robustness.payload_exact_match = false;
    assert.match(render(result, 'admin'), /Assinatura não recuperada/);
});

test('HV2 selection is sent only with HV2, never leaks into another module', () => {
    const config = { hv2_robustness: 'dct_qim_ecc', audio_perturb: true };
    assert.equal(buildLegacyRequest('video', 'hide_video_2', 'auto', config).hv2_robustness, 'dct_qim_ecc');
    assert.equal(buildLegacyRequest('video', 'hide_video_1', 'auto', config).hv2_robustness, undefined);
});

test('experimental selection preserves every explicitly selected HV2 module', () => {
    const { selectProfile } = require('../frontend/js/hv2-robustness.js');
    const config = selectProfile({ face_attack: true, ocr_attack: true, lsb_affect_bits: 3,
        visual_noise_enabled: true, audio_perturb: true, metadata_mode: 'simulate_iphone' }, 'lsb_dct', 'admin');
    assert.equal(config.hv2_robustness, 'lsb_dct');
    assert.equal(config.lsb_affect_bits, 3);
    assert.equal(config.face_attack, true);
    assert.equal(config.ocr_attack, true);
    assert.equal(config.visual_noise_enabled, true);
    assert.equal(config.audio_perturb, true);
    assert.equal(config.metadata_mode, 'simulate_iphone');
    assert.equal(selectProfile(config, 'classic', 'admin').hv2_robustness, 'classic');
    assert.throws(() => selectProfile(config, 'dct_qim_ecc', 'user'));
});
