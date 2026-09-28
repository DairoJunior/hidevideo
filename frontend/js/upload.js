/**
 * Video upload with drag-and-drop support.
 * Supports single or batch (up to 20 videos).
 */

const MAX_BATCH_SIZE = 20;
const MAX_VIDEO_SIZE_BYTES = 300 * 1024 * 1024;
const MAX_VIDEO_DURATION_SECONDS = 10 * 60;
const LAST_UPLOAD_KEY = 'hidevideo.lastUploadId';

function rememberUpload(uploadId) {
    if (uploadId) sessionStorage.setItem(LAST_UPLOAD_KEY, uploadId);
}

async function restoreRecentUpload() {
    const remembered = sessionStorage.getItem(LAST_UPLOAD_KEY);
    if (!remembered) return;
    const response = await fetch(`/api/uploads/${remembered}`);
    if (response.status === 401 || response.status === 404) {
        if (remembered) sessionStorage.removeItem(LAST_UPLOAD_KEY);
        return;
    }
    const upload = await _jsonResponse(response);
    if (upload.state !== 'available') return;

    rememberUpload(upload.upload_id);
    SINGLE_UPLOAD.videoId = upload.upload_id;
    const isImage = upload.kind === 'image';
    const isAudio = upload.kind === 'audio';
    const info = upload.media_info || {};
    const uploadInfo = document.getElementById('upload-info');
    uploadInfo?.classList.remove('hidden');
    const name = document.getElementById('file-name');
    const size = document.getElementById('file-size');
    const duration = document.getElementById('file-duration');
    if (name) name.textContent = upload.filename;
    if (size) size.textContent = `${((upload.size || 0) / 1024 / 1024).toFixed(1)} MB`;
    if (duration) {
        const seconds = Number(info.duration || 0);
        duration.textContent = isImage ? '\u2014' : `${Math.floor(seconds / 60)}:${Math.floor(seconds % 60).toString().padStart(2, '0')}`;
    }
    const fill = document.getElementById('upload-fill');
    if (fill) fill.style.width = '100%';
    document.getElementById('upload-progress')?.classList.remove('hidden');
    const compress = document.getElementById('btn-compress');
    if (compress) compress.classList.toggle('hidden', isImage || isAudio);
    document.getElementById('btn-remove-upload')?.classList.remove('hidden');
    const original = document.getElementById('video-original');
    if (original) original.src = `/api/video/original/${upload.upload_id}`;
    onUploadComplete(upload.upload_id, info);
}

// True for the image formats the image modules accept (JPG/PNG). Images are
// routed to /api/upload-image instead of /api/upload.
function _isImageFile(file) {
    return file.type === 'image/jpeg' || file.type === 'image/png';
}

function _isAudioFile(file) {
    return file.type.startsWith('audio/') || /\.(wav|mp3|m4a|aac|flac|ogg)$/i.test(file.name || '');
}

// Accept a file if it is a supported video OR a supported image.
function _isAcceptedFile(file) {
    return file.type.startsWith('video/') || _isImageFile(file) || _isAudioFile(file);
}

function readMediaDuration(file) {
    return new Promise((resolve, reject) => {
        const videoUrl = URL.createObjectURL(file);
        const video = document.createElement(_isAudioFile(file) ? 'audio' : 'video');
        const cleanup = () => {
            video.removeAttribute('src');
            URL.revokeObjectURL(videoUrl);
        };
        video.preload = 'metadata';
        video.onloadedmetadata = () => {
            const duration = Number(video.duration);
            cleanup();
            if (!Number.isFinite(duration) || duration <= 0) {
                reject(new Error('Não foi possível identificar a duração da mídia.'));
                return;
            }
            resolve(duration);
        };
        video.onerror = () => {
            cleanup();
            reject(new Error('Não foi possível ler os metadados da mídia.'));
        };
        video.src = videoUrl;
    });
}

