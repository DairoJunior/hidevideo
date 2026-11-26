'use strict';
const fs = require('node:fs/promises');
const path = require('node:path');
const {createHash} = require('node:crypto');
const {execFile} = require('node:child_process');
const {promisify} = require('node:util');
const execute = promisify(execFile);
const languages = new Set(['pt','en','es','de','fr','it']);
const digest = value => createHash('sha256').update(value).digest('hex');

async function say(args, timeout) {
  try { return (await execute('/usr/bin/say', args, {timeout, maxBuffer:1024 * 1024})).stdout; }
  catch { throw new Error('O macOS não conseguiu usar a voz. Confira as vozes instaladas e tente novamente.'); }
}

async function windowsSpeech(mode, options = {}) {
  const executable = path.join(process.env.SystemRoot, 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe');
  const script = await fs.readFile(path.join(__dirname, 'voices-win.ps1'), 'utf8');
  try {
    const result = await execute(executable, ['-NoProfile','-NonInteractive','-Command',script], {
      windowsHide:true, timeout:mode==='list' ? 20000 : 120000, maxBuffer:1024*1024,
      env:{...process.env, HIDEZ_SPEECH_MODE:mode, ...options}
    });
    return result.stdout;
  } catch { throw new Error('O Windows não conseguiu usar a voz. Confira as vozes de fala instaladas.'); }
}

async function listVoices() {
  if (process.platform === 'win32') {
    const voices = JSON.parse(await windowsSpeech('list'));
    return voices.filter(v => typeof v.name === 'string' && typeof v.language === 'string' && languages.has(v.language.slice(0,2)));
  }
  const voices = new Map();
  for (const line of (await say(['-v','?'], 20_000)).split('\n')) {
    const row = /^(.+?)\s+([a-z]{2}_[A-Z]{2})\s+#/.exec(line);
    if (!row || !languages.has(row[2].slice(0,2))) continue;
    const name = row[1].trim();
    voices.set(name + '/' + row[2], {name, language:row[2]});
  }
  return [...voices.values()];
}

async function readWave(file) {
  const info = await fs.stat(file);
  if (!info.isFile() || info.size < 44 || info.size > 32*1024*1024) throw new Error('A voz não gerou uma faixa WAV válida.');
  const bytes = await fs.readFile(file);
  let pcm = false, hasSamples = false;
  for (let at=12; at+8<=bytes.length;) {
    const size = bytes.readUInt32LE(at+4);
    const start = at+8;
    if (start+size>bytes.length) break;
    const type = bytes.toString('ascii', at, at+4);
    if (type==='fmt ' && size>=16) pcm = bytes.readUInt16LE(start)===1 &&
      bytes.readUInt32LE(start+4)===24000 && bytes.readUInt16LE(start+14)===16;
    if (type==='data' && size>=2) hasSamples=true;
    at=start+size+(size % 2);
  }
  if (bytes.toString('ascii',0,4)!=='RIFF' || bytes.toString('ascii',8,12)!=='WAVE' || !pcm || !hasSamples) {
    throw new Error('O sistema não gerou uma faixa WAV PCM de 24 kHz.');
  }
  return bytes;
}

async function generateVoice(input, {directory, scope, registry, checkAccess}) {
  checkAccess();
  const {language, voice, text} = input || {};
  if (!languages.has(language)) throw new Error('Escolha um idioma disponível.');
  if (typeof text!=='string' || text.length>1000 || !text.isWellFormed() || /[\x00-\x08\x0b\x0c\x0e-\x1f]/.test(text)) {
    throw new Error('Digite um texto válido com até 1.000 caracteres.');
  }
  const spoken = text.replace(/[\[\]]/g,'').trim();
  if (!spoken) throw new Error('Escreva o texto da voz.');
  const voices = await listVoices();
  if (!voices.some(v => v.name===voice && v.language.startsWith(language+'_'))) {
    throw new Error('Escolha uma voz instalada para este idioma.');
  }
  const folder = path.join(directory,digest(scope));
  await fs.mkdir(folder,{recursive:true,mode:0o700});
  const file = path.join(folder, digest(JSON.stringify([language,voice,spoken])) + '.wav');
  let bytes;
  try { bytes=await readWave(file); }
  catch (error) {
    if (error.code!=='ENOENT') throw error;
    const work = await fs.mkdtemp(path.join(folder,'.gerando-'));
    try {
      const source = path.join(work,'roteiro.txt'), output = path.join(work,'voz.wav');
      await fs.writeFile(source,spoken,{mode:0o600});
      if (process.platform === 'win32') {
        await windowsSpeech('render',{HIDEZ_SPEECH_VOICE:voice,HIDEZ_SPEECH_INPUT:source,HIDEZ_SPEECH_OUTPUT:output});
      } else {
        await say(['-v', voice, '-o', output, '--file-format=WAVE', '--data-format=LEI16@24000', '-f', source],120_000);
      }
      bytes = await readWave(output);
      await fs.chmod(output,0o600);
      checkAccess();
      try { await fs.link(output,file); }
      catch (e) { if (e.code!=='EEXIST') throw e; bytes=await readWave(file); }
    } finally { await fs.rm(work,{recursive:true,force:true}); }
  }
  checkAccess();
  return {name:'White Script - '+voice+'.wav', path:registry.allow(file), bytes};
}

module.exports = {listVoices, generateVoice};
