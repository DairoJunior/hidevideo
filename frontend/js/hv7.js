(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.HV7 = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    const SHARED_HV2_KEYS = new Set([
        'hv2_robustness',
        'hv2_variation_mode',
        'hv2_variation_template_ids',
        'hv2_variation_count',
        'lsb_mode',
        'lsb_intensity',
        'lsb_affect_bits',
        'visual_noise_enabled',
        'visual_noise_type',
        'visual_noise_intensity',
        'audio_perturb',
        'audio_intensity',
        'audio_mode',
        'metadata_clean',
        'metadata_mode',
        'metadata_seed',
        'metadata_include_location',
        'ocr_attack',
        'lambda_ocr',
        'ocr_feature_weight',
        'face_attack',
        'lambda_face',
        'face_feature_weight',
        'face_mode',
        'face_reference_id',
        'face_ensemble',
        'face_freq_attack',
        'face_makeup_attack',
    ]);

    function createState() {
        return { upload: null, gainMode: 'attenuated' };
    }

    function setAudioUpload(state, upload) {
        return {
            ...state,
            upload: upload ? {
                uploadId: String(upload.uploadId || ''),
                filename: String(upload.filename || ''),
                status: String(upload.status || 'available'),
            } : null,
        };
    }

    function buildHV7Fields(state, hv2Fields, isAdmin) {
        const shared = Object.fromEntries(
            Object.entries(hv2Fields || {}).filter(([key]) => SHARED_HV2_KEYS.has(key)),
        );
        const requestedGain = state && state.gainMode === 'original' ? 'original' : 'attenuated';
        return {
            ...shared,
            hv7_audio_upload_id: String(state?.upload?.uploadId || ''),
            hv7_lfe_gain_mode: isAdmin ? requestedGain : 'attenuated',
        };
    }

    function buildHV7Request(mediaId, executionRoute, fields) {
        const allowed = Object.fromEntries(
            Object.entries(fields || {}).filter(([key]) => (
                key === 'hv7_audio_upload_id'
                || key === 'hv7_lfe_gain_mode'
                || SHARED_HV2_KEYS.has(key)
            )),
        );
        return {
            video_id: String(mediaId),
            hide_mode: 'hide_video_7',
            execution_route: String(executionRoute || 'auto'),
            ...allowed,
        };
    }

    function validate(state) {
        if (!state?.upload?.uploadId) return 'Envie um arquivo MP3 para usar o Hide Audio.';
        if (state.upload.status !== 'available') return 'Aguarde o upload do MP3 concluir.';
        if (!String(state.upload.filename || '').toLowerCase().endsWith('.mp3')) {
            return 'O Hide Audio aceita somente arquivos MP3.';
        }
        return null;
    }

    function estimateHV7Time(values) {
        const duration = Math.max(1, Number(values?.durationSec) || 1);
        const variations = Math.max(0, Math.min(5, Number(values?.variationCount) || 0));
        const total = Math.max(4, duration * 0.08 * (1 + variations));
        return {
            minSec: Math.max(3, Math.floor(total * 0.75)),
            maxSec: Math.max(6, Math.ceil(total * 1.5)),
            perMediaSec: Math.ceil(total),
        };
    }

    return {
        createState,
        setAudioUpload,
        buildHV7Fields,
        buildHV7Request,
        validate,
        validateHV7Config: validate,
        estimateHV7Time,
    };
}));
