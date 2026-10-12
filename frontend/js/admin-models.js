(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.AdminModelControls = api;
})(typeof window !== 'undefined' ? window : globalThis, function () {
    function badgeClass(state) {
        return state === 'ready' || state === 'approved' ? 'on' : 'off';
    }
    function normalizeCapabilities(items) {
        if (!Array.isArray(items)) return [];
        const limits = { id: 96, role: 32, provider: 64, model_id: 96, state: 32, reason: 96 };
        return items.filter(item => item && typeof item === 'object' && !Array.isArray(item))
            .map(item => Object.fromEntries(Object.entries(limits).map(([field, limit]) => [
                field, typeof item[field] === 'string' ? item[field].slice(0, limit) : '',
            ])));
    }
    function capabilityBadge(state) {
        if (state === 'ready') return 'on';
        if (state === 'optional') return 'neutral';
        return 'off';
    }
    function capabilityReason(reason) {
        const explanations = {
            no_ready_worker: 'nenhum worker persistente pronto; o RunPod serverless é confirmado no resultado de cada job (no_ready_worker)',
            runtime_not_integrated: 'runtime ainda não integrado (runtime_not_integrated)',
            runtime_dependency_missing: 'dependência de execução ausente (runtime_dependency_missing)',
            serverless_per_job_result: 'validador Serverless verificado no resultado de cada processamento (serverless_per_job_result)',
            artifact_missing: 'artefato ausente (artifact_missing)',
            capability_disabled: 'capacidade desativada (capability_disabled)',
        };
        return explanations[reason] || reason || '';
    }
    function releaseSummary(releases) {
        const active = Array.isArray(releases)
            ? releases.find(item => item && item.active)
            : null;
        if (!active) {
            return {
                text: 'Nenhuma release de modelos avançados ativa. HV2/HV7 básico continua disponível; opções Anti-OCR e Anti-Face permanecem indisponíveis.',
                state: 'warning',
            };
        }
        return {
            text: `Release ativa ${String(active.release || '')}: ${Number(active.artifact_count) || 0} artefatos.`,
            state: 'success',
        };
    }
    function summarizeWorkers(workers) {
        const grouped = {};
        (workers || []).forEach(item => {
            const id = item.worker_id || 'desconhecido';
            grouped[id] = grouped[id] || { worker_id: id, ready: 0, total: 0, state: 'ready' };
            grouped[id].total += 1;
            if (item.state === 'ready') grouped[id].ready += 1;
            else grouped[id].state = item.state || 'blocked';
        });
        return Object.values(grouped);
    }
    return Object.freeze({
        badgeClass, summarizeWorkers, normalizeCapabilities, capabilityBadge,
        capabilityReason, releaseSummary,
    });
});
