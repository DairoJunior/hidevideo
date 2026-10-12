(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.AudioProfiles = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    const PROFILES = Object.freeze({
        gentle: Object.freeze({
            userLabel: 'Suave',
            userDescription: 'Ajuste discreto para preservar ao máximo a experiência sonora.',
            adminDetail: 'psycho (mascaramento psicoacústico)',
            modes: Object.freeze(['psycho']),
        }),
        balanced: Object.freeze({
            userLabel: 'Equilibrado',
            userDescription: 'Combina estabilidade, cobertura e fidelidade para uso geral.',
            adminDetail: 'noise + jitter + psycho (ruído, variação temporal e mascaramento)',
            modes: Object.freeze(['noise', 'jitter', 'psycho']),
        }),
        complete: Object.freeze({
            userLabel: 'Completo',
            userDescription: 'Aplica todas as camadas sonoras disponíveis em CPU.',
            adminDetail: 'noise + jitter + psycho + pitch + formant + notch + room + phase + quantize + dither',
            modes: Object.freeze([
                'noise', 'jitter', 'psycho', 'pitch', 'formant', 'notch', 'room',
                'phase', 'quantize', 'dither',
            ]),
        }),
        custom: Object.freeze({
            userLabel: 'Personalizado',
            userDescription: 'Permite ao administrador escolher as transformações técnicas.',
            adminDetail: 'seleção técnica manual',
            modes: Object.freeze([]),
        }),
    });

    function clampIntensity(value) {
        const numeric = Number(value);
        if (!Number.isFinite(numeric)) return 0.35;
        return Math.max(0.1, Math.min(1, numeric > 1 ? numeric / 100 : numeric));
    }

    function normalizeModes(value, profile) {
        const supplied = Array.isArray(value) ? value : String(value || '').split(',');
        const modes = supplied.map(item => String(item).trim()).filter(Boolean);
        if (modes.length) return modes;
        return [...(PROFILES[profile] || PROFILES.balanced).modes];
    }

    function buildFields(values, prefix) {
        const safePrefix = String(prefix || '').replace(/[^a-z0-9_]/gi, '');
        if (!safePrefix) throw new Error('Audio field prefix is required.');
        const profile = Object.hasOwn(PROFILES, values.profile) ? values.profile : 'balanced';
        const modes = normalizeModes(values.modes, profile);
        const fields = {
            [`${safePrefix}_audio_enabled`]: values.enabled !== false,
            [`${safePrefix}_audio_profile`]: profile,
            [`${safePrefix}_audio_mode`]: modes.join(','),
            [`${safePrefix}_audio_intensity`]: clampIntensity(values.intensity),
            [`${safePrefix}_audio_seed`]: values.seed == null || values.seed === '' ? null : Number.parseInt(values.seed, 10),
        };
        return fields;
    }

    return { PROFILES, buildFields, clampIntensity, normalizeModes };
}));
