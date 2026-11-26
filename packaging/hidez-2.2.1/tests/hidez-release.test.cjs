'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { createRequire } = require('node:module');
const release = path.resolve(__dirname, '../standalone/release');
const localRequire = createRequire(path.join(release, 'package.json'));
const { sources, voiceSources, packedFiles, releaseConfig, stageProduct, verifyPayload } = localRequire('./staging.cjs');

function fixture(t) {
  const temp = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'hide-z-release-test-')));
  t.after(() => fs.rmSync(temp, { recursive: true, force: true }));
  const product = path.join(temp, 'product');
  const stage = path.join(temp, 'stage');
  fs.mkdirSync(product);
  fs.mkdirSync(stage);
  for (const file of sources) {
    const target = path.resolve(product, voiceSources[file] || file);
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, 'content of ' + file);
  }
  const metadata = { main: 'main.cjs', version: '2.1.0', scripts: { postinstall: 'never' }, dependencies: { omitted: '*' } };
  fs.writeFileSync(path.join(product, 'package.json'), JSON.stringify(metadata));
  return { temp, product, stage };
}

test('produção exige origem pública HTTPS e o MAS funciona sem servidor', () => {
  assert.deepEqual(releaseConfig('release', 'mas'), { channel: 'mas', serviceOrigin: null });
  assert.deepEqual(releaseConfig('release', 'windows', 'https://app.hidez.com/'),
    { channel: 'windows', serviceOrigin: 'https://app.hidez.com' });
  for (const invalid of [undefined, 'https://hidez.invalid', 'https://example.com', 'https://a.localhost',
    'https://127.0.0.1', 'http://app.hidez.com', 'https://user:password@app.hidez.com',
    'https://app.hidez.com/extra', 'https://app.hidez.com/?', 'https://app.hidez.com/#']) {
    assert.throws(() => releaseConfig('release', 'direct', invalid));
  }
  assert.deepEqual(releaseConfig('preview', 'direct'), {channel:'direct', serviceOrigin:'http://127.0.0.1:4780', preview:true});
  assert.equal(releaseConfig('preview', 'windows', 'https://qa.hidez.com').preview, true);
  for (const invalid of ['http://127.0.0.1:4781', 'http://localhost:4780', 'http://127.0.0.1:4780/extra', 'http://qa.hidez.com']) {
    assert.throws(() => releaseConfig('preview', 'direct', invalid));
  }
  assert.throws(() => releaseConfig('release', 'anything', 'https://app.hidez.com'));
  assert.throws(() => releaseConfig('invalid', 'mas'));
});

test('o estágio preserva somente o produto revisado e gera metadados HIDE-Z', t => {
  const { product, stage } = fixture(t);
  fs.writeFileSync(path.join(product, 'vendor.asar'), 'reference');
  fs.writeFileSync(path.join(product, '.env'), 'ignored');
  fs.writeFileSync(path.join(product, 'release-config.json'), '{"channel":"mas"}');
  stageProduct(product, stage, releaseConfig('preview', 'direct'), 'HIDE-Z', 'HIDE-Z Preview');
  assert.deepEqual(fs.readdirSync(stage, { recursive: true }).map(file => String(file).replaceAll('\\','/'))
    .filter(file => fs.statSync(path.join(stage, file)).isFile()).sort(), packedFiles);
  const metadata = JSON.parse(fs.readFileSync(path.join(stage, 'package.json')));
  assert.equal(metadata.name, 'hide-z');
  assert.equal(metadata.productName, 'HIDE-Z Preview');
  assert.equal(metadata.version, '2.1.0');
  assert.equal(metadata.dependencies, undefined);
  assert.equal(metadata.scripts, undefined);
  assert.equal(JSON.parse(fs.readFileSync(path.join(stage, 'release-config.json'))).channel, 'direct');
});

test('arquivos obrigatórios ausentes ou redirecionados impedem o pacote', t => {
  const { temp, stage, product } = fixture(t);
  const source = path.join(product, sources[0]);
  fs.unlinkSync(source);
  assert.throws(() => stageProduct(product, stage, {channel:'mas',serviceOrigin:null}), /ENOENT/);
  if (process.platform === 'win32') return; // Creating file symlinks can require elevated Windows privileges.
  fs.writeFileSync(path.join(temp, 'outside'), 'reference');
  fs.symlinkSync(path.join(temp, 'outside'), source);
  assert.throws(() => stageProduct(product, stage, {channel:'mas',serviceOrigin:null}), /imprópria/);
});

test('a inspeção compara cada byte de conteúdo e rejeita entradas extras no ASAR', async t => {
  const { product, stage, temp } = fixture(t);
  const asar = localRequire('@electron/asar');
  stageProduct(product, stage, releaseConfig('release', 'mas'));
  const archive = path.join(temp, 'app.asar');
  await asar.createPackage(stage, archive);
  await verifyPayload(archive, stage);
  fs.appendFileSync(path.join(stage, 'main.cjs'), 'changed');
  await assert.rejects(verifyPayload(archive, stage), /mudou/);
  fs.writeFileSync(path.join(stage, 'extra.js'), 'unexpected');
  const extra = path.join(temp, 'extra.asar');
  await asar.createPackage(stage, extra);
  await assert.rejects(verifyPayload(extra, stage), /Inventário/);
});

test('o pacote recusa materiais de desenvolvimento e credenciais em arquivos aprovados', t => {
  for (const sample of [
    '//# sourceMappingURL=data:application/json;base64,AAAA',
    '/*# sourceMappingURL=private.css.map */',
    '-----BEGIN PRIVATE KEY-----',
    'sk_live_' + 'x'.repeat(32),
    'rk_live_' + 'x'.repeat(32),
    'whsec_' + 'x'.repeat(32)
  ]) {
    const {product,stage} = fixture(t);
    fs.writeFileSync(path.join(product, 'editor.js'), sample);
    assert.throws(() => stageProduct(product, stage, releaseConfig('preview','direct')), error =>
      /distribuição/.test(error.message) && !error.message.includes(sample));
  }
});

test('a verificação também reconhece segredos sem prefixo configurados no ambiente de distribuição', () => {
  const {checkDistributedText} = require('../standalone/commerce/distribution.cjs');
  for (const name of ['HIDEZ_HUBLA_WEBHOOK_TOKEN','HIDEZ_LASTLINK_WEBHOOK_SECRET']) {
    const token = 'somente-para-este-teste-123456';
    assert.throws(() => checkDistributedText('config.js', Buffer.from('const valor = "' + token + '"'), {[name]:token}),
      error => /distribuição/.test(error.message) && !error.message.includes(token));
  }
});

test('commercial previews include the pinned MIT face detector and its notices', () => {
  const {createHash}=require('node:crypto');
  const product=path.resolve(release,'../product');
  const hashes={
    'pico/pico.js':'785b981cc79e5fa3f7557dc3fa7773629d7529994d7627de41b77d8687649309',
    'pico/facefinder.bin':'d8014993e7298c7b1865d1f8b855d6dbf4ec5c808bf879e2091ab6837abf90cd'
  };
  for(const [file,digest] of Object.entries(hashes)){
    assert.ok(packedFiles.includes(file));
    assert.equal(createHash('sha256').update(fs.readFileSync(path.join(product,file))).digest('hex'),digest);
  }
  for(const file of ['pico/LICENSE.txt','pico/NOTICE.txt'])assert.ok(packedFiles.includes(file));
  assert.ok(packedFiles.includes('image-engine.cjs'));
  assert.doesNotMatch(packedFiles.join('\n'),/adversarial|safe.speak|hide.copy|celebrifilter/i);
});
