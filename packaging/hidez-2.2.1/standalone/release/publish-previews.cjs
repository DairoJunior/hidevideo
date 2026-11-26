'use strict';

const path = require('node:path');
const {stat} = require('node:fs/promises');
const {createReadStream} = require('node:fs');
const {createHash} = require('node:crypto');
const {createRequire} = require('node:module');
const commerce = createRequire(require.resolve('../commerce/package.json'));
const {put, head, BlobNotFoundError} = commerce('@vercel/blob');
const {hostedPreview, downloadPreview} = commerce('./downloads.cjs');

async function verify(stream, file) {
  const hash = createHash('sha256');
  let bytes = 0;
  for await (const part of stream) {
    bytes += part.length;
    hash.update(part);
  }
  if (bytes !== file.bytes || hash.digest('hex') !== file.sha256) throw Error('Integridade inválida em ' + file.filename);
}

async function publish(directory, platform) {
  const file = hostedPreview(process.env, platform);
  if (!file) throw Error('Configure o canal de prévia e o armazenamento privado.');
  const source = path.join(directory, file.filename);
  if (!(await stat(source)).isFile()) throw Error('Instalador ausente.');
  await verify(createReadStream(source), file);
  let metadata;
  try {
    metadata = await head(file.pathname);
  } catch (error) {
    if (!(error instanceof BlobNotFoundError)) throw error;
    metadata = await put(file.pathname, createReadStream(source), {access:'private', multipart:true,
      contentType:'application/octet-stream', addRandomSuffix:false, allowOverwrite:false});
  }
  if (!new URL(metadata.url).hostname.endsWith('.private.blob.vercel-storage.com')) throw Error('O arquivo exige armazenamento privado.');
  const anonymous = await fetch(metadata.url, {method:'HEAD'});
  if (![401,403,404].includes(anonymous.status)) throw Error('Verifique a privacidade do instalador.');
  let url;
  await downloadPreview(process.env, platform, {writeHead(_, headers){url = headers.Location;}, end(){}}, () => true);
  const response = await fetch(url);
  if (!response.ok) throw Error('Falha ao baixar instalador publicado (' + response.status + ').');
  if (!/attachment/i.test(response.headers.get('content-disposition') || '')) throw Error('O navegador não recebeu um anexo.');
  await verify(response.body, file);
  console.log(file.filename, file.bytes, 'bytes · SHA-256 verificado');
}

(async () => {
  const directory = process.argv[2];
  if (!directory) throw Error('Informe o diretório que contém os instaladores.');
  for (const platform of ['mac','windows']) await publish(directory, platform);
})().catch(error => {
  console.error(error.name, String(error.message).replace(/https?:\/\/\S+|vercel_blob_\S+/gi,'[oculto]'));
  process.exitCode = 1;
});
