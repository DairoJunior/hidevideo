(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.BatchManifest = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    const STORAGE_KEY = 'hidevideo:active-batch:v1';

    function save(storage, manifest) {
        storage.setItem(STORAGE_KEY, JSON.stringify(manifest));
        return manifest;
    }

    function create(storage, hideMode, config, files, batchId) {
        const id = String(batchId || (globalThis.crypto?.randomUUID?.() || `${Date.now()}`));
        return save(storage, {
            version: 1,
            batchId: id,
            hideMode: String(hideMode),
            config: JSON.parse(JSON.stringify(config || {})),
            createdAt: Date.now(),
            items: (files || []).map((item, index) => ({
                videoId: String(item.videoId || ''),
                name: String(item.name || `video-${index + 1}`),
                status: 'pending',
                jobId: null,
                requestKey: `${id}:${index + 1}`,
            })),
        });
    }

    function load(storage) {
        try {
            const parsed = JSON.parse(storage.getItem(STORAGE_KEY) || 'null');
            if (!parsed || parsed.version !== 1 || !Array.isArray(parsed.items)) return null;
            return parsed;
        } catch (_error) {
            return null;
        }
    }

    function update(storage, manifest, index, values) {
        const items = manifest.items.map((item, itemIndex) => (
            itemIndex === index ? { ...item, ...values } : item
        ));
        return save(storage, { ...manifest, items, updatedAt: Date.now() });
    }

    function markSubmitted(storage, manifest, index, jobId) {
        return update(storage, manifest, index, { status: 'processing', jobId: String(jobId) });
    }

    function markCompleted(storage, manifest, index) {
        return update(storage, manifest, index, { status: 'completed' });
    }

    function markFailed(storage, manifest, index, error) {
        return update(storage, manifest, index, { status: 'failed', error: String(error || 'Falhou') });
    }

    function actionFor(item) {
        if (item?.status === 'completed' && item.jobId) return 'fetch_result';
        if (item?.status === 'processing' && item.jobId) return 'watch';
        if (item?.status === 'pending') return 'submit';
        return 'none';
    }

    function clear(storage) {
        storage.removeItem(STORAGE_KEY);
    }

    return {
        STORAGE_KEY,
        create,
        load,
        save,
        markSubmitted,
        markCompleted,
        markFailed,
        actionFor,
        clear,
    };
}));
