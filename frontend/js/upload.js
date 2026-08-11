/**
 * Video upload with drag-and-drop support.
 * Supports single or batch (up to 10 videos).
 */

const MAX_BATCH_SIZE = 10;

// True for the image formats the image modules accept (JPG/PNG). Images are
// routed to /api/upload-image instead of /api/upload.
function _isImageFile(file) {
    return file.type === 'image/jpeg' || file.type === 'image/png';
}

// Accept a file if it is a supported video OR a supported image.
function _isAcceptedFile(file) {
    return file.type.startsWith('video/') || _isImageFile(file);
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
            alert('Nenhum arquivo de vídeo ou imagem encontrado.');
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
});

function handleFiles(files) {
    if (files.length > MAX_BATCH_SIZE) {
        alert(`Máximo de ${MAX_BATCH_SIZE} vídeos por vez. Você selecionou ${files.length}.`);
        files = files.slice(0, MAX_BATCH_SIZE);
    }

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
    countEl.textContent = `${total} vídeos selecionados${uploaded > 0 ? ` (${uploaded} enviados)` : ''}`;

    itemsEl.innerHTML = BATCH_STATE.files.map((f, i) => {
        const sizeMB = (f.size / 1024 / 1024).toFixed(1);
        let statusIcon = '';
        let statusClass = '';
        if (f.status === 'uploading') {
            statusIcon = '...';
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
        if (f.status === 'uploaded' && f.videoId) {
            const label = f.compressState === 'compressing' ? 'Compactando...'
                : f.compressState === 'done' ? 'Compactado'
                : 'Compactar';
            const disabled = (f.compressState === 'compressing' || f.compressState === 'done') ? 'disabled' : '';
            compressBtn = `<button type="button" class="btn-compress btn-compress-batch" data-index="${i}" ${disabled} onclick="compressBatchItem(${i})">${label}</button>`;
        }
        const compressNote = f.compressNote
            ? `<span class="batch-item-compress-note">${f.compressNote}</span>`
            : '';
        return `<div class="batch-item ${statusClass}" data-index="${i}">
            <span class="batch-item-name">${f.name}</span>
            <span class="batch-item-size" data-size-index="${i}">${sizeMB} MB</span>
            ${compressBtn}
            ${compressNote}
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
    for (let i = 0; i < BATCH_STATE.files.length; i++) {
        const entry = BATCH_STATE.files[i];
        entry.status = 'uploading';
        renderBatchList();

        try {
            const result = await uploadSingleFile(entry.file);
            entry.videoId = result.videoId;
            // Keep the per-file metadata (dimensions, frames, duration) so the
            // time estimate can be computed for the batch preview below.
            entry.videoInfo = result.videoInfo || null;
            entry.status = 'uploaded';
        } catch (err) {
            entry.status = 'failed';
            console.error(`Upload failed for ${entry.name}:`, err);
        }
        renderBatchList();
    }

    // Check how many uploaded successfully
    const uploadedCount = BATCH_STATE.files.filter(f => f.status === 'uploaded').length;
    if (uploadedCount === 0) {
        alert('Nenhum vídeo foi enviado com sucesso.');
        return;
    }

    // Show mode selection — use first uploaded video for preview
    const first = BATCH_STATE.files.find(f => f.status === 'uploaded');
    APP_STATE.videoId = first.videoId;

    const videoOriginal = document.getElementById('video-original');
    if (videoOriginal) {
        videoOriginal.src = `/api/video/original/${first.videoId}`;
    }

    onUploadComplete(first.videoId, first.videoInfo || null);
}

function uploadSingleFile(file) {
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
                    videoInfo: data.video_info || data.image_info || null,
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
        xhr.send(formData);
    });
}

async function handleFile(file) {
    // Validate type (video or supported image)
    if (!_isAcceptedFile(file)) {
        alert('Por favor selecione um arquivo de vídeo ou imagem (JPG/PNG).');
        return;
    }

    const isImage = _isImageFile(file);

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
        // Get duration from video element
        const videoUrl = URL.createObjectURL(file);
        const tempVideo = document.createElement('video');
        tempVideo.src = videoUrl;
        tempVideo.addEventListener('loadedmetadata', () => {
            const duration = tempVideo.duration;
            const mins = Math.floor(duration / 60);
            const secs = Math.floor(duration % 60);
            if (fileDuration) fileDuration.textContent = `${mins}:${secs.toString().padStart(2, '0')}`;
            URL.revokeObjectURL(videoUrl);
        });
    }

    // Show progress bar
    if (uploadProgress) uploadProgress.classList.remove('hidden');

    // Upload
    try {
        const formData = new FormData();
        formData.append('file', file);

        const endpoint = isImage ? '/api/upload-image' : '/api/upload';
        const xhr = new XMLHttpRequest();

        xhr.upload.addEventListener('progress', (e) => {
            if (e.lengthComputable && uploadFill) {
                const percent = (e.loaded / e.total) * 100;
                uploadFill.style.width = `${percent}%`;
            }
        });

        const response = await new Promise((resolve, reject) => {
            xhr.open('POST', endpoint);

            xhr.onload = () => {
                if (xhr.status >= 200 && xhr.status < 300) {
                    resolve(JSON.parse(xhr.responseText));
                } else {
                    const error = JSON.parse(xhr.responseText);
                    reject(new Error(error.detail || 'Upload falhou'));
                }
            };

            xhr.onerror = () => reject(new Error('Erro de rede'));
            xhr.send(formData);
        });

        if (uploadFill) uploadFill.style.width = '100%';

        // Remember uploaded id for single-file compression
        SINGLE_UPLOAD.videoId = response.video_id;

        // Compression is a video-only (ffmpeg) feature. Hide it for images.
        const compressBtn = document.getElementById('btn-compress');
        if (compressBtn) {
            if (isImage) {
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

        // Preview: images use the original-video URL too (the backend serves
        // /api/video/original/{id} with an image media type). The comparison
        // view renders <img> vs <video> based on results.is_image.
        const videoOriginal = document.getElementById('video-original');
        if (videoOriginal) {
            videoOriginal.src = `/api/video/original/${response.video_id}`;
        }

        // Notify app (image uploads return image_info; videos return video_info)
        onUploadComplete(response.video_id, response.video_info || response.image_info);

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
    const resp = await fetch(`/api/compress/${videoId}`, { method: 'POST' });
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

function clearBatch() {
    BATCH_STATE.files = [];
    BATCH_STATE.isBatch = false;
    document.getElementById('batch-file-list')?.classList.add('hidden');
    document.getElementById('upload-info')?.classList.add('hidden');
    // Reset file input
    const fileInput = document.getElementById('file-input');
    if (fileInput) fileInput.value = '';
}
