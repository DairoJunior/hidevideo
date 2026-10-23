const test = require('node:test');
const assert = require('node:assert/strict');

const BatchManifest = require('../frontend/js/batch-manifest.js');

function storageFixture() {
  const values = new Map();
  return {
    getItem: key => values.get(key) || null,
    setItem: (key, value) => values.set(key, value),
    removeItem: key => values.delete(key),
  };
}

test('batch manifest persists ten items without media bytes and keeps stable request keys', () => {
  const storage = storageFixture();
  const files = Array.from({ length: 10 }, (_, index) => ({
    videoId: `upload-${index}`, name: `video-${index}.mp4`, file: Buffer.from('media'),
  }));
  const created = BatchManifest.create(storage, 'hide_video_2', { hv2_variation_count: 5 }, files, 'batch-1');
  const restored = BatchManifest.load(storage);

  assert.equal(restored.items.length, 10);
  assert.deepEqual(restored, created);
  assert.ok(restored.items.every(item => item.requestKey.startsWith('batch-1:')));
  assert.doesNotMatch(JSON.stringify(restored), /media/);
});

test('submitted and completed items survive reload and are never submitted twice', () => {
  const storage = storageFixture();
  let manifest = BatchManifest.create(storage, 'hide_video_2', {}, [
    { videoId: 'a', name: 'a.mp4' }, { videoId: 'b', name: 'b.mp4' },
  ], 'batch-2');
  manifest = BatchManifest.markSubmitted(storage, manifest, 0, 'job-a');
  manifest = BatchManifest.markCompleted(storage, manifest, 0);

  const restored = BatchManifest.load(storage);
  assert.equal(BatchManifest.actionFor(restored.items[0]), 'fetch_result');
  assert.equal(BatchManifest.actionFor(restored.items[1]), 'submit');
  assert.equal(restored.items[0].jobId, 'job-a');
});

test('in-flight item resumes watching its existing job', () => {
  const storage = storageFixture();
  let manifest = BatchManifest.create(storage, 'hide_video_7', { hv7_lfe_gain_db: -18 }, [
    { videoId: 'a', name: 'a.mp4' },
  ], 'batch-3');
  manifest = BatchManifest.markSubmitted(storage, manifest, 0, 'job-a');

  const restored = BatchManifest.load(storage);
  assert.equal(BatchManifest.actionFor(restored.items[0]), 'watch');
  assert.equal(restored.config.hv7_lfe_gain_db, -18);
});
