const test = require('node:test');
const assert = require('node:assert/strict');

const MediaResultReport = require('../frontend/js/media-result-report.js');

const result = {
  hide_mode: 'hide_video_7',
  validation: { duration: 4.2, audio_streams: 2, channels: [1, 1], decodable: true },
  hv7: {
    execution: { cpu_only: true, device: 'cpu' },
    audio: { profile: 'balanced', modes: ['noise', 'jitter'], seed: 42 },
    ab_manifest: { layout: 'dual_track', downmix_warning: true },
  },
};

test('user report shows observed evidence without technical transform IDs', () => {
  const html = MediaResultReport.render(result, 'user');
  assert.match(html, /2 faixas/);
  assert.match(html, /CPU/);
  assert.doesNotMatch(html, /noise|jitter|seed/i);
});

test('admin report includes reproducibility diagnostics', () => {
  const html = MediaResultReport.render(result, 'admin');
  assert.match(html, /noise/);
  assert.match(html, /42/);
  assert.match(html, /dual_track/);
});