async function validateFileBeforeUpload(file) {
    return window.HideVideoUploadValidation.validateUploadCandidate(file, {
        isAcceptedFile: _isAcceptedFile,
        isImageFile: _isImageFile,
        isAudioFile: _isAudioFile,
        readDuration: readMediaDuration,
        maxSize: MAX_VIDEO_SIZE_BYTES,
        maxDuration: MAX_VIDEO_DURATION_SECONDS,
    });
}

// Batch state — accessible from app.js
const BATCH_STATE = {
    files: [],       // Array of { file, videoId, status, name, size }
    isBatch: false,
};

document.addEventListener('DOMContentLoaded', () => {
    const dropZone = document.getElementById('drop-zone');
    const fileInput = document.getElementById('file-input');

    if (!dropZone || !fileInput) return;

    // Click to browse
    dropZone.addEventListener('click', () => fileInput.click());

    // Drag events
    dropZone.addEventListener('dragover', (e) => {
        e.preventDefault();
        dropZone.classList.add('dragover');
    });

    dropZone.addEventListener('dragleave', () => {
        dropZone.classList.remove('dragover');
    });

    dropZone.addEventListener('drop', (e) => {
        e.preventDefault();
        dropZone.classList.remove('dragover');

        const files = Array.from(e.dataTransfer.files).filter(_isAcceptedFile);
        if (files.length === 0) {
            alert('Nenhum arquivo de mídia compatível encontrado.');
            return;
        }
        handleFiles(files);
    });

    // File input change (supports multiple)
    fileInput.addEventListener('change', () => {
        const files = Array.from(fileInput.files).filter(_isAcceptedFile);
        if (files.length > 0) {
            handleFiles(files);
        }
        fileInput.value = '';
    });

    restoreRecentUpload().catch(error => console.warn('Nao foi possivel restaurar o upload:', error));
});

function handleFiles(files) {
    if (files.length > MAX_BATCH_SIZE) {
        alert(`Máximo de ${MAX_BATCH_SIZE} vídeos por vez. Você selecionou ${files.length}.`);
        files = files.slice(0, MAX_BATCH_SIZE);
    }

    // Configuration and route selection do not need to wait for media bytes.
    // This keeps the interface useful while a multipart upload is running.
    document.getElementById('mode-section')?.classList.remove('hidden');
    if (typeof applyModuleAccess === 'function') applyModuleAccess();

    if (files.length === 1) {
        // Single file — use original flow
        BATCH_STATE.files = [];
        BATCH_STATE.isBatch = false;
        document.getElementById('batch-file-list')?.classList.add('hidden');
        handleFile(files[0]);
    } else {
        // Batch — show file list, upload all
        BATCH_STATE.isBatch = true;
        BATCH_STATE.files = files.map(f => ({
            file: f,
            videoId: null,
            status: 'pending',
            name: f.name,
            size: f.size,
        }));
        document.getElementById('upload-info')?.classList.add('hidden');
        renderBatchList();
        uploadBatch();
    }
}

