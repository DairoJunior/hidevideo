(function (root) {
    'use strict';

    async function validateUploadCandidate(file, options) {
        if (!options.isAcceptedFile(file)) {
            throw new Error('Selecione um arquivo de vídeo ou imagem JPG/PNG.');
        }
        if (options.isImageFile(file)) {
            return { isImage: true, isAudio: false, duration: null, metadataDeferred: false };
        }
        const isAudio = options.isAudioFile ? options.isAudioFile(file) : false;
        if (file.size > options.maxSize) {
            throw new Error('A mídia excede o limite de 300 MB.');
        }
        let duration;
        try {
            duration = await options.readDuration(file);
        } catch (error) {
            // Browser codec support is narrower than FFmpeg's. The backend is
            // authoritative and will reject invalid media after streaming it.
            return { isImage: false, isAudio, duration: null, metadataDeferred: true };
        }
        if (duration > options.maxDuration) {
            throw new Error('A mídia excede o limite de 10 minutos.');
        }
        return { isImage: false, isAudio, duration, metadataDeferred: false };
    }

    function summarizeUploadFailures(files) {
        const causes = [...new Set(files.map(file => String(file.error || '').trim()).filter(Boolean))];
        if (!causes.length) return 'Nenhum arquivo foi enviado. Revise os arquivos e tente novamente.';
        const detail = causes.slice(0, 2).join(' · ');
        return `Nenhum arquivo foi enviado. ${detail}`;
    }

    function moduleAvailabilityForMedia(mediaKind, moduleId, mediaInfo) {
        const kind = mediaKind || 'video';
        let compatible = true;
        let message = '';

        if (kind === 'audio') {
            compatible = false;
            message = moduleId === 'hide_video_7'
                ? 'Envie o vídeo principal e selecione o MP3 no painel Hide Audio.'
                : 'Envie um vídeo ou uma imagem para usar este módulo.';
        } else if (kind === 'image') {
            compatible = moduleId.startsWith('hide_image_') || moduleId === 'media_tools';
            if (!compatible) message = 'Envie um vídeo para usar este módulo.';
        } else {
            compatible = moduleId.startsWith('hide_video_') || moduleId === 'media_tools';
            if (!compatible) {
                message = 'Envie uma imagem para usar este módulo.';
            }
        }

        return { compatible, hidden: false, message };
    }

    function applyModuleAvailability(card, availability) {
        if (!card || !availability) return;
        card.classList.toggle('media-unavailable', !availability.compatible);
        card.classList.toggle('hidden', Boolean(availability.hidden));
        card.setAttribute('aria-disabled', availability.compatible ? 'false' : 'true');
        card.setAttribute('title', availability.message || '');
        let note = card.querySelector('.mode-media-note');
        if (!note && root.document && typeof root.document.createElement === 'function') {
            note = root.document.createElement('span');
            note.className = 'mode-media-note';
            card.appendChild(note);
        }
        if (note) {
            note.textContent = availability.message || '';
            note.hidden = availability.compatible || !availability.message;
        }
    }

    const api = {
        applyModuleAvailability,
        moduleAvailabilityForMedia,
        summarizeUploadFailures,
        validateUploadCandidate,
    };
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    root.HideVideoUploadValidation = api;
})(typeof globalThis !== 'undefined' ? globalThis : window);
