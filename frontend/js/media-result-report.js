(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.MediaResultReport = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    function escapeHTML(value) {
        return String(value == null ? '' : value)
            .replaceAll('&', '&amp;').replaceAll('<', '&lt;')
            .replaceAll('>', '&gt;').replaceAll('"', '&quot;').replaceAll("'", '&#039;');
    }

    function render(result, role) {
        if (!result || typeof result !== 'object') return '';
        const validation = result.validation || {};
        const hv7 = result.hv7 || {};
        const execution = hv7.execution || result.execution || {};
        const audio = hv7.audio || {};
        const manifest = hv7.ab_manifest || {};
        const streams = Number(validation.audio_streams || 0);
        const duration = Number(validation.duration || validation.duration_sec || 0);
        const isAdmin = role === 'admin';
        const status = validation.decodable === false ? 'Requer revisão' : 'Validado';
        const details = [
            `<span class="result-evidence__item"><strong>${escapeHTML(status)}</strong><small>arquivo decodificável</small></span>`,
            `<span class="result-evidence__item"><strong>${duration > 0 ? `${duration.toFixed(1)} s` : 'Concluído'}</strong><small>duração observada</small></span>`,
            `<span class="result-evidence__item"><strong>${streams} ${streams === 1 ? 'faixa' : 'faixas'}</strong><small>áudio preservado</small></span>`,
            `<span class="result-evidence__item"><strong>${execution.cpu_only || execution.device === 'cpu' ? 'CPU' : 'Local'}</strong><small>rota executada</small></span>`,
        ];
        if (manifest.downmix_warning) {
            details.push('<span class="result-evidence__warning">A comparação A/B pode ser reduzida a estéreo por alguns reprodutores.</span>');
        }
        if (isAdmin) {
            const modes = Array.isArray(audio.modes) ? audio.modes.join(', ') : audio.modes;
            details.push(`<span class="result-evidence__admin"><strong>Diagnóstico técnico</strong><small>profile=${escapeHTML(audio.profile)}; modes=${escapeHTML(modes)}; seed=${escapeHTML(audio.seed)}; layout=${escapeHTML(manifest.layout)}</small></span>`);
        }
        return `<section class="result-evidence" aria-label="Evidências do processamento"><h3>Resultado observado</h3><div class="result-evidence__grid">${details.join('')}</div></section>`;
    }

    return { render };
}));