function renderBatchList() {
    const container = document.getElementById('batch-file-list');
    const itemsEl = document.getElementById('batch-items');
    const countEl = document.getElementById('batch-count');
    if (!container || !itemsEl) return;

    container.classList.remove('hidden');
    const total = BATCH_STATE.files.length;
    const uploaded = BATCH_STATE.files.filter(f => f.status === 'uploaded' || f.status === 'done').length;
    countEl.textContent = `${total} mídias selecionadas${uploaded > 0 ? ` (${uploaded} enviadas)` : ''}`;

    itemsEl.innerHTML = BATCH_STATE.files.map((f, i) => {
        const sizeMB = (f.size / 1024 / 1024).toFixed(1);
        let statusIcon = '';
        let statusClass = '';
        if (f.status === 'uploading') {
            statusIcon = `${Math.round(f.progress || 0)}%`;
            statusClass = 'batch-item-uploading';
        } else if (f.status === 'finalizing') {
            statusIcon = 'Finalizando…';
            statusClass = 'batch-item-uploading';
        } else if (f.status === 'uploaded') {
            statusIcon = '\u2713';
            statusClass = 'batch-item-uploaded';
        } else if (f.status === 'done') {
            statusIcon = '\u2713\u2713';
            statusClass = 'batch-item-done';
        } else if (f.status === 'failed') {
            statusIcon = '\u2717';
            statusClass = 'batch-item-failed';
        } else if (f.status === 'processing') {
            statusIcon = '\u25B6';
            statusClass = 'batch-item-processing';
        }
        // Show a Compactar button only for successfully uploaded items
        let compressBtn = '';
        if (f.status === 'uploaded' && f.videoId && !_isAudioFile(f.file) && !_isImageFile(f.file)) {
            const label = f.compressState === 'compressing' ? 'Compactando...'
                : f.compressState === 'done' ? 'Compactado'
                : 'Compactar';
            const disabled = (f.compressState === 'compressing' || f.compressState === 'done') ? 'disabled' : '';
            compressBtn = `<button type="button" class="btn-compress btn-compress-batch" data-index="${i}" ${disabled} onclick="compressBatchItem(${i})">${label}</button>`;
        }
        const compressNote = f.compressNote
            ? `<span class="batch-item-compress-note">${f.compressNote}</span>`
            : '';
        const retryBtn = f.status === 'failed'
            ? `<button type="button" class="btn-small" onclick="retryBatchUpload(${i})">Tentar novamente</button>`
            : '';
        const uploadError = f.status === 'failed' && f.error
            ? `<span class="batch-item-compress-note">${String(f.error).replace(/[<>&"]/g, '')}</span>`
            : '';
        return `<div class="batch-item ${statusClass}" data-index="${i}">
            <span class="batch-item-name">${f.name}</span>
            <span class="batch-item-size" data-size-index="${i}">${sizeMB} MB</span>
            ${compressBtn}
            ${compressNote}
            ${uploadError}
            ${retryBtn}
            <span class="batch-item-status">${statusIcon}</span>
        </div>`;
    }).join('');
}

/**
 * Compress a single already-uploaded batch item. Asks for confirmation
 * before applying the compressed version.
 */
async function compressBatchItem(index) {
    const entry = BATCH_STATE.files[index];
    if (!entry || !entry.videoId || entry.status !== 'uploaded') return;

    entry.compressState = 'compressing';
    entry.compressNote = '';
    renderBatchList();

    try {
        const data = await requestCompression(entry.videoId);

        if (!data.compressed) {
            entry.compressState = null;
            entry.compressNote = data.message || 'Já otimizado';
            renderBatchList();
            return;
        }

        const useIt = confirm(
            `"${entry.name}" compactado!\n\n` +
            `Original: ${data.original_size_mb} MB\n` +
            `Novo: ${data.new_size_mb} MB (-${data.saved_percent}%)\n\n` +
            `Deseja usar a versão compactada?`
        );

        if (!useIt) {
            entry.compressState = null;
            entry.compressNote = 'Original mantido';
            renderBatchList();
            return;
        }

        // Apply: update tracked size and mark as done
        entry.size = data.new_size_mb * 1024 * 1024;
        entry.compressState = 'done';
        entry.compressNote = `-${data.saved_percent}%`;
        renderBatchList();
    } catch (err) {
        entry.compressState = null;
        entry.compressNote = `Erro: ${err.message}`;
        renderBatchList();
    }
}

