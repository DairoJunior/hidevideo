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
    return Object.freeze({ badgeClass, summarizeWorkers, normalizeCapabilities, capabilityBadge });
});
