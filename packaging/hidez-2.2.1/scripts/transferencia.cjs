'use strict';
const path = require('node:path');
const fs = require('node:fs');
const os = require('node:os');
const {spawnSync, spawn} = require('node:child_process');
const project = path.resolve(__dirname,'..');
const tools = path.resolve(project,'../Ferramentas');
const release = path.join(project,'standalone/release');
const commerce = path.join(project,'standalone/commerce');
const windows = process.platform === 'win32';
const media = path.join(project,'standalone/media-runtime',windows ? 'windows-x64' : 'bin');
const nodeDir = path.dirname(process.execPath);
const npm = windows ? path.join(nodeDir,'node_modules/npm/bin/npm-cli.js') : path.join(nodeDir,'../lib/node_modules/npm/bin/npm-cli.js');
const env = {...process.env,PATH:[media,nodeDir,process.env.PATH].join(path.delimiter),
  electron_config_cache:path.resolve(project,'../.ambiente/electron-cache'),HIDEZ_FFMPEG_BUILD_CACHE:media,
  ELECTRON_BUILDER_CACHE:path.resolve(project,'../.ambiente/builder')};
for (const key of Object.keys(env)) {
  if (/^HIDEZ_/.test(key) && key!=='HIDEZ_FFMPEG_BUILD_CACHE') delete env[key];
}
const data = path.resolve(process.env.HIDEZ_TRANSFER_LOCAL_DIR || path.join(os.homedir(),'.hidez','transferencia-dev'));
const origin = 'http://127.0.0.1:4792';
Object.assign(env,{HIDEZ_DEV_MEDIA_BIN:media,HIDEZ_PUBLIC_ORIGIN:origin,HIDEZ_DEV_SERVICE_ORIGIN:origin,HIDEZ_DATA_DIR:data,HIDEZ_COMMERCE_HOST:'127.0.0.1',HIDEZ_COMMERCE_PORT:'4792'});
function run(exe,args,cwd=project,extra=env) {
  const p=spawnSync(exe,args,{env:extra,cwd,stdio:'inherit'});
  if(p.error)throw p.error;
  if(p.status!==0)throw Error(path.basename(exe)+' terminou com '+(p.signal||p.status));
}
function electron() {return require(path.join(release,'node_modules/electron'));}
function prepare() {
  const npmCache=path.resolve(project,'../.ambiente/npm-cache');
  fs.cpSync(path.join(tools,'npm-cache'),npmCache,{recursive:true});
  fs.cpSync(path.join(tools,'electron-cache'),env.electron_config_cache,{recursive:true});
  for(const cwd of [project,commerce,release])
    run(process.execPath,[npm,'ci','--offline','--cache',npmCache,'--ignore-scripts','--no-fund','--no-audit'],cwd);
  run(process.execPath,[path.join(release,'node_modules/electron/install.js')],release);
}
function ready() {
  if(!fs.existsSync(path.join(release,'node_modules/electron/path.txt')) ||
    !fs.existsSync(path.join(project,'node_modules/acorn/package.json')) ||
    !fs.existsSync(path.join(commerce,'node_modules/@vercel/blob/package.json'))) prepare();
}
function configureLocalWebMedia() {
  fs.mkdirSync(data,{recursive:true,mode:0o700});
  const crypto = require('node:crypto');
  const keyFile = path.join(data,'web-media.key');
  if (!fs.existsSync(keyFile)) {
    const temporary = path.join(data,crypto.randomUUID()+'.tmp');
    fs.writeFileSync(temporary,crypto.randomBytes(32).toString('hex'),{flag:'wx',mode:0o600});
    try {
      fs.linkSync(temporary,keyFile);
    } catch (error) {
      if (error.code !== 'EEXIST') throw error;
    } finally {
      fs.unlinkSync(temporary);
    }
  }
  const key = fs.readFileSync(keyFile,'utf8');
  if (!/^[a-f0-9]{64}$/.test(key)) throw Error('Confira a chave do processador na pasta de dados local.');
  Object.assign(env,{
    HIDEZ_MEDIA_SECRET:key, HIDEZ_MEDIA_ORIGIN:'http://127.0.0.1:4793',
    HIDEZ_MEDIA_HOST:'127.0.0.1', HIDEZ_MEDIA_PORT:'4793', HIDEZ_MEDIA_DIR:path.join(data,'midia')
  });
}
function python() {
  const folder=path.resolve(project,'../.ambiente/python');
  const executable=path.join(folder,windows?'python.exe':'bin/python3');
  const wheels=path.join(tools,'python',windows?'windows-x64':'mac-arm64');
  if(!fs.existsSync(executable))run('tar',['-xf',path.join(wheels,'python-3.12.16.tar.gz'),'-C',path.dirname(folder)]);
  return {executable,wheels};
}
function testMakeup(){
  const {executable,wheels}=python();
  run(executable,['-m','pip','install','--disable-pip-version-check','--no-index','--find-links',wheels,'numpy==2.2.6','opencv-python-headless==4.12.0.88']);
  run(executable,['-m','unittest','discover','-s','tests','-p','test_beauty.py'],project,{...env,PYTHONDONTWRITEBYTECODE:'1'});
}
async function main(){
  const command=process.argv[2]||'iniciar';
  if(command==='conferir'){
    const top = fs.realpathSync(path.dirname(project));
    const manifest = JSON.parse(fs.readFileSync(path.join(top,'Integridade.json'),'utf8'));
    if (manifest.format !== 1 || manifest.algorithm !== 'sha256' || !Array.isArray(manifest.files) || !manifest.files.length) {
      throw Error('Formato de manifesto desconhecido.');
    }
    for (const item of manifest.files) {
      if (typeof item.path !== 'string' || item.path.split('/').some(part => !part || part === '.' || part === '..') ||
          item.path.includes('\\') || path.isAbsolute(item.path)) {
        throw Error('Caminho inválido no manifesto.');
      }
      const filename = path.resolve(top,item.path);
      const relativePath = path.relative(top,filename);
      if (!relativePath || relativePath.startsWith('..' + path.sep) || path.isAbsolute(relativePath) ||
          path.relative(filename,fs.realpathSync(filename)) !== '' || !fs.lstatSync(filename).isFile() ||
          fs.statSync(filename).size !== item.bytes) {
        throw Error('Cópia incompleta ou redirecionada em ' + item.path);
      }
      const hash=require('node:crypto').createHash('sha256');
      for await(const chunk of fs.createReadStream(filename))hash.update(chunk);
      if(hash.digest('hex')!==item.sha256)throw Error('Arquivo alterado: '+item.path);
    }
    console.log(manifest.files.length+' arquivos conferidos por SHA-256.');
    return;
  }
  if(command==='preparar')return prepare();
  if(command==='testar-maquiagem')return testMakeup();
  if(command==='admin'){
    const {localAdminUrl}=require(path.join(commerce,'master.cjs'));
    console.log('Abra no navegador deste computador. Este endereço é privado.\n'+localAdminUrl(env));
    return;
  }
  ready();
  if(['iniciar','portal','worker'].includes(command))configureLocalWebMedia();
  if(command==='worker')return run(process.execPath,[path.join(commerce,'web-media/worker.cjs')]);
  if(command==='portal')return run(process.execPath,[path.join(commerce,'server.cjs')]);
  if(command==='editor')return run(electron(),[path.join(project,'standalone/product')]);
  if(command==='idiomas')return run(process.execPath,[path.join(project,'scripts/build-locales.cjs'),'--check']);
  if(command==='testar'){
    const names=fs.readdirSync(path.join(project,'tests')).filter(n=>n.endsWith('.test.cjs')).sort();
    return run(process.execPath,['--test','--test-concurrency=1',...names.map(n=>path.join('tests',n))],project,
      {...env,HIDEZ_ELECTRON_BINARY:electron()});
  }
  if(command==='empacotar'){
    const platform=windows?'win32-x64':'darwin-arm64';
    const cache=path.join(tools,'electron-cache');
    const zips=fs.readdirSync(cache).map(d=>path.join(cache,d,'electron-v45.4.1-'+platform+'.zip'));
    const electronZip=zips.find(f=>fs.existsSync(f));
    if(!electronZip)throw Error('Distribuição do Electron ausente para '+platform);
    fs.cpSync(path.join(tools,'builder-downloads'),path.join(env.ELECTRON_BUILDER_CACHE,'downloads'),{recursive:true});
    return run(process.execPath,['build.cjs','preview',windows?'windows':'direct',windows?'x64':'arm64'],release,
      {...env,HIDEZ_BUILD_PYTHON:python().executable,HIDEZ_ELECTRON_ZIP:electronZip,HIDEZ_SERVICE_ORIGIN:'https://api.hidevideo.pro'});
  }
  if(command!=='iniciar')throw Error('Use conferir, iniciar, preparar, admin, portal, worker, editor, idiomas, testar, testar-maquiagem ou empacotar.');
  const {createService}=require(path.join(commerce,'server.cjs'));
  const service=createService({env});
  const {once}=require('node:events');
  try {
    service.server.listen(4792,'127.0.0.1');await once(service.server,'listening');
    console.log('Portal local em '+origin+' · conta em '+origin+'/conta');
    console.log('Para configurar o primeiro administrador, execute o lançador com o argumento admin em outro terminal.');
    const child=spawn(electron(),[path.join(project,'standalone/product')],{cwd:project,env,stdio:'inherit'});
    const [code]=await once(child,'exit');if(code)process.exitCode=code;
  } finally {
    service.server.closeAllConnections();
    if(service.server.listening)await new Promise(done=>service.server.close(done));
    service.db.close();
  }
}
main().catch(e=>{console.error(e.message);process.exitCode=1;});
