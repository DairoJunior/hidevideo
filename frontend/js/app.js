/**
 * Main application logic.
 * Supports two modes: Hide Video 1 (adversarial) and Hide Video 2 (LSB stego).
 */

// Configuração anterior (backup para "voltar")
const PREVIOUS_CONFIG = {
    target_model: 'both',
    method: 'pgd',
    quality: 'standard',
    eps: 4 / 255,
    yolo_mode: 'suppress',
    clip_target_text: 'a person walking on the beach',
    lambda_yolo: 0.5,
    lambda_clip: 0.5,
    batch_size: 8,
    uap_mode: false,
    uap_sample_size: 15,
    uap_epochs: 5,
    ensemble_enabled: false,
    ensemble_models: ['yolov8n', 'ViT-B/32', 'resnet50'],
    audio_perturb: false,
    audio_intensity: 0.5,
    audio_mode: 'combined',
    compression_robust: false,
    hash_attack: false,
    lambda_hash: 0.3,
    embedding_diversity: false,
    lambda_diversity: 0.3,
    lsb_mode: 'cloak',
    lsb_intensity: 0.8,
    lsb_affect_bits: 1,
};

const APP_STATE = {
    videoId: null,
    jobId: null,
    hideMode: 'hide_video_1',
    config: {
        // Hide Video 1 — VPS/CPU mode (rápido, UAP)
        target_model: 'both',
        method: 'pgd',
        quality: 'vps_cpu',
        eps: 4 / 255,
        yolo_mode: 'suppress',
        clip_target_text: 'a person walking on the beach',
        lambda_yolo: 0.5,
        lambda_clip: 0.5,
        batch_size: 8,
        // UAP mode (ativo por padrão com vps_cpu)
        uap_mode: true,
        uap_sample_size: 15,
        uap_epochs: 5,
        // Ensemble
        ensemble_enabled: false,
        ensemble_models: ['yolov8n', 'ViT-B/32', 'resnet50'],
        // Audio perturbation
        audio_perturb: false,
        audio_intensity: 0.5,
        audio_mode: 'combined',
        // Robustness features
        compression_robust: false,
        hash_attack: false,
        lambda_hash: 0.3,
        embedding_diversity: false,
        lambda_diversity: 0.3,
        // Hide Video 2
        lsb_mode: 'cloak',
        lsb_intensity: 0.8,
        lsb_affect_bits: 1,
    },
};

// Restaurar configuração anterior
function restoreConfig() {
    Object.assign(APP_STATE.config, JSON.parse(JSON.stringify(PREVIOUS_CONFIG)));
    // Atualizar UI para refletir config restaurada
    syncUIFromConfig();
    alert('Configuração anterior restaurada (Standard, PGD, sem UAP).');
}

function syncUIFromConfig() {
    const cfg = APP_STATE.config;

    // Quality buttons
    document.querySelectorAll('[data-field="quality"]').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.value === cfg.quality);
    });

    // Method buttons
    document.querySelectorAll('[data-field="method"]').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.value === cfg.method);
    });

    // Target model buttons
    document.querySelectorAll('[data-field="target_model"]').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.value === cfg.target_model);
    });

    // Epsilon slider
    const epsSlider = document.getElementById('eps-slider');
    const epsValue = document.getElementById('eps-value');
    if (epsSlider) {
        const epsInt = Math.round(cfg.eps * 255);
        epsSlider.value = epsInt;
        if (epsValue) epsValue.textContent = `${epsInt}/255`;
    }

    // Weight slider
    const weightSlider = document.getElementById('weight-slider');
    const yoloW = document.getElementById('yolo-weight');
    const clipW = document.getElementById('clip-weight');
    if (weightSlider) {
        const yoloPct = Math.round(cfg.lambda_yolo * 100);
        weightSlider.value = yoloPct;
        if (yoloW) yoloW.textContent = `${yoloPct}%`;
        if (clipW) clipW.textContent = `${100 - yoloPct}%`;
    }

    // Audio controls
    const audioIntSlider = document.getElementById('audio-intensity-slider');
    const audioIntVal = document.getElementById('audio-intensity-value');
    if (audioIntSlider && cfg.audio_intensity !== undefined) {
        audioIntSlider.value = Math.round(cfg.audio_intensity * 100);
        if (audioIntVal) audioIntVal.textContent = `${Math.round(cfg.audio_intensity * 100)}%`;
    }
    document.querySelectorAll('[data-field="audio_mode"]').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.value === cfg.audio_mode);
    });

    // Checkboxes
    const compToggle = document.getElementById('compression-robust-toggle');
    if (compToggle) compToggle.checked = cfg.compression_robust;

    const hashToggle = document.getElementById('hash-attack-toggle');
    if (hashToggle) {
        hashToggle.checked = cfg.hash_attack;
        document.getElementById('hash-attack-config')?.classList.toggle('hidden', !cfg.hash_attack);
    }

    const divToggle = document.getElementById('embedding-diversity-toggle');
    if (divToggle) {
        divToggle.checked = cfg.embedding_diversity;
        document.getElementById('embedding-diversity-config')?.classList.toggle('hidden', !cfg.embedding_diversity);
    }

    const ensToggle = document.getElementById('ensemble-toggle');
    if (ensToggle) {
        ensToggle.checked = cfg.ensemble_enabled;
        document.getElementById('ensemble-models-config')?.classList.toggle('hidden', !cfg.ensemble_enabled);
    }

    const audioToggle = document.getElementById('audio-perturb-toggle');
    if (audioToggle) {
        audioToggle.checked = cfg.audio_perturb;
        document.getElementById('audio-perturb-config')?.classList.toggle('hidden', !cfg.audio_perturb);
    }

    updateConfigVisibility();
}

