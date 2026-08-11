/**
 * Comparison display: side-by-side original vs perturbed results.
 */

function displayComparison(results) {
    if (!results) return;

    // Image modules produce a still PNG, not a video. Render <img> previews and
    // skip the video-only sync/autoplay path entirely.
    if (results.is_image) {
        _showImagePreview('video-original', `/api/video/original/${APP_STATE.videoId}`);
        _showImagePreview('video-perturbed', `/api/stream/${APP_STATE.jobId}`);
        displayYoloResults(results);
        displayClipResults(results);
        displaySummary(results);
        return;
    }

    // Video path: make sure any leftover image previews from a prior image
    // run are hidden and the <video> elements are visible again.
    ['video-original', 'video-perturbed'].forEach(id => {
        document.getElementById(`${id}-img`)?.classList.add('hidden');
        document.getElementById(id)?.classList.remove('hidden');
    });

    // Set video sources
    const videoOriginal = document.getElementById('video-original');
    const videoPerturbed = document.getElementById('video-perturbed');

    if (videoPerturbed && APP_STATE.jobId) {
        videoPerturbed.src = `/api/stream/${APP_STATE.jobId}`;
        videoPerturbed.load();
    }

    // Ensure original video uses server URL
    if (videoOriginal && APP_STATE.videoId && !videoOriginal.src.includes('/api/video/')) {
        videoOriginal.src = `/api/video/original/${APP_STATE.videoId}`;
        videoOriginal.load();
    }

    // Sync video playback + autoplay
    syncVideos();

    if (results.hide_mode === 'hide_video_4') {
        displayHV4Results(results.hv4 || {});
    } else {
        // Existing visual-model result path for HV1-3.
        displayYoloResults(results);
        displayClipResults(results);
        displaySummary(results);
    }
}

// Replace a <video> preview with an <img> in the same wrapper (image modules).
// Hides the original <video> so it doesn't try to load a PNG as a movie.
function _showImagePreview(videoElemId, src) {
    const videoEl = document.getElementById(videoElemId);
    if (!videoEl) return;
    const wrapper = videoEl.closest('.video-wrapper') || videoEl.parentElement;
    videoEl.pause?.();
    videoEl.removeAttribute('src');
    videoEl.classList.add('hidden');

    const imgId = `${videoElemId}-img`;
    let img = document.getElementById(imgId);
    if (!img) {
        img = document.createElement('img');
        img.id = imgId;
        img.className = 'comparison-image';
        img.alt = videoElemId === 'video-original' ? 'Imagem original' : 'Imagem processada';
        wrapper?.appendChild(img);
    }
    img.classList.remove('hidden');
    img.src = src;
}

function displayHV4Results(result) {
    const originalYolo = document.getElementById('original-yolo');
    const perturbedYolo = document.getElementById('perturbed-yolo');
    const originalClip = document.getElementById('original-clip');
    const perturbedClip = document.getElementById('perturbed-clip');
    if (originalYolo) originalYolo.textContent = 'HV4 não altera os frames do vídeo.';
    if (perturbedYolo) perturbedYolo.textContent = 'Frames preservados; somente o áudio foi processado.';
    if (originalClip) originalClip.textContent = result.original_transcript || 'Sem transcrição local.';
    if (perturbedClip) perturbedClip.textContent = result.adversarial_transcript || 'Sem transcrição local.';

    const grid = document.getElementById('summary-grid');
    if (!grid) return;
    grid.textContent = '';
    const row = document.createElement('div');
    row.className = 'summary-row hv4-summary-row';
    HV4.buildHV4Summary(result).forEach(item => {
        const card = document.createElement('div');
        card.className = `summary-stat${item.tone ? ` stat-${item.tone}` : ''}`;
        const value = document.createElement('div');
        value.className = 'stat-value hv4-stat-value';
        value.textContent = item.value;
        const label = document.createElement('div');
        label.className = 'stat-label';
        label.textContent = item.label;
        card.append(value, label);
        row.appendChild(card);
    });
    grid.appendChild(row);
}

