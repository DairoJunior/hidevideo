const assert = require('assert');
const { filterLanguages, normalizeSearch, PRIORITY_FALLBACK } = require('../frontend/js/language-combobox.js');

const items = [
  { code: 'pt', label_pt: 'Português', label_native: 'Português', label_en: 'portuguese' },
  { code: 'zh', label_pt: 'Chinês mandarim', label_native: '中文', label_en: 'chinese' },
];
assert.deepStrictEqual(filterLanguages(items, 'portugues').map(x => x.code), ['pt']);
assert.deepStrictEqual(filterLanguages(items, '中文').map(x => x.code), ['zh']);
assert.deepStrictEqual(filterLanguages(items, 'ZH').map(x => x.code), ['zh']);
assert.strictEqual(normalizeSearch('Árabe'), 'arabe');
assert.deepStrictEqual(PRIORITY_FALLBACK.slice(0, 3).map(x => x.code), ['pt', 'en', 'es']);
console.log('Language combobox behavior: OK');