async function uploadBatch() {
    const indexes = BATCH_STATE.files.map((_, index) => index);
    const runBounded = window.HideVideoMultipart?.runBounded
        || (async (items, _limit, task) => {
            const results = [];
            for (let index = 0; index < items.length; index += 1) {
                results.push(await task(items[index], index));
            }
            return results;
        });
    await runBounded(indexes, 2, async (i) => {
        const entry = BATCH_STATE.files[i];

        try {
            const validation = await validateFileBeforeUpload(entry.file);
            entry.duration = validation.duration;
            entry.status = 'uploading';
            renderBatchList();
            const result = await uploadSingleFile(entry.file, (percent, phase) => {
                entry.progress = percent;
                if (phase === 'finalizing') entry.status = 'finalizing';
                renderBatchList();
            });
            entry.videoId = result.videoId;
            // Keep the per-file metadata (dimensions, frames, duration) so the
            // time estimate can be computed for the batch preview below.
            entry.videoInfo = result.videoInfo || null;
            entry.mediaKind = _isAudioFile(entry.file) ? 'audio' : _isImageFile(entry.file) ? 'image' : 'video';
            entry.status = 'uploaded';
        } catch (err) {
            entry.status = 'failed';
            entry.error = err.message;
            console.error(`Upload failed for ${entry.name}:`, err);
        }
        renderBatchList();
    });

    // Check how many uploaded successfully
    const uploadedCount = BATCH_STATE.files.filter(f => f.status === 'uploaded').length;
    if (uploadedCount === 0) {
        const message = window.HideVideoUploadValidation.summarizeUploadFailures(BATCH_STATE.files);
        if (typeof showProcessError === 'function') showProcessError(message);
        else alert(message);
        return;
    }

    // Show mode selection — use first uploaded video for preview
    const first = BATCH_STATE.files.find(f => f.status === 'uploaded');
    rememberUpload(first.videoId);
    APP_STATE.videoId = first.videoId;
    APP_STATE.uploadMediaKind = first.mediaKind || 'video';

    const videoOriginal = document.getElementById('video-original');
    if (videoOriginal) {
        videoOriginal.src = `/api/video/original/${first.videoId}`;
    }

    onUploadComplete(first.videoId, first.videoInfo || null);
}

async function retryBatchUpload(index) {
    const entry = BATCH_STATE.files[index];
    if (!entry || entry.status !== 'failed') return;
    entry.status = 'uploading';
    entry.error = '';
    renderBatchList();
    try {
        const validation = await validateFileBeforeUpload(entry.file);
        entry.duration = validation.duration;
        const result = await uploadSingleFile(entry.file, (percent, phase) => {
            entry.progress = percent;
            entry.status = phase === 'finalizing' ? 'finalizing' : 'uploading';
            renderBatchList();
        });
        entry.videoId = result.videoId;
        rememberUpload(entry.videoId);
        entry.videoInfo = result.videoInfo;
        entry.mediaKind = _isAudioFile(entry.file) ? 'audio' : _isImageFile(entry.file) ? 'image' : 'video';
        entry.status = 'uploaded';
        onUploadComplete(entry.videoId, entry.videoInfo);
    } catch (error) {
        entry.status = 'failed';
        entry.error = error.message;
    }
    renderBatchList();
}

const RESUMABLE_CHUNK_SIZE = 8 * 1024 * 1024;

async function _jsonResponse(response) {
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        const detail = typeof data.detail === 'string' ? data.detail : data.detail?.message;
        const error = new Error(detail || `Falha no upload (${response.status})`);
        error.status = response.status;
        error.data = data;
        throw error;
    }
    return data;
}

async function uploadFileResumable(file, onProgress = () => {}) {
    const started = await _jsonResponse(await fetch('/api/uploads/start', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ filename: file.name, size: file.size, media_type: file.type || 'application/octet-stream' }),
    }));
    let offset = started.committed_offset || 0;
    const chunkSize = Math.min(started.chunk_size || RESUMABLE_CHUNK_SIZE, RESUMABLE_CHUNK_SIZE);
    while (offset < file.size) {
        const end = Math.min(offset + chunkSize, file.size);
        const body = file.slice(offset, end);
        let response;
        for (let retry = 0; retry < 3; retry++) {
            try {
                response = await fetch(`/api/uploads/${started.upload_id}/chunk?offset=${offset}`, {
                    method: 'PUT', headers: { 'Content-Type': 'application/octet-stream' }, body,
                });
                if (response.status === 409) {
                    const conflict = await response.json();
                    offset = conflict.detail?.committed_offset ?? offset;
                    response = null;
                    break;
                }
                const committed = await _jsonResponse(response);
                offset = committed.committed_offset;
                onProgress((offset / file.size) * 100, 'uploading');
                break;
            } catch (error) {
                if (retry === 2) throw error;
                await new Promise(resolve => setTimeout(resolve, 500 * (retry + 1)));
            }
        }
        if (response === null) continue;
    }
    onProgress(100, 'finalizing');
    const completed = await _jsonResponse(await fetch(`/api/uploads/${started.upload_id}/complete`, { method: 'POST' }));
    return { videoId: completed.upload_id || completed.video_id, videoInfo: completed.video_info || completed.audio_info || completed.image_info || completed.media_info || null };
}