function syncVideos() {
    const videoOrig = document.getElementById('video-original');
    const videoPert = document.getElementById('video-perturbed');

    if (!videoOrig || !videoPert) return;

    let syncing = false;

    // Autoplay both when loaded
    let origReady = false;
    let pertReady = false;

    function tryAutoplay() {
        if (origReady && pertReady) {
            videoOrig.currentTime = 0;
            videoPert.currentTime = 0;
            videoOrig.muted = true;
            videoPert.muted = true;
            videoOrig.play().catch(() => {});
            videoPert.play().catch(() => {});
        }
    }

    videoOrig.addEventListener('canplay', () => { origReady = true; tryAutoplay(); }, { once: true });
    videoPert.addEventListener('canplay', () => { pertReady = true; tryAutoplay(); }, { once: true });

    videoOrig.addEventListener('play', () => {
        if (!syncing) { syncing = true; videoPert.currentTime = videoOrig.currentTime; videoPert.play().catch(() => {}); syncing = false; }
    });
    videoOrig.addEventListener('pause', () => {
        if (!syncing) { syncing = true; videoPert.pause(); syncing = false; }
    });
    videoOrig.addEventListener('seeked', () => {
        if (!syncing) { syncing = true; videoPert.currentTime = videoOrig.currentTime; syncing = false; }
    });

    videoPert.addEventListener('play', () => {
        if (!syncing) { syncing = true; videoOrig.currentTime = videoPert.currentTime; videoOrig.play().catch(() => {}); syncing = false; }
    });
    videoPert.addEventListener('pause', () => {
        if (!syncing) { syncing = true; videoOrig.pause(); syncing = false; }
    });
    videoPert.addEventListener('seeked', () => {
        if (!syncing) { syncing = true; videoOrig.currentTime = videoPert.currentTime; syncing = false; }
    });
}

function displayYoloResults(results) {
    const originalYolo = document.getElementById('original-yolo');
    const perturbedYolo = document.getElementById('perturbed-yolo');

    if (!originalYolo || !perturbedYolo) return;

    const origSummary = results.original?.summary?.yolo || {};
    const pertSummary = results.perturbed?.summary?.yolo || {};

    // Original
    const origClasses = origSummary.class_counts || {};
    if (Object.keys(origClasses).length > 0) {
        const sorted = Object.entries(origClasses).sort((a, b) => b[1] - a[1]);
        originalYolo.innerHTML = sorted
            .map(([cls, count]) =>
                `<div class="detection-item">
                    <span class="detection-name">${cls}</span>
                    <span class="detection-count">${count} frames</span>
                </div>`
            ).join('');
    } else {
        originalYolo.innerHTML = '<div class="no-data">Nenhuma detecção</div>';
    }

    // Perturbed
    const pertClasses = pertSummary.class_counts || {};
    if (Object.keys(pertClasses).length > 0) {
        const sorted = Object.entries(pertClasses).sort((a, b) => b[1] - a[1]);
        perturbedYolo.innerHTML = sorted
            .map(([cls, count]) =>
                `<div class="detection-item changed">
                    <span class="detection-name">${cls}</span>
                    <span class="detection-count">${count} frames</span>
                </div>`
            ).join('');
    } else {
        perturbedYolo.innerHTML =
            `<div class="detection-success-msg">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
                    <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/>
                    <polyline points="22 4 12 14.01 9 11.01"/>
                </svg>
                Todas as detecções suprimidas!
            </div>`;
    }
}

function displayClipResults(results) {
    const originalClip = document.getElementById('original-clip');
    const perturbedClip = document.getElementById('perturbed-clip');

    if (!originalClip || !perturbedClip) return;

    const origPerFrame = results.original?.per_frame?.clip || [];
    const pertPerFrame = results.perturbed?.per_frame?.clip || [];

    if (origPerFrame.length > 0) {
        const origScores = origPerFrame[0].scores || {};
        originalClip.innerHTML = renderScoreBars(origScores, 'original');
    } else {
        originalClip.innerHTML = '<div class="no-data">Sem dados CLIP</div>';
    }

    if (pertPerFrame.length > 0) {
        const pertScores = pertPerFrame[0].scores || {};
        perturbedClip.innerHTML = renderScoreBars(pertScores, 'perturbed');
    } else {
        perturbedClip.innerHTML = '<div class="no-data">Sem dados CLIP</div>';
    }
}

