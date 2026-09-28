(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.MediaTools = api;
})(typeof window !== 'undefined' ? window : globalThis, function () {
    const MEDIA_KINDS = new Set(['video', 'image']);

    function supportsMediaKind(kind) {
        return MEDIA_KINDS.has(String(kind || ''));
    }

    function buildRequest(videoId, executionRoute, config) {
        return {
            video_id: videoId,
            hide_mode: 'media_tools',
            execution_route: executionRoute || 'auto',
            visual_noise_enabled: Boolean(config.visual_noise_enabled),
            visual_noise_type: config.visual_noise_type || 'gaussian',
            visual_noise_intensity: Number(config.visual_noise_intensity),
            metadata_clean: Boolean(config.metadata_clean),
            metadata_mode: config.metadata_mode || 'strip',
            metadata_seed: config.metadata_seed ?? null,
            metadata_include_location: Boolean(config.metadata_include_location),
        };
    }

    function validate(config) {
        if (!config.visual_noise_enabled && !config.metadata_clean) {
            return 'Ative o processamento de metadados, o ruído visual ou ambos.';
        }
        return null;
    }

    function estimateSeconds(options) {
        const duration = Math.max(1, Number(options.duration) || 1);
        const mediaKind = supportsMediaKind(options.mediaKind) ? options.mediaKind : 'video';
        const noiseCost = options.visualNoiseEnabled
            ? (mediaKind === 'image' ? 1.5 : Math.max(4, duration * 0.65))
            : 0;
        const metadataCost = options.metadataEnabled ? (mediaKind === 'image' ? 0.5 : 2) : 0;
        const baseCost = mediaKind === 'image' ? 0.5 : 1.5;
        const total = baseCost + noiseCost + metadataCost;
        return {
            minSec: Math.max(1, Math.round(total * 0.75)),
            maxSec: Math.max(2, Math.round(total * 1.6)),
        };
    }

    return { buildRequest, estimateSeconds, supportsMediaKind, validate };
});
