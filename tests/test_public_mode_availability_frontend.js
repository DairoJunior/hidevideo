const test = require('node:test')
const assert = require('node:assert/strict')

const PublicModeAvailability = require('../frontend/js/public-mode-availability.js')

function card(mode) {
  const classes = new Set()
  const attributes = new Map()
  const status = { hidden: true, textContent: '' }
  return {
    dataset: { mode },
    classList: {
      add(name) { classes.add(name) },
      remove(name) { classes.delete(name) },
      contains(name) { return classes.has(name) },
    },
    setAttribute(name, value) { attributes.set(name, String(value)) },
    getAttribute(name) { return attributes.get(name) ?? null },
    querySelector(selector) {
      return selector === '[data-public-runtime-status]' ? status : null
    },
    status,
  }
}

test('common-user image cards fail closed when no honest model readiness is available', () => {
  const cards = [card('hide_image_1'), card('hide_image_2'), card('hide_video_2')]
  const buttons = {
    'btn-process-himg1': { disabled: false, title: '' },
    'btn-process-himg2': { disabled: false, title: '' },
  }
  const root = {
    querySelectorAll: () => cards,
    getElementById: id => buttons[id] || null,
  }

  assert.equal(PublicModeAvailability.apply(root, { role: 'user' }), 2)
  for (const image of cards.slice(0, 2)) {
    assert.equal(image.classList.contains('runtime-unavailable'), true)
    assert.equal(image.getAttribute('aria-disabled'), 'true')
    assert.match(image.getAttribute('title'), /disponibilidade.*não pôde ser confirmada/i)
    assert.equal(image.status.hidden, false)
    assert.equal(image.status.textContent, 'Indisponível no momento')
  }
  assert.equal(cards[2].classList.contains('runtime-unavailable'), false)
  for (const button of Object.values(buttons)) {
    assert.equal(button.disabled, true)
    assert.match(button.title, /disponibilidade.*não pôde ser confirmada/i)
  }
})

test('common-user image card is enabled only after the server confirms readiness', () => {
  const cards = [card('hide_image_1'), card('hide_image_2')]
  const buttons = {
    'btn-process-himg1': { disabled: false, title: '', dataset: {} },
    'btn-process-himg2': { disabled: false, title: '', dataset: {} },
  }
  const root = {
    querySelectorAll: () => cards,
    getElementById: id => buttons[id] || null,
  }
  const availability = {
    schema_version: 1,
    modules: {
      hide_image_1: { runnable: true, reason: 'ready' },
      hide_image_2: { runnable: false, reason: 'temporarily_unavailable' },
    },
  }

  assert.equal(PublicModeAvailability.apply(root, { role: 'user' }, availability), 1)
  assert.equal(cards[0].classList.contains('runtime-unavailable'), false)
  assert.equal(cards[0].getAttribute('aria-disabled'), 'false')
  assert.equal(cards[0].status.hidden, true)
  assert.equal(buttons['btn-process-himg1'].disabled, false)
  assert.equal(cards[1].classList.contains('runtime-unavailable'), true)
  assert.equal(buttons['btn-process-himg2'].disabled, true)
})

test('availability refresh stores only a valid bounded server response', async () => {
  const valid = {
    schema_version: 1,
    modules: {
      hide_image_1: { runnable: true, reason: 'ready', secret: 'ignored' },
      hide_image_2: { runnable: false, reason: 'temporarily_unavailable' },
      hide_video_2: { runnable: true, reason: 'ready' },
    },
  }
  const stored = await PublicModeAvailability.refresh(
    { role: 'user' },
    async () => ({ ok: true, json: async () => valid }),
  )

  assert.deepEqual(stored, {
    schema_version: 1,
    modules: {
      hide_image_1: { runnable: true, reason: 'ready' },
      hide_image_2: { runnable: false, reason: 'temporarily_unavailable' },
    },
  })
  assert.equal(PublicModeAvailability.isModeBlocked('hide_image_1', { role: 'user' }), false)
  assert.equal(PublicModeAvailability.isModeBlocked('hide_image_2', { role: 'user' }), true)
})

test('administrator image cards are not changed by the public availability guard', () => {
  const cards = [card('hide_image_1'), card('hide_image_2')]
  const root = { querySelectorAll: () => cards, getElementById: () => null }

  assert.equal(PublicModeAvailability.apply(root, { role: 'admin' }), 0)
  for (const image of cards) {
    assert.equal(image.classList.contains('runtime-unavailable'), false)
    assert.equal(image.getAttribute('aria-disabled'), null)
    assert.equal(image.status.hidden, true)
  }
})

test('unavailable helper treats media and runtime blockers consistently', () => {
  const image = card('hide_image_1')
  assert.equal(PublicModeAvailability.isUnavailable(image), false)
  image.classList.add('media-unavailable')
  assert.equal(PublicModeAvailability.isUnavailable(image), true)
  image.classList.remove('media-unavailable')
  image.classList.add('runtime-unavailable')
  assert.equal(PublicModeAvailability.isUnavailable(image), true)
})

test('common-user complement policy keeps HV2 controls on HV7 without changing admin', () => {
  const user = { role: 'user' }
  const admin = { role: 'admin' }

  assert.equal(PublicModeAvailability.showsSharedAudio('hide_video_2', user), true)
  assert.equal(PublicModeAvailability.showsSharedAudio('hide_video_7', user), true)
  assert.equal(PublicModeAvailability.showsSharedAudio('hide_video_7', admin), true)
  assert.equal(PublicModeAvailability.showsSharedAudio('hide_image_1', user), false)
  assert.equal(PublicModeAvailability.showsSharedAudio(null, user), false)

  assert.equal(PublicModeAvailability.showsMetadata('hide_video_2', user, true), true)
  assert.equal(PublicModeAvailability.showsMetadata('hide_video_7', user, true), true)
  assert.equal(PublicModeAvailability.showsMetadata('hide_image_1', user, true), false)
  assert.equal(PublicModeAvailability.showsMetadata('hide_image_2', user, true), false)
  assert.equal(PublicModeAvailability.showsMetadata('hide_image_1', admin, true), true)
  assert.equal(PublicModeAvailability.isModeBlocked('hide_image_1', user, null), true)
  assert.equal(PublicModeAvailability.isModeBlocked('hide_image_1', admin), false)
  assert.equal(PublicModeAvailability.isModeBlocked('hide_video_2', user), false)
})
