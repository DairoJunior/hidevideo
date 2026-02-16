/**
 * Main application logic.
 * Supports two modes: Hide Video 1 (adversarial) and Hide Video 2 (LSB stego).
 */

const APP_STATE = {
    videoId: null,
    jobId: null,
    hideMode: 'hide_video_1',
    config: {
        // Hide Video 1
        target_model: 'both',
        method: 'pgd',
        quality: 'standard',
        eps: 4 / 255,
        yolo_mode: 'suppress',
        clip_target_text: 'a person walking on the beach',
        lambda_yolo: 0.5,
        lambda_clip: 0.5,
        batch_size: 8,
        // UAP mode
        uap_mode: false,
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

// === Initialize ===
document.addEventListener('DOMContentLoaded', () => {
    initModeSelector();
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
