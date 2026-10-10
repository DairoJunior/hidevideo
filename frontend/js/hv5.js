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
            hv5_visual_noise_enabled: Boolean(values.visualNoiseEnabled),
            hv5_visual_noise_type: String(values.visualNoiseType || 'gaussian'),
            hv5_visual_noise_intensity: Number(values.visualNoiseIntensity) / 100,
            hv5_audio_perturb: Boolean(values.audioEnabled),
            hv5_audio_mode: String(values.audioMode || 'combined'),
            hv5_audio_intensity: Number(values.audioIntensity) / 100,
        };
    }

    function buildHV5Request(videoId, executionRoute, config) {
        return {
            video_id: String(videoId),
            hide_mode: 'hide_video_5',
            execution_route: String(executionRoute || 'auto'),
            lsb_mode: config.lsb_mode,
            lsb_intensity: config.lsb_intensity,
            lsb_affect_bits: config.lsb_affect_bits,
            hv5_diversity_intensity: config.hv5_diversity_intensity,
            hv5_compression_robust: config.hv5_compression_robust,
            hv5_compression_quality_min: config.hv5_compression_quality_min,
            hv5_compression_quality_max: config.hv5_compression_quality_max,
            hv5_ensemble_enabled: config.hv5_ensemble_enabled,
            hv5_ensemble_profile: config.hv5_ensemble_profile,
            hv5_visual_noise_enabled: config.hv5_visual_noise_enabled,
            hv5_visual_noise_type: config.hv5_visual_noise_type,
            hv5_visual_noise_intensity: config.hv5_visual_noise_intensity,
            hv5_audio_perturb: config.hv5_audio_perturb,
            hv5_audio_mode: config.hv5_audio_mode,
            hv5_audio_intensity: config.hv5_audio_intensity,
            metadata_clean: config.metadata_clean,
            metadata_mode: config.metadata_mode,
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
        if (!['gaussian', 'uniform', 'salt_pepper'].includes(config.hv5_visual_noise_type)) {
            return 'Selecione um tipo de ruído visual válido.';
        }
        if (!Number.isFinite(config.hv5_visual_noise_intensity)
            || config.hv5_visual_noise_intensity < 0
            || config.hv5_visual_noise_intensity > 1) {
            return 'A intensidade do ruído visual deve ficar entre 0 e 100%.';
        }
        const audioModes = String(config.hv5_audio_mode || '').split(',').map(item => item.trim());
        const supportedAudio = new Set([
            'noise', 'jitter', 'combined', 'psycho', 'pitch', 'formant',
            'notch', 'room', 'phase', 'quantize', 'dither', 'all',
        ]);
        if (!audioModes.length || audioModes.some(mode => !supportedAudio.has(mode))) {
            return 'Selecione um modo de áudio válido.';
        }
        if (!Number.isFinite(config.hv5_audio_intensity)
            || config.hv5_audio_intensity < 0.1
            || config.hv5_audio_intensity > 1) {
            return 'A intensidade do áudio deve ficar entre 10 e 100%.';
        }
        return null;
    }

    function estimateHV5Time(values) {
        const frames = Math.max(1, Number(values.totalFrames) || 1);
        const duration = Math.max(0, Number(values.durationSec) || frames / 30);
        const batchCount = Math.max(1, Number.parseInt(values.batchCount, 10) || 1);
        const config = values.config || {};
        let perVideoSec = 8; // safety screening and initialization
        perVideoSec += frames * 0.06; // ensemble + LSB streaming cost
        perVideoSec += Math.max(12, duration * 1.2); // browser-compatible encode
        if (config.hv5_ensemble_enabled && config.hv5_ensemble_profile === 'balanced') perVideoSec += 5;
        if (config.hv5_compression_robust) perVideoSec += 2;
        if (config.hv5_visual_noise_enabled) perVideoSec += Math.max(2, frames * 0.004);
        if (config.hv5_audio_perturb) {
            const modes = String(config.hv5_audio_mode || 'combined').split(',');
            perVideoSec += 2 + modes.length;
        }
        perVideoSec = Math.round(perVideoSec);
        const total = perVideoSec * batchCount;
        return {
            minSec: Math.max(5, Math.round(total * 0.8)),
            maxSec: Math.max(10, Math.round(total * 1.5)),
            perVideoSec,
            batchCount,
        };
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

    return { buildHV5Fields, buildHV5Request, buildHV5Summary, estimateHV5Time, validateHV5Config };
}));
