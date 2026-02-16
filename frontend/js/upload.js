/**
 * Video upload with drag-and-drop support.
 */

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

        const files = e.dataTransfer.files;
        if (files.length > 0) {
            handleFile(files[0]);
        }
    });

    // File input change
    fileInput.addEventListener('change', () => {
        if (fileInput.files.length > 0) {
            handleFile(fileInput.files[0]);
        }
    });
});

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
