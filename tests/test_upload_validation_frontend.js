const test = require('node:test');
const assert = require('node:assert/strict');

const {
    applyModuleAvailability,
    moduleAvailabilityForMedia,
    summarizeUploadFailures,
    validateUploadCandidate,
} = require('../frontend/js/upload-validation.js');

const baseOptions = {
    isAcceptedFile: () => true,
    isImageFile: () => false,
    maxSize: 300 * 1024 * 1024,
    maxDuration: 600,
};

test('browser metadata probe failure is deferred to the authoritative backend validation', async () => {
    const result = await validateUploadCandidate(
        { size: 1024 },
        { ...baseOptions, readDuration: async () => { throw new Error('codec unsupported by browser'); } },
    );
    assert.equal(result.isImage, false);
    assert.equal(result.duration, null);
    assert.equal(result.metadataDeferred, true);
});

test('known size and duration limits still reject before upload', async () => {
    await assert.rejects(
        validateUploadCandidate(
            { size: 301 * 1024 * 1024 },
            { ...baseOptions, readDuration: async () => 10 },
        ),
        /300 MB/,
    );
    await assert.rejects(
        validateUploadCandidate(
            { size: 1024 },
            { ...baseOptions, readDuration: async () => 601 },
        ),
        /10 minutos/,
    );
});

test('batch failure summary exposes the useful per-file cause', () => {
    assert.equal(
        summarizeUploadFailures([
            { name: 'a.mp4', error: 'Formato inválido' },
            { name: 'b.mp4', error: 'Formato inválido' },
        ]),
        'Nenhum arquivo foi enviado. Formato inválido',
    );
});

test('incompatible Hide Image cards remain visible after a video upload', () => {
    assert.deepEqual(
        moduleAvailabilityForMedia('video', 'hide_image_1'),
        {
            compatible: false,
            hidden: false,
            message: 'Envie uma imagem para usar este módulo.',
        },
    );
    assert.deepEqual(
        moduleAvailabilityForMedia('video', 'hide_image_2'),
        {
            compatible: false,
            hidden: false,
            message: 'Envie uma imagem para usar este módulo.',
        },
    );
});

test('compatible cards stay visible and enabled for the uploaded media', () => {
    assert.deepEqual(
        moduleAvailabilityForMedia('image', 'hide_image_1'),
        { compatible: true, hidden: false, message: '' },
    );
    assert.deepEqual(
        moduleAvailabilityForMedia('video', 'hide_video_1'),
        { compatible: true, hidden: false, message: '' },
    );
    assert.deepEqual(
        moduleAvailabilityForMedia('image', 'media_tools'),
        { compatible: true, hidden: false, message: '' },
    );
});

test('HV7 accepts silent videos because the finalizer provides stereo silence', () => {
    const availability = moduleAvailabilityForMedia('video', 'hide_video_7', { has_audio: false });
    assert.equal(availability.compatible, true);
    assert.equal(availability.message, '');
});

test('availability presentation disables an incompatible card without hiding it', () => {
    const classes = new Set(['mode-card']);
    const attributes = new Map();
    const note = { textContent: '', hidden: true };
    const card = {
        classList: {
            toggle(name, enabled) {
                if (enabled) classes.add(name);
                else classes.delete(name);
            },
        },
        setAttribute(name, value) { attributes.set(name, value); },
        querySelector(selector) {
            return selector === '.mode-media-note' ? note : null;
        },
    };

    applyModuleAvailability(card, {
        compatible: false,
        hidden: false,
        message: 'Envie uma imagem para usar este módulo.',
    });

    assert.equal(classes.has('media-unavailable'), true);
    assert.equal(classes.has('hidden'), false);
    assert.equal(attributes.get('aria-disabled'), 'true');
    assert.equal(note.hidden, false);
    assert.equal(note.textContent, 'Envie uma imagem para usar este módulo.');
});
