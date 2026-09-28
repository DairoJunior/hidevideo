'use strict';

(function exposeModeCardDetails(root, factory) {
  const api = factory(root)
  if (typeof module !== 'undefined' && module.exports) module.exports = api
  if (root) root.ModeCardDetails = api

  if (typeof document !== 'undefined') {
    const initialize = () => {
      api.initModeCardDetails(document)
      api.initLabPresetDetails(document)
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initialize)
    else initialize()
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function createModeCardDetails(root) {
  function detailIdFor(card, index) {
    const source = card.dataset?.mode || card.id || `mode-${index + 1}`
    return `mode-details-${source.replace(/[^a-zA-Z0-9_-]/g, '-')}`
  }

  function initModeCardDetails(scope) {
    if (!scope?.querySelectorAll || !scope?.createElement) return 0

    let initialized = 0
    scope.querySelectorAll('.mode-card').forEach((card, index) => {
      if (card.querySelector('.mode-more-button')) return

      const detailContent = Array.from(card.querySelectorAll(':scope > .mode-subtitle, :scope > .mode-desc'))
      const tags = card.querySelector('.mode-tags')
      if (!detailContent.length || !tags) return

      const panel = scope.createElement('div')
      const button = scope.createElement('button')
      panel.id = detailIdFor(card, index)
      panel.className = 'mode-card-details'
      panel.hidden = true
      panel.setAttribute('role', 'region')

      button.id = `${panel.id}-toggle`
      button.type = 'button'
      button.className = 'mode-more-button'
      button.textContent = 'Ver mais'
      button.setAttribute('aria-expanded', 'false')
      button.setAttribute('aria-controls', panel.id)
      panel.setAttribute('aria-labelledby', button.id)

      tags.insertAdjacentElement('afterend', button)
      button.insertAdjacentElement('afterend', panel)
      detailContent.forEach(element => panel.appendChild(element))

      button.addEventListener('click', event => {
        event.preventDefault()
        event.stopPropagation()
        const willOpen = panel.hidden
        panel.hidden = !willOpen
        button.textContent = willOpen ? 'Ver menos' : 'Ver mais'
        button.setAttribute('aria-expanded', String(willOpen))
        card.classList.toggle('details-open', willOpen)
      })

      initialized += 1
    })

    return initialized
  }

  function labDetailIdFor(card, index) {
    const source = card.dataset?.labPreset || card.id || `profile-${index + 1}`
    return `lab-profile-details-${source.replace(/[^a-zA-Z0-9_-]/g, '-')}`
  }

  function initLabPresetDetails(scope) {
    if (!scope?.querySelectorAll || !scope?.createElement) return 0

    const summary = scope.getElementById?.('platform-summary') || scope.querySelector?.('#platform-summary')
    const disclosures = []
    let initialized = 0

    const closeAll = () => {
      disclosures.forEach(({ card, button, panel }) => {
        panel.hidden = true
        button.textContent = 'Ver mais'
        button.setAttribute('aria-expanded', 'false')
        card.classList.toggle('details-open', false)
      })
      if (summary) summary.hidden = true
    }

    if (summary) {
      summary.hidden = true
      summary.setAttribute('aria-live', 'polite')
    }

    scope.querySelectorAll('.platform-card').forEach((card, index) => {
      if (card.querySelector('.platform-more-button')) return

      const detailContent = Array.from(card.querySelectorAll(':scope > .platform-card-desc'))
      const name = card.querySelector('.platform-card-name')
      if (!detailContent.length || !name) return

      const panel = scope.createElement('div')
      const button = scope.createElement('button')
      panel.id = labDetailIdFor(card, index)
      panel.className = 'platform-card-details'
      panel.hidden = true
      panel.setAttribute('role', 'region')

      button.id = `${panel.id}-toggle`
      button.type = 'button'
      button.className = 'platform-more-button'
      button.textContent = 'Ver mais'
      button.setAttribute('aria-expanded', 'false')
      button.setAttribute('aria-controls', summary ? `${panel.id} ${summary.id}` : panel.id)
      panel.setAttribute('aria-labelledby', button.id)

      name.insertAdjacentElement('afterend', button)
      button.insertAdjacentElement('afterend', panel)
      detailContent.forEach(element => panel.appendChild(element))

      const disclosure = { card, button, panel }
      disclosures.push(disclosure)

      button.addEventListener('click', event => {
        event.preventDefault()
        event.stopPropagation()
        const willOpen = panel.hidden

        if (willOpen && !card.classList.contains('active') && typeof card.click === 'function') {
          card.click()
        }

        closeAll()
        if (!willOpen) return

        panel.hidden = false
        button.textContent = 'Ver menos'
        button.setAttribute('aria-expanded', 'true')
        card.classList.toggle('details-open', true)
        if (summary) summary.hidden = false
      })

      initialized += 1
    })

    return initialized
  }

  return { initModeCardDetails, initLabPresetDetails }
})
