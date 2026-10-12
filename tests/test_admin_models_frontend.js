const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const vm = require('node:vm');
const controls = require('../frontend/js/admin-models.js');

test('admin page cache-busts the model controller asset', () => {
  const html = fs.readFileSync(path.join(__dirname, '../frontend/admin.html'), 'utf8');
  for (const [asset, pattern] of [
    ['frontend/js/admin-models.js', /<script src="\/js\/admin-models\.js\?v=([a-f0-9]{12})"><\/script>/],
    ['frontend/css/admin.css', /<link rel="stylesheet" href="\/css\/admin\.css\?v=([a-f0-9]{12})">/],
  ]) {
    const match = html.match(pattern);
    assert.ok(match, `${asset} must use a content-versioned URL`);
    const content = fs.readFileSync(path.join(__dirname, '..', asset));
    const digest = crypto.createHash('sha256').update(content).digest('hex').slice(0, 12);
    assert.equal(match[1], digest, `${asset} cache key must match its content`);
  }
});

test('admin warning messages are visibly rendered', () => {
  const css = fs.readFileSync(path.join(__dirname, '../frontend/css/admin.css'), 'utf8');
  assert.match(css, /\.msg\.warning\s*\{[^}]*display:\s*block;/s);
});

test('release summary does not claim base processing is blocked', () => {
  assert.equal(typeof controls.releaseSummary, 'function');
  assert.deepEqual(controls.releaseSummary([]), {
    text: 'Nenhuma release de modelos avançados ativa. HV2/HV7 básico continua disponível; opções Anti-OCR e Anti-Face permanecem indisponíveis.',
    state: 'warning',
  });
  assert.deepEqual(controls.releaseSummary([{
    active: true, release: '2026.10.12.1', artifact_count: 7,
  }]), {
    text: 'Release ativa 2026.10.12.1: 7 artefatos.',
    state: 'success',
  });
});

test('normalizes only bounded capability fields without private data', () => {
  assert.equal(typeof controls.normalizeCapabilities, 'function');
  const item = {
    id: '<ocr>', role: 'processor', provider: 'pytorch', model_id: 'dbnet',
    state: 'missing', reason: 'artifact_missing', path: '/secret',
    sha256: 'private-hash', environment: { TOKEN: 'secret' },
  };
  const normalized = controls.normalizeCapabilities([item]);
  assert.deepEqual(normalized, [{
    id: '<ocr>', role: 'processor', provider: 'pytorch', model_id: 'dbnet',
    state: 'missing', reason: 'artifact_missing',
  }]);
  assert.notEqual(normalized[0], item);
});

test('ignores malformed entries and never stringifies nested capability values', () => {
  assert.equal(typeof controls.normalizeCapabilities, 'function');
  assert.deepEqual(controls.normalizeCapabilities(null), []);
  assert.deepEqual(controls.normalizeCapabilities({ capabilities: [] }), []);
  assert.deepEqual(controls.normalizeCapabilities([null, [], 'secret', {
    id: 'ocr', role: null, provider: { path: '/private' },
    model_id: ['secret'], state: 'missing', reason: { token: 'secret' },
  }]), [{ id: 'ocr', role: '', provider: '', model_id: '', state: 'missing', reason: '' }]);
  assert.deepEqual(controls.normalizeCapabilities([{
    id: 'i'.repeat(110), role: 'r'.repeat(45), provider: 'p'.repeat(80),
    model_id: 'm'.repeat(110), state: 's'.repeat(45), reason: 'e'.repeat(110),
  }]), [{
    id: 'i'.repeat(96), role: 'r'.repeat(32), provider: 'p'.repeat(64),
    model_id: 'm'.repeat(96), state: 's'.repeat(32), reason: 'e'.repeat(96),
  }]);
});

test('maps readiness states to safe badge classes', () => {
  assert.equal(typeof controls.capabilityBadge, 'function');
  for (const [state, expected] of [
    ['ready', 'on'], ['optional', 'neutral'], ['missing', 'off'],
    ['blocked', 'off'], ['approved', 'off'], ['anything-else', 'off'],
    ['on" onclick="attack()', 'off'], [null, 'off'],
  ]) assert.equal(controls.capabilityBadge(state), expected);
});