function uploadSingleFileLegacy(file, onProgress = () => {}) {
    if (!_isImageFile(file) || file.size > RESUMABLE_CHUNK_SIZE) {
        return uploadFileResumable(file, onProgress);
    }
    return new Promise((resolve, reject) => {
        const formData = new FormData();
        formData.append('file', file);

        const endpoint = _isImageFile(file) ? '/api/upload-image' : '/api/upload';
        const xhr = new XMLHttpRequest();
        xhr.open('POST', endpoint);

        xhr.onload = () => {
            if (xhr.status >= 200 && xhr.status < 300) {
                const data = JSON.parse(xhr.responseText);
                // Return both the id and the metadata so callers can drive the
                // time estimate. Images expose image_info instead of video_info.
                resolve({
                    videoId: data.video_id,
                    videoInfo: data.video_info || data.audio_info || data.image_info || data.media_info || null,
                });
            } else {
                try {
                    const error = JSON.parse(xhr.responseText);
                    reject(new Error(error.detail || 'Upload falhou'));
                } catch {
                    reject(new Error('Upload falhou'));
                }
            }
        };

        xhr.onerror = () => reject(new Error('Erro de rede'));
        xhr.upload.onprogress = (event) => {
            if (event.lengthComputable) onProgress((event.loaded / event.total) * 100, 'uploading');
        };
        xhr.send(formData);
    });
}

const DIRECT_MULTIPART_UPLOADER = window.HideVideoMultipart
    ? window.HideVideoMultipart.createMultipartUploader()
    : null;

function uploadSingleFile(file, onProgress = () => {}) {
    if (!DIRECT_MULTIPART_UPLOADER || !window.HideVideoMultipart) {
        return uploadSingleFileLegacy(file, onProgress);
    }
    return window.HideVideoMultipart.uploadWithDirectFallback(
        () => DIRECT_MULTIPART_UPLOADER.upload(file, {
            onProgress: event => onProgress(event.percent, event.phase),
        }).then(data => ({
            videoId: data.upload_id,
            videoInfo: data.media_info || null,
        })),
        () => uploadSingleFileLegacy(file, onProgress),
    );
}

