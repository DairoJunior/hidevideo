(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.AdminModelControls = api;
})(typeof window !== 'undefined' ? window : globalThis, function () {
    function badgeClass(state) {
        return state === 'ready' || state === 'approved' ? 'on' : 'off';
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
    return Object.freeze({ badgeClass, summarizeWorkers });
});
