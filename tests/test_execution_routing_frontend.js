const test = require('node:test');
const assert = require('node:assert/strict');

const {
  createExecutionRouting,
  decisionText,
  isConfigurationAvailable,
  processRoutePayload,
} = require('../frontend/js/execution-routing.js');


test('three explicit execution choices are available with automatic recommended', () => {
  const routing = createExecutionRouting();
  assert.deepEqual(routing.choices.map(choice => choice.id), ['auto', 'local', 'cloud']);
  assert.equal(routing.requestedRoute, 'auto');
  assert.equal(routing.choices[0].recommended, true);
});


test('unsupported local choice is disabled while cloud remains selectable', () => {
  const routing = createExecutionRouting();
  routing.applyDecision({
    requested_route: 'auto', selected_route: 'cloud', local_supported: false,
    reasons: ['Memória local abaixo do necessário.'], policy_version: 1,
  });
  assert.throws(() => routing.select('local'), /não está disponível/i);
  assert.equal(routing.select('cloud'), 'cloud');
  assert.match(decisionText(routing.decision), /Memória local/);
});


test('route is serialized per processing request rather than globally', () => {
  assert.deepEqual(processRoutePayload({ quality: 'fast' }, 'local'), {
    quality: 'fast', execution_route: 'local',
  });
  assert.deepEqual(processRoutePayload({ quality: 'fast' }, 'cloud'), {
    quality: 'fast', execution_route: 'cloud',
  });
});


test('module configuration stays available while upload is selected or running', () => {
  assert.equal(isConfigurationAvailable('selected'), true);
  assert.equal(isConfigurationAvailable('uploading'), true);
  assert.equal(isConfigurationAvailable('uploaded'), true);
  assert.equal(isConfigurationAvailable('empty'), false);
});