async function handleFile(file) {
    let validation;
    try {
        validation = await validateFileBeforeUpload(file);
    } catch (error) {
        alert(error.message);
        return;
    }
    const isImage = validation.isImage;
    const isAudio = validation.isAudio;

    // Show file info
    const uploadInfo = document.getElementById('upload-info');
    const fileName = document.getElementById('file-name');
    const fileSize = document.getElementById('file-size');
    const fileDuration = document.getElementById('file-duration');
    const uploadProgress = document.getElementById('upload-progress');
    const uploadFill = document.getElementById('upload-fill');

    if (uploadInfo) uploadInfo.classList.remove('hidden');
    if (fileName) fileName.textContent = file.name;
    if (fileSize) fileSize.textContent = `${(file.size / 1024 / 1024).toFixed(1)} MB`;

    if (isImage) {
        // Images have no duration.
        if (fileDuration) fileDuration.textContent = '\u2014';
    } else {
        if (Number.isFinite(validation.duration)) {
            const mins = Math.floor(validation.duration / 60);
            const secs = Math.floor(validation.duration % 60);
            if (fileDuration) fileDuration.textContent = `${mins}:${secs.toString().padStart(2, '0')}`;
        } else if (fileDuration) {
            fileDuration.textContent = 'Validação no servidor';
        }
    }

    // Show progress bar
    if (uploadProgress) uploadProgress.classList.remove('hidden');

    // Upload
    try {
        const result = await uploadSingleFile(file, (percent, phase) => {
            if (uploadFill) uploadFill.style.width = `${percent}%`;
            if (fileDuration && phase === 'finalizing') fileDuration.textContent = 'Finalizando…';
        });
        const response = { video_id: result.videoId, video_info: result.videoInfo };
        APP_STATE.uploadMediaKind = isAudio ? 'audio' : isImage ? 'image' : 'video';

        if (uploadFill) uploadFill.style.width = '100%';

        // Remember uploaded id for single-file compression
        SINGLE_UPLOAD.videoId = response.video_id;
        rememberUpload(response.video_id);

        // Compression is a video-only (ffmpeg) feature. Hide it for images.
        const compressBtn = document.getElementById('btn-compress');
        if (compressBtn) {
            if (isImage || isAudio) {
                compressBtn.classList.add('hidden');
            } else {
                compressBtn.classList.remove('hidden');
                compressBtn.disabled = false;
                compressBtn.textContent = 'Compactar';
            }
        }
        const compressStatus = document.getElementById('compress-status');
        if (compressStatus) {
            compressStatus.classList.add('hidden');
            compressStatus.textContent = '';
        }
        document.getElementById('btn-remove-upload')?.classList.remove('hidden');

        // Preview: images use the original-video URL too (the backend serves
        // /api/video/original/{id} with an image media type). The comparison
        // view renders <img> vs <video> based on results.is_image.
        const videoOriginal = document.getElementById('video-original');
        if (videoOriginal) {
            videoOriginal.src = `/api/video/original/${response.video_id}`;
        }

        // Notify app (image uploads return image_info; videos return video_info)
        onUploadComplete(response.video_id, response.video_info || response.audio_info || response.image_info);

    } catch (err) {
        alert(`Erro no upload: ${err.message}`);
        if (uploadFill) uploadFill.style.width = '0%';
    }
}

// Tracks the current single uploaded video (for the Compactar button)
const SINGLE_UPLOAD = { videoId: null };

/**
 * Call the backend to compress a video that is already uploaded.
 * Returns the response object, or throws on error.
 */
async function requestCompression(videoId) {
    let resp;
    try {
        resp = await fetch(`/api/compress/${videoId}`, { method: 'POST' });
    } catch (_error) {
        throw new Error('Servidor indisponível durante a compactação; verifique o serviço e tente novamente.');
    }
    if (!resp.ok) {
        const err = await resp.json().catch(() => ({ detail: 'Erro ao compactar' }));
        throw new Error(err.detail || 'Erro ao compactar');
    }
    return resp.json();
}

/**
 * Compress the single uploaded video. Shows the new size and asks the user
 * to confirm using it before refreshing the preview.
 */
