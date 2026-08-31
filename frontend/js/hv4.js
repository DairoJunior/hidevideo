(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.HV4 = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    function buildHV4Fields(values) {
        return {
            hv4_target_text: String(values.targetText || '').trim(),
            hv4_language: String(values.language || 'pt').trim().toLowerCase(),
            hv4_model: 'base',
            hv4_primary_asr: 'whisper',
            hv4_validation_asr: ['whisper', 'xlsr'],
            hv4_epsilon: Number(values.epsilon),
            hv4_steps: Number.parseInt(values.steps, 10),
        };
    }

    function buildHV4Request(videoId, executionRoute, config) {
        const sharedKeys = new Set([
            'visual_noise_enabled',
            'visual_noise_type',
            'visual_noise_intensity',
            'metadata_clean',
            'metadata_mode',
        ]);
        const fields = Object.fromEntries(
            Object.entries(config || {}).filter(([key]) => (
                key.startsWith('hv4_') || sharedKeys.has(key)
            )),
        );
        return {
            ...fields,
            video_id: String(videoId),
            hide_mode: 'hide_video_4',
            execution_route: String(executionRoute || 'auto'),
        };
    }

    function validateHV4Config(config) {
        if (!String(config.hv4_target_text || '').trim()) {
            return 'Informe o Texto B para executar o experimento local.';
        }
        if (!/^[a-z]{2,3}$/.test(config.hv4_language || '')) {
            return 'Selecione um idioma disponível no catálogo.';
        }
        if (config.hv4_model !== 'base') {
            return 'O HV4 usa Whisper Base como modelo principal.';
        }
        if (!Number.isFinite(config.hv4_epsilon) || config.hv4_epsilon < 0.003 || config.hv4_epsilon > 0.05) {
            return 'A intensidade HV4 deve ficar entre 0.003 e 0.05.';
        }
        if (!Number.isInteger(config.hv4_steps) || config.hv4_steps < 20 || config.hv4_steps > 500) {
            return 'Os passos HV4 devem ficar entre 20 e 500.';
        }
        return null;
    }

    function buildHV4Summary(result) {
        const matched = Boolean(result && result.target_matched);
        return [
            { label: 'Texto B', value: String(result?.target_text || '—'), tone: '' },
            { label: 'ASR original', value: String(result?.original_transcript || '—'), tone: '' },
            { label: 'ASR processado', value: String(result?.adversarial_transcript || '—'), tone: matched ? 'success' : 'warning' },
            { label: 'Alvo local exato', value: matched ? 'Sim' : 'Não', tone: matched ? 'success' : 'warning' },
            { label: 'SNR', value: result?.snr_db == null ? '—' : `${result.snr_db} dB`, tone: '' },
            { label: 'L∞', value: result?.linf == null ? '—' : String(result.linf), tone: '' },
        ];
    }

    function buildHV4Rows(result, isAdmin = false) {
        const evaluations = result?.asr_evaluations || {};
        const rows = ['whisper', 'xlsr'].map(id => {
            const item = evaluations[id] || {};
            const available = item.status === 'validated';
            return {
                id,
                model: id === 'whisper' ? 'Whisper Base' : 'Wav2Vec2/XLS-R CTC',
                exact: available ? Boolean(item.exact) : null,
                similarity: available && Number.isFinite(Number(item.similarity)) ? Math.round(Number(item.similarity) * 100) : null,
                status: item.status || 'unavailable',
            };
        });
        const technicalDetails = isAdmin ? {
            target: result?.target_text || '',
            original_transcript: result?.original_transcript || '',
            final_transcript: result?.adversarial_transcript || '',
            snr_db: result?.snr_db,
            linf: result?.linf,
            windows: result?.target_plan || [],
        } : null;
        return { rows, technicalDetails };
    }

    return { buildHV4Fields, buildHV4Request, buildHV4Rows, buildHV4Summary, validateHV4Config };
}));
