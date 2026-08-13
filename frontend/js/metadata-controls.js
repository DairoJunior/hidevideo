(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.MetadataControls = api;
})(typeof window !== 'undefined' ? window : globalThis, function () {
    function isMetadataAvailableForMode(mode) {
        return /^hide_(video_[1-4]|image_[12])$/.test(String(mode || ''));
    }

    function buildMetadataPresentation(mode, metadataMode) {
        const noun = String(mode || '').startsWith('hide_image_') ? 'imagem' : 'vídeo';
        const subject = noun === 'imagem' ? 'da imagem' : 'do vídeo';
        const hint = metadataMode === 'spoof'
            ? `Substitui os metadados ${subject} por dados falsos de dispositivo, localização e data.`
            : `Remove todos os metadados ${subject} (GPS, câmera, data e software).`;
        return { noun, hint };
    }

    return { buildMetadataPresentation, isMetadataAvailableForMode };
});