function renderScoreBars(scores, type) {
    if (!scores || Object.keys(scores).length === 0) return '<div class="no-data">Sem dados</div>';

    return Object.entries(scores)
        .sort((a, b) => b[1] - a[1])
        .slice(0, 5)
        .map(([label, score]) => {
            const pct = (score * 100).toFixed(1);
            const width = Math.max(score * 100, 2);
            return `
                <div class="score-bar">
                    <span class="label" title="${label}">${label}</span>
                    <div class="bar">
                        <div class="bar-fill ${type}" style="width: ${width}%"></div>
                    </div>
                    <span class="value">${pct}%</span>
                </div>
            `;
        }).join('');
}

function displaySummary(results) {
    const grid = document.getElementById('summary-grid');
    if (!grid) return;

    const origSummary = results.original?.summary || {};
    const pertSummary = results.perturbed?.summary || {};
    const origYolo = origSummary.yolo || {};
    const pertYolo = pertSummary.yolo || {};
    const origClip = origSummary.clip || {};
    const pertClip = pertSummary.clip || {};

    const origDetections = origYolo.total_detections || 0;
    const pertDetections = pertYolo.total_detections || 0;
    const suppressionRate = origDetections > 0
        ? ((1 - pertDetections / origDetections) * 100).toFixed(0)
        : '—';

    const isHV2 = results.hide_mode === 'hide_video_2';

    let html = '<div class="summary-row">';

    // Row 1: Overview
    html += statCard(origSummary.total_frames || 0, 'Frames', '');
    if (!isHV2) {
        html += statCard(origDetections, 'YOLO Original', '');
        html += statCard(pertDetections, 'YOLO Processado', pertDetections === 0 ? 'success' : pertDetections < origDetections ? 'warning' : 'danger');
        html += statCard(suppressionRate !== '—' ? `${suppressionRate}%` : '—', 'Supressão', parseInt(suppressionRate) >= 80 ? 'success' : parseInt(suppressionRate) >= 50 ? 'warning' : '');
    }
    html += '</div>';

    // Row 2: CLIP comparison (if available)
    const origLabel = origClip.most_common_label;
    const pertLabel = pertClip.most_common_label;
    if (origLabel || pertLabel) {
        html += '<div class="summary-row clip-row">';
        html += `<div class="clip-comparison">
            <div class="clip-side">
                <div class="clip-label-title">CLIP viu no Original</div>
                <div class="clip-label-value">${origLabel || '—'}</div>
            </div>
            <div class="clip-arrow">
                <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                    <line x1="5" y1="12" x2="19" y2="12"/>
                    <polyline points="12 5 19 12 12 19"/>
                </svg>
            </div>
            <div class="clip-side">
                <div class="clip-label-title">CLIP viu no Processado</div>
                <div class="clip-label-value ${pertLabel && origLabel && pertLabel !== origLabel ? 'changed' : ''}">${pertLabel || '—'}</div>
            </div>
        </div>`;
        html += '</div>';
    }

    // Row 3: Robustness metrics (if available)
    const robustness = results.robustness_metrics;
    if (robustness) {
        html += '<div class="summary-row robustness-row">';
        html += '<div class="robustness-section"><div class="robustness-title">Robustez</div><div class="robustness-grid">';

        if (robustness.hash) {
            const h = robustness.hash;
            html += statCard(
                `${(h.phash_bits_changed_pct || 0).toFixed(0)}%`,
                'pHash Alterado',
                (h.phash_bits_changed_pct || 0) > 20 ? 'success' : 'warning'
            );
            html += statCard(
                `${(h.dhash_bits_changed_pct || 0).toFixed(0)}%`,
                'dHash Alterado',
                (h.dhash_bits_changed_pct || 0) > 20 ? 'success' : 'warning'
            );
        }

        if (robustness.embedding) {
            const e = robustness.embedding;
            html += statCard(
                `${(e.avg_cosine_distance || 0).toFixed(3)}`,
                'Dist. Coseno',
                (e.avg_cosine_distance || 0) > 0.3 ? 'success' : 'warning'
            );
            html += statCard(
                `${((e.avg_cosine_similarity || 0) * 100).toFixed(0)}%`,
                'Sim. Embedding',
                (e.avg_cosine_similarity || 0) < 0.7 ? 'success' : 'warning'
            );
        }

        html += '</div></div></div>';
    }

    grid.innerHTML = html;
}

function statCard(value, label, colorClass) {
    return `
        <div class="summary-stat ${colorClass ? 'stat-' + colorClass : ''}">
            <div class="stat-value">${value}</div>
            <div class="stat-label">${label}</div>
        </div>
    `;
}