async function compressCurrentVideo() {
    const videoId = SINGLE_UPLOAD.videoId;
    if (!videoId) return;

    const btn = document.getElementById('btn-compress');
    const statusEl = document.getElementById('compress-status');
    const fileSize = document.getElementById('file-size');

    if (btn) {
        btn.disabled = true;
        btn.textContent = 'Compactando...';
    }
    if (statusEl) {
        statusEl.classList.remove('hidden');
        statusEl.className = 'compress-status';
        statusEl.textContent = 'Compactando o vídeo, aguarde...';
    }

    try {
        const data = await requestCompression(videoId);

        if (!data.compressed) {
            if (statusEl) {
                statusEl.className = 'compress-status info';
                statusEl.textContent = data.message || 'O vídeo já está otimizado.';
            }
            if (btn) {
                btn.disabled = false;
                btn.textContent = 'Compactar';
            }
            return;
        }

        // Ask the user to confirm using the compressed version
        const useIt = confirm(
            `Vídeo compactado com sucesso!\n\n` +
            `Tamanho original: ${data.original_size_mb} MB\n` +
            `Novo tamanho: ${data.new_size_mb} MB (-${data.saved_percent}%)\n\n` +
            `Deseja usar a versão compactada?`
        );

        if (!useIt) {
            if (statusEl) {
                statusEl.className = 'compress-status info';
                statusEl.textContent = 'Versão compactada descartada. O vídeo original foi mantido.';
            }
            if (btn) {
                btn.disabled = false;
                btn.textContent = 'Compactar';
            }
            return;
        }

        // Update the displayed size and refresh the preview
        if (fileSize) fileSize.textContent = `${data.new_size_mb} MB`;
        if (statusEl) {
            statusEl.className = 'compress-status success';
            statusEl.textContent =
                `Compactado: ${data.original_size_mb} MB → ${data.new_size_mb} MB (-${data.saved_percent}%)`;
        }

        const videoOriginal = document.getElementById('video-original');
        if (videoOriginal) {
            // Cache-bust so the browser reloads the new (smaller) file
            videoOriginal.src = `/api/video/original/${videoId}?t=${Date.now()}`;
        }

        if (btn) {
            btn.disabled = true;
            btn.textContent = 'Compactado';
        }
    } catch (err) {
        if (statusEl) {
            statusEl.className = 'compress-status error';
            statusEl.textContent = `Erro: ${err.message}`;
        }
        if (btn) {
            btn.disabled = false;
            btn.textContent = 'Compactar';
        }
    }
}

function resetCurrentUploadUi() {
    SINGLE_UPLOAD.videoId = null;
    sessionStorage.removeItem(LAST_UPLOAD_KEY);
    if (typeof APP_STATE !== 'undefined') {
        APP_STATE.videoId = null;
        APP_STATE.videoInfo = null;
        APP_STATE.jobId = null;
    }

    document.getElementById('upload-info')?.classList.add('hidden');
    document.getElementById('upload-progress')?.classList.add('hidden');
    const fill = document.getElementById('upload-fill');
    if (fill) fill.style.width = '0%';
    ['btn-compress', 'btn-remove-upload'].forEach(id => {
        const button = document.getElementById(id);
        if (button) button.classList.add('hidden');
    });
    const status = document.getElementById('compress-status');
    if (status) {
        status.classList.add('hidden');
        status.textContent = '';
    }
    const fileInput = document.getElementById('file-input');
    if (fileInput) fileInput.value = '';
    ['video-original', 'video-perturbed'].forEach(id => {
        const media = document.getElementById(id);
        if (media) {
            media.removeAttribute('src');
            media.load?.();
        }
    });
    ['mode-section', 'audio-section', 'metadata-section', 'progress-section',
        'results-section', 'batch-results-section'].forEach(id => {
        document.getElementById(id)?.classList.add('hidden');
    });
}

async function removeCurrentUpload() {
    const videoId = SINGLE_UPLOAD.videoId;
    if (!videoId || !confirm('Remover definitivamente este arquivo? Esta ação não pode ser desfeita.')) return;

    const button = document.getElementById('btn-remove-upload');
    if (button) {
        button.disabled = true;
        button.textContent = 'Removendo…';
    }
    try {
        const response = await fetch(`/api/uploads/${videoId}`, { method: 'DELETE' });
        if (!response.ok) {
            const error = await response.json().catch(() => ({ detail: 'Não foi possível remover o arquivo' }));
            throw new Error(error.detail || 'Não foi possível remover o arquivo');
        }
        resetCurrentUploadUi();
    } catch (error) {
        alert(error.message);
    } finally {
        if (button) {
            button.disabled = false;
            button.textContent = 'Remover';
        }
    }
}

function clearBatch() {
    BATCH_STATE.files = [];
    BATCH_STATE.isBatch = false;
    document.getElementById('batch-file-list')?.classList.add('hidden');
    document.getElementById('upload-info')?.classList.add('hidden');
    // Reset file input
    const fileInput = document.getElementById('file-input');
    if (fileInput) fileInput.value = '';
    sessionStorage.removeItem(LAST_UPLOAD_KEY);
}