// === Platform Presets ===
const PLATFORM_PRESETS = {
    meta: {
        name: 'Meta Ads',
        target_model: 'both',
        method: 'pgd',
        quality: 'vps_cpu',
        eps: 8 / 255,
        lambda_yolo: 0.6,
        lambda_clip: 0.4,
        uap_mode: true,
        compression_robust: true,
        hash_attack: true,
        lambda_hash: 0.5,
        embedding_diversity: true,
        lambda_diversity: 0.3,
        ensemble_enabled: false,
        audio_perturb: false,
        summary: [
            'Anti-Compressão ativada (Meta recomprime a ~70%)',
            'Anti-Hash ativado com peso alto (contra Media Matching)',
            'Anti-Similaridade ativada (contra clustering)',
            'Epsilon 8/255 (mais forte para sobreviver ao pipeline Meta)',
            'YOLO 60% / CLIP 40%',
            'Dica: Processe também com Hide Video 2 depois para melhor resultado',
        ],
    },
    tiktok: {
        name: 'TikTok Ads',
        target_model: 'both',
        method: 'pgd',
        quality: 'vps_cpu',
        eps: 6 / 255,
        lambda_yolo: 0.5,
        lambda_clip: 0.5,
        uap_mode: true,
        compression_robust: true,
        hash_attack: true,
        lambda_hash: 0.4,
        embedding_diversity: false,
        ensemble_enabled: false,
        audio_perturb: true,
        audio_intensity: 0.5,
        audio_mode: 'combined',
        summary: [
            'Testado e aprovado — HV1 passou no TikTok Ads',
            'Anti-Compressão ativada (TikTok comprime agressivamente)',
            'Anti-Hash ativado com peso maior (similarity detection)',
            'Epsilon 6/255 (mais forte, TikTok degrada mais)',
            'Perturbação de áudio ativada (detecção de música/fala)',
        ],
    },
    google: {
        name: 'Google / YouTube',
        beta: true,
        target_model: 'both',
        method: 'pgd',
        quality: 'vps_cpu',
        eps: 4 / 255,
        lambda_yolo: 0.3,
        lambda_clip: 0.7,
        uap_mode: true,
        compression_robust: true,
        hash_attack: false,
        embedding_diversity: true,
        lambda_diversity: 0.3,
        ensemble_enabled: false,
        audio_perturb: true,
        audio_intensity: 0.5,
        audio_mode: 'combined',
        summary: [
            'BETA — Ainda não testado em produção',
            'Anti-Compressão ativada (YouTube recodifica H.264)',
            'Anti-Similaridade ativada (contra clustering de embeddings)',
            'CLIP peso maior 70% (Google foca em análise semântica)',
            'Perturbação de áudio ativada (Content ID)',
        ],
    },
    custom: {
        name: 'Personalizado',
        summary: [
            'Configure manualmente cada opção nas Opções Avançadas abaixo.',
            'Use se nenhum preset atende sua necessidade.',
        ],
    },
};

