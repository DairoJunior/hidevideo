'use strict';

// Generate deployable assets from the same authored markup and JS as the Portuguese pages.
// Only literal tokens are translated. Dynamic values, expressions and identifiers stay intact.
const fs = require('node:fs');
const path = require('node:path');
const acorn = require('acorn');
const root = path.resolve(__dirname, '../standalone');
const catalog = name => require(path.join(root, 'i18n', name + '.en.json'));
const targets = [
  ['commerce/public', 'commerce/en/public', ['site.html', 'portal.html', 'site.js', 'portal.js', 'account-operations.mjs'], catalog('web')],
  ['commerce/admin-ui', 'commerce/en/admin-ui', ['master-panel.mjs', 'portal-bundles.mjs'], {...catalog('web'), ...catalog('admin')}],
  ['product', 'product/en', ['index.html', 'editor.js', 'render.js'], catalog('app')],
  ['design/white-script', 'product/en/white-script', ['white-script.mjs'], catalog('app')],
];
function localize(source, filename, messages) {
  const escape = key => key.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const entries = Object.keys(messages).sort((a, b) => b.length - a.length);
  const phrases = new RegExp('(?<![\\p{L}\\p{N}_-])(?:' + entries.map(escape).join('|') +
    ')(?![\\p{L}\\p{N}_-])', 'gu');
  const translate = literal => literal.replace(phrases, match => messages[match]);
  if (filename.endsWith('.html')) return translate(source);
  const chunks = [];
  let position = 0;
  const options = {ecmaVersion:'latest', sourceType:'module'};
  for (const token of acorn.tokenizer(source, options)) {
    if (!['string','template'].includes(token.type.label)) continue;
    chunks.push(source.slice(position, token.start), translate(source.slice(token.start, token.end)));
    position = token.end;
  }
  chunks.push(source.slice(position));
  const compiled = chunks.join('');
  acorn.parse(compiled, options);
  return compiled;
}
for (const [from, to, files, dictionary] of targets) {
  const messages = {...dictionary, 'pt-BR':'en-US'};
  for (const file of files) {
    const target = path.join(root, to, file);
    const content = localize(fs.readFileSync(path.join(root, from, file), 'utf8'), file, messages);
    if (process.argv.includes('--check')) {
      if (fs.readFileSync(target, 'utf8') !== content) throw Error('Regenere o idioma de ' + file);
    } else {
      fs.mkdirSync(path.dirname(target), {recursive:true});
      fs.writeFileSync(target, content);
    }
  }
}
