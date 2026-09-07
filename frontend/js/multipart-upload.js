(function (root) {
    'use strict';

    const DEFAULT_PART_SIZE = 16 * 1024 * 1024;
    const MIN_CONCURRENCY = 2;
    const INITIAL_CONCURRENCY = 4;
    const MAX_CONCURRENCY = 6;
    const STATE_VERSION = 1;

    class MultipartUploadError extends Error {
        constructor(message, status = 0) {
            super(message);
            this.name = 'MultipartUploadError';
            this.status = status;
            this.fallbackAllowed = status === 503;
        }
    }

    class AdaptiveConcurrency {
        constructor() {
            this.current = INITIAL_CONCURRENCY;
            this._stableParts = 0;
        }

        onThrottle() {
            this.current = Math.max(MIN_CONCURRENCY, Math.floor(this.current / 2));
            this._stableParts = 0;
        }

        onStablePart() {
            this._stableParts += 1;
            if (this._stableParts >= 3 && this.current < MAX_CONCURRENCY) {
                this.current += 1;
                this._stableParts = 0;
            }
        }
    }

    function fileFingerprint(file) {
        return `${file.name}|${file.size}|${file.lastModified || 0}|${file.type || ''}`;
    }

    function stateKey(file) {
        return `hidevideo.multipart.v${STATE_VERSION}.${encodeURIComponent(fileFingerprint(file))}`;
    }

    function randomId() {
        if (root.crypto && typeof root.crypto.randomUUID === 'function') {
            return root.crypto.randomUUID();
        }
        if (!root.crypto || typeof root.crypto.getRandomValues !== 'function') {
            throw new Error('Secure browser randomness is unavailable');
        }
        const bytes = new Uint8Array(32);
        root.crypto.getRandomValues(bytes);
        return Array.from(bytes, value => value.toString(16).padStart(2, '0')).join('');
    }

    async function jsonResponse(response) {
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            const detail = typeof data.detail === 'string' ? data.detail : `Falha no upload (${response.status})`;
            throw new MultipartUploadError(detail, response.status);
        }
        return data;
    }

    function createMultipartUploader(dependencies = {}) {
        const fetchImpl = dependencies.fetch || root.fetch.bind(root);
        const storage = dependencies.storage || root.sessionStorage;
        const sleep = dependencies.sleep || (ms => new Promise(resolve => setTimeout(resolve, ms)));

        async function putPart(part, body, policy) {
            let lastError;
            for (let attempt = 0; attempt < 3; attempt += 1) {
                try {
                    const response = await fetchImpl(part.url, {
                        method: 'PUT',
                        headers: { 'Content-Type': 'application/octet-stream' },
                        body,
                    });
                    if (!response.ok) {
                        const error = new MultipartUploadError(`Falha ao enviar parte ${part.part_number}`, response.status);
                        if (response.status === 429 || response.status >= 500) policy.onThrottle();
                        throw error;
                    }
                    const etag = response.headers.get('ETag') || response.headers.get('etag');
                    if (!etag) throw new MultipartUploadError('R2 não retornou o ETag da parte', 502);
                    policy.onStablePart();
                    return etag.replace(/^"|"$/g, '');
                } catch (error) {
                    lastError = error;
                    if (error.status === 401 || error.status === 403 || error.status === 400) throw error;
                    policy.onThrottle();
                    if (attempt < 2) {
                        const jitter = Math.floor(Math.random() * 250);
                        await sleep((2 ** attempt) * 500 + jitter);
                    }
                }
            }
            throw lastError;
        }

        async function upload(file, options = {}) {
            const onProgress = options.onProgress || (() => {});
            const signal = options.signal;
            const key = stateKey(file);
            let saved;
            try {
                saved = JSON.parse(storage && storage.getItem(key) || 'null');
            } catch (_) {
                saved = null;
            }
            if (saved && saved.fingerprint !== fileFingerprint(file)) saved = null;
            const idempotencyKey = saved && saved.idempotencyKey || randomId();
            const kind = file.type === 'image/jpeg' || file.type === 'image/png' ? 'image' : 'video';
            const started = await jsonResponse(await fetchImpl('/api/multipart/start', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    filename: file.name,
                    size: file.size,
                    media_type: file.type || 'application/octet-stream',
                    kind,
                    idempotency_key: idempotencyKey,
                }),
                signal,
            }));

            const partSize = started.part_size || DEFAULT_PART_SIZE;
            const completed = new Map((started.completed_parts || []).map(part => [
                Number(part.part_number), String(part.etag).replace(/^"|"$/g, ''),
            ]));
            const state = {
                version: STATE_VERSION,
                fingerprint: fileFingerprint(file),
                filename: file.name,
                size: file.size,
                lastModified: file.lastModified || 0,
                uploadId: started.upload_id,
                idempotencyKey,
                completedParts: Object.fromEntries(completed),
            };
            if (storage) storage.setItem(key, JSON.stringify(state));

            const expectedParts = started.expected_parts || Math.ceil(file.size / partSize);
            const missing = [];
            for (let number = 1; number <= expectedParts; number += 1) {
                if (!completed.has(number)) missing.push(number);
            }
            if (missing.length) {
                const signed = await jsonResponse(await fetchImpl(
                    `/api/multipart/${started.upload_id}/parts/sign`,
                    {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ part_numbers: missing }),
                        signal,
                    },
                ));
                const byNumber = new Map(signed.parts.map(part => [Number(part.part_number), part]));
                const queue = [...missing];
                const policy = new AdaptiveConcurrency();
                const workers = Array.from({ length: policy.current }, async () => {
                    while (queue.length) {
                        if (signal && signal.aborted) throw new DOMException('Upload cancelado', 'AbortError');
                        const number = queue.shift();
                        const start = (number - 1) * partSize;
                        const end = Math.min(start + partSize, file.size);
                        const signedPart = byNumber.get(number);
                        if (!signedPart) throw new MultipartUploadError(`Autorização ausente para parte ${number}`, 502);
                        const etag = await putPart(signedPart, file.slice(start, end), policy);
                        completed.set(number, etag);
                        state.completedParts[String(number)] = etag;
                        if (storage) storage.setItem(key, JSON.stringify(state));
                        const uploadedBytes = [...completed.keys()].reduce((total, partNumber) => {
                            const partStart = (partNumber - 1) * partSize;
                            return total + Math.min(partSize, file.size - partStart);
                        }, 0);
                        onProgress({
                            uploadedBytes,
                            totalBytes: file.size,
                            percent: file.size ? (uploadedBytes / file.size) * 100 : 100,
                            activeParts: policy.current,
                            phase: 'uploading',
                        });
                    }
                });
                await Promise.all(workers);
            }

            const parts = [...completed.entries()]
                .map(([part_number, etag]) => ({ part_number, etag }))
                .sort((a, b) => a.part_number - b.part_number);
            onProgress({ uploadedBytes: file.size, totalBytes: file.size, percent: 100,
                activeParts: 0, phase: 'finalizing' });
            const result = await jsonResponse(await fetchImpl(
                `/api/multipart/${started.upload_id}/complete`,
                {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ parts }),
                    signal,
                },
            ));
            if (storage) storage.removeItem(key);

            // Completion assembles the object; a worker then inspects it. The
            // upload is not usable until that verdict lands, so wait for it
            // here rather than letting the caller submit a file nothing has
            // looked at.
            if (result.state === 'uploaded_unverified') {
                return await waitForValidation(started.upload_id, result, signal, onProgress);
            }
            return result;
        }

        /** Poll until the upload is accepted or rejected. */
        async function waitForValidation(uploadId, completion, signal, onProgress) {
            const deadline = Date.now() + VALIDATION_TIMEOUT_MS;
            let delay = 500;

            while (Date.now() < deadline) {
                if (signal && signal.aborted) throw new Error('Upload cancelado');
                onProgress({ uploadedBytes: completion.size, totalBytes: completion.size,
                    percent: 100, activeParts: 0, phase: 'validating' });

                await new Promise(resolve => setTimeout(resolve, delay));
                // Back off gently: most files are accepted on the first or
                // second look, and a large video takes a while to download and
                // probe.
                delay = Math.min(delay * 1.5, 4000);

                const status = await jsonResponse(await fetchImpl(
                    `/api/multipart/${uploadId}`, { signal }));

                if (status.state === 'available') {
                    return { ...completion, state: 'available',
                        media_info: status.media_info || completion.media_info || null };
                }
                if (status.state === 'rejected' || status.state === 'deleted') {
                    throw new Error(status.validation_error
                        || 'O arquivo foi recusado na verificação.');
                }
            }
            throw new Error('A verificação do arquivo demorou demais. Tente novamente.');
        }

        return { upload };
    }

    // How long to wait for a verdict before giving up. Generous: a 300 MiB
    // video has to be downloaded and probed by a worker that may be starting
    // cold.
    const VALIDATION_TIMEOUT_MS = 5 * 60 * 1000;

    async function uploadWithDirectFallback(directUpload, legacyUpload) {
        try {
            return await directUpload();
        } catch (error) {
            if (error && error.status === 503) return legacyUpload();
            throw error;
        }
    }

    async function runBounded(items, limit, task) {
        const values = Array.from(items);
        const results = new Array(values.length);
        let next = 0;
        const workerCount = Math.max(1, Math.min(Number(limit) || 1, values.length || 1));
        const workers = Array.from({ length: workerCount }, async () => {
            while (true) {
                const index = next;
                next += 1;
                if (index >= values.length) return;
                results[index] = await task(values[index], index);
            }
        });
        await Promise.all(workers);
        return results;
    }

    const api = {
        AdaptiveConcurrency,
        MultipartUploadError,
        createMultipartUploader,
        fileFingerprint,
        uploadWithDirectFallback,
        runBounded,
    };
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    root.HideVideoMultipart = api;
})(typeof globalThis !== 'undefined' ? globalThis : window);
