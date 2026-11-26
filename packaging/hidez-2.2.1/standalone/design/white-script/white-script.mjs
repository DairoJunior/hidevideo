import { scriptFor, themeLabelsFor } from './roteiros.mjs';

const languages = [
  ['pt', 'Português'], ['en', 'English'], ['es', 'Español'],
  ['de', 'Deutsch'], ['fr', 'Français'], ['it', 'Italiano'],
];

// The desktop bridge owns the WAV. The object URL is only a preview for this panel.
export function mountWhiteScript(container, { client, onSelect, getSelection, subscribe }) {
  const doc = container.ownerDocument;
  const panel = doc.createElement('details');
  panel.className = 'ws-module';
  panel.innerHTML = `
    <summary>White Script <span>Narração</span></summary>
    <div class="ws-body">
      <div class="ws-pair">
        <label>Idioma<select name="language" aria-label="Idioma"></select></label>
        <label>Voz<select name="voice" aria-label="Voz" disabled></select></label>
      </div>
      <div class="ws-theme">
        <label>Roteiro<select name="theme" aria-label="Roteiro"></select></label>
        <button type="button" data-ws-template>Gerar roteiro</button>
      </div>
      <label>Texto da narração
        <textarea name="text" maxlength="1000" rows="4" placeholder="Escreva a narração ou escolha um roteiro."></textarea>
      </label>
      <div class="ws-actions">
        <button type="button" data-hz="primary" data-ws-synthesize disabled>Gerar voz</button>
        <output aria-label="Contagem de caracteres">0/1000</output>
      </div>
      <p role="status"></p>
      <div data-ws-result hidden>
        <audio controls preload="metadata" aria-label="Prévia da narração"></audio>
        <p>A voz começa com o vídeo. O áudio original baixa durante a fala. A narração termina, no máximo, junto com o vídeo.</p>
        <div class="ws-actions">
          <button type="button" data-ws-use>Usar narração no vídeo</button>
          <button type="button" data-ws-clear>Limpar áudio</button>
          <a download="white-script.wav">Baixar WAV</a>
        </div>
      </div>
      <div data-ws-selected hidden>
        <span></span>
        <button type="button" data-ws-remove>Remover narração</button>
      </div>
    </div>
  `;
  const q = selector => panel.querySelector(selector);
  const language = q('[name=language]'), voice = q('[name=voice]'), theme = q('[name=theme]');
  const text = q('[name=text]'), template = q('[data-ws-template]'), generate = q('[data-ws-synthesize]');
  const counter = q('output'), status = q('[role=status]'), result = q('[data-ws-result]');
  const player = q('audio'), download = q('a'), use = q('[data-ws-use]'), remove = q('[data-ws-remove]');
  const selection = q('[data-ws-selected]'), selectedName = selection.querySelector('span');
  const controller = new AbortController();
  const {signal} = controller;
  let url = null, candidate = null, running = false, ready = false, voices = [];

  function option(value, label) {
    const node = doc.createElement('option');
    node.value = value;
    node.textContent = label;
    return node;
  }
  language.append(...languages.map(([value, label]) => option(value, label)));
  const interfaceLanguage = doc.documentElement.lang.startsWith('en') ? 'en' : 'pt';
  language.value = interfaceLanguage;
  const themeLabels = themeLabelsFor(interfaceLanguage);
  theme.append(option('custom', 'Personalizado'), ...themeLabels.map((label, i) => option(String(i), label)));

  function showSelection() {
    const selected = getSelection();
    selection.hidden = !selected?.path;
    selectedName.textContent = selected?.path ? 'Narração selecionada · ' + selected.name : '';
    const isSelected = !!candidate && candidate.path === selected?.path;
    use.disabled = isSelected;
    use.textContent = isSelected ? 'Narração em uso' : 'Usar narração no vídeo';
  }

  function update() {
    counter.value = text.value.length + '/1000';
    generate.disabled = running || !voice.value || !text.value.trim();
    template.disabled = running || theme.value === 'custom';
  }
  function refreshVoices() {
    const available = voices.filter(row => row.language.split(/[-_]/)[0] === language.value);
    voice.replaceChildren(...(available.length ? available.map(row => option(row.name, row.name)) :
      [option('', ready ? 'Nenhuma voz instalada neste idioma' : 'Carregando vozes…')]));
    const luciana = language.value === 'pt' && available.find(row => row.name.startsWith('Luciana'));
    if (luciana) voice.value = luciana.name;
    voice.disabled = running || !available.length;
    status.textContent = ready && !available.length ? 'Instale uma voz para este idioma nos ajustes do macOS.' : '';
    update();
  }
  function clearPreview() {
    if (!url) return;
    player.pause();
    player.removeAttribute('src');
    player.load();
    download.removeAttribute('href');
    URL.revokeObjectURL(url);
    url = null;
    candidate = null;
    result.hidden = true;
    status.textContent = '';
  }
  language.addEventListener('change', () => { clearPreview(); refreshVoices(); }, {signal});
  voice.addEventListener('change', clearPreview, {signal});
  theme.addEventListener('change', update, {signal});
  text.addEventListener('input', () => { clearPreview(); update(); }, {signal});
  template.addEventListener('click', () => {
    if (template.disabled) return;
    clearPreview();
    text.value = scriptFor(Number(theme.value), language.value);
    update();
    text.focus();
  }, {signal});

  generate.addEventListener('click', async () => {
    if (generate.disabled) return;
    running = true;
    language.disabled = voice.disabled = theme.disabled = text.disabled = true;
    clearPreview();
    update();
    status.textContent = 'Gerando voz…';
    try {
      const generated = await client.generate({language:language.value, voice:voice.value, text:text.value});
      if (signal.aborted) return;
      if (!generated?.path?.startsWith('/') || !generated.name || !ArrayBuffer.isView(generated.bytes) || generated.bytes.byteLength <= 44)
        throw new Error('A geração não produziu um arquivo WAV válido.');
      candidate = {path:generated.path, name:generated.name};
      url = URL.createObjectURL(new Blob([generated.bytes], {type:'audio/wav'}));
      player.src = download.href = url;
      download.download = generated.name;
      result.hidden = false;
      showSelection();
      status.textContent = 'Narração pronta para ouvir.';
    } catch (error) {
      if (!signal.aborted) status.textContent = error.message || 'Não foi possível gerar a voz.';
    } finally {
      if (!signal.aborted) {
        running = false;
        language.disabled = theme.disabled = text.disabled = false;
        voice.disabled = !voice.value;
        update();
      }
    }
  }, {signal});
  function select(track) {
    try {
      onSelect(track);
      showSelection();
      status.textContent = track ? 'Narração selecionada para a exportação.' : 'Narração removida.';
    } catch (error) { status.textContent = error.message; }
  }
  use.addEventListener('click', () => { if (candidate && !use.disabled) select(candidate); }, {signal});
  q('[data-ws-clear]').addEventListener('click', () => {
    try {
      if (candidate && getSelection()?.path === candidate.path) onSelect(null);
      clearPreview();
      showSelection();
      status.textContent = 'Áudio gerado removido.';
      generate.focus();
    } catch (error) { status.textContent = error.message; }
  }, {signal});
  remove.addEventListener('click', () => select(null), {signal});
  panel.addEventListener('toggle', () => { if (!panel.open && url) player.pause(); }, {signal});

  const unsubscribe = subscribe(showSelection);
  refreshVoices();
  showSelection();
  container.append(panel);
  void (async () => {
    try {
      const installed = await client.voices();
      if (signal.aborted) return;
      if (!Array.isArray(installed)) throw new Error('A lista de vozes não está disponível.');
      voices = installed.filter(row => typeof row?.name === 'string' && typeof row.language === 'string');
      ready = true;
      refreshVoices();
    } catch (error) {
      if (signal.aborted) return;
      ready = true;
      refreshVoices();
      status.textContent = error.message || 'Não foi possível listar as vozes.';
    }
  })();
  return {destroy() { controller.abort(); unsubscribe(); clearPreview(); panel.remove(); }};
}
