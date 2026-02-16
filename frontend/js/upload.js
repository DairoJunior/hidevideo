/**
 * Video upload with drag-and-drop support.
 * Supports single or batch (up to 20 videos).
 */

const MAX_BATCH_SIZE = 20;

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

        const files = Array.from(e.dataTransfer.files).filter(f => f.type.startsWith('video/'));
        if (files.length === 0) {
            alert('Nenhum arquivo de vídeo encontrado.');
            return;
        }
        handleFiles(files);
    });

    // File input change (supports multiple)
    fileInput.addEventListener('change', () => {
        const files = Array.from(fileInput.files).filter(f => f.type.startsWith('video/'));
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
        return `<div class="batch-item ${statusClass}" data-index="${i}">
            <span class="batch-item-name">${f.name}</span>
            <span class="batch-item-size">${sizeMB} MB</span>
            <span class="batch-item-status">${statusIcon}</span>
        </div>`;
    }).join('');
}

async function uploadBatch() {
    for (let i = 0; i < BATCH_STATE.files.length; i++) {
        const entry = BATCH_STATE.files[i];
        entry.status = 'uploading';
        renderBatchList();

        try {
            const videoId = await uploadSingleFile(entry.file);
            entry.videoId = videoId;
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

    onUploadComplete(first.videoId, null);
}

function uploadSingleFile(file) {
    return new Promise((resolve, reject) => {
        const formData = new FormData();
        formData.append('file', file);

        const xhr = new XMLHttpRequest();
        xhr.open('POST', '/api/upload');

        xhr.onload = () => {
            if (xhr.status >= 200 && xhr.status < 300) {
                const data = JSON.parse(xhr.responseText);
                resolve(data.video_id);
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
    // Validate type
    if (!file.type.startsWith('video/')) {
        alert('Por favor selecione um arquivo de vídeo.');
        return;
    }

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

    // Show progress bar
    if (uploadProgress) uploadProgress.classList.remove('hidden');

    // Upload
    try {
        const formData = new FormData();
        formData.append('file', file);

        const xhr = new XMLHttpRequest();

        xhr.upload.addEventListener('progress', (e) => {
            if (e.lengthComputable && uploadFill) {
                const percent = (e.loaded / e.total) * 100;
                uploadFill.style.width = `${percent}%`;
            }
        });

        const response = await new Promise((resolve, reject) => {
            xhr.open('POST', '/api/upload');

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

        // Set original video for preview (use server URL for reliable playback)
        const videoOriginal = document.getElementById('video-original');
        if (videoOriginal) {
            videoOriginal.src = `/api/video/original/${response.video_id}`;
        }

        // Notify app
        onUploadComplete(response.video_id, response.video_info);

    } catch (err) {
        alert(`Erro no upload: ${err.message}`);
        if (uploadFill) uploadFill.style.width = '0%';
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
