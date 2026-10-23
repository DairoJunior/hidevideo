(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.ImageModes = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    const SIMPLE_KEYS = new Set([
        'visual_noise_enabled', 'visual_noise_type', 'visual_noise_intensity',
        'metadata_clean', 'metadata_mode', 'metadata_seed', 'metadata_include_location',
    ]);

    function normalizeProfile(value) {
        return value === 'fast' ? 'fast' : 'strong';
    }

    function buildRequest(mediaId, hideMode, executionRoute, config, isAdmin) {
        const source = config || {};
        const fields = isAdmin
            ? Object.fromEntries(Object.entries(source).filter(([, value]) => value !== undefined))
            : Object.fromEntries(Object.entries(source).filter(([key, value]) => (
                SIMPLE_KEYS.has(key) && value !== undefined
            )));
        return {
            ...fields,
            video_id: String(mediaId),
            hide_mode: String(hideMode),
            execution_route: String(executionRoute || 'auto'),
            image_profile: normalizeProfile(source.image_profile),
        };
    }

    return { normalizeProfile, buildRequest };
}));
