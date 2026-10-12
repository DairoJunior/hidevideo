(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.ProcessRequest = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    const ENVELOPE_KEYS = new Set([
        'video_id',
        'hide_mode',
        'execution_route',
        'execution_device',
    ]);
    const HV2_ONLY_KEYS = new Set([
        'hv2_robustness',
        'hv2_variation_mode',
        'hv2_variation_template_ids',
        'hv2_variation_count',
        'face_validation',
    ]);

    function isSerializableValue(value) {
        return value !== undefined && !(typeof value === 'number' && !Number.isFinite(value));
    }

    function buildLegacyRequest(mediaId, hideMode, executionRoute, config) {
        const fields = Object.fromEntries(
            Object.entries(config || {}).filter(([key, value]) => (
                !ENVELOPE_KEYS.has(key) && isSerializableValue(value)
                && (!key.startsWith('hv7_') || hideMode === 'hide_video_7')
                && (!HV2_ONLY_KEYS.has(key) || ['hide_video_2', 'hide_video_7'].includes(hideMode))
            )),
        );
        return {
            ...fields,
            video_id: String(mediaId),
            hide_mode: String(hideMode),
            execution_route: String(executionRoute || 'auto'),
        };
    }

    return { buildLegacyRequest };
});