let currentPlatform = 'meta';

function applyPlatformPreset(platform) {
    currentPlatform = platform;
    const preset = PLATFORM_PRESETS[platform];

    // Update platform cards
    document.querySelectorAll('.platform-card').forEach(card => {
        card.classList.toggle('active', card.dataset.platform === platform);
    });

    // Update display name
    const nameEl = document.getElementById('platform-name-display');
    if (nameEl) nameEl.textContent = preset.name;

    // Update summary
    const itemsEl = document.getElementById('platform-summary-items');
    if (itemsEl) {
        itemsEl.innerHTML = preset.summary
            .map(s => `<div class="platform-summary-item">${s}</div>`)
            .join('');
    }

    // Apply config (skip for custom)
    if (platform !== 'custom') {
        const cfg = APP_STATE.config;
        cfg.target_model = preset.target_model;
        cfg.method = preset.method;
        cfg.quality = preset.quality;
        cfg.eps = preset.eps;
        cfg.lambda_yolo = preset.lambda_yolo;
        cfg.lambda_clip = preset.lambda_clip;
        cfg.uap_mode = preset.uap_mode;
        cfg.compression_robust = preset.compression_robust;
        cfg.hash_attack = preset.hash_attack;
        if (preset.lambda_hash !== undefined) cfg.lambda_hash = preset.lambda_hash;
        cfg.embedding_diversity = preset.embedding_diversity;
        if (preset.lambda_diversity !== undefined) cfg.lambda_diversity = preset.lambda_diversity;
        cfg.ensemble_enabled = preset.ensemble_enabled;
        cfg.audio_perturb = preset.audio_perturb || false;
        if (preset.audio_intensity !== undefined) cfg.audio_intensity = preset.audio_intensity;
        if (preset.audio_mode !== undefined) cfg.audio_mode = preset.audio_mode;

        syncUIFromConfig();
    }

    // Auto-open advanced for custom
    const advEl = document.getElementById('advanced-config');
    if (platform === 'custom' && advEl && advEl.classList.contains('hidden')) {
        toggleAdvanced();
    }
}

function initPlatformSelector() {
    document.querySelectorAll('.platform-card').forEach(card => {
        card.addEventListener('click', () => {
            applyPlatformPreset(card.dataset.platform);
        });
    });
    // Apply default preset on load
    applyPlatformPreset('meta');
}

// === Advanced Toggle ===
function toggleAdvanced() {
    const content = document.getElementById('advanced-config');
    const icon = document.getElementById('advanced-toggle-icon');
    if (content && icon) {
        content.classList.toggle('hidden');
        icon.textContent = content.classList.contains('hidden') ? '+' : '−';
    }
}

// === Initialize ===
document.addEventListener('DOMContentLoaded', () => {
    initModeSelector();
    initPlatformSelector();
    initToggleButtons();
    initSliders();
    initEnsembleControls();
    initRobustnessControls();
    initAudioControls();
    initProcessButtons();
    initExportButtons();
});

// === Mode Selector ===
function initModeSelector() {
    document.querySelectorAll('.mode-card').forEach(card => {
        card.addEventListener('click', () => {
            document.querySelectorAll('.mode-card').forEach(c => c.classList.remove('active'));
            card.classList.add('active');

            APP_STATE.hideMode = card.dataset.mode;

            // Show/hide config sections
            const isHV1 = APP_STATE.hideMode === 'hide_video_1';
            document.getElementById('config-hv1')?.classList.toggle('hidden', !isHV1);
            document.getElementById('config-hv2')?.classList.toggle('hidden', isHV1);

            // Audio section stays visible for both modes
            if (APP_STATE.videoId) {
                showSection('audio-section');
            }
        });
    });
}

// === Toggle Buttons ===
function initToggleButtons() {
    document.querySelectorAll('.btn-toggle').forEach(btn => {
        btn.addEventListener('click', () => {
            const field = btn.dataset.field;
            const value = btn.dataset.value;

            // Deactivate siblings
            btn.parentElement.querySelectorAll('.btn-toggle').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');

            // Update config (handle numeric values)
            if (field === 'lsb_affect_bits') {
                APP_STATE.config[field] = parseInt(value);
            } else {
                APP_STATE.config[field] = value;
            }

            // Set UAP mode when VPS/CPU quality is selected
            if (field === 'quality') {
                APP_STATE.config.uap_mode = (value === 'vps_cpu');
            }

            updateConfigVisibility();
        });
    });
}

