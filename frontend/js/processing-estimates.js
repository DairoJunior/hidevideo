(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.ProcessingEstimates = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    function variationCount(config) {
        if (config?.hv2_variation_mode === 'manual') {
            return Math.min(5, (config.hv2_variation_template_ids || []).length);
        }
        if (config?.hv2_variation_mode === 'automatic') {
            return Math.max(0, Math.min(5, Number(config.hv2_variation_count) || 0));
        }
        return 0;
    }

    function estimateHV2(values) {
        const frames = Math.max(1, Number(values?.totalFrames) || 1);
        const duration = Math.max(1, Number(values?.durationSec) || frames / 30);
        const batchCount = Math.max(1, Number(values?.batchCount) || 1);
        const config = values?.config || {};
        const profile = String(config.hv2_robustness || 'dct_qim_ecc');
        const perFrame = profile === 'classic' ? 0.004 : profile === 'lsb_dct' ? 0.025 : 0.055;
        const decodeAndSignature = Math.max(8, frames * perFrame);
        const encode = Math.max(20, duration * 1.5);
        const validation = profile === 'classic' ? 6 : Math.max(12, duration * 0.7);
        const audioModes = String(config.audio_mode || 'combined').split(',').filter(Boolean).length;
        const audio = config.audio_perturb ? Math.max(4, duration * 0.18 + audioModes) : 0;
        const metadata = config.metadata_clean === false ? 0 : 2;
        const variations = variationCount(config);
        const perVariation = Math.max(20, duration * 2.0) + decodeAndSignature;
        const perMediaSec = decodeAndSignature + encode + validation + audio + metadata + variations * perVariation;
        const total = perMediaSec * batchCount;
        return {
            minSec: Math.ceil(total * 0.9),
            maxSec: Math.ceil(total * 1.8),
            perMediaSec: Math.ceil(perMediaSec),
            perturbTime: decodeAndSignature,
            audioTime: audio,
            reconstructTime: encode,
            overheadTime: validation + metadata,
            variationTime: variations * perVariation,
            variationCount: variations,
            batchCount,
        };
    }

    return { estimateHV2, variationCount };
}));
