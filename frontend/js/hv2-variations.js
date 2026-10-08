(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.HV2Variations = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    const CATALOG = Object.freeze([
        ['sutil_clean', 'Sutil Clean', 'geometria_cor'],
        ['warm_crop', 'Warm Crop', 'cor_quente'],
        ['cool_cinematic', 'Cool Cinematic', 'cor_fria'],
        ['vibrant_boost', 'Vibrant Boost', 'saturacao'],
        ['muted_fade', 'Muted Fade', 'composicao'],
        ['zoom_quente', 'Zoom Quente', 'cor_quente'],
        ['cinza_suave', 'Cinza Suave', 'monocromatico'],
        ['reframe_lateral', 'Reframe Lateral', 'recomposicao'],
        ['sepia_leve', 'Sépia Leve', 'tom_sepia'],
        ['neon_pop', 'Neon Pop', 'alta_vibracao'],
        ['foco_central', 'Foco Central', 'blur_artistico'],
        ['gelo', 'Gelo', 'cor_fria'],
        ['dark_moody', 'Dark Moody', 'dark'],
        ['retro_vhs', 'Retrô VHS', 'retro'],
        ['limpo_pro', 'Limpo Pro', 'limpeza'],
        ['capa_estatica', 'Capa Estática', 'especial'],
        ['blur_entrada', 'Blur de Entrada', 'especial'],
    ].map(([id, label, category]) => Object.freeze({ id, label, category })));
    const CATALOG_IDS = new Set(CATALOG.map(item => item.id));
    const MODES = new Set(['none', 'manual', 'automatic']);

    function defaultState() {
        return Object.freeze({ mode: 'none', templateIds: Object.freeze([]), automaticCount: 1 });
    }

    function makeState(mode, templateIds, automaticCount) {
        return Object.freeze({
            mode,
            templateIds: Object.freeze([...templateIds]),
            automaticCount,
        });
    }

    function selectMode(state, mode) {
        if (!MODES.has(mode)) throw new Error('Modo de variação inválido.');
        if (mode === 'manual') return makeState(mode, state.templateIds || [], 1);
        if (mode === 'automatic') return makeState(mode, [], state.automaticCount || 1);
        return defaultState();
    }

    function toggleTemplate(state, id) {
        if (state.mode !== 'manual') throw new Error('Selecione o modo manual.');
        if (!CATALOG_IDS.has(id)) throw new Error('Variação de vídeo inválida.');
        const selected = [...state.templateIds];
        const index = selected.indexOf(id);
        if (index >= 0) selected.splice(index, 1);
        else {
            if (selected.length >= 5) throw new Error('Selecione até 5 variações por vídeo.');
            selected.push(id);
        }
        return makeState('manual', selected, state.automaticCount || 1);
    }

    function setAutomaticCount(state, count) {
        if (state.mode !== 'automatic') throw new Error('Selecione o modo automático.');
        const parsed = Number.parseInt(count, 10);
        if (!Number.isInteger(parsed) || parsed < 1 || parsed > 5) {
            throw new Error('Escolha entre 1 e 5 variações por vídeo.');
        }
        return makeState('automatic', [], parsed);
    }

    function validate(state) {
        if (!state || !MODES.has(state.mode)) return 'Selecione um modo de variação válido.';
        if (state.mode === 'manual') {
            if (!Array.isArray(state.templateIds) || state.templateIds.length < 1 || state.templateIds.length > 5) {
                return 'Selecione entre 1 e 5 variações.';
            }
            if (new Set(state.templateIds).size !== state.templateIds.length
                || !state.templateIds.every(id => CATALOG_IDS.has(id))) {
                return 'Revise as variações selecionadas.';
            }
        }
        if (state.mode === 'automatic'
            && (!Number.isInteger(state.automaticCount) || state.automaticCount < 1 || state.automaticCount > 5)) {
            return 'Escolha entre 1 e 5 variações por vídeo.';
        }
        return null;
    }

    function buildFields(state) {
        const error = validate(state);
        if (error) throw new Error(error);
        return {
            hv2_variation_mode: state.mode,
            hv2_variation_template_ids: state.mode === 'manual' ? [...state.templateIds] : [],
            hv2_variation_count: state.mode === 'automatic' ? state.automaticCount : 0,
        };
    }

    return {
        CATALOG,
        defaultState,
        selectMode,
        toggleTemplate,
        setAutomaticCount,
        validate,
        buildFields,
    };
}));
