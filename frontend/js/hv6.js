(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.HV6 = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    const STRATEGIES = new Set(['face_track', 'full_frame', 'hybrid']);
    const STRENGTHS = new Set(['light', 'balanced', 'intense']);
    const FACE_POLICIES = new Set(['continuous', 'strict']);
    const VISUAL_TYPES = new Set(['gaussian', 'uniform', 'salt_pepper']);
    const AUDIO_MODES = new Set(['noise', 'jitter', 'combined', 'psycho', 'pitch', 'formant', 'notch', 'room', 'all']);

    function buildHV6Fields(values) {
        const audioProfiles = (typeof globalThis !== 'undefined' && globalThis.AudioProfiles)
            || (typeof require === 'function' ? require('./audio-profiles.js') : null);
        const audioFields = audioProfiles ? audioProfiles.buildFields({
            enabled: Boolean(values.audioEnabled),
            profile: values.audioProfile || 'balanced',
            intensity: values.audioIntensity,
            modes: values.audioModes || values.audioMode,
            seed: values.audioSeed,
        }, 'hv6') : {
            hv6_audio_enabled: Boolean(values.audioEnabled),
            hv6_audio_profile: String(values.audioProfile || 'balanced'),
            hv6_audio_mode: String(values.audioMode || 'combined'),
            hv6_audio_intensity: Number(values.audioIntensity ?? 35) / 100,
            hv6_audio_seed: values.audioSeed == null ? null : Number.parseInt(values.audioSeed, 10),
        };
        const metadataMode = String(values.metadataMode || 'strip');
        const simulatedMetadata = metadataMode === 'simulate_iphone' || metadataMode === 'simulate_mobile';
        return {
            hv6_strategy: String(values.strategy || 'hybrid'),
            hv6_strength: String(values.strength || 'balanced'),
            hv6_face_policy: String(values.facePolicy || 'continuous'),
            hv6_face_enabled: values.faceEnabled !== false,
            hv6_ocr_enabled: values.ocrEnabled !== false,
            hv6_content_enabled: values.contentEnabled !== false,
            hv6_hash_enabled: values.hashEnabled !== false,
            hv6_visual_enabled: Boolean(values.visualEnabled),
            hv6_visual_type: String(values.visualType || 'gaussian'),
            hv6_visual_intensity: Number(values.visualIntensity ?? 25) / 100,
            ...audioFields,
            hv6_metadata_enabled: values.metadataEnabled !== false,
            hv6_metadata_mode: metadataMode,
            hv6_metadata_seed: values.metadataSeed == null || values.metadataSeed === '' ? null : Number.parseInt(values.metadataSeed, 10),
            hv6_metadata_include_location: values.metadataIncludeLocation == null
                ? simulatedMetadata
                : Boolean(values.metadataIncludeLocation),
        };
    }

    function buildHV6Request(videoId, executionRoute, config) {
        return { video_id: String(videoId), hide_mode: 'hide_video_6', execution_route: String(executionRoute || 'auto'), ...Object.fromEntries(Object.entries(config).filter(([key]) => key.startsWith('hv6_'))) };
    }

    function validateHV6Config(config) {
        if (!STRATEGIES.has(config.hv6_strategy)) return 'Selecione uma estratégia de proteção válida.';
        if (!STRENGTHS.has(config.hv6_strength)) return 'Selecione uma intensidade válida.';
        if (!FACE_POLICIES.has(config.hv6_face_policy)) return 'Selecione uma política facial válida.';
        if (![config.hv6_face_enabled, config.hv6_ocr_enabled, config.hv6_content_enabled, config.hv6_hash_enabled].some(Boolean)) return 'Mantenha ao menos uma frente de proteção ativa.';
        if (!VISUAL_TYPES.has(config.hv6_visual_type) || !Number.isFinite(config.hv6_visual_intensity) || config.hv6_visual_intensity < 0 || config.hv6_visual_intensity > 1) return 'Revise a camada visual.';
        const audioModes = String(config.hv6_audio_mode || '').split(',').map((mode) => mode.trim()).filter(Boolean);
        if (!audioModes.length || !audioModes.every((mode) => AUDIO_MODES.has(mode)) || !Number.isFinite(config.hv6_audio_intensity) || config.hv6_audio_intensity < 0.1 || config.hv6_audio_intensity > 1) return 'Revise a proteção de áudio.';
        if (!['preserve', 'strip', 'simulate_iphone', 'simulate_mobile'].includes(config.hv6_metadata_mode)) return 'Selecione um modo de metadados válido.';
        return null;
    }

    function estimateHV6Time(values) {
        const frames = Math.max(1, Number(values.totalFrames) || 1);
        const duration = Math.max(0, Number(values.durationSec) || frames / 30);
        const batchCount = Math.max(1, Number.parseInt(values.batchCount, 10) || 1);
        const config = values.config || {};
        const strategyFactor = {
            face_track: 0.78,
            hybrid: 1,
            full_frame: 1.22,
        }[config.hv6_strategy] || 1;
        const strengthFactor = {
            light: 0.62,
            balanced: 1,
            intense: 1.48,
        }[config.hv6_strength] || 1;

        const targetCount = [
            config.hv6_face_enabled,
            config.hv6_ocr_enabled,
            config.hv6_content_enabled,
            config.hv6_hash_enabled,
        ].filter(Boolean).length || 1;
        const targetFactor = 0.55 + (targetCount * 0.1125);
        const perturbTime = Math.max(6, frames * 0.055 * strategyFactor * strengthFactor * targetFactor);
        const visualTime = config.hv6_visual_enabled ? Math.max(2, frames * 0.004) : 0;
        const audioModes = String(config.hv6_audio_mode || 'combined').split(',');
        const audioTime = config.hv6_audio_enabled ? 2 + audioModes.length : 0;
        const reconstructTime = Math.max(12, duration * 1.2);
        const metadataTime = config.hv6_metadata_enabled === false ? 0 : 2;
        const overheadTime = 8;
        const perVideoSec = Math.round(perturbTime + visualTime + audioTime + reconstructTime + metadataTime + overheadTime);
        const totalSec = perVideoSec * batchCount;

        return {
            minSec: Math.max(5, Math.round(totalSec * 0.8)),
            maxSec: Math.max(10, Math.round(totalSec * 1.5)),
            perVideoSec,
            perturbTime,
            audioTime,
            reconstructTime,
            overheadTime: overheadTime + metadataTime + visualTime,
            batchCount,
        };
    }

    return { buildHV6Fields, buildHV6Request, estimateHV6Time, validateHV6Config };
}));
