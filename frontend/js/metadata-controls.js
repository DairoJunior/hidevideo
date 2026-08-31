(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.MetadataControls = api;
})(typeof window !== 'undefined' ? window : globalThis, function () {
    function isMetadataAvailableForMode(mode) {
        return /^hide_(video_[1-7]|image_[12])$/.test(String(mode || ''));
    }

    function normalizeMetadataMode(mode) {
        const normalized = String(mode || 'strip');
        if (normalized === 'spoof') return 'simulate_mobile';
        if (!['preserve', 'strip', 'simulate_iphone', 'simulate_mobile'].includes(normalized)) {
            throw new Error('unsupported_metadata_mode');
        }
        return normalized;
    }

    function buildMetadataPresentation(mode, metadataMode) {
        const noun = String(mode || '').startsWith('hide_image_') ? 'imagem' : 'vídeo';
        const subject = noun === 'imagem' ? 'da imagem' : 'do vídeo';
        const normalized = normalizeMetadataMode(metadataMode);
        const hints = {
            preserve: `Preserva as informações existentes ${subject}.`,
            strip: `Remove os metadados ${subject} (GPS, câmera, data e software).`,
            simulate_iphone: `Remove primeiro os metadados originais e insere um perfil iPhone simulado atual, coerente e explicitamente sintético.`,
            simulate_mobile: `Remove primeiro os metadados originais e insere um perfil de celular simulado atual, coerente e explicitamente sintético.`,
        };
        const hint = hints[normalized];
        return { noun, hint };
    }

    function buildMetadataFields({ enabled = true, mode = 'strip', seed = null, includeLocation = null } = {}) {
        const normalizedMode = normalizeMetadataMode(mode);
        const simulated = normalizedMode === 'simulate_iphone' || normalizedMode === 'simulate_mobile';
        return {
            metadata_clean: Boolean(enabled),
            metadata_mode: normalizedMode,
            metadata_seed: seed == null || seed === '' ? null : Number.parseInt(seed, 10),
            metadata_include_location: includeLocation == null ? simulated : Boolean(includeLocation),
        };
    }

    return { buildMetadataFields, buildMetadataPresentation, isMetadataAvailableForMode, normalizeMetadataMode };
});
