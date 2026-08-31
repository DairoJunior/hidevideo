(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.HV4Audio = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    const HV4_AUDIO_MODES = Object.freeze([
        'noise', 'jitter', 'psycho', 'pitch', 'formant', 'notch', 'room',
    ]);

    function normalizeHV4AudioModes(value) {
        const requested = String(value || 'combined').split(',').map(item => item.trim()).filter(Boolean);
        const expanded = [];
        requested.forEach(mode => {
            if (mode === 'combined') expanded.push('noise', 'jitter');
            else if (mode === 'all') expanded.push(...HV4_AUDIO_MODES);
            else expanded.push(mode);
        });
        if (!expanded.length || expanded.some(mode => !HV4_AUDIO_MODES.includes(mode))) {
            throw new Error('unsupported_hv4_audio_mode');
        }
        return [...new Set(expanded)].join(',');
    }

    function buildHV4AudioFields({ enabled = false, mode = 'combined', intensity = 50, seed = '' } = {}) {
        const parsedIntensity = Number(intensity);
        const normalizedIntensity = parsedIntensity > 1 ? parsedIntensity / 100 : parsedIntensity;
        if (!Number.isFinite(normalizedIntensity) || normalizedIntensity < 0.1 || normalizedIntensity > 1) {
            throw new Error('hv4_audio_intensity_out_of_range');
        }
        return {
            hv4_audio_enabled: Boolean(enabled),
            hv4_audio_mode: normalizeHV4AudioModes(mode),
            hv4_audio_intensity: normalizedIntensity,
            hv4_audio_seed: seed === '' || seed == null ? null : Number.parseInt(seed, 10),
        };
    }

    function nextHV4AudioMode(current, clicked) {
        if (clicked === 'combined' || clicked === 'all') return clicked;
        if (!HV4_AUDIO_MODES.includes(clicked)) throw new Error('unsupported_hv4_audio_mode');
        const active = String(current || 'combined')
            .split(',')
            .filter(mode => HV4_AUDIO_MODES.includes(mode));
        const selected = new Set(active);
        if (selected.has(clicked)) selected.delete(clicked);
        else selected.add(clicked);
        return selected.size ? [...selected].join(',') : 'combined';
    }

    return { HV4_AUDIO_MODES, buildHV4AudioFields, nextHV4AudioMode, normalizeHV4AudioModes };
}));
