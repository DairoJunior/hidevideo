(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.MetadataControls = api;
})(typeof window !== 'undefined' ? window : globalThis, function () {
    function isMetadataAvailableForMode(mode) {
        return /^hide_(video_[1-7]|image_[12])$/.test(String(mode || ''))
            || mode === 'media_tools';
    }

    function normalizeMetadataMode(mode) {
        const normalized = String(mode || 'strip');
        if (normalized === 'spoof') return 'simulate_mobile';
        if (!['preserve', 'strip', 'simulate_iphone', 'simulate_mobile'].includes(normalized)) {
            throw new Error('unsupported_metadata_mode');
        }
        return normalized;
    }

    function buildMetadataPresentation(mode, metadataMode, mediaKind) {
        const noun = String(mode || '').startsWith('hide_image_') || mediaKind === 'image'
            ? 'imagem'
            : 'vídeo';
        const subject = noun === 'imagem' ? 'da imagem' : 'do vídeo';
        const normalized = normalizeMetadataMode(metadataMode);
        const hints = {
            preserve: `Preserva as informações existentes ${subject}.`,
            strip: `Remove os metadados ${subject} (GPS, câmera, data e software).`,
            simulate_iphone: `Aplica um perfil iPhone simulado e registra que os dados são sintéticos.`,
            simulate_mobile: `Aplica um perfil de celular simulado e registra que os dados são sintéticos.`,
        };
        const hint = hints[normalized];
        return { noun, hint };
    }

    return { buildMetadataPresentation, isMetadataAvailableForMode, normalizeMetadataMode };
});