function updateConfigVisibility() {
    const target = APP_STATE.config.target_model;
    const yoloConfig = document.getElementById('yolo-config');
    const clipConfig = document.getElementById('clip-config');
    const weightConfig = document.getElementById('weight-config');

    if (yoloConfig) yoloConfig.classList.toggle('hidden', target === 'clip');
    if (clipConfig) clipConfig.classList.toggle('hidden', target === 'yolo');
    if (weightConfig) weightConfig.classList.toggle('hidden', target !== 'both');
}

// === Sliders ===
function initSliders() {
    // Epsilon slider (HV1)
    const epsSlider = document.getElementById('eps-slider');
    const epsValue = document.getElementById('eps-value');
    if (epsSlider) {
        epsSlider.addEventListener('input', () => {
            const val = parseInt(epsSlider.value);
            epsValue.textContent = `${val}/255`;
            APP_STATE.config.eps = val / 255;
        });
    }

    // Weight slider (HV1)
    const weightSlider = document.getElementById('weight-slider');
    const yoloWeight = document.getElementById('yolo-weight');
    const clipWeight = document.getElementById('clip-weight');
    if (weightSlider) {
        weightSlider.addEventListener('input', () => {
            const val = parseInt(weightSlider.value);
            yoloWeight.textContent = `${val}%`;
            clipWeight.textContent = `${100 - val}%`;
            APP_STATE.config.lambda_yolo = val / 100;
            APP_STATE.config.lambda_clip = (100 - val) / 100;
        });
    }

    // LSB intensity slider (HV2)
    const lsbSlider = document.getElementById('lsb-intensity-slider');
    const lsbValue = document.getElementById('lsb-intensity-value');
    if (lsbSlider) {
        lsbSlider.addEventListener('input', () => {
            const val = parseInt(lsbSlider.value);
            lsbValue.textContent = `${val}%`;
            APP_STATE.config.lsb_intensity = val / 100;
        });
    }
}

// === Ensemble Controls ===
function initEnsembleControls() {
    const toggle = document.getElementById('ensemble-toggle');
    const modelsConfig = document.getElementById('ensemble-models-config');
    if (!toggle || !modelsConfig) return;

    toggle.addEventListener('change', () => {
        APP_STATE.config.ensemble_enabled = toggle.checked;
        modelsConfig.classList.toggle('hidden', !toggle.checked);
    });

    document.querySelectorAll('.ensemble-model-cb').forEach(cb => {
        cb.addEventListener('change', () => {
            const selected = [];
            document.querySelectorAll('.ensemble-model-cb:checked').forEach(el => {
                selected.push(el.value);
            });
            APP_STATE.config.ensemble_models = selected;
        });
    });
}

// === Robustness Controls ===
function initRobustnessControls() {
    // Compression robust toggle
    const compToggle = document.getElementById('compression-robust-toggle');
    if (compToggle) {
        compToggle.addEventListener('change', () => {
            APP_STATE.config.compression_robust = compToggle.checked;
        });
    }

    // Hash attack toggle + slider
    const hashToggle = document.getElementById('hash-attack-toggle');
    const hashConfig = document.getElementById('hash-attack-config');
    if (hashToggle && hashConfig) {
        hashToggle.addEventListener('change', () => {
            APP_STATE.config.hash_attack = hashToggle.checked;
            hashConfig.classList.toggle('hidden', !hashToggle.checked);
        });
    }

    const hashSlider = document.getElementById('hash-weight-slider');
    const hashValue = document.getElementById('hash-weight-value');
    if (hashSlider) {
        hashSlider.addEventListener('input', () => {
            const val = parseInt(hashSlider.value);
            hashValue.textContent = `${val}%`;
            APP_STATE.config.lambda_hash = val / 100;
        });
    }

    // Embedding diversity toggle + slider
    const divToggle = document.getElementById('embedding-diversity-toggle');
    const divConfig = document.getElementById('embedding-diversity-config');
    if (divToggle && divConfig) {
        divToggle.addEventListener('change', () => {
            APP_STATE.config.embedding_diversity = divToggle.checked;
            divConfig.classList.toggle('hidden', !divToggle.checked);
        });
    }

    const divSlider = document.getElementById('diversity-weight-slider');
    const divValue = document.getElementById('diversity-weight-value');
    if (divSlider) {
        divSlider.addEventListener('input', () => {
            const val = parseInt(divSlider.value);
            divValue.textContent = `${val}%`;
            APP_STATE.config.lambda_diversity = val / 100;
        });
    }
}

