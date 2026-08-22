(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.HV5 = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    function buildHV5Fields(values) {
        return {
            lsb_mode: String(values.lsbMode || 'cloak'),
            lsb_intensity: Number(values.lsbIntensity) / 100,
            lsb_affect_bits: Number.parseInt(values.lsbBits, 10),
            hv5_diversity_intensity: Number(values.diversityIntensity) / 100,
            hv5_compression_robust: Boolean(values.compressionRobust),
            hv5_compression_quality_min: 65,
            hv5_compression_quality_max: 90,
            hv5_ensemble_enabled: Boolean(values.ensembleEnabled),
            hv5_ensemble_profile: String(values.ensembleProfile || 'balanced'),
            nsfw_attack: false,
        };
    }

    function validateHV5Config(config) {
        if (!['cloak', 'embed'].includes(config.lsb_mode)) {
            return 'Selecione um modo LSB válido.';
        }
        if (!Number.isFinite(config.lsb_intensity) || config.lsb_intensity < 0 || config.lsb_intensity > 1) {
            return 'A intensidade LSB deve ficar entre 0 e 100%.';
        }
        if (!Number.isInteger(config.lsb_affect_bits) || config.lsb_affect_bits < 1 || config.lsb_affect_bits > 3) {
            return 'A quantidade de bits deve ficar entre 1 e 3.';
        }
        if (!Number.isFinite(config.hv5_diversity_intensity)
            || config.hv5_diversity_intensity < 0
            || config.hv5_diversity_intensity > 0.6) {
            return 'A diversidade deve ficar entre 0 e 60%.';
        }
        if (!['light', 'balanced'].includes(config.hv5_ensemble_profile)) {
            return 'Selecione um perfil de conjunto válido.';
        }
        return null;
    }

    function buildHV5Summary(result) {
        const screening = result?.content_screening?.status;
        return [
            {
                label: 'Triagem defensiva',
                value: screening === 'allowed' ? 'Concluída' : 'Bloqueada',
                tone: screening === 'allowed' ? 'success' : 'warning',
            },
            {
                label: 'Processamento',
                value: result?.streaming ? 'Streaming' : '—',
                tone: result?.streaming ? 'success' : '',
            },
        ];
    }

    return { buildHV5Fields, buildHV5Summary, validateHV5Config };
}));
