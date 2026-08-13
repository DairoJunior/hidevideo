const assert = require('assert');
const {
    buildMetadataPresentation,
    isMetadataAvailableForMode,
} = require('../frontend/js/metadata-controls.js');

for (const mode of ['hide_image_1', 'hide_image_2']) {
    assert.strictEqual(isMetadataAvailableForMode(mode), true);
    assert.deepStrictEqual(buildMetadataPresentation(mode, 'strip'), {
        noun: 'imagem',
        hint: 'Remove todos os metadados da imagem (GPS, câmera, data e software).',
    });
}

assert.deepStrictEqual(buildMetadataPresentation('hide_video_1', 'strip'), {
    noun: 'vídeo',
    hint: 'Remove todos os metadados do vídeo (GPS, câmera, data e software).',
});
assert.match(
    buildMetadataPresentation('hide_image_1', 'spoof').hint,
    /dados falsos/i,
);

console.log('Image metadata frontend behavior: OK');