// === Audio Controls ===
function initAudioControls() {
    const toggle = document.getElementById('audio-perturb-toggle');
    const audioConfig = document.getElementById('audio-perturb-config');
    if (!toggle || !audioConfig) return;

    toggle.addEventListener('change', () => {
        APP_STATE.config.audio_perturb = toggle.checked;
        audioConfig.classList.toggle('hidden', !toggle.checked);
    });

    // Audio intensity slider
    const slider = document.getElementById('audio-intensity-slider');
    const valueLabel = document.getElementById('audio-intensity-value');
    if (slider) {
        slider.addEventListener('input', () => {
            const val = parseInt(slider.value);
            valueLabel.textContent = `${val}%`;
            APP_STATE.config.audio_intensity = val / 100;
        });
    }
}

// === Process Buttons ===
function initProcessButtons() {
    // Hide Video 1 button
    const btnHV1 = document.getElementById('btn-process-hv1');
    if (btnHV1) {
        btnHV1.addEventListener('click', () => startProcessing('hide_video_1'));
    }

    // Hide Video 2 button
    const btnHV2 = document.getElementById('btn-process-hv2');
    if (btnHV2) {
        btnHV2.addEventListener('click', () => startProcessing('hide_video_2'));
    }
}

async function startProcessing(hideMode) {
    if (!APP_STATE.videoId) {
        alert('Faça upload de um vídeo primeiro.');
        return;
    }

    // Check if batch mode
    if (BATCH_STATE.isBatch) {
        startBatchProcessing(hideMode);
        return;
    }

    // Get CLIP target text
    const clipInput = document.getElementById('clip-target');
    if (clipInput) {
        APP_STATE.config.clip_target_text = clipInput.value.trim() || 'an empty room';
    }

    // Disable buttons
    const btn = hideMode === 'hide_video_1'
        ? document.getElementById('btn-process-hv1')
        : document.getElementById('btn-process-hv2');

    if (btn) {
        btn.disabled = true;
        btn.textContent = 'Processando...';
    }

    try {
        const body = {
            video_id: APP_STATE.videoId,
            hide_mode: hideMode,
            ...APP_STATE.config,
        };

        const response = await fetch('/api/process', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });

        const data = await response.json();

        if (!response.ok) {
            throw new Error(data.detail || 'Erro ao iniciar processamento');
        }

        APP_STATE.jobId = data.job_id;
        APP_STATE.hideMode = hideMode;

        showSection('progress-section');
        connectProgress(data.job_id);

    } catch (err) {
        alert(`Erro: ${err.message}`);
        if (btn) {
            btn.disabled = false;
            btn.textContent = hideMode === 'hide_video_1'
                ? 'Processar com Hide Video 1'
                : 'Processar com Hide Video 2';
        }
    }
}

