const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')

const HV7 = require('../frontend/js/hv7.js')
const MediaResultReport = require('../frontend/js/media-result-report.js')

test('HV7 compact result labels a partial delivery honestly', () => {
  const html = HV7.renderResult('job-1', {
    delivery_status: 'partial_success',
    variations: [{ index: 1, state: 'failed', label: 'Variação 1' }],
  })
  assert.match(html, /Entrega concluída parcialmente/)
  assert.doesNotMatch(html, /processado com sucesso/)
  assert.match(html, /Baixar vídeo/)
})

test('HV2 report explains partial delivery while retaining base download flow', () => {
  const html = MediaResultReport.render({
    hide_mode: 'hide_video_2',
    delivery_status: 'partial_success',
    delivery_validation: { effect_status: 'retained' },
    variations: [{ index: 1, state: 'failed', label: 'Variação 1' }],
  }, 'user', { jobId: 'job-2' })
  assert.match(html, /Vídeo-base pronto/)
  assert.match(html, /não foram concluídos/)
})

test('batch UI counts partial deliveries separately from complete successes', () => {
  const source = fs.readFileSync('frontend/js/app.js', 'utf8')
  assert.match(source, /delivery_status\s*===\s*['"]partial_success['"]/)
  assert.match(source, /Concluído parcialmente/)
})
