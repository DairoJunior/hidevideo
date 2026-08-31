(function (root, factory) {
    const api = factory(root && root.AudioProfiles);
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.HV7 = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (AudioProfilesGlobal) {
    'use strict';

    const AudioProfiles = AudioProfilesGlobal || (typeof require === 'function' ? require('./audio-profiles.js') : null);
    const LAYOUTS = new Set(['dual_track', 'stereo_split', 'discrete_4ch']);
    const METADATA_MODES = new Set(['preserve', 'strip', 'simulate_iphone', 'simulate_mobile']);

    function buildHV7Fields(values) {
        const profile = Object.hasOwn(AudioProfiles.PROFILES, values.profile) ? values.profile : 'balanced';
        const modes = AudioProfiles.normalizeModes(values.modes, profile);
        const layout = LAYOUTS.has(values.abLayout) ? values.abLayout : 'dual_track';
        const metadataMode = METADATA_MODES.has(values.metadataMode) ? values.metadataMode : 'preserve';
        const simulatedMetadata = metadataMode === 'simulate_iphone' || metadataMode === 'simulate_mobile';
        return {
            hide_mode: 'hide_video_7',
            execution_device: 'cpu',
            hv7_audio_profile: profile,
            hv7_audio_modes: modes.join(','),
            hv7_audio_intensity: AudioProfiles.clampIntensity(values.intensity),
            hv7_seed: values.seed == null || values.seed === '' ? null : Number.parseInt(values.seed, 10),
            hv7_ab_enabled: Boolean(values.abEnabled),
            hv7_ab_layout: layout,
            hv7_metadata_mode: metadataMode,
            hv7_metadata_seed: values.metadataSeed == null || values.metadataSeed === '' ? null : Number.parseInt(values.metadataSeed, 10),
            hv7_metadata_include_location: values.metadataIncludeLocation == null
                ? simulatedMetadata
                : Boolean(values.metadataIncludeLocation),
        };
    }

    function buildHV7Request(mediaId, executionRoute, fields) {
        const allowed = Object.fromEntries(Object.entries(fields || {}).filter(([key]) => key.startsWith('hv7_')));
        return {
            video_id: String(mediaId),
            hide_mode: 'hide_video_7',
            execution_route: String(executionRoute || 'auto'),
            ...allowed,
        };
    }

    function estimateHV7Time(values) {
        const duration = Math.max(1, Number(values.durationSec) || 1);
        const profile = Object.hasOwn(AudioProfiles.PROFILES, values.profile) ? values.profile : 'balanced';
        const modes = AudioProfiles.normalizeModes(values.modes, profile);
        const transformCount = Math.max(1, modes.length);

        // Calibrated from completed CPU-local jobs. These transforms operate on
        // decoded PCM arrays and run much faster than media real time; the old
        // formula incorrectly multiplied duration by near-real-time factors.
        const transform = Math.max(0.8, duration * (0.0035 + transformCount * 0.0025));
        const abCost = values.abEnabled ? Math.max(0.6, duration * 0.006) : 0;
        const muxCost = Math.max(0.6, duration * 0.004);
        const metadataCost = values.metadataMode && values.metadataMode !== 'preserve'
            ? Math.max(0.35, duration * 0.001)
            : 0;
        const total = transform + abCost + muxCost + metadataCost + 1.4;
        return {
            minSec: Math.max(2, Math.floor(total * 0.75)),
            maxSec: Math.max(5, Math.ceil(total * 2.1)),
            perMediaSec: Math.ceil(total),
            transformSec: Math.max(1, Math.round(transform)),
            transformCount,
            muxSec: Math.max(1, Math.round(muxCost + abCost)),
            metadataSec: metadataCost > 0 ? Math.max(1, Math.round(metadataCost)) : 0,
            calibration: 'local_cpu_observed_v1',
        };
    }

    function validateHV7Config(fields) {
        if (!Object.hasOwn(AudioProfiles.PROFILES, fields.hv7_audio_profile)) return 'Selecione um perfil de áudio válido.';
        if (!Number.isFinite(fields.hv7_audio_intensity) || fields.hv7_audio_intensity < 0.1 || fields.hv7_audio_intensity > 1) return 'Revise a intensidade do áudio.';
        if (!LAYOUTS.has(fields.hv7_ab_layout)) return 'Selecione uma disposição A/B válida.';
        if (!METADATA_MODES.has(fields.hv7_metadata_mode)) return 'Selecione um modo de metadados válido.';
        return null;
    }

    return { buildHV7Fields, buildHV7Request, estimateHV7Time, validateHV7Config };
}));
