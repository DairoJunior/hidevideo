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

test('standalone tools report describes only metadata and pixel noise', () => {
  const html = MediaResultReport.render({
    hide_mode: 'media_tools',
    media_kind: 'image',
    model_processing: false,
    metadata: { enabled: true, success: true, mode: 'simulate_iphone' },
    visual_noise: { enabled: true, type: 'gaussian', intensity: 0.35 },
  }, 'admin');
  assert.match(html, /Sem modelos/);
  assert.match(html, /Perfil iPhone simulado/);
  assert.match(html, /Gaussiano/);
  assert.doesNotMatch(html, /faixas|áudio preservado/);
});

test('legacy video report does not claim zero audio tracks when validation count is absent', () => {
  const html = MediaResultReport.render({
    hide_mode: 'hide_video_2',
    video_info: { duration_sec: 11.1 },
    attack_config: { audio_perturb: true },
  }, 'admin');

  assert.match(html, /11\.1 s/);
  assert.match(html, /Conforme a origem/);
  assert.doesNotMatch(html, />0 faixas</);
  assert.doesNotMatch(html, /profile=; modes=; seed=; layout=/);
});

test('HV2 report describes measured delivery instead of claiming unverified success', () => {
  const result = {
    hide_mode: 'hide_video_2',
    delivery_validation: {
      technical_status: 'passed',
      duration_sec: 8.4,
      audio_expected: true,
      audio_preserved: true,
      effect_status: 'degraded',
      effect_survived: true,
      lsb_retention_ratio: 0.63,
      mean_absolute_delta: 1.25,
      psnr_db: 46.2,
    },
  };

  const userHtml = MediaResultReport.render(result, 'user');
  const adminHtml = MediaResultReport.render(result, 'admin');

  assert.match(userHtml, /Arquivo validado/);
  assert.match(userHtml, /Ajuste parcialmente preservado/);
  assert.doesNotMatch(userHtml, /LSB|0\.63|PSNR/i);
  assert.match(adminHtml, /LSB retention=63\.0%/);
  assert.match(adminHtml, /PSNR=46\.2 dB/);
});

test('independent face validation is visible only in the admin report', () => {
  const measured = {
    hide_mode: 'hide_video_2',
    delivery_validation: { effect_status: 'retained' },
    model_validation: {
      face_validator: {
        status: 'completed', reason: '', model_id: 'insightface/antelopev2',
        comparison_outcome: 'measured', sampled_frames: 8,
        comparable_faces: 6, mean_cosine_similarity: 0.42,
      },
    },
  };

  const userHtml = MediaResultReport.render(measured, 'user');
  const adminHtml = MediaResultReport.render(measured, 'admin');

  assert.doesNotMatch(userHtml, /Antelope|face_validator|cosseno/i);
  assert.match(adminHtml, /Validação facial independente/);
  assert.match(adminHtml, /completed/);
  assert.match(adminHtml, /0\.420/);
  assert.match(adminHtml, /6/);
});

test('admin report explains an unavailable face validator explicitly', () => {
  const html = MediaResultReport.render({
    hide_mode: 'hide_video_2',
    delivery_validation: { effect_status: 'retained' },
    model_validation: {
      face_validator: {
        status: 'skipped', reason: 'runtime_dependency_missing',
        model_id: 'insightface/antelopev2',
      },
    },
  }, 'admin');

  assert.match(html, /Validação facial independente/);
  assert.match(html, /skipped/);
  assert.match(html, /runtime_dependency_missing/);
});

test('HV2 report appends completed variation and bundle downloads from artifact ids', () => {
  const html = MediaResultReport.render({
    hide_mode: 'hide_video_2',
    delivery_validation: { duration_sec: 8.4, effect_status: 'retained' },
    variations: [
      { artifact_id: 'var01', label: 'Gelo', state: 'completed', filename: 'approved_78-hv2-var01.mp4' },
      { artifact_id: 'var02', label: 'Capa Estática', state: 'failed', error: 'Não foi possível gerar esta variação.' },
    ],
    variation_summary: { state: 'partial_success', bundle_state: 'completed', completed: 1, failed: 1 },
  }, 'user', { jobId: 'job 78' });

  assert.match(html, /approved_78-hv2-var01\.mp4/);
  assert.match(html, /\/api\/export\/job%2078\/variations\/var01/);
  assert.match(html, /\/api\/export\/job%2078\/variations\.zip/);
  assert.match(html, /Não foi possível gerar esta variação\./);
  assert.doesNotMatch(html, /variations\/var02/);
});

test('HV2 variation links are built from encoded ids, never from filenames', () => {
  const html = MediaResultReport.render({
    hide_mode: 'hide_video_2',
    delivery_validation: { effect_status: 'retained' },
    variations: [{ artifact_id: 'var01', label: '<Gelo>', state: 'completed', filename: 'unsafe/name.mp4' }],
    variation_summary: { bundle_state: 'completed' },
  }, 'user', { jobId: 'job/1' });

  assert.match(html, /job%2F1\/variations\/var01/);
  assert.doesNotMatch(html, /href="[^"]*unsafe/);
  assert.match(html, /&lt;Gelo&gt;/);
});
