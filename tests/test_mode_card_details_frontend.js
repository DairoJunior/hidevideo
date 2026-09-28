const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const test = require('node:test')

const modulePath = path.resolve(__dirname, '../frontend/js/mode-card-details.js')

function fakeElement(tagName = 'div') {
  const attributes = new Map()
  const listeners = new Map()
  const classes = new Set()
  return {
    tagName: tagName.toUpperCase(),
    id: '',
    className: '',
    textContent: '',
    type: '',
    hidden: false,
    children: [],
    insertions: [],
    classList: {
      toggle(name, force) {
        if (force === false) classes.delete(name)
        else if (force === true || !classes.has(name)) classes.add(name)
        else classes.delete(name)
      },
      contains(name) {
        return classes.has(name)
      },
    },
    setAttribute(name, value) {
      attributes.set(name, String(value))
    },
    getAttribute(name) {
      return attributes.get(name) ?? null
    },
    addEventListener(type, listener) {
      const registered = listeners.get(type) || []
      registered.push(listener)
      listeners.set(type, registered)
    },
    appendChild(child) {
      this.children.push(child)
    },
    insertAdjacentElement(position, child) {
      this.insertions.push({ position, child })
    },
    click() {
      const event = {
        defaultPrevented: false,
        propagationStopped: false,
        preventDefault() { this.defaultPrevented = true },
        stopPropagation() { this.propagationStopped = true },
      }
      for (const listener of listeners.get('click') || []) listener(event)
      return event
    },
  }
}

function fakeCard(index) {
  const card = fakeElement()
  const subtitle = fakeElement('p')
  const description = fakeElement('p')
  const tags = fakeElement()
  subtitle.className = 'mode-subtitle'
  subtitle.textContent = `Nome técnico ${index}`
  description.className = 'mode-desc'
  description.textContent = `Descrição ${index}`
  card.id = `mode-card-${index}`
  card.dataset = { mode: `mode_${index}` }
  card.querySelectorAll = selector => {
    if (selector === ':scope > .mode-subtitle, :scope > .mode-desc') return [subtitle, description]
    if (selector === ':scope > .mode-desc') return [description]
    return []
  }
  card.querySelector = selector => selector === '.mode-tags' ? tags : null
  return { card, subtitle, description, tags }
}

function fakePlatformCard(index, active = false) {
  const card = fakeElement()
  const name = fakeElement('div')
  const description = fakeElement('div')
  name.className = 'platform-card-name'
  name.textContent = `Perfil ${index}`
  description.className = 'platform-card-desc'
  description.textContent = `Explicação ${index}`
  card.dataset = { labPreset: `preset_${index}` }
  card.classList.toggle('active', active)
  card.querySelectorAll = selector => {
    if (selector === ':scope > .platform-card-desc') return [description]
    return []
  }
  card.querySelector = selector => {
    if (selector === '.platform-card-name') return name
    if (selector === '.platform-more-button') return null
    return null
  }
  return { card, name, description }
}

test('all mode cards receive an accessible independent details disclosure', () => {
  assert.equal(fs.existsSync(modulePath), true, 'the mode-card disclosure component must exist')
  const { initModeCardDetails } = require(modulePath)
  const fixtures = Array.from({ length: 10 }, (_, index) => fakeCard(index + 1))
  const scope = {
    querySelectorAll: selector => selector === '.mode-card' ? fixtures.map(item => item.card) : [],
    createElement: fakeElement,
  }

  assert.equal(initModeCardDetails(scope), 10)

  for (const { card, subtitle, description, tags } of fixtures) {
    const button = tags.insertions[0].child
    const panel = button.insertions[0].child
    assert.equal(button.tagName, 'BUTTON')
    assert.equal(button.type, 'button')
    assert.equal(button.textContent, 'Ver mais')
    assert.equal(button.getAttribute('aria-expanded'), 'false')
    assert.equal(button.getAttribute('aria-controls'), panel.id)
    assert.equal(panel.hidden, true)
    assert.equal(panel.children[0], subtitle)
    assert.equal(panel.children[1], description)

    const opened = button.click()
    assert.equal(opened.propagationStopped, true)
    assert.equal(panel.hidden, false)
    assert.equal(button.textContent, 'Ver menos')
    assert.equal(button.getAttribute('aria-expanded'), 'true')
    assert.equal(card.classList.contains('details-open'), true)

    button.click()
    assert.equal(panel.hidden, true)
    assert.equal(button.textContent, 'Ver mais')
    assert.equal(button.getAttribute('aria-expanded'), 'false')
  }
})

test('laboratory preset cards use Ver mais and Ver menos with one open profile at a time', () => {
  const { initLabPresetDetails } = require(modulePath)
  const summary = fakeElement()
  summary.id = 'platform-summary'
  const fixtures = [
    fakePlatformCard(1, true),
    fakePlatformCard(2),
    fakePlatformCard(3),
    fakePlatformCard(4),
  ]
  let secondCardSelections = 0
  fixtures[1].card.addEventListener('click', () => { secondCardSelections += 1 })

  const scope = {
    querySelectorAll: selector => selector === '.platform-card' ? fixtures.map(item => item.card) : [],
    getElementById: id => id === 'platform-summary' ? summary : null,
    createElement: fakeElement,
  }

  assert.equal(initLabPresetDetails(scope), 4)
  assert.equal(summary.hidden, true)
  assert.equal(summary.getAttribute('aria-live'), 'polite')

  const firstButton = fixtures[0].name.insertions[0].child
  const firstPanel = firstButton.insertions[0].child
  assert.equal(firstButton.textContent, 'Ver mais')
  assert.equal(firstButton.getAttribute('aria-expanded'), 'false')
  assert.equal(firstButton.getAttribute('aria-controls'), `${firstPanel.id} platform-summary`)
  assert.equal(firstPanel.hidden, true)
  assert.equal(firstPanel.children[0], fixtures[0].description)

  const opened = firstButton.click()
  assert.equal(opened.propagationStopped, true)
  assert.equal(firstButton.textContent, 'Ver menos')
  assert.equal(firstButton.getAttribute('aria-expanded'), 'true')
  assert.equal(firstPanel.hidden, false)
  assert.equal(summary.hidden, false)

  const secondButton = fixtures[1].name.insertions[0].child
  const secondPanel = secondButton.insertions[0].child
  secondButton.click()
  assert.equal(secondCardSelections, 1, 'opening an inactive profile must also select it')
  assert.equal(firstPanel.hidden, true)
  assert.equal(firstButton.textContent, 'Ver mais')
  assert.equal(secondPanel.hidden, false)
  assert.equal(secondButton.textContent, 'Ver menos')
  assert.equal(summary.hidden, false)

  secondButton.click()
  assert.equal(secondPanel.hidden, true)
  assert.equal(secondButton.textContent, 'Ver mais')
  assert.equal(summary.hidden, true)
})
