/**
 * Main application logic.
 * Supports Hide Video 1-5 and the image modules.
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
    visual_noise_enabled: false,
    visual_noise_type: 'gaussian',
    visual_noise_intensity: 0.5,
    hv5_visual_noise_enabled: false,
    hv5_visual_noise_type: 'gaussian',
    hv5_visual_noise_intensity: 0.5,
    hv5_audio_perturb: false,
    hv5_audio_mode: 'combined',
    hv5_audio_intensity: 0.5,
    compression_robust: false,
    hash_attack: false,
    lambda_hash: 0.3,
    embedding_diversity: false,
    lambda_diversity: 0.3,
    nsfw_attack: false,
    lambda_nsfw: 0.4,
    nsfw_feature_weight: 0.5,
    ocr_attack: false,
    lambda_ocr: 0.3,
    ocr_feature_weight: 0.5,
    face_attack: false,
    face_validation: false,
    lambda_face: 0.3,
    face_feature_weight: 0.5,
    face_mode: 'disrupt',
    face_reference_id: null,
    face_ensemble: false,
    face_freq_attack: false,
    face_makeup_attack: false,
    lsb_mode: 'cloak',
    lsb_intensity: 0.8,
    lsb_affect_bits: 1,
    // Metadata
    metadata_clean: true,
    metadata_mode: 'strip',
};

const APP_STATE = {
    videoId: null,
    jobId: null,
    hideMode: 'hide_video_1',
    executionRoute: 'auto',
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
        visual_noise_enabled: false,
        visual_noise_type: 'gaussian',
        visual_noise_intensity: 0.5,
        // Robustness features
        compression_robust: false,
        hash_attack: false,
        lambda_hash: 0.3,
        embedding_diversity: false,
        lambda_diversity: 0.3,
        // NSFW attack
        nsfw_attack: false,
        lambda_nsfw: 0.4,
        nsfw_feature_weight: 0.5,
        // OCR attack
        ocr_attack: false,
        lambda_ocr: 0.3,
        ocr_feature_weight: 0.5,
        // Face attack
        face_attack: false,
        face_validation: false,
        lambda_face: 0.3,
        face_feature_weight: 0.5,
        face_mode: 'disrupt',
        face_reference_id: null,
        face_ensemble: false,
        face_freq_attack: false,
        face_makeup_attack: false,
        // Hide Video 2
        hv2_robustness: 'classic',
        lsb_mode: 'cloak',
        lsb_intensity: 0.8,
        lsb_affect_bits: 1,
        hv2_variation_mode: 'none',
        hv2_variation_template_ids: [],
        hv2_variation_count: 0,
        // Metadata
        metadata_clean: true,
        metadata_mode: 'strip',
        // Hide Video 4 — local ASR lab
        hv4_target_text: '',
        hv4_language: 'pt',
        hv4_model: 'tiny',
        hv4_epsilon: 0.01,
        hv4_steps: 150,
        // Hide Video 5 — defensive combined pipeline
        hv5_diversity_intensity: 0.3,
        hv5_compression_robust: true,
        hv5_compression_quality_min: 65,
        hv5_compression_quality_max: 90,
        hv5_ensemble_enabled: true,
        hv5_ensemble_profile: 'balanced',
        hv5_visual_noise_enabled: false,
        hv5_visual_noise_type: 'gaussian',
        hv5_visual_noise_intensity: 0.5,
        hv5_audio_perturb: false,
        hv5_audio_mode: 'combined',
        hv5_audio_intensity: 0.5,
        hv7_audio_upload_id: '',
        hv7_lfe_gain_db: -18,
    },
};

let hv2VariationState = HV2Variations.defaultState();
let hv7State = HV7.createState();
let hv7UploadController = null;
let hv7Processing = false;
const LAST_COMPLETED_JOB_KEY = 'hidevideo:last-completed-job';

function freezeProcessingConfig(config) {
    const copy = { ...config };
    Object.keys(copy).forEach(key => {
        if (Array.isArray(copy[key])) copy[key] = Object.freeze([...copy[key]]);
    });
    return Object.freeze(copy);
}

// === Quality Presets (mirrors backend/config.py) ===
const QUALITY_PRESETS = {
    preview:  { method: 'fgsm', keyframe_interval: 30, pgd_steps: 1 },
    fast:     { method: 'fgsm', keyframe_interval: 5,  pgd_steps: 1 },
    standard: { method: 'pgd',  keyframe_interval: 5,  pgd_steps: 10 },
    high:     { method: 'pgd',  keyframe_interval: 1,  pgd_steps: 20 },
    vps_cpu:  { method: 'pgd',  keyframe_interval: 1,  pgd_steps: 1, uap: true },
};

// === Time Estimation ===
function estimateProcessingTime() {
    const info = APP_STATE.videoInfo;
    if (!info) return null;

    if (APP_STATE.hideMode === 'hide_video_7') {
        return HV7.estimateHV7Time({
            durationSec: info.duration_sec || info.duration || 1,
            variationCount: APP_STATE.config.hv2_variation_mode === 'automatic'
                ? APP_STATE.config.hv2_variation_count
                : APP_STATE.config.hv2_variation_template_ids?.length,
        });
    }
    if (!info.total_frames) return null;

    const cfg = APP_STATE.config;
    const totalFrames = info.total_frames;
    const preset = QUALITY_PRESETS[cfg.quality] || QUALITY_PRESETS.vps_cpu;
    const isHV2 = APP_STATE.hideMode === 'hide_video_2';
    const isHV3 = APP_STATE.hideMode === 'hide_video_3';
    const isHV5 = APP_STATE.hideMode === 'hide_video_5';
    const isHV6 = APP_STATE.hideMode === 'hide_video_6';

    let batchCount = 1;
    if (typeof BATCH_STATE !== 'undefined' && BATCH_STATE.isBatch) {
        batchCount = BATCH_STATE.files.filter(f => f.status === 'uploaded').length || 1;
    }

    if (isHV2) {
        const durationSec = (info.duration_sec && isFinite(info.duration_sec))
            ? info.duration_sec
            : totalFrames / 30;
        return ProcessingEstimates.estimateHV2({
            totalFrames,
            durationSec,
            batchCount,
            config: cfg,
        });
    }

    if (isHV5) {
        const durationSec = (info.duration_sec && isFinite(info.duration_sec))
            ? info.duration_sec
            : totalFrames / 30;
        const hv5Estimate = HV5.estimateHV5Time({
            totalFrames,
            durationSec,
            batchCount,
            config: cfg,
        });
        const audioModes = String(cfg.hv5_audio_mode || 'combined').split(',');
        const audioTime = cfg.hv5_audio_perturb ? 2 + audioModes.length : 0;
        return {
            ...hv5Estimate,
            perturbTime: Math.max(1, Math.round(hv5Estimate.perVideoSec * 0.55)),
            audioTime,
            reconstructTime: Math.max(12, Math.round(durationSec * 1.2)),
            overheadTime: 8,
        };
    }

    if (isHV6) {
        const durationSec = (info.duration_sec && isFinite(info.duration_sec))
            ? info.duration_sec
            : totalFrames / 30;
        return HV6.estimateHV6Time({
            totalFrames,
            durationSec,
            batchCount,
            config: cfg,
        });
    }

    // === Per-step costs (seconds per PGD step per keyframe batch) ===
    // Base: YOLO forward+backward (~0.08s) + CLIP forward+backward (~0.08s)
    const baseStepCost = 0.16;
    // Face: detection (~0.15s) + crop/resize + ArcFace forward+backward (~0.12s)
    const faceStepCost = 0.30;
    // Face ensemble: 3x forward passes (ArcFace+CosFace+AdaFace) + backward
    const faceEnsembleStepCost = 0.70;
    // Face freq + makeup adds ~0.1s per step
    const faceFreqMakeupCost = 0.10;
    // Additional attack costs per step
    const nsfwStepCost = 0.08;
    const ocrStepCost = 0.10;

    const streamCostPerFrame = 0.008;
    const interpolateCostPerFrame = 0.003;
    const lsbCostPerFrame = 0.002;

    // Fixed costs
    const durationSec = (info.duration_sec && isFinite(info.duration_sec)) ? info.duration_sec : totalFrames / 30;
    // Extraction: ~0.01s/frame for decode
    const extractionTime = Math.max(3, totalFrames * 0.01);
    const classificationTime = 15;
    const verificationTime = 12;
    // ffmpeg re-encode: ~1-2s per second of video
    const ffmpegReencodeTime = Math.max(20, durationSec * 1.5);
    // Temporal smoothing + interpolation post-processing
    const postProcessTime = Math.max(2, totalFrames * 0.002);

    let perturbTime = 0;
    let audioTime = 0;
    let reconstructTime = ffmpegReencodeTime + postProcessTime;
    let metadataTime = cfg.metadata_clean ? 1 : 0;
    let overheadTime = extractionTime + classificationTime + verificationTime;

    // Compute step cost based on active attacks
    function computeStepCost() {
        let cost = baseStepCost;
        if (cfg.nsfw_attack) cost += nsfwStepCost;
        if (cfg.ocr_attack) cost += ocrStepCost;
        if (cfg.face_attack) {
            if (cfg.face_ensemble) {
                cost += faceEnsembleStepCost;
            } else {
                cost += faceStepCost;
            }
            if (cfg.face_freq_attack || cfg.face_makeup_attack) {
                cost += faceFreqMakeupCost;
            }
        }
        if (cfg.compression_robust) cost *= 1.15;
        if (cfg.hash_attack) cost += 0.04;
        if (cfg.embedding_diversity) cost += 0.05;
        if (cfg.ensemble_enabled) cost *= 2.0;
        return cost;
    }

    if (isHV3) {
        // HV3: OCR-only adversarial perturbation (no YOLO/CLIP overhead)
        // Read HV3-specific quality from its own buttons (not HV1 quality)
        const hv3QualityBtn = document.querySelector('[data-field="hv3_quality"].active');
        const hv3Quality = hv3QualityBtn ? hv3QualityBtn.dataset.value : 'vps_cpu';
        const hv3Preset = QUALITY_PRESETS[hv3Quality] || QUALITY_PRESETS.vps_cpu;

        const ocrOnlyStepCost = ocrStepCost; // Only OCR forward+backward
        const isUAP = hv3Preset.uap || false;

        if (isUAP) {
            const sampleSize = cfg.uap_sample_size || 15;
            const epochs = cfg.uap_epochs || 5;
            perturbTime = sampleSize * epochs * ocrOnlyStepCost + totalFrames * streamCostPerFrame;
        } else {
            const kfInterval = hv3Preset.keyframe_interval;
            const steps = hv3Preset.pgd_steps;
            const keyframes = Math.ceil(totalFrames / kfInterval);
            const interpolated = totalFrames - keyframes;
            perturbTime = keyframes * steps * ocrOnlyStepCost + interpolated * interpolateCostPerFrame;
        }
        // HV3 skips verification — exclude verificationTime from overhead
        overheadTime = extractionTime + classificationTime;
    } else if (isHV2) {
        // LSB base: very fast (bitwise op, 64 frames/batch)
        perturbTime = totalFrames * lsbCostPerFrame;
        overheadTime = extractionTime + 5;

        // If OCR or Face attack is on, add adversarial two-pass
        if (cfg.ocr_attack || cfg.face_attack) {
            const faceOnly = cfg.face_attack && !cfg.ocr_attack;
            const ocrOnly = cfg.ocr_attack && !cfg.face_attack;
            const twoPassSteps = faceOnly ? 8 : (ocrOnly ? 8 : 5);
            const twoPassKfInterval = faceOnly ? 10 : 5;
            const twoPassKeyframes = Math.ceil(totalFrames / twoPassKfInterval);

            // Two-pass uses CombinedAttack: step cost depends on active attacks
            let twoPassStepCost = baseStepCost;
            if (cfg.face_attack) {
                if (cfg.face_ensemble) {
                    twoPassStepCost += faceEnsembleStepCost;
                } else {
                    twoPassStepCost += faceStepCost;
                }
                if (cfg.face_freq_attack || cfg.face_makeup_attack) {
                    twoPassStepCost += faceFreqMakeupCost;
                }
            }
            if (cfg.ocr_attack) twoPassStepCost += ocrStepCost;

            perturbTime += twoPassKeyframes * twoPassSteps * twoPassStepCost;
        }
    } else {
        // HV1
        const isUAP = cfg.uap_mode || preset.uap;
        const stepCost = computeStepCost();

        if (isUAP) {
            const sampleSize = cfg.uap_sample_size || 15;
            const epochs = cfg.uap_epochs || 5;
            // UAP: each epoch iterates all samples, ~10 gradient steps per sample
            perturbTime = sampleSize * epochs * stepCost + totalFrames * streamCostPerFrame;
        } else {
            const kfInterval = preset.keyframe_interval;
            const steps = preset.pgd_steps;
            const keyframes = Math.ceil(totalFrames / kfInterval);
            const interpolated = totalFrames - keyframes;
            perturbTime = keyframes * steps * stepCost + interpolated * interpolateCostPerFrame;
        }
    }

    // Audio
    if (cfg.audio_perturb) {
        const modes = (cfg.audio_mode || 'combined').split(',');
        audioTime = 3 + Math.max(0, modes.length - 1);
    }

    // Batch multiplier
    const variationCount = isHV2
        ? (cfg.hv2_variation_mode === 'manual'
            ? (cfg.hv2_variation_template_ids || []).length
            : cfg.hv2_variation_mode === 'automatic' ? Number(cfg.hv2_variation_count || 0) : 0)
        : 0;
    const variationTime = variationCount * durationSec * 2.2;
    const perVideoCost = perturbTime + audioTime + reconstructTime + metadataTime + overheadTime + variationTime;
    const totalSec = perVideoCost * batchCount;

    // Range: min = 0.8x (optimistic), max = 1.5x (pessimistic CPU/load)
    const minSec = Math.max(5, Math.round(totalSec * 0.8));
    const maxSec = Math.max(10, Math.round(totalSec * 1.5));

    return { minSec, maxSec, perturbTime, audioTime, reconstructTime, overheadTime, variationTime, variationCount, batchCount };
}

function formatTimeRange(minSec, maxSec) {
    function fmt(sec) {
        sec = Math.round(sec);
        if (sec < 60) return `${sec}s`;
        if (sec < 3600) {
            const m = Math.floor(sec / 60);
            const s = sec % 60;
            return s > 0 ? `${m}min ${s}s` : `${m}min`;
        }
        const h = Math.floor(sec / 3600);
        const m = Math.floor((sec % 3600) / 60);
        return m > 0 ? `${h}h ${m}min` : `${h}h`;
    }
    if (maxSec < 5) return '< 5s';
    if (minSec === maxSec) return `~${fmt(minSec)}`;
    return `~${fmt(minSec)} - ${fmt(maxSec)}`;
}

function updateTimeEstimate() {
    const est = APP_STATE.hideMode === 'media_tools'
        ? MediaTools.estimateSeconds({
            mediaKind: APP_STATE.uploadMediaKind || 'video',
            duration: APP_STATE.videoInfo?.duration || 1,
            visualNoiseEnabled: APP_STATE.config.visual_noise_enabled,
            metadataEnabled: APP_STATE.config.metadata_clean,
        })
        : estimateProcessingTime();

    const panelHV1 = document.getElementById('time-estimate-hv1');
    const panelHV2 = document.getElementById('time-estimate-hv2');
    const panelHV3 = document.getElementById('time-estimate-hv3');
    const panelHV5 = document.getElementById('time-estimate-hv5');
    const panelHV6 = document.getElementById('time-estimate-hv6');
    const panelHV7 = document.getElementById('time-estimate-hv7');
    const panelMediaTools = document.getElementById('time-estimate-media-tools');
    const valueHV1 = document.getElementById('time-estimate-value-hv1');
    const valueHV2 = document.getElementById('time-estimate-value-hv2');
    const valueHV3 = document.getElementById('time-estimate-value-hv3');
    const valueHV5 = document.getElementById('time-estimate-value-hv5');
    const valueHV6 = document.getElementById('time-estimate-value-hv6');
    const valueHV7 = document.getElementById('time-estimate-value-hv7');
    const valueMediaTools = document.getElementById('time-estimate-value-media-tools');
    const breakdownHV1 = document.getElementById('time-estimate-breakdown-hv1');
    const breakdownHV2 = document.getElementById('time-estimate-breakdown-hv2');
    const breakdownHV3 = document.getElementById('time-estimate-breakdown-hv3');
    const breakdownHV5 = document.getElementById('time-estimate-breakdown-hv5');
    const breakdownHV6 = document.getElementById('time-estimate-breakdown-hv6');
    const breakdownHV7 = document.getElementById('time-estimate-breakdown-hv7');
    const breakdownMediaTools = document.getElementById('time-estimate-breakdown-media-tools');

    if (!est) {
        if (panelHV1) panelHV1.classList.add('hidden');
        if (panelHV2) panelHV2.classList.add('hidden');
        if (panelHV3) panelHV3.classList.add('hidden');
        if (panelHV5) panelHV5.classList.add('hidden');
        if (panelHV6) panelHV6.classList.add('hidden');
        if (panelHV7) panelHV7.classList.add('hidden');
        if (panelMediaTools) panelMediaTools.classList.add('hidden');
        return;
    }

    const timeStr = formatTimeRange(est.minSec, est.maxSec);

    // Breakdown parts
    const parts = [];
    if (est.perturbTime > 1) parts.push(`Perturbacao: ~${formatTimeRange(Math.round(est.perturbTime * 0.7), Math.round(est.perturbTime * 1.8))}`);
    if (est.audioTime > 0) parts.push(`Audio: ~${Math.round(est.audioTime)}s`);
    if (est.reconstructTime > 1) parts.push(`Reconstrucao: ~${Math.round(est.reconstructTime)}s`);
    if (est.overheadTime > 1) parts.push(`Overhead: ~${Math.round(est.overheadTime)}s`);
    if (est.transformSec > 0) parts.push(`Transformações de áudio (${est.transformCount}): ~${Math.round(est.transformSec)}s`);
    if (est.muxSec > 0) parts.push(`Codificação/mux (empacotamento do arquivo): ~${Math.round(est.muxSec)}s`);
    if (est.metadataSec > 0) parts.push(`Metadados (reescrita das informações): ~${Math.round(est.metadataSec)}s`);
    if (est.variationTime > 0) parts.push(`Estimativa para ${est.variationCount} variação(ões) por vídeo: ~${Math.round(est.variationTime)}s`);
    if (est.batchCount > 1) parts.push(`x${est.batchCount} videos`);
    const breakdownHTML = parts.map(p => `<span>${p}</span>`).join('');

    const mode = APP_STATE.hideMode;

    if (panelHV1) {
        panelHV1.classList.toggle('hidden', mode !== 'hide_video_1');
        if (valueHV1) valueHV1.textContent = timeStr;
        if (breakdownHV1) breakdownHV1.innerHTML = breakdownHTML;
    }
    if (panelHV2) {
        panelHV2.classList.toggle('hidden', mode !== 'hide_video_2');
        if (valueHV2) valueHV2.textContent = timeStr;
        if (breakdownHV2) breakdownHV2.innerHTML = breakdownHTML;
    }
    if (panelHV3) {
        panelHV3.classList.toggle('hidden', mode !== 'hide_video_3');
        if (valueHV3) valueHV3.textContent = timeStr;
        if (breakdownHV3) breakdownHV3.innerHTML = breakdownHTML;
    }
    if (panelHV5) {
        panelHV5.classList.toggle('hidden', mode !== 'hide_video_5');
        if (valueHV5) valueHV5.textContent = timeStr;
        if (breakdownHV5) breakdownHV5.innerHTML = breakdownHTML;
    }
    if (panelHV6) {
        panelHV6.classList.toggle('hidden', mode !== 'hide_video_6');
        if (valueHV6) valueHV6.textContent = timeStr;
        if (breakdownHV6) breakdownHV6.innerHTML = breakdownHTML;
    }
    if (panelHV7) {
        panelHV7.classList.toggle('hidden', mode !== 'hide_video_7');
        if (valueHV7) valueHV7.textContent = timeStr;
        if (breakdownHV7) breakdownHV7.innerHTML = `<span>Proteção visual, edições e áudio 5.1</span><span>${est.variationCount || 0} variação(ões) por vídeo</span>`;
    }
    if (panelMediaTools) {
        panelMediaTools.classList.toggle('hidden', mode !== 'media_tools');
        if (valueMediaTools) valueMediaTools.textContent = timeStr;
        if (breakdownMediaTools) {
            const operations = [];
            if (APP_STATE.config.visual_noise_enabled) operations.push('ruído visual em streaming');
            if (APP_STATE.config.metadata_clean) operations.push('reescrita de metadados');
            breakdownMediaTools.innerHTML = `<span>${operations.join(' + ')}</span>`;
        }
    }
}

// Restaurar configuração anterior
function restoreConfig() {
    Object.assign(APP_STATE.config, JSON.parse(JSON.stringify(PREVIOUS_CONFIG)));
    // Atualizar UI para refletir config restaurada
    syncUIFromConfig();
    updateTimeEstimate();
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
    // Audio mode: support multi-select (comma-separated)
    const activeAudioModes = (cfg.audio_mode || 'combined').split(',').map(m => m.trim());
    document.querySelectorAll('[data-field="audio_mode"]').forEach(btn => {
        const val = btn.dataset.value;
        if (val === 'all') {
            // "Todos" is active if all individual modes are selected
            btn.classList.toggle('active',
                _AUDIO_INDIVIDUAL_MODES.every(m => activeAudioModes.includes(m))
            );
        } else {
            btn.classList.toggle('active', activeAudioModes.includes(val));
        }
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

    const nsfwToggle = document.getElementById('nsfw-attack-toggle');
    if (nsfwToggle) {
        nsfwToggle.checked = cfg.nsfw_attack;
        document.getElementById('nsfw-attack-config')?.classList.toggle('hidden', !cfg.nsfw_attack);
    }

    const nsfwSlider = document.getElementById('nsfw-weight-slider');
    const nsfwValue = document.getElementById('nsfw-weight-value');
    if (nsfwSlider && cfg.lambda_nsfw !== undefined) {
        nsfwSlider.value = Math.round(cfg.lambda_nsfw * 100);
        if (nsfwValue) nsfwValue.textContent = `${Math.round(cfg.lambda_nsfw * 100)}%`;
    }

    // OCR attack
    const ocrToggle = document.getElementById('ocr-attack-toggle');
    if (ocrToggle) {
        ocrToggle.checked = cfg.ocr_attack;
        document.getElementById('ocr-attack-config')?.classList.toggle('hidden', !cfg.ocr_attack);
    }

    const ocrSlider = document.getElementById('ocr-weight-slider');
    const ocrValue = document.getElementById('ocr-weight-value');
    if (ocrSlider && cfg.lambda_ocr !== undefined) {
        ocrSlider.value = Math.round(cfg.lambda_ocr * 100);
        if (ocrValue) ocrValue.textContent = `${Math.round(cfg.lambda_ocr * 100)}%`;
    }

    // Face attack
    const faceToggle = document.getElementById('face-attack-toggle');
    if (faceToggle) {
        faceToggle.checked = cfg.face_attack;
        document.getElementById('face-attack-config')?.classList.toggle('hidden', !cfg.face_attack);
    }

    const faceSlider = document.getElementById('face-weight-slider');
    const faceValue = document.getElementById('face-weight-value');
    if (faceSlider && cfg.lambda_face !== undefined) {
        faceSlider.value = Math.round(cfg.lambda_face * 100);
        if (faceValue) faceValue.textContent = `${Math.round(cfg.lambda_face * 100)}%`;
    }

    // Face mode dropdown + reference section visibility
    const faceModeSelect = document.getElementById('face-mode-select');
    if (faceModeSelect) {
        faceModeSelect.value = cfg.face_mode || 'disrupt';
        const faceModeLbl = document.getElementById('face-mode-value');
        if (faceModeLbl) faceModeLbl.textContent = cfg.face_mode === 'impersonate' ? 'Impersonação' : 'Disrupção';
    }
    const faceRefSection = document.getElementById('face-reference-section');
    if (faceRefSection) {
        faceRefSection.classList.toggle('hidden', cfg.face_mode !== 'impersonate');
    }
    // If reset to disrupt, clear reference state
    if (cfg.face_mode === 'disrupt') {
        const refPreview = document.getElementById('face-reference-preview');
        const refStatus = document.getElementById('face-reference-status');
        if (refPreview) refPreview.classList.add('hidden');
        if (refStatus) { refStatus.textContent = ''; refStatus.className = 'face-reference-status'; }
    }

    // Face advanced options (HV1)
    const faceEnsembleToggle = document.getElementById('face-ensemble-toggle');
    if (faceEnsembleToggle) faceEnsembleToggle.checked = cfg.face_ensemble || false;
    const faceFreqToggle = document.getElementById('face-freq-toggle');
    if (faceFreqToggle) faceFreqToggle.checked = cfg.face_freq_attack || false;
    const faceMakeupToggle = document.getElementById('face-makeup-toggle');
    if (faceMakeupToggle) faceMakeupToggle.checked = cfg.face_makeup_attack || false;

    // HV2 OCR/Face toggles (mirror same config)
    const hv2OcrToggle = document.getElementById('hv2-ocr-attack-toggle');
    if (hv2OcrToggle) {
        hv2OcrToggle.checked = cfg.ocr_attack;
        document.getElementById('hv2-ocr-attack-config')?.classList.toggle('hidden', !cfg.ocr_attack);
    }
    const hv2OcrSlider = document.getElementById('hv2-ocr-weight-slider');
    const hv2OcrValue = document.getElementById('hv2-ocr-weight-value');
    if (hv2OcrSlider && cfg.lambda_ocr !== undefined) {
        hv2OcrSlider.value = Math.round(cfg.lambda_ocr * 100);
        if (hv2OcrValue) hv2OcrValue.textContent = `${Math.round(cfg.lambda_ocr * 100)}%`;
    }

    const hv2FaceToggle = document.getElementById('hv2-face-attack-toggle');
    if (hv2FaceToggle) {
        hv2FaceToggle.checked = cfg.face_attack;
        document.getElementById('hv2-face-attack-config')?.classList.toggle('hidden', !cfg.face_attack);
    }
    const hv2FaceValidationToggle = document.getElementById('hv2-face-validation-toggle');
    if (hv2FaceValidationToggle) {
        hv2FaceValidationToggle.checked = !!cfg.face_validation;
    }
    const hv2FaceSlider = document.getElementById('hv2-face-weight-slider');
    const hv2FaceValue = document.getElementById('hv2-face-weight-value');
    if (hv2FaceSlider && cfg.lambda_face !== undefined) {
        hv2FaceSlider.value = Math.round(cfg.lambda_face * 100);
        if (hv2FaceValue) hv2FaceValue.textContent = `${Math.round(cfg.lambda_face * 100)}%`;
    }

    // HV2 Face mode dropdown + reference section visibility
    const hv2FaceModeSelect = document.getElementById('hv2-face-mode-select');
    if (hv2FaceModeSelect) {
        hv2FaceModeSelect.value = cfg.face_mode || 'disrupt';
        const hv2FaceModeLbl = document.getElementById('hv2-face-mode-value');
        if (hv2FaceModeLbl) hv2FaceModeLbl.textContent = cfg.face_mode === 'impersonate' ? 'Impersonação' : 'Disrupção';
    }
    const hv2FaceRefSection = document.getElementById('hv2-face-reference-section');
    if (hv2FaceRefSection) {
        hv2FaceRefSection.classList.toggle('hidden', cfg.face_mode !== 'impersonate');
    }
    if (cfg.face_mode === 'disrupt') {
        const hv2RefPreview = document.getElementById('hv2-face-reference-preview');
        const hv2RefStatus = document.getElementById('hv2-face-reference-status');
        if (hv2RefPreview) hv2RefPreview.classList.add('hidden');
        if (hv2RefStatus) { hv2RefStatus.textContent = ''; hv2RefStatus.className = 'face-reference-status'; }
    }

    // HV2 Face advanced options
    const hv2FaceEnsembleToggle = document.getElementById('hv2-face-ensemble-toggle');
    if (hv2FaceEnsembleToggle) hv2FaceEnsembleToggle.checked = cfg.face_ensemble || false;
    const hv2FaceFreqToggle = document.getElementById('hv2-face-freq-toggle');
    if (hv2FaceFreqToggle) hv2FaceFreqToggle.checked = cfg.face_freq_attack || false;
    const hv2FaceMakeupToggle = document.getElementById('hv2-face-makeup-toggle');
    if (hv2FaceMakeupToggle) hv2FaceMakeupToggle.checked = cfg.face_makeup_attack || false;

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

    // Metadata sync
    const metaToggle = document.getElementById('metadata-clean-toggle');
    if (metaToggle) {
        metaToggle.checked = cfg.metadata_clean;
        const metaConfig = document.getElementById('metadata-config');
        if (metaConfig) metaConfig.classList.toggle('hidden', !cfg.metadata_clean);
    }

    updateConfigVisibility();
}

// === Local laboratory presets ===
const LAB_PRESETS = {
    balanced: {
        adminName: 'PGD + UAP multimodelo',
        userName: 'Equilibrado',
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
        lambda_diversity: 0.4,
        nsfw_attack: false,
        ocr_attack: false,
        face_attack: false,
        ensemble_enabled: true,
        ensemble_models: ['yolov8n', 'ViT-B/32', 'resnet50'],
        audio_perturb: true,
        audio_intensity: 0.7,
        audio_mode: 'psycho,pitch,notch,room',
        metadata_clean: true,
        metadata_mode: 'simulate_mobile',
        adminSummary: [
            'PGD/UAP (perturbação iterativa e universal)',
            'YOLO + CLIP + pHash + ensemble (objetivos multimodelo)',
            'Embedding diversity (variação das representações internas)',
            'Psychoacoustic masking (mascaramento sonoro) + pitch + notch + room',
            'Metadata simulation (perfil móvel explicitamente sintético)',
        ],
        userSummary: [
            'Recodificação robusta ativada para comparação local',
            'Variação estatística e temporal moderada',
            'Execução multimodelo disponível no laboratório',
            'Áudio: mascaramento, pitch, notch e ambiente',
            'Perfil de celular explicitamente simulado',
        ],
    },
    audio_text: {
        adminName: 'CLIP/NSFW + áudio',
        userName: 'Áudio e texto',
        target_model: 'both',
        method: 'pgd',
        quality: 'vps_cpu',
        eps: 8 / 255,
        lambda_yolo: 0.3,
        lambda_clip: 0.7,
        uap_mode: true,
        compression_robust: true,
        hash_attack: true,
        lambda_hash: 0.4,
        embedding_diversity: true,
        lambda_diversity: 0.3,
        nsfw_attack: true,
        lambda_nsfw: 0.5,
        nsfw_feature_weight: 0.5,
        ocr_attack: false,
        face_attack: false,
        ensemble_enabled: false,
        audio_perturb: true,
        audio_intensity: 0.6,
        audio_mode: 'psycho,pitch,formant,notch',
        metadata_clean: true,
        metadata_mode: 'simulate_mobile',
        adminSummary: [
            'PGD/UAP com λCLIP 0,7 (ênfase no objetivo semântico)',
            'CLIP + NSFW (classificação semântica e conteúdo sensível)',
            'Embedding diversity (variação das representações internas)',
            'Psychoacoustic masking (mascaramento sonoro) + pitch + formant + notch',
            'Metadata simulation (perfil móvel explicitamente sintético)',
        ],
        userSummary: [
            'Prioridade para áudio e texto em teste local',
            'Mascaramento, pitch, formantes e notch',
            'Recodificação e variação estatística ativadas',
            'Perfil de celular explicitamente simulado',
        ],
    },
    reencode: {
        adminName: 'Robustez H.264',
        userName: 'Recodificação',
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
        nsfw_attack: true,
        lambda_nsfw: 0.3,
        nsfw_feature_weight: 0.5,
        ocr_attack: false,
        face_attack: false,
        ensemble_enabled: true,
        ensemble_models: ['yolov8n', 'ViT-B/32', 'resnet50'],
        audio_perturb: true,
        audio_intensity: 0.5,
        audio_mode: 'noise,psycho,pitch,room',
        metadata_clean: true,
        metadata_mode: 'simulate_mobile',
        adminSummary: [
            'PGD/UAP com ε 4/255 (limite de perturbação visual)',
            'Compression robustness H.264 (teste após nova codificação)',
            'Embedding diversity (variação das representações internas)',
            'Noise + psychoacoustic masking + pitch + room (cadeia de áudio)',
            'Metadata simulation (perfil móvel explicitamente sintético)',
        ],
        userSummary: [
            'Perfil destinado a medir nova codificação H.264',
            'Variação de similaridade e conteúdo ativada',
            'Áudio com ruído, mascaramento, pitch e ambiente',
            'Perfil de celular explicitamente simulado',
        ],
    },
    custom: {
        adminName: 'Configuração manual',
        userName: 'Personalizado',
        adminSummary: [
            'Configuração manual (controle individual dos parâmetros técnicos).',
        ],
        userSummary: [
            'Configure manualmente cada opção nas Opções Avançadas abaixo.',
            'Use se nenhum preset atende sua necessidade.',
        ],
    },
};

let currentLabPreset = 'balanced';

function applyLabPreset(presetId) {
    currentLabPreset = presetId;
    const preset = LAB_PRESETS[presetId];
    const isAdmin = window.CURRENT_USER?.role === 'admin';
    const displayName = isAdmin ? preset.adminName : preset.userName;
    const displaySummary = isAdmin ? preset.adminSummary : preset.userSummary;

    // Update laboratory preset cards
    document.querySelectorAll('.platform-card').forEach(card => {
        card.classList.toggle('active', card.dataset.labPreset === presetId);
    });

    // Update display name
    const nameEl = document.getElementById('platform-name-display');
    if (nameEl) nameEl.textContent = displayName;

    // Update summary
    const itemsEl = document.getElementById('platform-summary-items');
    if (itemsEl) {
        itemsEl.innerHTML = displaySummary
            .map(s => `<div class="platform-summary-item">${s}</div>`)
            .join('');
    }

    // Apply config (skip for custom)
    if (presetId !== 'custom') {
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
        if (preset.ensemble_models) cfg.ensemble_models = preset.ensemble_models;
        cfg.nsfw_attack = preset.nsfw_attack || false;
        if (preset.lambda_nsfw !== undefined) cfg.lambda_nsfw = preset.lambda_nsfw;
        if (preset.nsfw_feature_weight !== undefined) cfg.nsfw_feature_weight = preset.nsfw_feature_weight;
        cfg.ocr_attack = preset.ocr_attack || false;
        if (preset.lambda_ocr !== undefined) cfg.lambda_ocr = preset.lambda_ocr;
        if (preset.ocr_feature_weight !== undefined) cfg.ocr_feature_weight = preset.ocr_feature_weight;
        cfg.face_attack = preset.face_attack || false;
        if (preset.lambda_face !== undefined) cfg.lambda_face = preset.lambda_face;
        if (preset.face_feature_weight !== undefined) cfg.face_feature_weight = preset.face_feature_weight;
        cfg.audio_perturb = preset.audio_perturb || false;
        if (preset.audio_intensity !== undefined) cfg.audio_intensity = preset.audio_intensity;
        if (preset.audio_mode !== undefined) cfg.audio_mode = preset.audio_mode;
        cfg.metadata_clean = preset.metadata_clean !== undefined ? preset.metadata_clean : true;
        cfg.metadata_mode = preset.metadata_mode || 'strip';

        syncUIFromConfig();
        updateTimeEstimate();
    }

    // Auto-open advanced for custom
    const advEl = document.getElementById('advanced-config');
    if (presetId === 'custom' && advEl && advEl.classList.contains('hidden')) {
        toggleAdvanced();
    }
}

window.refreshLabPresetPresentation = () => applyLabPreset(currentLabPreset);

function initPlatformSelector() {
    document.querySelectorAll('.platform-card').forEach(card => {
        card.addEventListener('click', () => {
            applyLabPreset(card.dataset.labPreset);
        });
    });
    // Apply default preset on load
    applyLabPreset('balanced');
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

function toggleHV2Advanced() {
    const content = document.getElementById('hv2-advanced-config');
    const icon = document.getElementById('hv2-advanced-toggle-icon');
    if (content && icon) {
        content.classList.toggle('hidden');
        icon.textContent = content.classList.contains('hidden') ? '+' : '−';
    }
}

function toggleHV3Advanced() {
    const content = document.getElementById('hv3-advanced-config');
    const icon = document.getElementById('hv3-advanced-toggle-icon');
    if (content && icon) {
        content.classList.toggle('hidden');
        icon.textContent = content.classList.contains('hidden') ? '+' : '−';
    }
}

function initHV3Controls() {
    // OCR weight slider
    const ocrSlider = document.getElementById('hv3-ocr-weight-slider');
    const ocrValue = document.getElementById('hv3-ocr-weight-value');
    if (ocrSlider && ocrValue) {
        ocrSlider.addEventListener('input', () => {
            const val = parseInt(ocrSlider.value);
            ocrValue.textContent = `${val}%`;
            APP_STATE.config.lambda_ocr = val / 100;
            updateTimeEstimate();
        });
    }

    // OCR feature weight slider
    const featSlider = document.getElementById('hv3-ocr-feature-slider');
    const featValue = document.getElementById('hv3-ocr-feature-value');
    if (featSlider && featValue) {
        featSlider.addEventListener('input', () => {
            const val = parseInt(featSlider.value);
            featValue.textContent = `${val}%`;
            APP_STATE.config.ocr_feature_weight = val / 100;
        });
    }

    // HV3 eps slider
    const epsSlider = document.getElementById('hv3-eps-slider');
    const epsValue = document.getElementById('hv3-eps-value');
    if (epsSlider && epsValue) {
        epsSlider.addEventListener('input', () => {
            const val = parseInt(epsSlider.value);
            epsValue.textContent = `${val}/255`;
            APP_STATE.config.eps = val / 255;
        });
    }

    // HV3 quality buttons
    document.querySelectorAll('[data-field="hv3_quality"]').forEach(btn => {
        btn.addEventListener('click', () => {
            btn.parentElement.querySelectorAll('.btn-toggle').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            updateTimeEstimate();
        });
    });

    // HV3 method buttons
    document.querySelectorAll('[data-field="hv3_method"]').forEach(btn => {
        btn.addEventListener('click', () => {
            btn.parentElement.querySelectorAll('.btn-toggle').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
        });
    });
}

function initHV4Controls() {
    const epsilonSlider = document.getElementById('hv4-epsilon-slider');
    const epsilonValue = document.getElementById('hv4-epsilon-value');
    if (epsilonSlider) {
        const updateEpsilon = () => {
            const value = parseInt(epsilonSlider.value, 10) / 1000;
            if (epsilonValue) epsilonValue.textContent = value.toFixed(3);
            APP_STATE.config.hv4_epsilon = value;
        };
        epsilonSlider.addEventListener('input', updateEpsilon);
        updateEpsilon();
    }

    const stepsSlider = document.getElementById('hv4-steps-slider');
    const stepsValue = document.getElementById('hv4-steps-value');
    if (stepsSlider) {
        const updateSteps = () => {
            const value = parseInt(stepsSlider.value, 10);
            if (stepsValue) stepsValue.textContent = String(value);
            APP_STATE.config.hv4_steps = value;
        };
        stepsSlider.addEventListener('input', updateSteps);
        updateSteps();
    }
}

function initVisualNoiseControls() {
    const toggle = document.getElementById('visual-noise-toggle');
    const config = document.getElementById('visual-noise-config');
    if (!toggle) return;

    const sync = () => {
        config?.classList.toggle('hidden', !toggle.checked);
        const intensity = document.getElementById('visual-noise-intensity')?.value || '50';
        const intensityValue = document.getElementById('visual-noise-intensity-value');
        if (intensityValue) intensityValue.textContent = `${intensity}%`;
        const fields = VisualNoise.buildVisualNoiseFields({
            enabled: toggle.checked,
            type: document.querySelector('input[name="visual-noise-type"]:checked')?.value,
            intensity,
        });
        Object.assign(APP_STATE.config, fields);
        updateTimeEstimate();
    };
    toggle.addEventListener('change', sync);
    document.getElementById('visual-noise-intensity')?.addEventListener('input', sync);
    document.querySelectorAll('input[name="visual-noise-type"]').forEach(input => {
        input.addEventListener('change', sync);
    });
    sync();
}

// HV5 deliberately owns an isolated visual/audio control surface.  It uses
// HV5-prefixed state and request fields so changing another module never
// changes these selections (and vice versa).
function initHV5LayerControls() {
    const visualToggle = document.getElementById('hv5-visual-noise-toggle');
    const visualConfig = document.getElementById('hv5-visual-noise-config');
    const visualSlider = document.getElementById('hv5-visual-noise-intensity');
    const visualValue = document.getElementById('hv5-visual-noise-intensity-value');
    const audioToggle = document.getElementById('hv5-audio-toggle');
    const audioConfig = document.getElementById('hv5-audio-config');
    const audioSlider = document.getElementById('hv5-audio-intensity');
    const audioValue = document.getElementById('hv5-audio-intensity-value');

    visualToggle?.addEventListener('change', () => {
        APP_STATE.config.hv5_visual_noise_enabled = visualToggle.checked;
        visualConfig?.classList.toggle('hidden', !visualToggle.checked);
        updateTimeEstimate();
    });
    visualSlider?.addEventListener('input', () => {
        if (visualValue) visualValue.textContent = `${visualSlider.value}%`;
        APP_STATE.config.hv5_visual_noise_intensity = Number(visualSlider.value) / 100;
        updateTimeEstimate();
    });
    document.querySelectorAll('input[name="hv5-visual-noise-type"]').forEach(radio => {
        radio.addEventListener('change', () => {
            if (radio.checked) APP_STATE.config.hv5_visual_noise_type = radio.value;
            updateTimeEstimate();
        });
    });

    audioToggle?.addEventListener('change', () => {
        APP_STATE.config.hv5_audio_perturb = audioToggle.checked;
        audioConfig?.classList.toggle('hidden', !audioToggle.checked);
        updateTimeEstimate();
    });
    audioSlider?.addEventListener('input', () => {
        if (audioValue) audioValue.textContent = `${audioSlider.value}%`;
        APP_STATE.config.hv5_audio_intensity = Number(audioSlider.value) / 100;
        updateTimeEstimate();
    });
}

function initHV6Controls() {
    const syncEstimateConfig = () => {
        const activeStrategy = document.querySelector('[data-hv6-strategy].active');
        Object.assign(APP_STATE.config, HV6.buildHV6Fields({
            strategy: activeStrategy?.dataset.hv6Strategy || 'hybrid',
            strength: document.getElementById('hv6-strength')?.value,
            facePolicy: document.getElementById('hv6-face-policy')?.value,
            faceEnabled: document.getElementById('hv6-face-toggle')?.checked ?? true,
            ocrEnabled: document.getElementById('hv6-ocr-toggle')?.checked ?? true,
            contentEnabled: document.getElementById('hv6-content-toggle')?.checked ?? true,
            hashEnabled: document.getElementById('hv6-hash-toggle')?.checked ?? true,
            visualEnabled: document.getElementById('hv6-visual-toggle')?.checked,
            visualType: document.getElementById('hv6-visual-type')?.value,
            visualIntensity: document.getElementById('hv6-visual-intensity')?.value,
            audioEnabled: document.getElementById('hv6-audio-toggle')?.checked,
            audioProfile: document.getElementById('hv6-audio-mode')?.value,
            audioIntensity: document.getElementById('hv6-audio-intensity')?.value,
            metadataEnabled: document.getElementById('hv6-metadata-toggle')?.checked,
            metadataMode: document.getElementById('hv6-metadata-mode')?.value,
        }));
        updateTimeEstimate();
    };

    document.querySelectorAll('[data-hv6-strategy]').forEach(button => {
        button.addEventListener('click', () => {
            document.querySelectorAll('[data-hv6-strategy]').forEach(item => {
                const selected = item === button;
                item.classList.toggle('active', selected);
                item.setAttribute('aria-pressed', String(selected));
            });
            APP_STATE.config.hv6_strategy = button.dataset.hv6Strategy;
            syncEstimateConfig();
        });
    });
    [
        'hv6-strength', 'hv6-visual-toggle', 'hv6-visual-type', 'hv6-visual-intensity',
        'hv6-audio-toggle', 'hv6-audio-mode', 'hv6-audio-intensity',
        'hv6-metadata-toggle', 'hv6-metadata-mode', 'hv6-face-toggle',
        'hv6-ocr-toggle', 'hv6-content-toggle', 'hv6-hash-toggle', 'hv6-face-policy',
    ].forEach(id => {
        const control = document.getElementById(id);
        control?.addEventListener(control.type === 'range' ? 'input' : 'change', syncEstimateConfig);
    });
    syncEstimateConfig();
}

function initHV7Controls() {
    const input = document.getElementById('hv7-audio-input');
    const dropzone = document.getElementById('hv7-audio-dropzone');
    hv7UploadController = HV7.createUploadController({
        uploadFile: file => uploadFileResumable(file),
        onChange: state => { hv7State = state; renderHV7AudioState(); },
    });
    const selectFile = async file => {
        if (!file) return;
        try {
            await hv7UploadController.selectFile(file);
        } catch (error) {
            renderHV7AudioState(error.message || 'Não foi possível enviar o MP3.');
        } finally {
            if (input) input.value = '';
        }
    };
    input?.addEventListener('change', () => selectFile(input.files?.[0]));
    ['dragenter', 'dragover', 'dragleave', 'drop'].forEach(type => {
        dropzone?.addEventListener(type, event => {
            event.preventDefault();
            event.stopPropagation();
            dropzone.classList.toggle('dragover', type === 'dragenter' || type === 'dragover');
            if (type !== 'drop') return undefined;
            const files = event.dataTransfer?.files;
            if (files?.length !== 1) {
                renderHV7AudioState('Selecione apenas um MP3 para todo o lote.');
                return undefined;
            }
            return selectFile(files[0]);
        });
    });
    document.getElementById('hv7-audio-replace')?.addEventListener('click', () => input?.click());
    document.getElementById('hv7-audio-remove')?.addEventListener('click', () => {
        hv7UploadController.remove();
        if (input) input.value = '';
    });
    const gain = document.getElementById('hv7-lfe-gain-db');
    gain?.addEventListener('input', () => {
        hv7UploadController.setGain(gain.value);
    });
    renderHV7AudioState();
}

function renderHV7AudioState(errorMessage = '') {
    const upload = hv7State.upload;
    const ready = HV7.validate(hv7State) === null;
    const isAdmin = window.CURRENT_USER?.role === 'admin';
    const gain = document.getElementById('hv7-lfe-gain-db');
    const gainValue = document.getElementById('hv7-lfe-gain-value');
    document.getElementById('hv7-gain-control')?.classList.remove('hidden');
    if (gain) gain.value = String(hv7State.gainDb);
    if (gainValue) gainValue.textContent = String(hv7State.gainDb) + ' dB';
    document.getElementById('hv7-audio-status')?.classList.toggle('hidden', !upload);
    const state = document.getElementById('hv7-audio-state');
    const filename = document.getElementById('hv7-audio-filename');
    const error = document.getElementById('hv7-audio-error');
    if (state) state.textContent = ready
        ? 'MP3 pronto para o lote'
        : upload?.status === 'uploading' ? 'Enviando MP3…' : 'Upload não concluído';
    if (filename) filename.textContent = upload?.filename || '';
    if (error) {
        error.textContent = errorMessage;
        error.classList.toggle('hidden', !errorMessage);
    }
    const processButton = document.getElementById('btn-process-hv2');
    if (processButton && APP_STATE.hideMode === 'hide_video_7') {
        processButton.disabled = hv7Processing || !ready;
    }
    Object.assign(APP_STATE.config, HV7.buildHV7Fields(hv7State, {}, isAdmin));
    updateHV7ReviewSummary();
    updateTimeEstimate();
}

function updateHV7ReviewSummary() {
    const summary = document.getElementById('hv7-review-summary');
    if (!summary) return;
    summary.classList.toggle('hidden', APP_STATE.hideMode !== 'hide_video_7');
    const count = hv2VariationState.mode === 'manual'
        ? hv2VariationState.templateIds.length
        : hv2VariationState.mode === 'automatic' ? hv2VariationState.automaticCount : 0;
    const videos = typeof BATCH_STATE !== 'undefined' && BATCH_STATE.isBatch
        ? BATCH_STATE.files.filter(file => file.status === 'uploaded').length : 1;
    summary.textContent = `${videos} vídeo(s), ${count} variação(ões) por vídeo. MP3: ${hv7State.upload?.filename || 'selecione um arquivo'}. Proteção HV2 e editor selecionados; AAC 5.1, MP3 no LFE (${hv7State.gainDb} dB).`;
}

function syncSharedHV2Presentation(mode) {
    const isHV7 = mode === 'hide_video_7';
    const adminHeading = document.getElementById('shared-hv2-heading');
    const userHeading = document.getElementById('shared-hv2-heading-user');
    if (adminHeading) adminHeading.textContent = isHV7
        ? '4. Proteção visual e edições — configuração HV2'
        : '3. Configuração — Hide Video 2 (LSB Steganography)';
    if (userHeading) userHeading.textContent = isHV7
        ? '4. Proteção visual e edições'
        : '3. Configuração — Hide Video 2';
    const processButton = document.getElementById('btn-process-hv2');
    if (processButton) {
        processButton.textContent = _getProcessButtonLabel(mode);
        processButton.disabled = isHV7 && HV7.validate(hv7State) !== null;
    }
}

function mountVisualNoisePanel(mode) {
    const panel = document.getElementById('visual-noise-section');
    if (!panel) return;
    if (mode === 'hide_video_5' || mode === 'hide_video_6') {
        panel.classList.add('hidden');
        return;
    }
    if (mode === 'media_tools') {
        const slot = document.querySelector('[data-visual-noise-mode="media-tools"]');
        if (slot && panel.parentElement !== slot) slot.appendChild(panel);
        panel.classList.remove('hidden');
        return;
    }
    const sharedHV2Slot = mode === 'hide_video_7' ? 'hv2' : null;
    if (sharedHV2Slot) {
        const slot = document.querySelector(`[data-visual-noise-mode="${sharedHV2Slot}"]`);
        if (slot && panel.parentElement !== slot) slot.appendChild(panel);
        panel.classList.remove('hidden');
        return;
    }
    const match = /^hide_(video|image)_([1-6])$/.exec(mode || '');
    if (!match) {
        panel.classList.add('hidden');
        return;
    }
    const prefix = match[1] === 'video' ? 'hv' : 'himg';
    const slot = document.querySelector(`[data-visual-noise-mode="${prefix}${match[2]}"]`);
    if (slot && panel.parentElement !== slot) slot.appendChild(panel);
    panel.classList.remove('hidden');
}

function mountMetadataPanel(mode) {
    const panel = document.getElementById('metadata-section');
    if (!panel) return;
    const target = mode === 'media_tools'
        ? document.querySelector('[data-metadata-mode="media-tools"]')
        : document.getElementById('metadata-section-home');
    if (!target || panel.parentElement === target) return;
    if (mode === 'media_tools') target.appendChild(panel);
    else target.insertAdjacentElement('afterend', panel);
}

function showHV2VariationError(message = '') {
    const error = document.getElementById('hv2-variation-error');
    if (!error) return;
    error.textContent = message;
    error.classList.toggle('hidden', !message);
}

function readHV2VariationStateFromDOM() {
    const activeMode = document.querySelector('[data-hv2-variation-mode].active')
        ?.dataset.hv2VariationMode;
    const mode = activeMode || hv2VariationState.mode;
    const templateIds = mode === 'manual'
        ? Array.from(document.querySelectorAll('[data-hv2-variation-template]:checked'))
            .map(input => input.value)
        : [];
    const automaticCount = mode === 'automatic'
        ? Number.parseInt(document.getElementById('hv2-variation-count')?.value || '1', 10)
        : 1;
    return Object.freeze({ mode, templateIds, automaticCount });
}

function renderHV2VariationControls() {
    const mode = hv2VariationState.mode;
    document.querySelectorAll('[data-hv2-variation-mode]').forEach(button => {
        const active = button.dataset.hv2VariationMode === mode;
        button.classList.toggle('active', active);
        button.setAttribute('aria-pressed', String(active));
    });

    const panel = document.getElementById('hv2-variation-manual');
    const automaticPanel = document.getElementById('hv2-variation-automatic');
    if (panel) panel.classList.toggle('hidden', mode !== 'manual');
    if (automaticPanel) automaticPanel.classList.toggle('hidden', mode !== 'automatic');

    document.querySelectorAll('[data-hv2-variation-template]').forEach(input => {
        input.checked = hv2VariationState.templateIds.includes(input.value);
    });
    const selectedCount = document.getElementById('hv2-variation-selected-count');
    if (selectedCount) selectedCount.textContent = `${hv2VariationState.templateIds.length} de 5 selecionadas`;
    const automaticCount = document.getElementById('hv2-variation-count');
    if (automaticCount) automaticCount.value = String(hv2VariationState.automaticCount);

    if (!HV2Variations.validate(hv2VariationState)) {
        Object.assign(APP_STATE.config, HV2Variations.buildFields(hv2VariationState));
    } else {
        APP_STATE.config.hv2_variation_mode = mode;
        APP_STATE.config.hv2_variation_template_ids = [...hv2VariationState.templateIds];
        APP_STATE.config.hv2_variation_count = mode === 'automatic' ? hv2VariationState.automaticCount : 0;
    }
    updateHV7ReviewSummary();
    updateTimeEstimate();
}

function initHV2VariationControls() {
    document.querySelectorAll('[data-hv2-variation-mode]').forEach(button => {
        button.addEventListener('click', () => {
            hv2VariationState = HV2Variations.selectMode(hv2VariationState, button.dataset.hv2VariationMode);
            showHV2VariationError();
            renderHV2VariationControls();
        });
    });
    document.querySelectorAll('[data-hv2-variation-template]').forEach(input => {
        input.addEventListener('change', () => {
            try {
                hv2VariationState = HV2Variations.toggleTemplate(hv2VariationState, input.value);
                showHV2VariationError();
            } catch (error) {
                showHV2VariationError(error.message);
            }
            renderHV2VariationControls();
        });
    });
    const count = document.getElementById('hv2-variation-count');
    count?.addEventListener('change', () => {
        try {
            hv2VariationState = HV2Variations.setAutomaticCount(hv2VariationState, count.value);
            showHV2VariationError();
        } catch (error) {
            showHV2VariationError(error.message);
        }
        renderHV2VariationControls();
    });
    renderHV2VariationControls();
}

// === Initialize ===
document.addEventListener('DOMContentLoaded', () => {
    initModeSelector();
    ExecutionRouting.initExecutionRouting(APP_STATE.hideMode);
    initPlatformSelector();
    initToggleButtons();
    HV2Robustness.init(APP_STATE, updateConfigVisibility);
    initHV2VariationControls();
    initSliders();
    initEnsembleControls();
    initRobustnessControls();
    initAudioControls();
    initMetadataControls();
    initHV3Controls();
    initHV4Controls();
    initHV5LayerControls();
    initHV6Controls();
    initHV7Controls();
    initVisualNoiseControls();
    mountVisualNoisePanel(APP_STATE.hideMode);
    initProcessButtons();
    initExportButtons();
    setTimeout(resumePendingBatch, 0);
});

// === Mode Selector ===
function initModeSelector() {
    document.querySelectorAll('.mode-card').forEach(card => {
        card.addEventListener('click', () => {
            if (PublicModeAvailability.isUnavailable(card)) {
                alert(card.getAttribute('title') || 'Envie uma mídia compatível para usar este módulo.');
                return;
            }
            document.querySelectorAll('.mode-card').forEach(c => c.classList.remove('active'));
            card.classList.add('active');

            APP_STATE.hideMode = card.dataset.mode;
            ExecutionRouting.refreshRecommendation(APP_STATE.hideMode).catch(() => {});

            // Show/hide config sections based on mode
            const mode = APP_STATE.hideMode;
            mountVisualNoisePanel(mode);
            mountMetadataPanel(mode);
            document.getElementById('config-hv1')?.classList.toggle('hidden', mode !== 'hide_video_1');
            document.getElementById('config-hv2')?.classList.toggle(
                'hidden', !['hide_video_2', 'hide_video_7'].includes(mode),
            );
            document.getElementById('config-hv3')?.classList.toggle('hidden', mode !== 'hide_video_3');
            document.getElementById('config-hv4')?.classList.toggle('hidden', mode !== 'hide_video_4');
            document.getElementById('config-hv5')?.classList.toggle('hidden', mode !== 'hide_video_5');
            document.getElementById('config-hv6')?.classList.toggle('hidden', mode !== 'hide_video_6');
            document.getElementById('config-hv7')?.classList.toggle('hidden', mode !== 'hide_video_7');
            document.getElementById('config-himg1')?.classList.toggle('hidden', mode !== 'hide_image_1');
            document.getElementById('config-himg2')?.classList.toggle('hidden', mode !== 'hide_image_2');
            document.getElementById('config-media-tools')?.classList.toggle('hidden', mode !== 'media_tools');
            syncSharedHV2Presentation(mode);

            // Common users keep the same optional audio layer in HV2 and HV7.
            // Image modes do not expose audio or metadata in the simplified UI.
            if (APP_STATE.videoId) {
                if (PublicModeAvailability.showsSharedAudio(mode, window.CURRENT_USER)) showSection('audio-section');
                else hideSection('audio-section');
                if (PublicModeAvailability.showsMetadata(
                    mode,
                    window.CURRENT_USER,
                    MetadataControls.isMetadataAvailableForMode(mode),
                )) {
                    showSection('metadata-section');
                    syncMetadataPresentation();
                } else hideSection('metadata-section');
            }

            // HV3: auto-enable audio + OCR
            if (mode === 'hide_video_3') {
                APP_STATE.config.audio_perturb = true;
                APP_STATE.config.ocr_attack = true;
                const audioToggle = document.getElementById('audio-perturb-toggle');
                if (audioToggle) {
                    audioToggle.checked = true;
                    document.getElementById('audio-perturb-config')?.classList.remove('hidden');
                }
            }

            // Keep the guide showing only the box for the newly-selected module
            // (non-admins). Admins are unaffected.
            if (typeof applyGuideRestrictions === 'function') {
                applyGuideRestrictions(new Set(window.ALLOWED_MODULES || []));
            }

            HV2Robustness.sync(APP_STATE);
            updateTimeEstimate();
        });
    });
}

// Restrict the visible HIDE VIDEO mode cards to the modules the current user
// is allowed to use. Admins receive all four (the backend reports the full set
// in `allowed_modules` for admins). Disallowed cards are removed from the DOM
// so a non-admin never even sees them. If the currently-active card becomes
// disallowed, the first allowed card is selected instead.
function applyModuleAccess(allowedModules) {
    // Remember the granted set so it can be re-applied after async UI changes
    // (e.g. once the mode-section becomes visible on upload complete).
    if (allowedModules) {
        window.ALLOWED_MODULES = Array.from(allowedModules);
    }
    const allowed = new Set(window.ALLOWED_MODULES || []);

    // Remove any mode card the user is not allowed to use.
    Array.from(document.querySelectorAll('.mode-card')).forEach(card => {
        if (!allowed.has(card.dataset.mode)) {
            card.remove();
        }
    });

    const visible = Array.from(document.querySelectorAll('.mode-card'));

    // No modules granted: replace the selector with a note and clear the mode.
    if (visible.length === 0) {
        const selector = document.querySelector('#mode-section .mode-selector');
        if (selector && !selector.dataset.noModules) {
            selector.dataset.noModules = '1';
            selector.innerHTML =
                '<p style="color:var(--muted,#9ca3af);">Nenhum módulo liberado para sua conta. '
                + 'Fale com o administrador.</p>';
        }
        APP_STATE.hideMode = null;
        return;
    }

    // Ensure the active card and APP_STATE.hideMode point at an allowed module.
    // If the current mode is not allowed (e.g. the default hide_video_1 was
    // removed), activate the first allowed card and sync config visibility.
    const activeAllowed = document.querySelector('.mode-card.active')
        && allowed.has(APP_STATE.hideMode);
    if (!activeAllowed) {
        document.querySelectorAll('.mode-card').forEach(c => c.classList.remove('active'));
        visible[0].click();  // click handler sets APP_STATE.hideMode + config panels
    }

    // Trim the "Como Funciona" guide and export options for regular users.
    applyGuideRestrictions(allowed);
}
window.applyModuleAccess = applyModuleAccess;

// Restrict export options and the "Como Funciona" guide for non-admin users:
// - remove the JSON export button (can leak raw classification data),
// - drop the "Resultados de testes reais" block (internal, not for users),
// - keep only the guide box for the module the user is actually using.
// Admins keep everything. Runs on every applyModuleAccess() call so it stays
// correct if the active mode changes.
function applyGuideRestrictions(allowed) {
    const isAdmin = !!(window.CURRENT_USER && window.CURRENT_USER.role === 'admin');
    if (isAdmin) return;

    // Remove the JSON export button entirely (defense: also hidden if present).
    const jsonBtn = document.getElementById('btn-export-json');
    if (jsonBtn) jsonBtn.remove();

    // Remove the internal test-results block.
    const testResults = document.querySelector('.guide-test-results');
    if (testResults) testResults.remove();

    // Keep only the guide box for the currently-active module.
    const active = APP_STATE.hideMode;
    document.querySelectorAll('.guide-mode-box').forEach(box => {
        const mode = box.dataset.mode;
        // Show the active module's box; hide others. If no active mode yet,
        // fall back to any allowed module so at least one stays visible.
        const keep = active ? mode === active : allowed.has(mode);
        box.classList.toggle('hidden', !keep);
    });
}

// === Toggle Buttons ===
function initToggleButtons() {
    document.querySelectorAll('.btn-toggle').forEach(btn => {
        btn.addEventListener('click', () => {
            const field = btn.dataset.field;
            const value = btn.dataset.value;
            const imageProfile = btn.dataset.imageProfile;

            if (imageProfile) {
                btn.parentElement.querySelectorAll('.btn-toggle').forEach(b => b.classList.remove('active'));
                btn.classList.add('active');
                APP_STATE.config.image_profile = ImageModes.normalizeProfile(imageProfile);
                updateTimeEstimate();
                return;
            }

            // Audio mode: multi-select behavior
            if (field === 'audio_mode') {
                _handleAudioModeClick(btn, value);
                updateConfigVisibility();
                return;
            }
            if (field === 'hv5_audio_mode') {
                _handleHV5AudioModeClick(btn, value);
                updateTimeEstimate();
                return;
            }

            // All other fields: single-select (deactivate siblings)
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

// Individual modes that can be multi-selected
const _AUDIO_INDIVIDUAL_MODES = [
    'noise', 'jitter', 'psycho', 'pitch', 'formant', 'notch', 'room',
    'phase', 'quantize', 'dither',
];

function _handleAudioModeClick(btn, value) {
    const container = btn.parentElement;
    const allBtns = container.querySelectorAll('.btn-toggle[data-field="audio_mode"]');

    if (value === 'combined') {
        // "Combinado" is exclusive: deactivate all, activate only this
        allBtns.forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        APP_STATE.config.audio_mode = 'combined';
        return;
    }

    if (value === 'all') {
        // Check if all individual modes are already active
        const allActive = _AUDIO_INDIVIDUAL_MODES.every(m =>
            container.querySelector(`[data-value="${m}"]`)?.classList.contains('active')
        );
        if (allActive) {
            // Toggle off: back to "Combinado"
            allBtns.forEach(b => b.classList.remove('active'));
            container.querySelector('[data-value="combined"]')?.classList.add('active');
            APP_STATE.config.audio_mode = 'combined';
        } else {
            // Activate all individual modes
            allBtns.forEach(b => b.classList.remove('active'));
            _AUDIO_INDIVIDUAL_MODES.forEach(m => {
                container.querySelector(`[data-value="${m}"]`)?.classList.add('active');
            });
            btn.classList.add('active');  // "Todos" button also active
            APP_STATE.config.audio_mode = _AUDIO_INDIVIDUAL_MODES.join(',');
        }
        return;
    }

    // Individual mode: toggle on/off
    // First, deactivate "Combinado" and "Todos" if active
    container.querySelector('[data-value="combined"]')?.classList.remove('active');
    container.querySelector('[data-value="all"]')?.classList.remove('active');

    btn.classList.toggle('active');

    // Collect all active individual modes
    const activeModes = [];
    _AUDIO_INDIVIDUAL_MODES.forEach(m => {
        const b = container.querySelector(`[data-value="${m}"]`);
        if (b && b.classList.contains('active')) activeModes.push(m);
    });

    if (activeModes.length === 0) {
        // Nothing selected: fallback to "Combinado"
        container.querySelector('[data-value="combined"]')?.classList.add('active');
        APP_STATE.config.audio_mode = 'combined';
    } else if (activeModes.length === _AUDIO_INDIVIDUAL_MODES.length) {
        // All selected: also highlight "Todos"
        container.querySelector('[data-value="all"]')?.classList.add('active');
        APP_STATE.config.audio_mode = activeModes.join(',');
    } else {
        APP_STATE.config.audio_mode = activeModes.join(',');
    }
}

function _handleHV5AudioModeClick(btn, value) {
    const container = btn.parentElement;
    const buttons = container.querySelectorAll('.btn-toggle[data-field="hv5_audio_mode"]');
    const individuals = _AUDIO_INDIVIDUAL_MODES;

    if (value === 'combined') {
        buttons.forEach(item => item.classList.remove('active'));
        btn.classList.add('active');
        APP_STATE.config.hv5_audio_mode = 'combined';
        return;
    }
    if (value === 'all') {
        buttons.forEach(item => item.classList.remove('active'));
        individuals.forEach(mode => {
            container.querySelector(`[data-value="${mode}"]`)?.classList.add('active');
        });
        btn.classList.add('active');
        APP_STATE.config.hv5_audio_mode = individuals.join(',');
        return;
    }

    container.querySelector('[data-value="combined"]')?.classList.remove('active');
    container.querySelector('[data-value="all"]')?.classList.remove('active');
    btn.classList.toggle('active');
    const active = individuals.filter(mode =>
        container.querySelector(`[data-value="${mode}"]`)?.classList.contains('active'));
    if (!active.length) {
        container.querySelector('[data-value="combined"]')?.classList.add('active');
        APP_STATE.config.hv5_audio_mode = 'combined';
    } else {
        APP_STATE.config.hv5_audio_mode = active.join(',');
        if (active.length === individuals.length) {
            container.querySelector('[data-value="all"]')?.classList.add('active');
        }
    }
}

function updateConfigVisibility() {
    HV2Robustness.sync(APP_STATE);
    const target = APP_STATE.config.target_model;
    const yoloConfig = document.getElementById('yolo-config');
    const clipConfig = document.getElementById('clip-config');
    const weightConfig = document.getElementById('weight-config');

    if (yoloConfig) yoloConfig.classList.toggle('hidden', target === 'clip');
    if (clipConfig) clipConfig.classList.toggle('hidden', target === 'yolo');
    if (weightConfig) weightConfig.classList.toggle('hidden', target !== 'both');

    updateTimeEstimate();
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
        updateTimeEstimate();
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
            updateTimeEstimate();
        });
    }

    // Hash attack toggle + slider
    const hashToggle = document.getElementById('hash-attack-toggle');
    const hashConfig = document.getElementById('hash-attack-config');
    if (hashToggle && hashConfig) {
        hashToggle.addEventListener('change', () => {
            APP_STATE.config.hash_attack = hashToggle.checked;
            hashConfig.classList.toggle('hidden', !hashToggle.checked);
            updateTimeEstimate();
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
            updateTimeEstimate();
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

    // NSFW attack toggle + slider
    const nsfwToggle = document.getElementById('nsfw-attack-toggle');
    const nsfwConfig = document.getElementById('nsfw-attack-config');
    if (nsfwToggle && nsfwConfig) {
        nsfwToggle.addEventListener('change', () => {
            APP_STATE.config.nsfw_attack = nsfwToggle.checked;
            nsfwConfig.classList.toggle('hidden', !nsfwToggle.checked);
            updateTimeEstimate();
        });
    }

    const nsfwSlider = document.getElementById('nsfw-weight-slider');
    const nsfwValue = document.getElementById('nsfw-weight-value');
    if (nsfwSlider) {
        nsfwSlider.addEventListener('input', () => {
            const val = parseInt(nsfwSlider.value);
            nsfwValue.textContent = `${val}%`;
            APP_STATE.config.lambda_nsfw = val / 100;
        });
    }

    // OCR attack toggle + slider
    const ocrToggle = document.getElementById('ocr-attack-toggle');
    const ocrConfig = document.getElementById('ocr-attack-config');
    if (ocrToggle && ocrConfig) {
        ocrToggle.addEventListener('change', () => {
            APP_STATE.config.ocr_attack = ocrToggle.checked;
            ocrConfig.classList.toggle('hidden', !ocrToggle.checked);
            // Sync HV2 toggle
            const hv2Toggle = document.getElementById('hv2-ocr-attack-toggle');
            if (hv2Toggle) hv2Toggle.checked = ocrToggle.checked;
            const hv2Config = document.getElementById('hv2-ocr-attack-config');
            if (hv2Config) hv2Config.classList.toggle('hidden', !ocrToggle.checked);
            updateTimeEstimate();
        });
    }

    const ocrSlider = document.getElementById('ocr-weight-slider');
    const ocrWeightValue = document.getElementById('ocr-weight-value');
    if (ocrSlider) {
        ocrSlider.addEventListener('input', () => {
            const val = parseInt(ocrSlider.value);
            ocrWeightValue.textContent = `${val}%`;
            APP_STATE.config.lambda_ocr = val / 100;
            // Sync HV2 slider
            const hv2Slider = document.getElementById('hv2-ocr-weight-slider');
            const hv2Value = document.getElementById('hv2-ocr-weight-value');
            if (hv2Slider) hv2Slider.value = val;
            if (hv2Value) hv2Value.textContent = `${val}%`;
        });
    }

    // Face attack toggle + slider
    const faceToggle = document.getElementById('face-attack-toggle');
    const faceConfig = document.getElementById('face-attack-config');
    if (faceToggle && faceConfig) {
        faceToggle.addEventListener('change', () => {
            APP_STATE.config.face_attack = faceToggle.checked;
            faceConfig.classList.toggle('hidden', !faceToggle.checked);
            // Sync HV2 toggle
            const hv2Toggle = document.getElementById('hv2-face-attack-toggle');
            if (hv2Toggle) hv2Toggle.checked = faceToggle.checked;
            const hv2Config = document.getElementById('hv2-face-attack-config');
            if (hv2Config) hv2Config.classList.toggle('hidden', !faceToggle.checked);
            updateTimeEstimate();
        });
    }

    const faceSlider = document.getElementById('face-weight-slider');
    const faceWeightValue = document.getElementById('face-weight-value');
    if (faceSlider) {
        faceSlider.addEventListener('input', () => {
            const val = parseInt(faceSlider.value);
            faceWeightValue.textContent = `${val}%`;
            APP_STATE.config.lambda_face = val / 100;
            // Sync HV2 slider
            const hv2Slider = document.getElementById('hv2-face-weight-slider');
            const hv2Value = document.getElementById('hv2-face-weight-value');
            if (hv2Slider) hv2Slider.value = val;
            if (hv2Value) hv2Value.textContent = `${val}%`;
        });
    }

    // Face mode select (disrupt / impersonate)
    initFaceModeSelect('face-mode-select', 'face-reference-section', 'hv2-face-mode-select', 'hv2-face-reference-section');
    initFaceModeSelect('hv2-face-mode-select', 'hv2-face-reference-section', 'face-mode-select', 'face-reference-section');

    // Face reference image upload
    initFaceReferenceUpload('face-reference-input', 'face-reference-preview', 'face-reference-img', 'face-reference-remove', 'face-reference-status');
    initFaceReferenceUpload('hv2-face-reference-input', 'hv2-face-reference-preview', 'hv2-face-reference-img', 'hv2-face-reference-remove', 'hv2-face-reference-status');

    // Face advanced options (ensemble, frequency, makeup) — sync HV1 <-> HV2
    function initFaceAdvancedToggle(hv1Id, hv2Id, configKey) {
        const hv1El = document.getElementById(hv1Id);
        const hv2El = document.getElementById(hv2Id);
        if (hv1El) {
            hv1El.addEventListener('change', () => {
                APP_STATE.config[configKey] = hv1El.checked;
                if (hv2El) hv2El.checked = hv1El.checked;
                updateTimeEstimate();
            });
        }
        if (hv2El) {
            hv2El.addEventListener('change', () => {
                APP_STATE.config[configKey] = hv2El.checked;
                if (hv1El) hv1El.checked = hv2El.checked;
                updateTimeEstimate();
            });
        }
    }
    initFaceAdvancedToggle('face-ensemble-toggle', 'hv2-face-ensemble-toggle', 'face_ensemble');
    initFaceAdvancedToggle('face-freq-toggle', 'hv2-face-freq-toggle', 'face_freq_attack');
    initFaceAdvancedToggle('face-makeup-toggle', 'hv2-face-makeup-toggle', 'face_makeup_attack');

    // === HV2 Anti-OCR toggle and slider ===
    const hv2OcrToggle = document.getElementById('hv2-ocr-attack-toggle');
    const hv2OcrConfig = document.getElementById('hv2-ocr-attack-config');
    if (hv2OcrToggle && hv2OcrConfig) {
        hv2OcrToggle.addEventListener('change', () => {
            APP_STATE.config.ocr_attack = hv2OcrToggle.checked;
            hv2OcrConfig.classList.toggle('hidden', !hv2OcrToggle.checked);
            // Sync HV1 toggle too
            const hv1Toggle = document.getElementById('ocr-attack-toggle');
            if (hv1Toggle) hv1Toggle.checked = hv2OcrToggle.checked;
            const hv1Config = document.getElementById('ocr-attack-config');
            if (hv1Config) hv1Config.classList.toggle('hidden', !hv2OcrToggle.checked);
            updateTimeEstimate();
        });
    }

    const hv2OcrSlider = document.getElementById('hv2-ocr-weight-slider');
    const hv2OcrWeightValue = document.getElementById('hv2-ocr-weight-value');
    if (hv2OcrSlider) {
        hv2OcrSlider.addEventListener('input', () => {
            const val = parseInt(hv2OcrSlider.value);
            hv2OcrWeightValue.textContent = `${val}%`;
            APP_STATE.config.lambda_ocr = val / 100;
            // Sync HV1 slider too
            const hv1Slider = document.getElementById('ocr-weight-slider');
            const hv1Value = document.getElementById('ocr-weight-value');
            if (hv1Slider) hv1Slider.value = val;
            if (hv1Value) hv1Value.textContent = `${val}%`;
        });
    }

    // === HV2 Anti-Face toggle and slider ===
    const hv2FaceToggle = document.getElementById('hv2-face-attack-toggle');
    const hv2FaceConfig = document.getElementById('hv2-face-attack-config');
    if (hv2FaceToggle && hv2FaceConfig) {
        hv2FaceToggle.addEventListener('change', () => {
            APP_STATE.config.face_attack = hv2FaceToggle.checked;
            hv2FaceConfig.classList.toggle('hidden', !hv2FaceToggle.checked);
            // Sync HV1 toggle too
            const hv1Toggle = document.getElementById('face-attack-toggle');
            if (hv1Toggle) hv1Toggle.checked = hv2FaceToggle.checked;
            const hv1Config = document.getElementById('face-attack-config');
            if (hv1Config) hv1Config.classList.toggle('hidden', !hv2FaceToggle.checked);
            updateTimeEstimate();
        });
    }

    const hv2FaceValidationToggle = document.getElementById('hv2-face-validation-toggle');
    if (hv2FaceValidationToggle) {
        hv2FaceValidationToggle.addEventListener('change', () => {
            APP_STATE.config.face_validation = hv2FaceValidationToggle.checked;
        });
    }

    const hv2FaceSlider = document.getElementById('hv2-face-weight-slider');
    const hv2FaceWeightValue = document.getElementById('hv2-face-weight-value');
    if (hv2FaceSlider) {
        hv2FaceSlider.addEventListener('input', () => {
            const val = parseInt(hv2FaceSlider.value);
            hv2FaceWeightValue.textContent = `${val}%`;
            APP_STATE.config.lambda_face = val / 100;
            // Sync HV1 slider too
            const hv1Slider = document.getElementById('face-weight-slider');
            const hv1Value = document.getElementById('face-weight-value');
            if (hv1Slider) hv1Slider.value = val;
            if (hv1Value) hv1Value.textContent = `${val}%`;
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
        updateTimeEstimate();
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

// === Metadata Controls ===
function initMetadataControls() {
    const toggle = document.getElementById('metadata-clean-toggle');
    const metaConfig = document.getElementById('metadata-config');
    if (!toggle || !metaConfig) return;

    toggle.addEventListener('change', () => {
        APP_STATE.config.metadata_clean = toggle.checked;
        metaConfig.classList.toggle('hidden', !toggle.checked);
        updateTimeEstimate();
    });

    // Listen to metadata mode button group
    document.querySelectorAll('[data-field="metadata_mode"]').forEach(btn => {
        btn.addEventListener('click', () => {
            APP_STATE.config.metadata_mode = btn.dataset.value;
            syncMetadataPresentation();
            updateTimeEstimate();
        });
    });
    syncMetadataPresentation();
}

function syncMetadataPresentation() {
    const presentation = MetadataControls.buildMetadataPresentation(
        APP_STATE.hideMode,
        APP_STATE.config.metadata_mode,
        APP_STATE.uploadMediaKind,
    );
    const modeHint = document.getElementById('metadata-mode-hint');
    if (modeHint) modeHint.textContent = presentation.hint;
    const description = document.getElementById('metadata-description');
    if (description) {
        description.textContent = `Remove ou falsifica GPS, data, câmera, software, copyright e outros dados embutidos na ${presentation.noun}.`;
    }
}

// === Process Buttons ===
function initProcessButtons() {
    // Hide Video 1 button
    const btnHV1 = document.getElementById('btn-process-hv1');
    if (btnHV1) {
        console.log('[init] btn-process-hv1 found, attaching listener');
        btnHV1.addEventListener('click', () => {
            console.log('[click] btn-process-hv1 clicked');
            startProcessing('hide_video_1');
        });
    } else {
        console.warn('[init] btn-process-hv1 NOT found');
    }

    // Hide Video 2 button
    const btnHV2 = document.getElementById('btn-process-hv2');
    if (btnHV2) {
        console.log('[init] btn-process-hv2 found, attaching listener');
        btnHV2.addEventListener('click', () => {
            console.log('[click] btn-process-hv2 clicked');
            if (APP_STATE.hideMode === 'hide_video_7') startProcessing('hide_video_7');
            else startProcessing('hide_video_2');
        });
    } else {
        console.warn('[init] btn-process-hv2 NOT found');
    }

    // Hide Video 3 button
    const btnHV3 = document.getElementById('btn-process-hv3');
    if (btnHV3) {
        console.log('[init] btn-process-hv3 found, attaching listener');
        btnHV3.addEventListener('click', () => {
            console.log('[click] btn-process-hv3 clicked');
            startProcessing('hide_video_3');
        });
    } else {
        console.warn('[init] btn-process-hv3 NOT found');
    }

    // Hide Video 4 button
    const btnHV4 = document.getElementById('btn-process-hv4');
    if (btnHV4) {
        btnHV4.addEventListener('click', () => startProcessing('hide_video_4'));
    }

    const btnHV5 = document.getElementById('btn-process-hv5');
    if (btnHV5) {
        btnHV5.addEventListener('click', () => startProcessing('hide_video_5'));
    }

    const btnHV6 = document.getElementById('btn-process-hv6');
    if (btnHV6) btnHV6.addEventListener('click', () => startProcessing('hide_video_6'));
    // Hide Image 1 button
    const btnHImg1 = document.getElementById('btn-process-himg1');
    if (btnHImg1) {
        btnHImg1.addEventListener('click', () => startProcessing('hide_image_1'));
    }

    // Hide Image 2 button
    const btnHImg2 = document.getElementById('btn-process-himg2');
    if (btnHImg2) {
        btnHImg2.addEventListener('click', () => startProcessing('hide_image_2'));
    }

    const btnMediaTools = document.getElementById('btn-process-media-tools');
    if (btnMediaTools) {
        btnMediaTools.addEventListener('click', () => startProcessing('media_tools'));
    }

    // Retry button on the error banner: re-run the current mode
    const btnRetry = document.getElementById('process-error-retry');
    if (btnRetry) {
        btnRetry.addEventListener('click', () => {
            clearProcessError();
            startProcessing(APP_STATE.hideMode || 'hide_video_1');
        });
    }
}

function _getProcessButton(hideMode) {
    if (hideMode === 'hide_video_1') return document.getElementById('btn-process-hv1');
    if (hideMode === 'hide_video_2') return document.getElementById('btn-process-hv2');
    if (hideMode === 'hide_video_3') return document.getElementById('btn-process-hv3');
    if (hideMode === 'hide_video_5') return document.getElementById('btn-process-hv5');
    if (hideMode === 'hide_video_6') return document.getElementById('btn-process-hv6');
    if (hideMode === 'hide_video_7') return document.getElementById('btn-process-hv2');
    if (hideMode === 'hide_image_1') return document.getElementById('btn-process-himg1');
    if (hideMode === 'hide_image_2') return document.getElementById('btn-process-himg2');
    if (hideMode === 'media_tools') return document.getElementById('btn-process-media-tools');
    return document.getElementById('btn-process-hv4');
}

function _getProcessButtonLabel(hideMode) {
    if (hideMode === 'hide_video_2') return 'Processar com Hide Video 2';
    if (hideMode === 'hide_video_4') return 'Executar experimento HV4';
    if (hideMode === 'hide_video_5') return 'Processar com Hide Video 5';
    if (hideMode === 'hide_video_6') return 'Aplicar proteção por cobertura';
    if (hideMode === 'hide_video_7') return 'Proteger vídeo com Hide Audio';
    if (hideMode === 'hide_image_1' || hideMode === 'hide_image_2') return 'Processar Imagem';
    if (hideMode === 'media_tools') return 'Aplicar metadados e ruído';
    return 'Processar Vídeo(s)';
}

// Re-enable all process buttons with their correct labels (single source of truth).
function resetProcessButtons() {
    hv7Processing = false;
    ['hide_video_1', 'hide_video_2', 'hide_video_3', 'hide_video_4', 'hide_video_5', 'hide_video_6', 'hide_video_7',
     'hide_image_1', 'hide_image_2', 'media_tools'].forEach(mode => {
        const btn = _getProcessButton(mode);
        if (btn) {
            btn.disabled = (
                mode === 'hide_video_7' && HV7.validate(hv7State) !== null
            ) || PublicModeAvailability.isModeBlocked(mode, window.CURRENT_USER);
            btn.textContent = _getProcessButtonLabel(mode);
        }
    });
}

function safeDisplayError(value, fallback = 'Erro no processamento') {
    if (typeof value === 'string' && value.trim()) return value.trim();
    if (value && typeof value.message === 'string' && value.message.trim()) {
        return value.message.trim();
    }
    return fallback;
}

// Show a visible error banner in the processing section and re-enable buttons.
function showProcessError(message) {
    // Request-validation failures happen before a job exists. In that path the
    // progress section has not been opened yet, so reveal it before rendering
    // the error; otherwise the click appears to do nothing.
    showSection('progress-section');
    const banner = document.getElementById('process-error');
    const msgEl = document.getElementById('process-error-message');
    const stageEl = document.getElementById('progress-stage');
    const percentEl = document.getElementById('progress-percent');

    if (msgEl) msgEl.textContent = safeDisplayError(message, 'Falha no processamento');
    if (banner) banner.classList.remove('hidden');
    if (stageEl) stageEl.textContent = 'Processamento interrompido';
    if (percentEl) percentEl.style.color = 'var(--danger)';

    resetProcessButtons();
}

// Clear any previous error banner before starting a new run.
function clearProcessError() {
    const banner = document.getElementById('process-error');
    const percentEl = document.getElementById('progress-percent');
    if (banner) banner.classList.add('hidden');
    if (percentEl) percentEl.style.color = '';
}

function _syncModeConfig(hideMode) {
    if ((hideMode.startsWith('hide_video_') || hideMode.startsWith('hide_image_') || hideMode === 'media_tools')
        && hideMode !== 'hide_video_5' && hideMode !== 'hide_video_6') {
        Object.assign(APP_STATE.config, VisualNoise.buildVisualNoiseFields({
            enabled: document.getElementById('visual-noise-toggle')?.checked,
            type: document.querySelector('input[name="visual-noise-type"]:checked')?.value,
            intensity: document.getElementById('visual-noise-intensity')?.value || '50',
        }));
    }
    // HV7 reuses the exact HV2 visual protection and variation snapshot.
    if (['hide_video_2', 'hide_video_7'].includes(hideMode)) {
        hv2VariationState = readHV2VariationStateFromDOM();
        Object.assign(APP_STATE.config, HV2Variations.buildFields(hv2VariationState));
        const hv2Ocr = document.getElementById('hv2-ocr-attack-toggle');
        const hv2Face = document.getElementById('hv2-face-attack-toggle');
        const hv2FaceValidation = document.getElementById('hv2-face-validation-toggle');
        if (hv2Ocr) APP_STATE.config.ocr_attack = hv2Ocr.checked;
        if (hv2Face) APP_STATE.config.face_attack = hv2Face.checked;
        APP_STATE.config.face_validation = !!hv2FaceValidation?.checked;
        const hv2OcrSlider = document.getElementById('hv2-ocr-weight-slider');
        const hv2FaceSlider = document.getElementById('hv2-face-weight-slider');
        if (hv2OcrSlider && hv2Ocr?.checked) APP_STATE.config.lambda_ocr = parseInt(hv2OcrSlider.value) / 100;
        if (hv2FaceSlider && hv2Face?.checked) APP_STATE.config.lambda_face = parseInt(hv2FaceSlider.value) / 100;
    }

    // For HV3, force OCR-only + audio config
    if (hideMode === 'hide_video_3') {
        APP_STATE.config.target_model = 'both'; // CombinedAttack required for OCR
        APP_STATE.config.ocr_attack = true;
        APP_STATE.config.lambda_ocr = (parseInt(document.getElementById('hv3-ocr-weight-slider')?.value || '100')) / 100;
        APP_STATE.config.ocr_feature_weight = (parseInt(document.getElementById('hv3-ocr-feature-slider')?.value || '50')) / 100;
        APP_STATE.config.audio_perturb = true;
        // Re-sync audio checkbox (audio is core for HV3)
        const audioToggle = document.getElementById('audio-perturb-toggle');
        if (audioToggle) {
            audioToggle.checked = true;
            document.getElementById('audio-perturb-config')?.classList.remove('hidden');
        }
        APP_STATE.config.lambda_yolo = 0.0;
        APP_STATE.config.lambda_clip = 0.0;
        APP_STATE.config.face_attack = false;
        APP_STATE.config.nsfw_attack = false;
        APP_STATE.config.hash_attack = false;
        APP_STATE.config.embedding_diversity = false;
        APP_STATE.config.ensemble_enabled = false;
        APP_STATE.config.compression_robust = false;
        const hv3QualityBtn = document.querySelector('[data-field="hv3_quality"].active');
        if (hv3QualityBtn) {
            APP_STATE.config.quality = hv3QualityBtn.dataset.value;
            APP_STATE.config.uap_mode = (hv3QualityBtn.dataset.value === 'vps_cpu');
        }
        const hv3MethodBtn = document.querySelector('[data-field="hv3_method"].active');
        if (hv3MethodBtn) APP_STATE.config.method = hv3MethodBtn.dataset.value;
        const hv3EpsSlider = document.getElementById('hv3-eps-slider');
        if (hv3EpsSlider) APP_STATE.config.eps = parseInt(hv3EpsSlider.value) / 255;
    }

    if (hideMode === 'hide_video_4') {
        const fields = HV4.buildHV4Fields({
            targetText: document.getElementById('hv4-target-text')?.value,
            language: document.getElementById('hv4-language')?.value,
            model: document.getElementById('hv4-model')?.value,
            epsilon: (parseInt(document.getElementById('hv4-epsilon-slider')?.value || '10', 10) / 1000),
            steps: document.getElementById('hv4-steps-slider')?.value,
        });
        Object.assign(APP_STATE.config, fields);
    }

    if (hideMode === 'hide_video_5') {
        const fields = HV5.buildHV5Fields({
            lsbMode: document.getElementById('hv5-lsb-mode')?.value,
            lsbIntensity: document.getElementById('hv5-lsb-intensity')?.value,
            lsbBits: document.getElementById('hv5-lsb-bits')?.value,
            diversityIntensity: document.getElementById('hv5-diversity-intensity')?.value,
            compressionRobust: document.getElementById('hv5-compression-toggle')?.checked,
            ensembleEnabled: document.getElementById('hv5-ensemble-toggle')?.checked,
            ensembleProfile: document.getElementById('hv5-ensemble-profile')?.value,
            visualNoiseEnabled: document.getElementById('hv5-visual-noise-toggle')?.checked,
            visualNoiseType: document.querySelector('input[name="hv5-visual-noise-type"]:checked')?.value,
            visualNoiseIntensity: document.getElementById('hv5-visual-noise-intensity')?.value || '50',
            audioEnabled: document.getElementById('hv5-audio-toggle')?.checked,
            audioMode: APP_STATE.config.hv5_audio_mode || 'combined',
            audioIntensity: document.getElementById('hv5-audio-intensity')?.value || '50',
        });
        Object.assign(APP_STATE.config, fields, {
            audio_perturb: false,
            nsfw_attack: false,
        });
    }

    if (hideMode === 'hide_video_6') {
        const activeStrategy = document.querySelector('[data-hv6-strategy].active');
        Object.assign(APP_STATE.config, HV6.buildHV6Fields({
            strategy: activeStrategy?.dataset.hv6Strategy || 'hybrid',
            strength: document.getElementById('hv6-strength')?.value,
            facePolicy: document.getElementById('hv6-face-policy')?.value,
            faceEnabled: document.getElementById('hv6-face-toggle')?.checked ?? true,
            ocrEnabled: document.getElementById('hv6-ocr-toggle')?.checked ?? true,
            contentEnabled: document.getElementById('hv6-content-toggle')?.checked ?? true,
            hashEnabled: document.getElementById('hv6-hash-toggle')?.checked ?? true,
            visualEnabled: document.getElementById('hv6-visual-toggle')?.checked,
            visualType: document.getElementById('hv6-visual-type')?.value,
            visualIntensity: document.getElementById('hv6-visual-intensity')?.value,
            audioEnabled: document.getElementById('hv6-audio-toggle')?.checked,
            audioProfile: document.getElementById('hv6-audio-mode')?.value,
            audioIntensity: document.getElementById('hv6-audio-intensity')?.value,
            metadataEnabled: document.getElementById('hv6-metadata-toggle')?.checked,
            metadataMode: document.getElementById('hv6-metadata-mode')?.value,
        }));
    }

    if (hideMode === 'hide_video_7') {
        hv7State = {
            ...hv7State,
            gainDb: HV7.normalizeGainDb(
                document.getElementById('hv7-lfe-gain-db')?.value ?? -18,
            ),
        };
        Object.assign(APP_STATE.config, HV7.buildHV7Fields(
            hv7State,
            { ...APP_STATE.config, ...HV2Variations.buildFields(hv2VariationState) },
            window.CURRENT_USER?.role === 'admin',
        ));
    }

    // Hide Image 1: adversarial perturbation on a single image (YOLO + CLIP).
    if (hideMode === 'hide_image_1') {
        APP_STATE.config.target_model = 'both';
        const profileBtn = document.querySelector(`[data-image-mode="${hideMode}"][data-image-profile].active`);
        const profile = ImageModes.normalizeProfile(profileBtn?.dataset.imageProfile);
        APP_STATE.config.image_profile = profile;
        APP_STATE.config.method = profile === 'fast' ? 'fgsm' : 'pgd';
        APP_STATE.config.quality = profile === 'fast' ? 'fast' : 'high';
        APP_STATE.config.steps = profile === 'fast' ? 1 : 20;
        const clipTarget = document.getElementById('himg1-clip-target');
        if (clipTarget) APP_STATE.config.clip_target_text = clipTarget.value;
        // Image modes never carry an audio pipeline; metadata remains available.
        APP_STATE.config.audio_perturb = false;
        APP_STATE.config.face_attack = false;
        APP_STATE.config.ocr_attack = false;
        APP_STATE.config.nsfw_attack = false;
        APP_STATE.config.hash_attack = false;
    }

    // Hide Image 2: all attacks combined on a single image (Face/OCR/NSFW/Hash).
    if (hideMode === 'hide_image_2') {
        APP_STATE.config.target_model = 'both';
        APP_STATE.config.audio_perturb = false;
        const profileBtn = document.querySelector(`[data-image-mode="${hideMode}"][data-image-profile].active`);
        const profile = ImageModes.normalizeProfile(profileBtn?.dataset.imageProfile);
        APP_STATE.config.image_profile = profile;
        APP_STATE.config.method = profile === 'fast' ? 'fgsm' : 'pgd';
        APP_STATE.config.quality = profile === 'fast' ? 'fast' : 'high';
        APP_STATE.config.steps = profile === 'fast' ? 1 : 20;
        const faceToggle = document.getElementById('himg2-face-toggle');
        const ocrToggle = document.getElementById('himg2-ocr-toggle');
        const nsfwToggle = document.getElementById('himg2-nsfw-toggle');
        const hashToggle = document.getElementById('himg2-hash-toggle');
        APP_STATE.config.face_attack = faceToggle ? faceToggle.checked : true;
        APP_STATE.config.ocr_attack = ocrToggle ? ocrToggle.checked : true;
        APP_STATE.config.nsfw_attack = nsfwToggle ? nsfwToggle.checked : true;
        APP_STATE.config.hash_attack = hashToggle ? hashToggle.checked : true;
    }
}

async function startProcessing(hideMode) {
    if (hideMode === 'hide_video_7' && hv7Processing) return;
    try {
        console.log('[startProcessing] called with', hideMode, 'videoId:', APP_STATE.videoId, 'isBatch:', typeof BATCH_STATE !== 'undefined' ? BATCH_STATE.isBatch : 'BATCH_STATE undefined');

        if (!APP_STATE.videoId) {
            alert('Envie uma mídia primeiro.');
            return;
        }

        // Clear any error banner from a previous failed run
        clearProcessError();

        if (['hide_video_2', 'hide_video_7'].includes(hideMode)) {
            const hv2VariationError = HV2Variations.validate(hv2VariationState);
            if (hv2VariationError) {
                showHV2VariationError(hv2VariationError);
                document.getElementById('hv2-variation-error')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
                return;
            }
            showHV2VariationError();
        }

        // Sync mode-specific config to APP_STATE before processing.
        _syncModeConfig(hideMode);

        if (hideMode === 'hide_video_4') {
            const hv4Error = HV4.validateHV4Config(APP_STATE.config);
            if (hv4Error) {
                alert(hv4Error);
                return;
            }
        }

        if (hideMode === 'hide_video_5') {
            const hv5Error = HV5.validateHV5Config(APP_STATE.config);
            if (hv5Error) {
                alert(hv5Error);
                return;
            }
        }

        if (hideMode === 'hide_video_6') {
            const hv6Error = HV6.validateHV6Config(APP_STATE.config);
            if (hv6Error) { alert(hv6Error); return; }
        }
        if (hideMode === 'hide_video_7') {
            const hv7Error = HV7.validateHV7Config(hv7State);
            if (hv7Error) { alert(hv7Error); return; }
        }
        if (hideMode === 'media_tools') {
            const mediaToolsError = MediaTools.validate(APP_STATE.config);
            if (mediaToolsError) { alert(mediaToolsError); return; }
        }

        const visualNoiseError = hideMode === 'hide_video_7' ? null : VisualNoise.validateVisualNoiseConfig(APP_STATE.config);
        if (visualNoiseError) {
            alert(visualNoiseError);
            return;
        }

        // Validate face impersonation requires reference image (after mode sync, since HV3 disables face_attack)
        if (APP_STATE.config.face_attack && APP_STATE.config.face_mode === 'impersonate' && !APP_STATE.config.face_reference_id) {
            alert('Modo Impersonação ativo mas nenhuma imagem de referência foi enviada. Envie uma foto ou mude para modo Disrupção.');
            return;
        }

        // Read shared text before taking an immutable batch configuration.
        const isImageMode = hideMode === 'hide_image_1' || hideMode === 'hide_image_2'
            || (hideMode === 'media_tools' && APP_STATE.uploadMediaKind === 'image');
        if (!isImageMode) {
            const clipInput = document.getElementById('clip-target');
            if (clipInput) APP_STATE.config.clip_target_text = clipInput.value.trim() || 'an empty room';
        }

        // Check if batch mode
        if (typeof BATCH_STATE !== 'undefined' && BATCH_STATE.isBatch) {
            const uploaded = BATCH_STATE.files.filter(f => f.status === 'uploaded');
            console.log('[startProcessing] batch mode, uploaded count:', uploaded.length);
            if (uploaded.length === 0) {
                alert('Nenhum vídeo pendente no lote. Faça upload novamente.');
                return;
            }
            const batchConfig = freezeProcessingConfig(APP_STATE.config);
            await startBatchProcessing(hideMode, batchConfig);
            return;
        }

        // Get CLIP target text (video modes only; image modes read their own
        // #himg1-clip-target in _syncModeConfig, so don't overwrite it here).
        if (!isImageMode) {
            const clipInput = document.getElementById('clip-target');
            if (clipInput) {
                APP_STATE.config.clip_target_text = clipInput.value.trim() || 'an empty room';
            }
        }

        // Disable buttons
        const btn = _getProcessButton(hideMode);
        if (hideMode === 'hide_video_7') hv7Processing = true;

        if (btn) {
            btn.disabled = true;
            btn.textContent = 'Processando...';
        }

        let body = ProcessRequest.buildLegacyRequest(
            APP_STATE.videoId,
            hideMode,
            ExecutionRouting.routing.requestedRoute,
            APP_STATE.config,
        );
        if (hideMode === 'hide_video_4') {
            body = HV4.buildHV4Request(
                APP_STATE.videoId,
                ExecutionRouting.routing.requestedRoute,
                APP_STATE.config,
            );
        }
        if (hideMode === 'hide_video_5') {
            body = HV5.buildHV5Request(
                APP_STATE.videoId,
                ExecutionRouting.routing.requestedRoute,
                APP_STATE.config,
            );
        }
        if (hideMode === 'hide_video_6') {
            body = HV6.buildHV6Request(APP_STATE.videoId, ExecutionRouting.routing.requestedRoute, APP_STATE.config);
        }
        if (hideMode === 'hide_video_7') {
            body = HV7.buildHV7Request(APP_STATE.videoId, ExecutionRouting.routing.requestedRoute, APP_STATE.config);
        }
        if (hideMode === 'media_tools') {
            body = MediaTools.buildRequest(APP_STATE.videoId, ExecutionRouting.routing.requestedRoute, APP_STATE.config);
        }
        if (hideMode === 'hide_image_1' || hideMode === 'hide_image_2') {
            body = ImageModes.buildRequest(
                APP_STATE.videoId,
                hideMode,
                ExecutionRouting.routing.requestedRoute,
                APP_STATE.config,
                window.CURRENT_USER?.role === 'admin',
            );
        }

        console.log('[startProcessing] sending request:', JSON.stringify(body).substring(0, 500));
        console.log('[startProcessing] ocr_attack:', body.ocr_attack, 'face_attack:', body.face_attack);

        const response = await fetch('/api/process', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });

        const data = await response.json();

        if (!response.ok) {
            throw new Error(ExecutionRouting.apiErrorMessage(data, 'Erro ao iniciar processamento'));
        }

        console.log('[startProcessing] job started:', data.job_id);
        APP_STATE.jobId = data.job_id;
        APP_STATE.hideMode = hideMode;
        APP_STATE.processingStartTime = Date.now();

        // Show single progress, hide batch
        showSection('progress-section');
        document.getElementById('single-progress')?.classList.remove('hidden');
        document.getElementById('batch-progress-container')?.classList.add('hidden');
        connectProgress(data.job_id);

    } catch (err) {
        console.error('[startProcessing] ERROR:', err);
        showProcessError(err.message);
    }
}

// === Batch Processing ===
// One video at a time: each adversarial pipeline is very CPU/RAM heavy, so
// running several in parallel freezes the machine. The backend also enforces
// a single-job queue; keeping this at 1 keeps the UI in sync with real state.
const MAX_CONCURRENT = 1;
let batchCompletedCount = 0;
let batchTotalCount = 0;
const batchResults = [];

async function startBatchProcessing(hideMode, configSnapshot, resumeManifest = null) {
    console.log('[startBatchProcessing] called with', hideMode);
    if (hideMode === 'hide_video_7') hv7Processing = true;

    const btn = _getProcessButton(hideMode);
    if (btn) {
        btn.disabled = true;
        btn.textContent = 'Processando lote...';
    }

    const uploaded = resumeManifest
        ? resumeManifest.items.map(item => ({ ...item }))
        : BATCH_STATE.files.filter(f => f.status === 'uploaded');
    let manifest = resumeManifest || BatchManifest.create(
        sessionStorage, hideMode, configSnapshot, uploaded,
    );
    uploaded.forEach((entry, index) => Object.assign(entry, manifest.items[index]));
    batchTotalCount = uploaded.length;
    batchCompletedCount = 0;
    batchResults.length = 0;
    APP_STATE.processingStartTime = Date.now();

    // Show batch progress UI
    showSection('progress-section');
    document.getElementById('single-progress')?.classList.add('hidden');
    const batchContainer = document.getElementById('batch-progress-container');
    if (batchContainer) batchContainer.classList.remove('hidden');

    // Render grid of cards
    renderBatchProgressGrid(uploaded);
    updateBatchOverall();

    // Parallel processing with concurrency limit
    let nextIndex = 0;

    async function runWorker() {
        while (nextIndex < uploaded.length) {
            const idx = nextIndex++;
            const entry = uploaded[idx];

            if (entry.status === 'failed') {
                batchResults.push({
                    name: entry.name, jobId: entry.jobId, status: 'failed', error: entry.error,
                });
                batchCompletedCount++;
                updateBatchOverall();
                continue;
            }

            updateBatchCard(idx, { status: 'processing', percent: 0, stage: 'Iniciando...' });

            try {
                let jobId = entry.jobId;
                const action = BatchManifest.actionFor(entry);
                if (action === 'submit') {
                    jobId = await processSingleVideo(
                        entry.videoId, hideMode, configSnapshot, entry.requestKey,
                    );
                    manifest = BatchManifest.markSubmitted(sessionStorage, manifest, idx, jobId);
                    Object.assign(entry, manifest.items[idx]);
                }
                entry.jobId = jobId;
                if (action !== 'fetch_result') await watchJobProgress(jobId, idx);
                const result = await fetchBatchResult(jobId);
                entry.status = 'done';
                manifest = BatchManifest.markCompleted(sessionStorage, manifest, idx);
                updateBatchCard(idx, { status: 'completed', percent: 100, jobId, result });
                batchResults.push({ name: entry.name, jobId, status: 'completed', result });
            } catch (err) {
                entry.status = 'failed';
                manifest = BatchManifest.markFailed(sessionStorage, manifest, idx, err.message);
                updateBatchCard(idx, { status: 'failed', error: err.message });
                batchResults.push({ name: entry.name, jobId: entry.jobId, status: 'failed', error: err.message });
            }

            batchCompletedCount++;
            updateBatchOverall();
        }
    }

    // Launch workers (up to MAX_CONCURRENT)
    const workerCount = Math.min(MAX_CONCURRENT, uploaded.length);
    const workers = [];
    for (let i = 0; i < workerCount; i++) {
        workers.push(runWorker());
    }
    await Promise.all(workers);

    // Calculate elapsed time for batch
    APP_STATE.processingEndTime = Date.now();
    if (APP_STATE.processingStartTime) {
        APP_STATE.processingElapsed = Math.round((APP_STATE.processingEndTime - APP_STATE.processingStartTime) / 1000);
    }

    // Re-enable buttons
    if (hideMode === 'hide_video_7') hv7Processing = false;
    if (btn) {
        btn.disabled = hideMode === 'hide_video_7' && HV7.validate(hv7State) !== null;
        btn.textContent = _getProcessButtonLabel(hideMode);
    }

    // Show batch results
    displayBatchResults(batchResults);
}

function resumePendingBatch() {
    const manifest = BatchManifest.load(sessionStorage);
    if (!manifest || !manifest.items.length) return;
    if (!manifest.items.some(item => ['pending', 'processing', 'completed'].includes(item.status))) return;
    BATCH_STATE.isBatch = true;
    BATCH_STATE.files = manifest.items.map(item => ({ ...item }));
    startBatchProcessing(
        manifest.hideMode,
        freezeProcessingConfig(manifest.config),
        manifest,
    ).catch(error => showProcessError(error.message));
}

async function processSingleVideo(videoId, hideMode, configSnapshot = APP_STATE.config, requestKey = null) {
    let body = ProcessRequest.buildLegacyRequest(
        videoId,
        hideMode,
        ExecutionRouting.routing.requestedRoute,
        configSnapshot,
    );
    if (hideMode === 'hide_video_4') {
        body = HV4.buildHV4Request(
            videoId,
            ExecutionRouting.routing.requestedRoute,
            configSnapshot,
        );
    }
    if (hideMode === 'hide_video_5') {
        body = HV5.buildHV5Request(
            videoId,
            ExecutionRouting.routing.requestedRoute,
            configSnapshot,
        );
    }
    if (hideMode === 'hide_video_6') {
        body = HV6.buildHV6Request(videoId, ExecutionRouting.routing.requestedRoute, configSnapshot);
    }
    if (hideMode === 'hide_video_7') {
        body = HV7.buildHV7Request(videoId, ExecutionRouting.routing.requestedRoute, configSnapshot);
    }
    if (hideMode === 'media_tools') {
        body = MediaTools.buildRequest(videoId, ExecutionRouting.routing.requestedRoute, configSnapshot);
    }
    if (hideMode === 'hide_image_1' || hideMode === 'hide_image_2') {
        body = ImageModes.buildRequest(
            videoId,
            hideMode,
            ExecutionRouting.routing.requestedRoute,
            configSnapshot,
            window.CURRENT_USER?.role === 'admin',
        );
    }

    const response = await fetch('/api/process', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            ...(requestKey ? { 'X-Idempotency-Key': requestKey } : {}),
        },
        body: JSON.stringify(body),
    });

    const data = await response.json();
    if (!response.ok) {
        throw new Error(ExecutionRouting.apiErrorMessage(data, 'Erro ao processar'));
    }
    return data.job_id;
}

async function fetchBatchResult(jobId) {
    try {
        const response = await fetch(`/api/results/${encodeURIComponent(jobId)}`);
        if (!response.ok) return null;
        const data = await response.json();
        return data.status === 'completed' && data.results ? data.results : null;
    } catch (error) {
        console.warn('Não foi possível carregar as variações do item concluído:', error);
        return null;
    }
}

// Watch progress for a specific job, updating its card
function watchJobProgress(jobId, cardIndex) {
    return new Promise((resolve, reject) => {
        const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        const wsUrl = `${protocol}//${window.location.host}/ws/progress/${jobId}`;
        const wsConn = new WebSocket(wsUrl);

        wsConn.onmessage = (event) => {
            try {
                const data = JSON.parse(event.data);
                const percent = Math.round(data.percent || 0);
                updateBatchCard(cardIndex, {
                    status: 'processing',
                    percent,
                    stage: data.stage || data.message || '',
                });

                if (data.status === 'completed') {
                    wsConn.close();
                    resolve();
                } else if (data.status === 'failed' || data.status === 'blocked') {
                    wsConn.close();
                    reject(new Error(safeDisplayError(data.error, 'Processamento falhou')));
                }
            } catch (err) {
                // ignore parse errors
            }
        };

        wsConn.onerror = () => {
            wsConn.close();
            pollJobProgress(jobId, cardIndex).then(resolve).catch(reject);
        };
    });
}

// Polling fallback for a specific job
function pollJobProgress(jobId, cardIndex) {
    return new Promise((resolve, reject) => {
        const interval = setInterval(async () => {
            try {
                const response = await fetch(`/api/status/${jobId}`);
                const data = await response.json();
                const percent = Math.round(data.progress?.percent || 0);

                updateBatchCard(cardIndex, {
                    status: 'processing',
                    percent,
                    stage: data.progress?.stage || '',
                });

                if (data.status === 'completed') {
                    clearInterval(interval);
                    resolve();
                } else if (data.status === 'failed' || data.status === 'blocked') {
                    clearInterval(interval);
                    reject(new Error(safeDisplayError(data.error, 'Falhou')));
                }
            } catch (err) {
                // keep polling
            }
        }, 1500);
    });
}

// === Batch UI Functions ===

function renderBatchProgressGrid(files) {
    const grid = document.getElementById('batch-grid');
    if (!grid) return;

    grid.innerHTML = files.map((entry, i) => `
        <div class="batch-card waiting" id="batch-card-${i}">
            <div class="batch-card-header">
                <span class="batch-card-name" title="${entry.name}">${entry.name}</span>
                <span class="batch-card-status" id="batch-card-status-${i}">Aguardando</span>
            </div>
            <div class="batch-card-progress">
                <div class="progress-bar">
                    <div class="progress-fill" id="batch-card-fill-${i}"></div>
                </div>
                <span class="batch-card-percent" id="batch-card-percent-${i}">0%</span>
            </div>
            <div class="batch-card-stage" id="batch-card-stage-${i}"></div>
            <a class="batch-card-download hidden" id="batch-card-download-${i}"
               target="_blank" rel="noopener" onclick="markDownloaded(this)">Baixar</a>
            <div class="batch-card-artifacts hidden" id="batch-card-artifacts-${i}"></div>
        </div>
    `).join('');
}

function escapeBatchHTML(value) {
    return String(value == null ? '' : value)
        .replaceAll('&', '&amp;').replaceAll('<', '&lt;')
        .replaceAll('>', '&gt;').replaceAll('"', '&quot;').replaceAll("'", '&#039;');
}

function renderBatchVariationActions(jobId, result) {
    const variations = Array.isArray(result?.variations) ? result.variations : [];
    const completed = variations.filter(item => item.state === 'completed' && item.artifact_id);
    if (!completed.length) return '';
    const encodedJob = encodeURIComponent(jobId);
    const links = completed.map(item => {
        const href = `/api/export/${encodedJob}/variations/${encodeURIComponent(item.artifact_id)}`;
        return `<a href="${href}" target="_blank" rel="noopener">${escapeBatchHTML(item.filename || item.label || item.artifact_id)}</a>`;
    });
    if (result?.variation_summary?.bundle_state === 'completed') {
        const bundleLabel = result?.hide_mode === 'hide_video_7'
            ? 'Baixar todos'
            : 'Baixar base + variações (ZIP)';
        links.unshift(`<a class="batch-variation-zip" href="${`/api/export/${encodedJob}/variations.zip`}" target="_blank" rel="noopener">${bundleLabel}</a>`);
    }
    return links.join('');
}

function updateBatchCard(index, { status, percent, stage, jobId, error, result }) {
    const card = document.getElementById(`batch-card-${index}`);
    if (!card) return;

    // Remove all state classes
    card.classList.remove('waiting', 'processing', 'completed', 'failed');
    card.classList.add(status);

    const statusEl = document.getElementById(`batch-card-status-${index}`);
    const fillEl = document.getElementById(`batch-card-fill-${index}`);
    const percentEl = document.getElementById(`batch-card-percent-${index}`);
    const stageEl = document.getElementById(`batch-card-stage-${index}`);
    const downloadEl = document.getElementById(`batch-card-download-${index}`);
    const artifactsEl = document.getElementById(`batch-card-artifacts-${index}`);

    if (downloadEl) {
        downloadEl.classList.add('hidden');
        downloadEl.removeAttribute('href');
    }
    if (artifactsEl) {
        artifactsEl.classList.add('hidden');
        artifactsEl.innerHTML = '';
    }

    if (status === 'processing') {
        if (statusEl) statusEl.textContent = `${percent}%`;
        if (fillEl) fillEl.style.width = `${percent}%`;
        if (percentEl) percentEl.textContent = `${percent}%`;
        if (stageEl) stageEl.textContent = stage || '';
    } else if (status === 'completed') {
        const partial = result?.delivery_status === 'partial_success';
        if (statusEl) statusEl.textContent = partial ? 'Concluído parcialmente' : 'Concluído';
        if (fillEl) fillEl.style.width = '100%';
        if (percentEl) percentEl.textContent = '100%';
        if (stageEl) stageEl.textContent = '';
        if (downloadEl && jobId) {
            downloadEl.href = `/api/export/${encodeURIComponent(jobId)}`;
            downloadEl.textContent = result?.hide_mode === 'hide_video_7' ? 'Baixar vídeo' : 'Baixar';
            downloadEl.classList.remove('hidden');
        }
        if (artifactsEl && jobId && result) {
            artifactsEl.innerHTML = renderBatchVariationActions(jobId, result);
            artifactsEl.classList.toggle('hidden', !artifactsEl.innerHTML);
        }
    } else if (status === 'failed') {
        if (statusEl) statusEl.textContent = 'Falhou';
        if (fillEl) fillEl.style.width = '0%';
        if (percentEl) percentEl.textContent = '';
        if (stageEl) stageEl.textContent = safeDisplayError(error);
    }
}

function updateBatchOverall() {
    const label = document.getElementById('batch-overall-label');
    const percentEl = document.getElementById('batch-overall-percent');
    const fill = document.getElementById('batch-overall-fill');

    const pct = batchTotalCount > 0 ? Math.round((batchCompletedCount / batchTotalCount) * 100) : 0;

    if (label) label.textContent = `${batchCompletedCount} de ${batchTotalCount} concluídos`;
    if (percentEl) percentEl.textContent = `${pct}%`;
    if (fill) fill.style.width = `${pct}%`;
}

function displayBatchResults(results) {
    const section = document.getElementById('batch-results-section');
    const list = document.getElementById('batch-results-list');
    if (!section || !list) return;

    showSection('batch-results-section');

    const completed = results.filter(r => r.status === 'completed' && r.result?.delivery_status !== 'partial_success');
    const partial = results.filter(r => r.status === 'completed' && r.result?.delivery_status === 'partial_success');
    const failed = results.filter(r => r.status === 'failed');

    // Build time info for batch
    let timeHTML = '';
    if (APP_STATE.processingStartTime && APP_STATE.processingEndTime) {
        const startDate = new Date(APP_STATE.processingStartTime);
        const endDate = new Date(APP_STATE.processingEndTime);
        const fmtTime = (d) => d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
        const sec = APP_STATE.processingElapsed || 0;
        let elapsedStr;
        if (sec < 60) elapsedStr = `${sec}s`;
        else if (sec < 3600) { const m = Math.floor(sec / 60); const s = sec % 60; elapsedStr = s > 0 ? `${m}min ${s}s` : `${m}min`; }
        else { const h = Math.floor(sec / 3600); const m = Math.floor((sec % 3600) / 60); elapsedStr = m > 0 ? `${h}h ${m}min` : `${h}h`; }
        timeHTML = `<div class="processing-time-info"><span>Inicio: ${fmtTime(startDate)}</span><span>Fim: ${fmtTime(endDate)}</span><span class="processing-time-elapsed">Duracao: ${elapsedStr}</span></div>`;
    }

    list.innerHTML = `
        ${timeHTML}
        <div class="batch-results-summary">
            <span class="batch-results-pass">${completed.length} concluído(s)</span>
            ${partial.length > 0 ? `<span class="batch-results-partial">${partial.length} concluído(s) parcialmente</span>` : ''}
            ${failed.length > 0 ? `<span class="batch-results-fail">${failed.length} falhou(aram)</span>` : ''}
        </div>
        ${results.map(r => `
            <div class="batch-result-item ${r.status === 'completed' ? 'batch-result-ok' : 'batch-result-err'}">
                <span class="batch-result-name">${r.name}</span>
                <span class="batch-result-status">${r.status === 'completed' ? (r.result?.delivery_status === 'partial_success' ? '! Concluído parcialmente' : '\u2713 Concluído') : '\u2717 ' + safeDisplayError(r.error, 'Falhou')}</span>
                ${r.status === 'completed' ? `<a class="batch-result-download" href="/api/export/${encodeURIComponent(r.jobId)}" target="_blank" onclick="markDownloaded(this)">${r.result?.hide_mode === 'hide_video_7' ? 'Baixar vídeo' : 'Baixar base'}</a>${renderBatchVariationActions(r.jobId, r.result)}` : ''}
            </div>
        `).join('')}
    `;
}

function markDownloaded(el) {
    el.classList.add('downloaded');
    el.textContent = 'Video Baixado com Sucesso';
}

function downloadAllBatch() {
    const completed = batchResults.filter(r => r.status === 'completed' && r.jobId);
    if (completed.length === 0) {
        alert('Nenhum vídeo processado para baixar.');
        return;
    }
    const select = document.getElementById('batch-export-resolution');
    const resolution = select ? select.value : 'original';
    // Use a programmatically-clicked <a download> per file instead of
    // window.open(): browsers block multiple window.open() calls from a single
    // user gesture (popup blocker), which is why only the first video was
    // downloading. Anchor-based downloads are not treated as popups. A short
    // stagger avoids the browser coalescing simultaneous downloads.
    completed.forEach((r, i) => {
        setTimeout(() => {
            const url = resolution === 'original'
                ? `/api/export/${r.jobId}`
                : `/api/export/${r.jobId}?resolution=${resolution}`;
            const a = document.createElement('a');
            a.href = url;
            a.download = '';  // hint the browser to download rather than navigate
            a.style.display = 'none';
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
        }, i * 800);
    });

    // Mark all individual download links as downloaded
    document.querySelectorAll('.batch-result-download').forEach(el => {
        markDownloaded(el);
    });

    // Mark the "Baixar Todos" button as downloaded
    const btnAll = document.getElementById('btn-download-all');
    if (btnAll) {
        btnAll.classList.add('downloaded');
        btnAll.textContent = 'Videos Baixados com Sucesso';
    }
}

// === Face Mode & Reference Image ===

function initFaceModeSelect(selectId, refSectionId, syncSelectId, syncRefSectionId) {
    const select = document.getElementById(selectId);
    if (!select) return;

    select.addEventListener('change', () => {
        const mode = select.value;
        APP_STATE.config.face_mode = mode;

        // Show/hide reference section
        const refSection = document.getElementById(refSectionId);
        if (refSection) refSection.classList.toggle('hidden', mode !== 'impersonate');

        // Sync to other panel (HV1 ↔ HV2)
        const syncSelect = document.getElementById(syncSelectId);
        if (syncSelect) syncSelect.value = mode;
        const syncRefSection = document.getElementById(syncRefSectionId);
        if (syncRefSection) syncRefSection.classList.toggle('hidden', mode !== 'impersonate');
    });
}

function initFaceReferenceUpload(inputId, previewId, imgId, removeId, statusId) {
    const input = document.getElementById(inputId);
    if (!input) return;

    input.addEventListener('change', async () => {
        const file = input.files[0];
        if (!file) return;

        const statusEl = document.getElementById(statusId);
        const previewEl = document.getElementById(previewId);
        const imgEl = document.getElementById(imgId);

        if (statusEl) {
            statusEl.textContent = 'Enviando...';
            statusEl.className = 'face-reference-status uploading';
        }

        try {
            const formData = new FormData();
            formData.append('file', file);

            const resp = await fetch('/api/upload-reference-face', {
                method: 'POST',
                body: formData,
            });

            if (!resp.ok) {
                const err = await resp.json().catch(() => ({ detail: 'Erro no upload' }));
                throw new Error(err.detail || 'Erro no upload');
            }

            const data = await resp.json();
            APP_STATE.config.face_reference_id = data.reference_id;

            // Show preview
            if (imgEl) {
                imgEl.src = URL.createObjectURL(file);
            }
            if (previewEl) previewEl.classList.remove('hidden');
            if (statusEl) {
                statusEl.textContent = `Rosto detectado (${data.faces_detected} face(s)). Embedding ${data.embedding_dim}D salvo.`;
                statusEl.className = 'face-reference-status success';
            }

            // Sync reference_id to the other panel's input too
            _syncFaceReferenceState();
        } catch (e) {
            if (statusEl) {
                statusEl.textContent = e.message;
                statusEl.className = 'face-reference-status error';
            }
            APP_STATE.config.face_reference_id = null;
        }
    });

    // Remove button
    const removeBtn = document.getElementById(removeId);
    if (removeBtn) {
        removeBtn.addEventListener('click', () => {
            APP_STATE.config.face_reference_id = null;
            input.value = '';
            const previewEl = document.getElementById(previewId);
            if (previewEl) previewEl.classList.add('hidden');
            const statusEl = document.getElementById(statusId);
            if (statusEl) {
                statusEl.textContent = '';
                statusEl.className = 'face-reference-status';
            }
            _syncFaceReferenceState();
        });
    }
}

function _syncFaceReferenceState() {
    // When one panel uploads/removes, sync status to the other
    const refId = APP_STATE.config.face_reference_id;
    const panels = [
        { status: 'face-reference-status', preview: 'face-reference-preview' },
        { status: 'hv2-face-reference-status', preview: 'hv2-face-reference-preview' },
    ];
    for (const p of panels) {
        const statusEl = document.getElementById(p.status);
        const previewEl = document.getElementById(p.preview);
        if (!refId) {
            if (previewEl) previewEl.classList.add('hidden');
            if (statusEl) {
                statusEl.textContent = '';
                statusEl.className = 'face-reference-status';
            }
        }
    }
}

// === Export Buttons ===
function initExportButtons() {
    const btnExport = document.getElementById('btn-export');
    if (btnExport) {
        btnExport.addEventListener('click', () => {
            if (!APP_STATE.jobId) return;
            const isImage = APP_STATE.isImageResult;
            const select = document.getElementById('export-resolution');
            const resolution = select ? select.value : 'original';
            // Images ignore resolution (no ffmpeg rescale); always plain export.
            const url = (isImage || resolution === 'original')
                ? `/api/export/${APP_STATE.jobId}`
                : `/api/export/${APP_STATE.jobId}?resolution=${resolution}`;
            window.open(url, '_blank');
            btnExport.classList.add('downloaded');
            btnExport.innerHTML = isImage
                ? 'Imagem Baixada com Sucesso'
                : 'Video Baixado com Sucesso';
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
    console.log('[onUploadComplete] videoId:', videoId, 'isBatch:', typeof BATCH_STATE !== 'undefined' ? BATCH_STATE.isBatch : 'N/A');
    APP_STATE.videoId = videoId;
    APP_STATE.videoInfo = videoInfo || null;
    showSection('mode-section');

    // Enforce per-user module access now that the mode cards are visible.
    // This removes disallowed cards and syncs APP_STATE.hideMode to an allowed one.
    if (typeof applyModuleAccess === 'function') applyModuleAccess();

    // Keep every module visible so switching media types remains understandable.
    // Incompatible choices are disabled with a clear next action instead of
    // disappearing from the selector.
    const mediaKind = APP_STATE.uploadMediaKind || 'video';
    document.querySelectorAll('.mode-card').forEach(card => {
        const cardMode = card.dataset.mode;
        const availability = HideVideoUploadValidation.moduleAvailabilityForMedia(mediaKind, cardMode);
        HideVideoUploadValidation.applyModuleAvailability(card, availability);
    });
    PublicModeAvailability.apply(document, window.CURRENT_USER);
    const activeCard = document.querySelector('.mode-card.active');
    if (!activeCard || PublicModeAvailability.isUnavailable(activeCard)) {
        const fallback = document.querySelector(
            '.mode-card:not(.media-unavailable):not(.runtime-unavailable)',
        );
        if (fallback) fallback.click();
        else APP_STATE.hideMode = null;
    }

    // Show the config for current mode
    const mode = APP_STATE.hideMode;
    document.getElementById('config-hv1')?.classList.toggle('hidden', mode !== 'hide_video_1');
    document.getElementById('config-hv2')?.classList.toggle(
        'hidden', !['hide_video_2', 'hide_video_7'].includes(mode),
    );
    document.getElementById('config-hv3')?.classList.toggle('hidden', mode !== 'hide_video_3');
    document.getElementById('config-hv4')?.classList.toggle('hidden', mode !== 'hide_video_4');
    document.getElementById('config-hv5')?.classList.toggle('hidden', mode !== 'hide_video_5');
    document.getElementById('config-hv6')?.classList.toggle('hidden', mode !== 'hide_video_6');
    document.getElementById('config-hv7')?.classList.toggle('hidden', mode !== 'hide_video_7');
    document.getElementById('config-himg1')?.classList.toggle('hidden', mode !== 'hide_image_1');
    document.getElementById('config-himg2')?.classList.toggle('hidden', mode !== 'hide_image_2');
    document.getElementById('config-media-tools')?.classList.toggle('hidden', mode !== 'media_tools');
    syncSharedHV2Presentation(mode);

    // Visual noise is shared by all video modes, including HV4.
    mountVisualNoisePanel(mode);
    mountMetadataPanel(mode);

    // Common users keep the same optional audio layer in HV2 and HV7.
    // Image modes do not expose audio or metadata in the simplified UI.
    if (PublicModeAvailability.showsSharedAudio(mode, window.CURRENT_USER)) showSection('audio-section');
    else hideSection('audio-section');
    if (PublicModeAvailability.showsMetadata(
        mode,
        window.CURRENT_USER,
        MetadataControls.isMetadataAvailableForMode(mode),
    )) {
        showSection('metadata-section');
        syncMetadataPresentation();
    } else hideSection('metadata-section');

    // Update time estimate
    updateTimeEstimate();
}

// Called when processing completes
function onProcessingComplete(jobId) {
    // Calculate elapsed time
    APP_STATE.processingEndTime = Date.now();
    if (APP_STATE.processingStartTime) {
        const elapsedMs = APP_STATE.processingEndTime - APP_STATE.processingStartTime;
        const elapsedSec = Math.round(elapsedMs / 1000);
        APP_STATE.processingElapsed = elapsedSec;
    }

    // Re-enable buttons
    resetProcessButtons();

    // Reset export UI for new result
    const btnExport = document.getElementById('btn-export');
    if (btnExport) {
        btnExport.classList.remove('downloaded');
        btnExport.innerHTML = 'Baixar Video Processado <span class="info-icon" data-tooltip="Baixa o video processado com as perturbacoes aplicadas.">i</span>';
    }
    const resSelect = document.getElementById('export-resolution');
    if (resSelect) resSelect.value = 'original';

    try {
        sessionStorage.setItem(LAST_COMPLETED_JOB_KEY, jobId);
    } catch (_error) {
        // Storage may be unavailable; the current result still works.
    }
    fetchAndDisplayResults(jobId);
}

function setHV7ResultPresentation(enabled) {
    document.getElementById('hv7-compact-result')?.classList.toggle('hidden', !enabled);
    ['results-mode-badge', 'media-result-report', 'processing-time-info', 'summary-container'].forEach(id => {
        document.getElementById(id)?.classList.toggle('hidden', enabled);
    });
    [
        '#results-section .comparison-container',
        '#results-section > .export-resolution-section',
        '#results-section > .export-buttons',
    ].forEach(selector => document.querySelector(selector)?.classList.toggle('hidden', enabled));
}

function renderHV7Result(jobId, results) {
    const container = document.getElementById('hv7-compact-result');
    if (!container) return;
    container.innerHTML = HV7.renderResult(jobId, results);
    if (window.CURRENT_USER?.role === 'admin') {
        const diagnostics = document.createElement('details');
        diagnostics.className = 'hv7-result-diagnostics';
        diagnostics.innerHTML = `<summary>Detalhes técnicos</summary><div>${MediaResultReport.render(results, 'admin', { jobId })}</div>`;
        container.appendChild(diagnostics);
    }
}

function renderCommonResult(jobId, results) {
    const container = document.getElementById('user-compact-result');
    if (!container) return;
    const partial = results?.delivery_status === 'partial_success';
    const isImage = !!results?.is_image;
    const encodedJob = encodeURIComponent(String(jobId));
    const variations = Array.isArray(results?.variations)
        ? results.variations.filter(item => item.state === 'completed' && item.artifact_id)
        : [];
    const variationLinks = variations.map(item => (
        `<a href="/api/export/${encodedJob}/variations/${encodeURIComponent(item.artifact_id)}" target="_blank" rel="noopener">${escapeBatchHTML(item.filename || item.label || 'Baixar variação')}</a>`
    ));
    if (results?.variation_summary?.bundle_state === 'completed') {
        variationLinks.unshift(`<a href="/api/export/${encodedJob}/variations.zip" target="_blank" rel="noopener">Baixar vídeo-base e variações</a>`);
    }
    container.innerHTML = `
        <div class="hv7-result-success${partial ? ' hv7-result-success--partial' : ''}">
            <span aria-hidden="true">${partial ? '!' : '✓'}</span>
            <div><strong>${partial ? 'Entrega concluída parcialmente' : `${isImage ? 'Imagem' : 'Vídeo'} processado`}</strong>
            <small>${partial ? 'O arquivo-base está pronto, mas nem todos os ajustes puderam ser confirmados.' : 'O arquivo está pronto para baixar.'}</small></div>
        </div>
        <div class="hv7-result-actions"><a class="hv7-result-download hv7-result-download--base" href="/api/export/${encodedJob}" target="_blank" rel="noopener">Baixar ${isImage ? 'imagem' : 'vídeo'}</a></div>
        ${variationLinks.length ? `<div class="hv7-result-actions">${variationLinks.join('')}</div>` : ''}
    `;
}

async function fetchAndDisplayResults(jobId) {
    try {
        const response = await fetch(`/api/results/${jobId}`);
        const data = await response.json();

        if (data.status === 'completed' && data.results) {
            APP_STATE.jobId = jobId;
            try {
                sessionStorage.setItem(LAST_COMPLETED_JOB_KEY, jobId);
            } catch (_error) {
                // Storage may be unavailable; keep the in-memory result.
            }
            showSection('results-section');
            const resultMode = data.results.hide_mode || APP_STATE.hideMode;
            const resultsTitle = document.querySelector('#results-section > h2');

            if (window.CURRENT_USER?.role !== 'admin') {
                APP_STATE.isImageResult = !!data.results.is_image;
                if (resultsTitle) resultsTitle.textContent = APP_STATE.isImageResult ? '5. Imagem pronta' : '5. Vídeo pronto';
                renderCommonResult(jobId, data.results);
                const btnExport = document.getElementById('btn-export');
                if (btnExport && !btnExport.classList.contains('downloaded')) {
                    btnExport.innerHTML = APP_STATE.isImageResult
                        ? 'Baixar Imagem Processada'
                        : 'Baixar Vídeo Processado';
                }
                displayProcessingTimeInfo();
                return;
            }

            if (resultMode === 'hide_video_7') {
                APP_STATE.isImageResult = false;
                setHV7ResultPresentation(true);
                if (resultsTitle) resultsTitle.textContent = '5. Vídeo pronto';
                renderHV7Result(jobId, data.results);
                return;
            }
            setHV7ResultPresentation(false);

            // Remember whether this result is a still image (PNG) so the
            // export button knows to skip resolution and label it correctly.
            APP_STATE.isImageResult = !!data.results.is_image;

            // Show mode badge
            const badge = document.getElementById('results-mode-badge');
            if (badge) {
                const mode = data.results.hide_mode || APP_STATE.hideMode;
                if (mode === 'hide_image_1') {
                    badge.innerHTML = '<span class="badge badge-hv1">Hide Image 1 — Adversarial Perturbation</span>';
                } else if (mode === 'hide_image_2') {
                    badge.innerHTML = '<span class="badge badge-hv2">Hide Image 2 — Ataques Combinados</span>';
                } else if (mode === 'hide_video_1') {
                    badge.innerHTML = '<span class="badge badge-hv1">Hide Video 1 — Adversarial Perturbation</span>';
                } else if (mode === 'hide_video_3') {
                    badge.innerHTML = '<span class="badge badge-hv3">Hide Video 3 — Audio + OCR Attack</span>';
                } else if (mode === 'hide_video_6') {
                    badge.innerHTML = '<span class="badge badge-hv3">Hide Video 6 — Proteção por cobertura</span>';
                } else if (mode === 'hide_video_7') {
                    badge.innerHTML = '<span class="badge badge-hv3">Laboratório de áudio — CPU</span>';
                } else if (mode === 'media_tools') {
                    badge.innerHTML = '<span class="badge badge-hv2">Metadados + Ruído — sem modelos</span>';
                } else {
                    badge.innerHTML = '<span class="badge badge-hv2">Hide Video 2 — LSB Steganography</span>';
                }
            }

            // Resolution rescale is video-only; hide it for image results.
            const resWrap = document.getElementById('export-resolution')?.closest('.export-resolution-wrap')
                || document.getElementById('export-resolution');
            if (resWrap) resWrap.classList.toggle('hidden', APP_STATE.isImageResult);

            // Label the export button for the correct medium.
            const btnExport = document.getElementById('btn-export');
            if (btnExport && !btnExport.classList.contains('downloaded')) {
                const isAudioResult = (data.results.hide_mode || APP_STATE.hideMode) === 'hide_video_7' && data.results.media_kind === 'audio';
                btnExport.innerHTML = APP_STATE.isImageResult
                    ? 'Baixar Imagem Processada <span class="info-icon" data-tooltip="Baixa a imagem PNG com as perturbacoes aplicadas.">i</span>'
                    : isAudioResult
                        ? 'Baixar Áudio Processado <span class="info-icon" data-tooltip="Baixa o áudio processado e validado.">i</span>'
                        : 'Baixar Vídeo Processado <span class="info-icon" data-tooltip="Baixa o vídeo processado e validado.">i</span>';
            }

            const evidence = document.getElementById('media-result-report');
            if (evidence) evidence.innerHTML = MediaResultReport.render(
                data.results,
                window.CURRENT_USER?.role || 'user',
                { jobId },
            );

            const isStandaloneTool = resultMode === 'media_tools';
            if (resultsTitle) {
                resultsTitle.textContent = isStandaloneTool
                    ? '5. Arquivo processado'
                    : '5. Comparação: Humano vs. IA';
            }
            document.getElementById('summary-container')?.classList.toggle('hidden', isStandaloneTool);
            document.querySelector('#results-section .comparison-container')?.classList.toggle('hidden', isStandaloneTool);

            // Show processing time info
            displayProcessingTimeInfo();

            if (!isStandaloneTool) displayComparison(data.results);
        } else if (data.status === 'failed' || data.status === 'blocked') {
            alert(`Processamento falhou: ${safeDisplayError(data.error, 'Falha no processamento')}`);
        }
    } catch (err) {
        console.error('Error fetching results:', err);
    }
}

function displayProcessingTimeInfo() {
    const container = document.getElementById('processing-time-info');
    if (!container) return;

    const startTime = APP_STATE.processingStartTime;
    const endTime = APP_STATE.processingEndTime;
    const elapsedSec = APP_STATE.processingElapsed;

    if (!startTime || !endTime || elapsedSec == null) {
        container.classList.add('hidden');
        return;
    }

    const startDate = new Date(startTime);
    const endDate = new Date(endTime);

    const fmtTime = (d) => d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit', second: '2-digit' });

    // Format elapsed
    let elapsedStr;
    if (elapsedSec < 60) {
        elapsedStr = `${elapsedSec}s`;
    } else if (elapsedSec < 3600) {
        const m = Math.floor(elapsedSec / 60);
        const s = elapsedSec % 60;
        elapsedStr = s > 0 ? `${m}min ${s}s` : `${m}min`;
    } else {
        const h = Math.floor(elapsedSec / 3600);
        const m = Math.floor((elapsedSec % 3600) / 60);
        elapsedStr = m > 0 ? `${h}h ${m}min` : `${h}h`;
    }

    container.innerHTML = `
        <span>Inicio: ${fmtTime(startDate)}</span>
        <span>Fim: ${fmtTime(endDate)}</span>
        <span class="processing-time-elapsed">Duracao: ${elapsedStr}</span>
    `;
    container.classList.remove('hidden');
}