// === Batch Processing ===
async function startBatchProcessing(hideMode) {
    const clipInput = document.getElementById('clip-target');
    if (clipInput) {
        APP_STATE.config.clip_target_text = clipInput.value.trim() || 'an empty room';
    }

    const btn = hideMode === 'hide_video_1'
        ? document.getElementById('btn-process-hv1')
        : document.getElementById('btn-process-hv2');
    if (btn) {
        btn.disabled = true;
        btn.textContent = 'Processando lote...';
    }

    const uploaded = BATCH_STATE.files.filter(f => f.status === 'uploaded');
    const total = uploaded.length;

    // Show progress section with batch overview
    showSection('progress-section');
    const batchOverview = document.getElementById('batch-progress-overview');
    if (batchOverview) batchOverview.classList.remove('hidden');

    const batchTotal = document.getElementById('batch-total-count');
    if (batchTotal) batchTotal.textContent = total;

    const batchResults = [];

    for (let i = 0; i < uploaded.length; i++) {
        const entry = uploaded[i];
        entry.status = 'processing';
        renderBatchList();

        // Update batch overview
        const batchIdx = document.getElementById('batch-current-index');
        const batchName = document.getElementById('batch-current-name');
        const batchFill = document.getElementById('batch-overall-fill');
        if (batchIdx) batchIdx.textContent = i + 1;
        if (batchName) batchName.textContent = entry.name;
        if (batchFill) batchFill.style.width = `${(i / total) * 100}%`;

        // Reset single progress
        const progressFill = document.getElementById('process-fill');
        const progressPercent = document.getElementById('progress-percent');
        const progressStage = document.getElementById('progress-stage');
        if (progressFill) progressFill.style.width = '0%';
        if (progressPercent) progressPercent.textContent = '0%';
        if (progressStage) progressStage.textContent = `Processando ${entry.name}...`;

        try {
            const jobId = await processSingleVideo(entry.videoId, hideMode);
            entry.jobId = jobId;
            await waitForJobCompletion(jobId);
            entry.status = 'done';
            batchResults.push({ name: entry.name, jobId, status: 'completed' });
        } catch (err) {
            entry.status = 'failed';
            batchResults.push({ name: entry.name, jobId: entry.jobId, status: 'failed', error: err.message });
        }
        renderBatchList();
    }

    // Update overall fill to 100%
    const batchFill = document.getElementById('batch-overall-fill');
    if (batchFill) batchFill.style.width = '100%';

    // Re-enable buttons
    if (btn) {
        btn.disabled = false;
        btn.textContent = 'Processar Vídeo(s)';
    }

    // Show batch results
    displayBatchResults(batchResults);
}

function processSingleVideo(videoId, hideMode) {
    return new Promise(async (resolve, reject) => {
        try {
            const body = {
                video_id: videoId,
                hide_mode: hideMode,
                ...APP_STATE.config,
            };

            const response = await fetch('/api/process', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body),
            });

            const data = await response.json();
            if (!response.ok) throw new Error(data.detail || 'Erro');
            resolve(data.job_id);
        } catch (err) {
            reject(err);
        }
    });
}

function waitForJobCompletion(jobId) {
    return new Promise((resolve, reject) => {
        const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        const wsUrl = `${protocol}//${window.location.host}/ws/progress/${jobId}`;
        const wsConn = new WebSocket(wsUrl);

        const progressFill = document.getElementById('process-fill');
        const progressPercent = document.getElementById('progress-percent');
        const progressStage = document.getElementById('progress-stage');

        wsConn.onmessage = (event) => {
            try {
                const data = JSON.parse(event.data);
                const percent = Math.round(data.percent || 0);
                if (progressFill) progressFill.style.width = `${percent}%`;
                if (progressPercent) progressPercent.textContent = `${percent}%`;
                if (progressStage) progressStage.textContent = data.stage || data.message || '';

                if (data.status === 'completed') {
                    wsConn.close();
                    resolve();
                } else if (data.status === 'failed') {
                    wsConn.close();
                    reject(new Error(data.error || 'Processamento falhou'));
                }
            } catch (err) {
                // ignore parse errors
            }
        };

        wsConn.onerror = () => {
            // Fall back to polling
            wsConn.close();
            pollForCompletion(jobId).then(resolve).catch(reject);
        };
    });
}

function pollForCompletion(jobId) {
    return new Promise((resolve, reject) => {
        const interval = setInterval(async () => {
            try {
                const response = await fetch(`/api/status/${jobId}`);
                const data = await response.json();

                const progressFill = document.getElementById('process-fill');
                const progressPercent = document.getElementById('progress-percent');
                const progressStage = document.getElementById('progress-stage');
                const percent = Math.round(data.progress?.percent || 0);
                if (progressFill) progressFill.style.width = `${percent}%`;
                if (progressPercent) progressPercent.textContent = `${percent}%`;
                if (progressStage) progressStage.textContent = data.progress?.stage || '';

                if (data.status === 'completed') {
                    clearInterval(interval);
                    resolve();
                } else if (data.status === 'failed') {
                    clearInterval(interval);
                    reject(new Error(data.error || 'Falhou'));
                }
            } catch (err) {
                // keep polling
            }
        }, 1500);
    });
}

