(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.HV7 = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    const SHARED_HV2_KEYS = new Set([
        'hv2_robustness',
        'hv2_variation_mode',
        'hv2_variation_template_ids',
        'hv2_variation_count',
        'lsb_mode',
        'lsb_intensity',
        'lsb_affect_bits',
        'visual_noise_enabled',
        'visual_noise_type',
        'visual_noise_intensity',
        'audio_perturb',
        'audio_intensity',
        'audio_mode',
        'metadata_clean',
        'metadata_mode',
        'metadata_seed',
        'metadata_include_location',
        'ocr_attack',
        'lambda_ocr',
        'ocr_feature_weight',
        'face_attack',
        'face_validation',
        'lambda_face',
        'face_feature_weight',
        'face_mode',
        'face_reference_id',
        'face_ensemble',
        'face_freq_attack',
        'face_makeup_attack',
    ]);

    function createState() {
        return { upload: null, gainDb: -18 };
    }

    function normalizeGainDb(value) {
        const parsed = Number(value);
        if (!Number.isFinite(parsed)) return -18;
        return Math.max(-48, Math.min(0, Math.round(parsed)));
    }

    function setAudioUpload(state, upload) {
        return {
            ...state,
            upload: upload ? {
                uploadId: String(upload.uploadId || ''),
                filename: String(upload.filename || ''),
                status: String(upload.status || 'available'),
            } : null,
        };
    }

    function buildHV7Fields(state, hv2Fields, isAdmin) {
        const shared = Object.fromEntries(
            Object.entries(hv2Fields || {}).filter(([key]) => SHARED_HV2_KEYS.has(key)),
        );
        return {
            ...shared,
            hv7_audio_upload_id: String(state?.upload?.uploadId || ''),
            hv7_lfe_gain_db: normalizeGainDb(state?.gainDb),
        };
    }

    function buildHV7Request(mediaId, executionRoute, fields) {
        const allowed = Object.fromEntries(
            Object.entries(fields || {}).filter(([key]) => (
                key === 'hv7_audio_upload_id'
                || key === 'hv7_lfe_gain_db'
                || SHARED_HV2_KEYS.has(key)
            )),
        );
        return {
            video_id: String(mediaId),
            hide_mode: 'hide_video_7',
            execution_route: String(executionRoute || 'auto'),
            ...allowed,
        };
    }

    function validate(state) {
        if (state?.upload?.status === 'uploading') return 'Aguarde o upload do MP3 concluir.';
        if (!state?.upload?.uploadId) return 'Envie um arquivo MP3 para usar o Hide Audio.';
        if (state.upload.status !== 'available') return 'Aguarde o upload do MP3 concluir.';
        if (!String(state.upload.filename || '').toLowerCase().endsWith('.mp3')) {
            return 'O Hide Audio aceita somente arquivos MP3.';
        }
        return null;
    }

    function createUploadController({ uploadFile, onChange = () => {} }) {
        let state = createState();
        let revision = 0;
        const publish = next => { state = next; onChange(state); };
        return {
            getState: () => state,
            setGain: gainDb => publish({
                ...state,
                gainDb: normalizeGainDb(gainDb),
            }),
            remove: () => { revision += 1; publish(setAudioUpload(state, null)); },
            async selectFile(file) {
                if (!String(file?.name || '').toLowerCase().endsWith('.mp3')) {
                    throw new Error('O Hide Audio aceita somente arquivos MP3.');
                }
                if (!(file.size > 0) || file.size > 300 * 1024 * 1024) {
                    throw new Error('Envie um MP3 não vazio de até 300 MB.');
                }
                const current = ++revision;
                publish(setAudioUpload(state, {
                    uploadId: '', filename: file.name, status: 'uploading',
                }));
                try {
                    const result = await uploadFile(file);
                    if (current !== revision) return;
                    if (!result?.videoId) {
                        throw new Error('O upload do MP3 não retornou um identificador.');
                    }
                    publish(setAudioUpload(state, {
                        uploadId: result.videoId, filename: file.name, status: 'available',
                    }));
                } catch (error) {
                    if (current !== revision) return;
                    publish(setAudioUpload(state, {
                        uploadId: '', filename: file.name, status: 'failed',
                    }));
                    throw error;
                }
            },
        };
    }

    function estimateHV7Time(values) {
        const duration = Math.max(1, Number(values?.durationSec) || 1);
        const variations = Math.max(0, Math.min(5, Number(values?.variationCount) || 0));
        const visualBase = Math.max(35, duration * 2.1);
        const hideAudio = Math.max(8, duration * 0.2);
        const perVariation = Math.max(30, duration * 2.6) + hideAudio;
        const total = visualBase + hideAudio + variations * perVariation;
        return {
            minSec: Math.max(10, Math.ceil(total * 0.9)),
            maxSec: Math.max(20, Math.ceil(total * 1.8)),
            perMediaSec: Math.ceil(total),
        };
    }

    function escapeHTML(value) {
        return String(value == null ? '' : value)
            .replaceAll('&', '&amp;')
            .replaceAll('<', '&lt;')
            .replaceAll('>', '&gt;')
            .replaceAll('"', '&quot;')
            .replaceAll("'", '&#039;');
    }

    function renderResult(jobId, results) {
        const encodedJob = encodeURIComponent(String(jobId));
        const variations = Array.isArray(results?.variations) ? results.variations : [];
        const rows = variations.map(item => {
            const label = escapeHTML(item.filename || item.label || `Variação ${item.index || ''}`);
            if (item.state !== 'completed' || !item.artifact_id) {
                return `<li class="hv7-result-variation hv7-result-variation--failed"><span>${label}</span><strong>Não concluída</strong></li>`;
            }
            const artifact = encodeURIComponent(String(item.artifact_id));
            return `<li class="hv7-result-variation"><span>${label}</span><a href="/api/export/${encodedJob}/variations/${artifact}" target="_blank" rel="noopener">Baixar</a></li>`;
        }).join('');
        const bundle = results?.variation_summary?.bundle_state === 'completed'
            ? `<a class="hv7-result-download hv7-result-download--bundle" href="/api/export/${encodedJob}/variations.zip" target="_blank" rel="noopener">Baixar todos</a>`
            : '';
        const partial = results?.delivery_status === 'partial_success';
        const title = partial ? 'Entrega concluída parcialmente' : 'Vídeo processado com sucesso';
        const detail = partial
            ? 'O vídeo-base está pronto, mas uma ou mais variações ou o pacote não foram concluídos.'
            : 'O arquivo-base e as variações concluídas estão prontos.';
        return `
            <div class="hv7-result-success${partial ? ' hv7-result-success--partial' : ''}" role="status">
                <span aria-hidden="true">${partial ? '!' : '✓'}</span>
                <div><strong>${title}</strong><small>${detail}</small></div>
            </div>
            <div class="hv7-result-actions">
                <a class="hv7-result-download hv7-result-download--base" href="/api/export/${encodedJob}" target="_blank" rel="noopener">Baixar vídeo</a>
                ${bundle}
            </div>
            ${rows ? `<ul class="hv7-result-variations">${rows}</ul>` : ''}
        `;
    }

    return {
        createState,
        normalizeGainDb,
        createUploadController,
        setAudioUpload,
        buildHV7Fields,
        buildHV7Request,
        validate,
        validateHV7Config: validate,
        estimateHV7Time,
        renderResult,
    };
}));