test('explains capability blockers without hiding the technical reason', () => {
  assert.equal(controls.capabilityReason('no_ready_worker'),
    'nenhum worker persistente pronto; o RunPod serverless é confirmado no resultado de cada job (no_ready_worker)');
  assert.equal(controls.capabilityReason('runtime_not_integrated'),
    'runtime ainda não integrado (runtime_not_integrated)');
  assert.equal(controls.capabilityReason('runtime_dependency_missing'),
    'dependência de execução ausente (runtime_dependency_missing)');
  assert.equal(controls.capabilityReason('serverless_per_job_result'),
    'validador Serverless verificado no resultado de cada processamento (serverless_per_job_result)');
  assert.equal(controls.capabilityReason('custom_reason'), 'custom_reason');
});

// Execute the page's real loader with a small DOM boundary double. Capability
// nodes reject innerHTML so unsafe rendering fails even for malicious fixtures.
function modelHealthPage(responses) {
  function element(tag, safe = true) {
    return {
      tag, children: [], textContent: '', className: '',
      appendChild(child) { this.children.push(child); return child; },
      replaceChildren(...children) { this.children = children; },
      set innerHTML(value) {
        if (safe) throw new Error('Capability data must use textContent');
        this.children = [];
      },
    };
  }
  const nodes = {
    'model-release-status': element('div'),
    'model-workers': element('tbody', false),
    'model-capabilities': element('tbody'),
  };
  const html = fs.readFileSync(path.join(__dirname, '../frontend/admin.html'), 'utf8');
  const start = html.indexOf('async function loadModelHealth()');
  const end = html.indexOf("document.getElementById('models-refresh-btn')", start);
  let index = 0;
  const context = vm.createContext({
    window: { AdminModelControls: controls },
    document: { getElementById: id => nodes[id], createElement: tag => element(tag) },
    api: async route => {
      assert.equal(route, '/api/admin/models');
      return { ok: true, json: async () => responses[index++] };
    },
    setMsg: (node, text) => { node.textContent = text; },
  });
  vm.runInContext(html.slice(start, end), context);
  return { nodes, load: () => context.loadModelHealth() };
}

function visibleText(node) {
  return node.textContent + node.children.map(visibleText).join('');
}

test('admin model refresh renders capability data as text with safe state badges', async () => {
  const page = modelHealthPage([{
    releases: [], workers: [], capabilities: [{
      id: '<img src=x onerror=attack()>', role: '<processor>', provider: '<pytorch>',
      model_id: '<dbnet>', state: 'optional', reason: '<script>attack()</script>',
      path: '/private/model.pt', sha256: 'private-hash',
    }, { id: 'unknown', state: 'on" onclick="attack()' }],
  }]);
  await page.load();
  const rows = page.nodes['model-capabilities'].children;
  assert.equal(rows.length, 2);
  assert.equal(rows[0].children.length, 4);
  assert.equal(visibleText(rows[0].children[0]), '<img src=x onerror=attack()>');
  assert.equal(visibleText(rows[0].children[1]), '<processor>');
  assert.equal(visibleText(rows[0].children[2]), '<pytorch> / <dbnet>');
  assert.equal(rows[0].children[3].children[0].className, 'badge neutral');
  assert.equal(visibleText(rows[0].children[3]), 'optional<script>attack()</script>');
  assert.equal(rows[1].children[3].children[0].className, 'badge off');
  assert.doesNotMatch(visibleText(page.nodes['model-capabilities']), /private/);
});

test('admin model refresh replaces diagnostics and tolerates absent capabilities', async () => {
  const page = modelHealthPage([
    { releases: [], workers: [], capabilities: [{ id: 'ocr', state: 'ready' }] },
    { releases: [], workers: [], capabilities: [{ id: 'whisper', state: 'missing' }] },
    { releases: [], workers: [] },
  ]);
  await page.load();
  assert.equal(page.nodes['model-capabilities'].children.length, 1);
  assert.equal(visibleText(page.nodes['model-capabilities'].children[0].children[0]), 'ocr');
  assert.equal(page.nodes['model-capabilities'].children[0].children[3].children[0].className, 'badge on');
  await page.load();
  assert.equal(page.nodes['model-capabilities'].children.length, 1);
  assert.equal(visibleText(page.nodes['model-capabilities'].children[0].children[0]), 'whisper');
  assert.equal(page.nodes['model-capabilities'].children[0].children[3].children[0].className, 'badge off');
  await page.load();
  assert.equal(page.nodes['model-capabilities'].children.length, 0);
});
