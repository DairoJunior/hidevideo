'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {checkDistributedText} = require('../commerce/distribution.cjs');

// Only these original voice modules enter from outside standalone/product.
const voiceSources = Object.freeze({
  'native-voice.cjs': '../desktop/white-script.cjs',
  'voices-win.ps1': '../desktop/voices-win.ps1',
  'white-script/white-script.mjs': '../design/white-script/white-script.mjs',
  'white-script/white-script.css': '../design/white-script/white-script.css',
  'white-script/roteiros.mjs': '../design/white-script/roteiros.mjs'
});
const sources = Object.freeze([
  'access.cjs', 'app.css', 'editor.js', 'index.html', 'main.cjs', 'outputs.cjs', 'native-export.cjs',
  'errors.en.json', 'package.json', 'preload.cjs', 'render.js', 'image-engine.cjs', 'en/index.html', 'en/editor.js', 'en/render.js',
  'en/white-script/white-script.mjs', 'cosmetics.js', 'photo.js',
  'pico/pico.js', 'pico/facefinder.bin', 'pico/NOTICE.txt', 'pico/LICENSE.txt', ...Object.keys(voiceSources)
]);
const packedFiles = Object.freeze([...sources, 'release-config.json'].sort());

function releaseConfig(mode, channel, origin) {
  assert.ok(['preview', 'release'].includes(mode), 'Modo esperado: preview ou release.');
  assert.ok(['direct', 'mas', 'windows'].includes(channel), 'Canal de distribuição inválido.');
  if (channel === 'mas') return { channel, serviceOrigin: null };
  const preview = mode === 'preview';
  const localPreview = 'http://127.0.0.1:4780';
  if (preview && (origin === undefined || origin === localPreview)) {
    return { channel, serviceOrigin: localPreview, preview: true };
  }
  const url = new URL(origin);
  assert.ok(url.protocol === 'https:' && !url.username && !url.password &&
    url.pathname === '/' && !url.href.includes('?') && !url.href.includes('#'), 'Informe uma origem HTTPS sem caminho ou credenciais.');
  const host = url.hostname;
  assert.match(host, /^(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}$/i, 'A origem deve usar um domínio DNS.');
  assert.doesNotMatch(host, /(?:^|\.)(?:localhost|local|internal)$/i, 'Informe um domínio público.');
  if (mode === 'release') {
    assert.doesNotMatch(host, /(?:^|\.)(?:invalid|test|example|example\.(?:com|net|org))$/i, 'O domínio de produção precisa estar configurado.');
  }
  return preview ? { channel, serviceOrigin: url.origin, preview: true } : { channel, serviceOrigin: url.origin };
}

function stageProduct(product, stage, config, publisher = 'HIDE-Z', productName = 'HIDE-Z') {
  assert.equal(fs.realpathSync(product), path.resolve(product), 'Diretório de produto deve ser real.');
  for (const file of sources) {
    const source = path.resolve(product, voiceSources[file] || file);
    assert.ok(fs.lstatSync(source).isFile() && fs.realpathSync(source) === source, 'Entrada imprópria: ' + file);
    if (file !== 'package.json') {
      fs.mkdirSync(path.dirname(path.join(stage, file)), { recursive: true });
      const target = path.join(stage, file);
      fs.copyFileSync(source, target, fs.constants.COPYFILE_EXCL);
      checkDistributedText(file, fs.readFileSync(target));
    }
  }
  const { main, version } = JSON.parse(fs.readFileSync(path.join(product, 'package.json')));
  assert.equal(main, 'main.cjs', 'Entrada do editor inesperada.');
  assert.match(version, /^\d+\.\d+\.\d+$/, 'Use uma versão numérica de três componentes.');
  const metadata = { name: 'hide-z', productName, version, main, description: 'HIDE-Z — Editor de vídeo', author: publisher };
  fs.writeFileSync(path.join(stage, 'package.json'), JSON.stringify(metadata, null, 2));
  fs.writeFileSync(path.join(stage, 'release-config.json'), JSON.stringify(config, null, 2));
}

async function verifyPayload(archive, stage) {
  const asar = await import('@electron/asar');
  const files = asar.listPackage(archive).map(file => file.replaceAll('\\', '/').replace(/^\//, ''))
    .filter(file => !asar.statFile(archive, path.normalize(file)).files).sort();
  assert.deepEqual(files, packedFiles, 'Inventário do ASAR difere das entradas aprovadas.');
  for (const file of files) {
    const data = asar.extractFile(archive, path.normalize(file));
    checkDistributedText(file, data);
    const expected = fs.readFileSync(path.join(stage, file));
    if (file === 'package.json') assert.deepEqual(JSON.parse(data), JSON.parse(expected));
    else assert.ok(data.equals(expected), 'O arquivo mudou dentro do ASAR: ' + file);
  }
}

module.exports = { sources, voiceSources, packedFiles, releaseConfig, stageProduct, verifyPayload };