function displayBatchResults(results) {
    const section = document.getElementById('batch-results-section');
    const list = document.getElementById('batch-results-list');
    if (!section || !list) return;

    showSection('batch-results-section');

    const completed = results.filter(r => r.status === 'completed');
    const failed = results.filter(r => r.status === 'failed');

    list.innerHTML = `
        <div class="batch-results-summary">
            <span class="batch-results-pass">${completed.length} concluído(s)</span>
            ${failed.length > 0 ? `<span class="batch-results-fail">${failed.length} falhou(aram)</span>` : ''}
        </div>
        ${results.map(r => `
            <div class="batch-result-item ${r.status === 'completed' ? 'batch-result-ok' : 'batch-result-err'}">
                <span class="batch-result-name">${r.name}</span>
                <span class="batch-result-status">${r.status === 'completed' ? '\u2713 Concluído' : '\u2717 ' + (r.error || 'Falhou')}</span>
                ${r.status === 'completed' ? `<a class="batch-result-download" href="/api/export/${r.jobId}" target="_blank">Baixar</a>` : ''}
            </div>
        `).join('')}
    `;
}

function downloadAllBatch() {
    const doneFiles = BATCH_STATE.files.filter(f => f.status === 'done' && f.jobId);
    if (doneFiles.length === 0) {
        alert('Nenhum vídeo processado para baixar.');
        return;
    }
    // Open each download in sequence (slight delay to avoid browser blocking)
    doneFiles.forEach((f, i) => {
        setTimeout(() => {
            window.open(`/api/export/${f.jobId}`, '_blank');
        }, i * 500);
    });
}

// === Export Buttons ===
function initExportButtons() {
    const btnExport = document.getElementById('btn-export');
    if (btnExport) {
        btnExport.addEventListener('click', () => {
            if (APP_STATE.jobId) {
                window.open(`/api/export/${APP_STATE.jobId}`, '_blank');
            }
        });
    }

    const btnJson = document.getElementById('btn-export-json');
    if (btnJson) {
        btnJson.addEventListener('click', async () => {
            if (!APP_STATE.jobId) return;
            try {
                const response = await fetch(`/api/results/${APP_STATE.jobId}`);
                const data = await response.json();
                const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
                const url = URL.createObjectURL(blob);
                const a = document.createElement('a');
                a.href = url;
                a.download = `results_${APP_STATE.jobId}.json`;
                a.click();
                URL.revokeObjectURL(url);
            } catch (err) {
                alert(`Erro: ${err.message}`);
            }
        });
    }
}

// === Section Management ===
function showSection(sectionId) {
    document.getElementById(sectionId)?.classList.remove('hidden');
}

function hideSection(sectionId) {
    document.getElementById(sectionId)?.classList.add('hidden');
}

// Called when upload completes
function onUploadComplete(videoId, videoInfo) {
    APP_STATE.videoId = videoId;
    showSection('mode-section');

    // Show the config for current mode
    const isHV1 = APP_STATE.hideMode === 'hide_video_1';
    document.getElementById('config-hv1')?.classList.toggle('hidden', !isHV1);
    document.getElementById('config-hv2')?.classList.toggle('hidden', isHV1);

    // Show audio section (works with both modes)
    showSection('audio-section');
}

// Called when processing completes
function onProcessingComplete(jobId) {
    // Re-enable buttons
    const btnHV1 = document.getElementById('btn-process-hv1');
    const btnHV2 = document.getElementById('btn-process-hv2');
    if (btnHV1) { btnHV1.disabled = false; btnHV1.textContent = 'Processar com Hide Video 1'; }
    if (btnHV2) { btnHV2.disabled = false; btnHV2.textContent = 'Processar com Hide Video 2'; }

    fetchAndDisplayResults(jobId);
}

async function fetchAndDisplayResults(jobId) {
    try {
        const response = await fetch(`/api/results/${jobId}`);
        const data = await response.json();

        if (data.status === 'completed' && data.results) {
            showSection('results-section');

            // Show mode badge
            const badge = document.getElementById('results-mode-badge');
            if (badge) {
                const mode = data.results.hide_mode || APP_STATE.hideMode;
                if (mode === 'hide_video_1') {
                    badge.innerHTML = '<span class="badge badge-hv1">Hide Video 1 — Adversarial Perturbation</span>';
                } else {
                    badge.innerHTML = '<span class="badge badge-hv2">Hide Video 2 — LSB Steganography</span>';
                }
            }

            displayComparison(data.results);
        } else if (data.status === 'failed') {
            alert(`Processamento falhou: ${data.error}`);
        }
    } catch (err) {
        console.error('Error fetching results:', err);
    }
}
