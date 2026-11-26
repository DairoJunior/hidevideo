'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {resolveProfile, createAccess} = require('../standalone/product/access.cjs');
const {mkdtemp, readFile, readdir, rm} = require('node:fs/promises');
const {tmpdir} = require('node:os');
const path = require('node:path');
const {createOutputStore} = require('../standalone/product/outputs.cjs');

test('a release pins its origin and its storefront, and development stays on loopback', () => {
  const profile = input => resolveProfile({packaged:true, platform:'darwin', mas:false,...input});
  assert.throws(()=>profile({config:{channel:'direct',serviceOrigin:'http://example.com'}}));
  assert.throws(()=>profile({config:{channel:'direct', serviceOrigin:'https://user:pass@site.test'}}));
  assert.throws(()=>profile({config:{channel:'mas',serviceOrigin:null}}));
  assert.throws(()=>profile({platform:'win32',config:{channel:'direct',serviceOrigin:'https://service.test'}}));
  assert.deepEqual(profile({mas:true,config:{channel:'mas',serviceOrigin:null}}),{channel:'mas',serviceOrigin:null});
  assert.throws(()=>resolveProfile({packaged:false,devOrigin:'https://outside.test'}));
  assert.equal(resolveProfile({packaged:false,devOrigin:'http://127.0.0.1:4780'}).serviceOrigin,'http://127.0.0.1:4780');
});

test('only a package labelled as a preview can use the local test portal', ()=>{
  const local='http://127.0.0.1:4780';
  const cfg={packaged:true,platform:'darwin',config:{channel:'direct',serviceOrigin:local,preview:true}};
  assert.equal(resolveProfile({...cfg,edition:'HIDE-Z Preview'}).serviceOrigin,local);
  assert.throws(()=>resolveProfile({...cfg,edition:'HIDE-Z'}));
  assert.throws(()=>resolveProfile({...cfg,edition:'HIDE-Z Preview',config:{...cfg.config,preview:false}}));
  assert.throws(()=>resolveProfile({...cfg,edition:'HIDE-Z Preview',config:{...cfg.config,serviceOrigin:'http://127.0.0.1:3001'}}));
});

test('the desktop checks current entitlement on every export, then revokes its token on sign out', async () => {
  let paid=true, invalidated=false;
  const service=async(url,options)=>{
    if(url.endsWith('/session')) return Response.json({token:'t'.repeat(48)});
    assert.equal(options.headers.Authorization,'Bearer '+'t'.repeat(48));
    if(url.endsWith('/logout')) { invalidated=true;return Response.json({ok:true}); }
    return Response.json({active:paid,email:'cliente@example.test'});
  };
  const access=createAccess({serviceOrigin:'https://service.test',channel:'direct'},service);
  await assert.rejects(access.authorize());
  assert.deepEqual(await access.login('cliente@example.test','customer-password'),{active:true,email:'cliente@example.test'});
  paid=false;
  await assert.rejects(access.authorize());
  await access.logout();
  assert.equal(invalidated,true);
  await assert.rejects(access.authorize());
});

test('exports preserve originals, clean interrupted files and use a unique final name', async t=>{
  const dir=await mkdtemp(path.join(tmpdir(),'hidez-files-'));
  t.after(()=>rm(dir,{recursive:true,force:true}));
  const outputs=createOutputStore(dir);
  await outputs.start('video.mp4','mp4');
  await assert.rejects(outputs.start('other.mp4','mp4'));
  await outputs.append(Uint8Array.from([1,2,3]));
  assert.equal(await outputs.finish(dir),'video-hidez-001.mp4');
  await outputs.start('video.mp4','mp4');
  await outputs.append(Uint8Array.from([4]));
  assert.equal(await outputs.finish(dir),'video-hidez-002.mp4');
  assert.deepEqual([...await readFile(path.join(dir,'video-hidez-001.mp4'))],[1,2,3]);
  await outputs.start('../video.mp4','mp4');
  await outputs.abort();
  assert.deepEqual((await readdir(dir)).sort(),['video-hidez-001.mp4','video-hidez-002.mp4']);
});

test('finaliza o MP4 com as ferramentas locais e preserva os fluxos, rejeitando arquivos inválidos', async t => {
  const {finalizeVideo} = require('../standalone/product/native-export.cjs');
  const bin = path.resolve(__dirname, '../standalone/media-runtime/bin');
  const ffmpeg = path.join(bin, 'ffmpeg');
  const ffprobe = path.join(bin, 'ffprobe');
  if (process.platform !== 'darwin' || process.arch !== 'arm64' || !require('node:fs').existsSync(ffmpeg)) return t.skip('Requer ferramentas nativas de teste.');
  const tmp = require('node:fs').mkdtempSync(path.join(require('node:os').tmpdir(), 'native-export-'));
  t.after(() => require('node:fs').rmSync(tmp, {recursive:true,force:true}));
  const execute = require('node:child_process').execFileSync;
  const input = path.join(tmp, 'export.mp4');
  execute(ffmpeg, ['-v','error','-f','lavfi','-i','color=s=64x64:r=12:d=1','-f','lavfi','-i','sine=d=1','-t','1','-c:v','libx264','-c:a','aac',input]);
  const result = await finalizeVideo(input, 'mp4', bin);
  assert.notEqual(result,input);
  function streams(file) {
    return execute(ffmpeg, ['-v','error','-i',file,'-map','0','-c','copy','-f','streamhash','-hash','sha256','-'],{encoding:'utf8'});
  }
  assert.equal(streams(result),streams(input));
  assert.equal(JSON.parse(execute(ffprobe,['-v','error','-show_entries','format=duration','-of','json',result])).format.duration,'1.000000');
  require('node:fs').writeFileSync(input,'broken');
  await assert.rejects(finalizeVideo(input,'mp4',bin));
});
