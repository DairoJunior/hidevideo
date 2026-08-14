const test = require('node:test');
const assert = require('node:assert/strict');

const {
    AdaptiveConcurrency,
    createMultipartUploader,
    fileFingerprint,
    uploadWithDirectFallback,
    runBounded,
} = require('../frontend/js/multipart-upload.js');


function responseJson(status, data, headers = {}) {
    return new Response(JSON.stringify(data), {
        status,
        headers: { 'Content-Type': 'application/json', ...headers },
    });
}


function videoFile(size) {
    const blob = new Blob([new Uint8Array(size)], { type: 'video/mp4' });
    Object.defineProperties(blob, {
        name: { value: 'movie.mp4' },
        lastModified: { value: 123456789 },
    });
    return blob;
}


test('adaptive concurrency starts at four, backs off to two, and never exceeds six', () => {
    const policy = new AdaptiveConcurrency();
    assert.equal(policy.current, 4);
    policy.onThrottle();
    assert.equal(policy.current, 2);
    for (let i = 0; i < 12; i++) policy.onStablePart();
    assert.equal(policy.current, 6);
    for (let i = 0; i < 12; i++) policy.onStablePart();
    assert.equal(policy.current, 6);
});


test('multipart uploads 16 MiB slices with at most four initial requests and ordered completion', async () => {
    const partSize = 16 * 1024 * 1024;
    const file = videoFile(partSize * 4 + 1);
    let active = 0;
    let maximumActive = 0;
    let completionParts;

    const fakeFetch = async (url, options = {}) => {
        if (url === '/api/multipart/start') {
            return responseJson(200, {
                upload_id: 'upload-1', part_size: partSize,
                expected_parts: 5, completed_parts: [], state: 'multipart_uploading',
            });
        }
        if (url === '/api/multipart/upload-1/parts/sign') {
            const requested = JSON.parse(options.body).part_numbers;
            return responseJson(200, {
                parts: requested.map(number => ({
                    part_number: number,
                    url: `https://r2.example/part-${number}`,
                    expires_in: 1800,
                })),
            });
        }
        if (String(url).startsWith('https://r2.example/part-')) {
            active += 1;
            maximumActive = Math.max(maximumActive, active);
            await new Promise(resolve => setTimeout(resolve, 5));
            active -= 1;
            const number = Number(String(url).split('-').pop());
            return new Response('', { status: 200, headers: { ETag: `etag-${number}` } });
        }
        if (url === '/api/multipart/upload-1/complete') {
            completionParts = JSON.parse(options.body).parts;
            return responseJson(200, { upload_id: 'upload-1', state: 'available', size: file.size });
        }
        throw new Error(`unexpected request ${url}`);
    };

    const progress = [];
    const result = await createMultipartUploader({ fetch: fakeFetch }).upload(file, {
        onProgress: event => progress.push(event),
    });

    assert.equal(result.state, 'available');
    assert.ok(maximumActive <= 4, `maximum active requests was ${maximumActive}`);
    assert.deepEqual(completionParts.map(part => part.part_number), [1, 2, 3, 4, 5]);
    assert.equal(progress.at(-1).uploadedBytes, file.size);
    assert.equal(progress.at(-1).percent, 100);
});


test('resume state contains control metadata and never media bytes', async () => {
    const saved = new Map();
    const history = [];
    const storage = {
        getItem: key => saved.get(key) || null,
        setItem: (key, value) => { saved.set(key, value); history.push(value); },
        removeItem: key => saved.delete(key),
    };
    const file = videoFile(20);
    const uploader = createMultipartUploader({
        storage,
        fetch: async (url, options = {}) => {
            if (url === '/api/multipart/start') {
                return responseJson(200, {
                    upload_id: 'upload-2', part_size: 16, expected_parts: 2,
                    completed_parts: [{ part_number: 1, etag: 'done', size: 16 }],
                    state: 'multipart_uploading',
                });
            }
            if (url.endsWith('/parts/sign')) {
                return responseJson(200, { parts: [{
                    part_number: 2, url: 'https://r2.example/part-2', expires_in: 1800,
                }] });
            }
            if (String(url).startsWith('https://r2.example/')) {
                return new Response('', { status: 200, headers: { ETag: 'etag-2' } });
            }
            return responseJson(200, { upload_id: 'upload-2', state: 'available', size: 20 });
        },
    });

    await uploader.upload(file);

    const serialized = history.join('');
    assert.equal(serialized.includes('Uint8Array'), false);
    assert.equal(serialized.includes('data:'), false);
    assert.equal(serialized.includes('movie.mp4'), true);
    assert.equal(typeof fileFingerprint(file), 'string');
});


test('authentication and validation failures are surfaced instead of falling back', async () => {
    const uploader = createMultipartUploader({
        fetch: async () => responseJson(401, { detail: 'Sessao expirada' }),
    });
    await assert.rejects(
        uploader.upload(videoFile(10)),
        error => error.status === 401 && error.fallbackAllowed === false,
    );
});


test('legacy transport is used only when direct storage is explicitly unavailable', async () => {
    let legacyCalls = 0;
    const unavailable = Object.assign(new Error('offline'), { status: 503 });
    const result = await uploadWithDirectFallback(
        () => Promise.reject(unavailable),
        () => { legacyCalls += 1; return Promise.resolve('legacy'); },
    );
    assert.equal(result, 'legacy');
    assert.equal(legacyCalls, 1);

    const unauthorized = Object.assign(new Error('expired'), { status: 401 });
    await assert.rejects(
        uploadWithDirectFallback(
            () => Promise.reject(unauthorized),
            () => { legacyCalls += 1; return Promise.resolve('wrong'); },
        ),
        error => error.status === 401,
    );
    assert.equal(legacyCalls, 1);
});


test('batch scheduler runs no more than two files concurrently', async () => {
    let active = 0;
    let maximum = 0;
    const results = await runBounded([1, 2, 3, 4, 5], 2, async value => {
        active += 1;
        maximum = Math.max(maximum, active);
        await new Promise(resolve => setTimeout(resolve, 3));
        active -= 1;
        return value * 2;
    });
    assert.equal(maximum, 2);
    assert.deepEqual(results, [2, 4, 6, 8, 10]);
});
