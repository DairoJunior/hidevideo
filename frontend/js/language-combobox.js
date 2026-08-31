(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.LanguageCombobox = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    const PRIORITY_FALLBACK = [
        ['pt', 'Português'], ['en', 'Inglês'], ['es', 'Espanhol'], ['fr', 'Francês'],
        ['de', 'Alemão'], ['it', 'Italiano'], ['zh', 'Chinês mandarim'], ['ja', 'Japonês'],
        ['ko', 'Coreano'], ['ar', 'Árabe'], ['hi', 'Hindi'], ['ru', 'Russo'],
    ].map(([code, label_pt], priority) => ({ code, label_pt, label_native: label_pt, label_en: code, priority, models: {} }));

    function normalizeSearch(value) {
        return String(value || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase();
    }

    function filterLanguages(items, query) {
        const needle = normalizeSearch(query).trim();
        if (!needle) return items.slice(0, 100);
        return items.filter(item => normalizeSearch([
            item.code, item.label_pt, item.label_native, item.label_en,
        ].join(' ')).includes(needle)).slice(0, 100);
    }

    function create(root, { items, value = 'pt', onChange = () => {} }) {
        const input = root.querySelector('[role="combobox"]');
        const hidden = root.querySelector('input[type="hidden"]');
        const list = root.querySelector('[role="listbox"]');
        const status = root.querySelector('[aria-live]');
        let active = -1;
        let selected = items.find(item => item.code === value) || items[0];

        function choose(item) {
            selected = item;
            hidden.value = item.code;
            input.value = `${item.label_pt} — ${item.label_native}`;
            list.hidden = true;
            input.setAttribute('aria-expanded', 'false');
            status.textContent = modelStatus(item);
            onChange(item);
        }
        function modelStatus(item) {
            const xlsr = item.models && item.models.xlsr;
            if (!xlsr) return 'Whisper Base disponível; disponibilidade XLS-R não confirmada.';
            if (xlsr.status === 'installed') return 'Whisper Base + validação XLS-R instalados.';
            if (xlsr.status === 'available_to_install') return 'Whisper Base; XLS-R disponível para instalação pelo administrador.';
            return 'Whisper Base; XLS-R ainda não validado para este idioma.';
        }
        function render(query = '') {
            const visible = filterLanguages(items, query);
            list.replaceChildren(...visible.map((item, index) => {
                const option = document.createElement('li');
                option.role = 'option';
                option.dataset.code = item.code;
                option.textContent = `${item.label_pt} · ${item.label_native} (${item.code})`;
                option.setAttribute('aria-selected', item.code === selected.code ? 'true' : 'false');
                option.addEventListener('pointerdown', event => { event.preventDefault(); choose(item); });
                if (index === active) option.classList.add('active');
                return option;
            }));
            list.hidden = false;
            input.setAttribute('aria-expanded', 'true');
            status.textContent = visible.length ? `${visible.length} idioma(s).` : 'Nenhum idioma encontrado.';
            return visible;
        }
        input.addEventListener('focus', () => render(''));
        input.addEventListener('input', () => { active = -1; render(input.value); });
        input.addEventListener('keydown', event => {
            const visible = filterLanguages(items, input.value);
            if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                event.preventDefault();
                active = Math.max(0, Math.min(visible.length - 1, active + (event.key === 'ArrowDown' ? 1 : -1)));
                render(input.value);
            } else if (event.key === 'Enter' && visible[active]) {
                event.preventDefault(); choose(visible[active]);
            } else if (event.key === 'Escape') {
                list.hidden = true; input.setAttribute('aria-expanded', 'false'); choose(selected);
            }
        });
        choose(selected);
        return { getValue: () => hidden.value, setItems: next => { items = next; choose(items.find(item => item.code === hidden.value) || items[0]); } };
    }

    async function load(url = '/api/runtime/asr-catalog') {
        try {
            const response = await fetch(url, { credentials: 'same-origin', cache: 'no-store' });
            if (!response.ok) throw new Error(`catalog_http_${response.status}`);
            const payload = await response.json();
            return { items: payload.languages, degraded: false };
        } catch (error) {
            return { items: PRIORITY_FALLBACK, degraded: true, error: String(error) };
        }
    }

    return { PRIORITY_FALLBACK, create, filterLanguages, load, normalizeSearch };
}));
