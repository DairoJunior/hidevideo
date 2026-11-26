'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const os=require('node:os');
const vm=require('node:vm');
const {createRequire}=require('node:module');
const {randomUUID}=require('node:crypto');
const {stageProduct}=require('../standalone/release/staging.cjs');
const {createAccess}=require('../standalone/product/access.cjs');

test('native photo processing follows editor IPC, entitlement, reservation and unique delivery', {timeout:180000}, async t=>{
  const resources=path.resolve(__dirname,'../standalone/release/native-engines/'+process.platform+'-'+process.arch);
  if(!fs.existsSync(path.join(resources,'image-engine/manifest.json')))return t.skip('Native image worker is required.');
  const dir=fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(),'hidez-desktop-integration-')));
  t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
  const stage=path.join(dir,'product');fs.mkdirSync(stage);
  stageProduct(path.resolve(__dirname,'../standalone/product'),stage,
    {channel:process.platform==='win32'?'windows':'direct',serviceOrigin:'https://service.example.test',preview:true,nativeImage:true,nativeMedia:false},'HIDE-Z','HIDE-Z Preview');
  const handlers=new Map(),calls=[];let window,errorBox,holdAccess=false,releaseAccess,accessStarted;
  const service=async(url,options={})=>{
    if(url.endsWith('/api/locale'))return Response.json({locale:'pt-BR'});
    if(url.endsWith('/session'))return Response.json({token:'t'.repeat(48)});
    if(url.endsWith('/access')){
      if(holdAccess){holdAccess=false;await new Promise(resolve=>{releaseAccess=resolve;accessStarted();});}
      return Response.json({active:true,email:'cliente@example.test',resources:['imageStudio']});
    }
    if(url.includes('/usage/')){calls.push({action:url.split('/').at(-1),data:JSON.parse(options.body)});return Response.json({ok:true});}
    throw new Error('Unexpected test service endpoint: '+url);
  };
  const app={isPackaged:true,getName:()=> 'HIDE-Z Preview',setName(){},setPath(){},
    getPath:()=>dir,requestSingleInstanceLock:()=>true,on(){},whenReady:()=>Promise.resolve(),
    getPreferredSystemLanguages:()=>['pt-BR'],getLocale:()=> 'pt-BR',quit(){}};
  class BrowserWindow{
    constructor(){window=this;this.webContents={mainFrame:{url:'hidez://editor/index.html'},setWindowOpenHandler(){},on(){}};}
    on(){}isDestroyed(){return false;}async loadURL(){}
  }
  const electron={app,BrowserWindow,ipcMain:{handle:(name,fn)=>handlers.set(name,fn)},
    dialog:{showErrorBox:(...args)=>{errorBox=args.join(':');}},
    session:{defaultSession:{setPermissionRequestHandler(){},setPermissionCheckHandler(){}}},
    shell:{},protocol:{registerSchemesAsPrivileged(){},handle(){}},net:{}};
  const localRequire=createRequire(path.join(stage,'main.cjs'));
  const context={require:name=>name==='electron'?electron:name==='./access.cjs'?{
    resolveProfile:localRequire('./access.cjs').resolveProfile,
    createAccess:(profile,_request,locale)=>createAccess(profile,service,locale)
  }:localRequire(name),__dirname:stage,console,URL,Response,Uint8Array,AbortController,
    fetch:service,process:{...process,resourcesPath:resources,mas:false},setTimeout,clearTimeout};
  vm.runInNewContext(fs.readFileSync(path.join(stage,'main.cjs'),'utf8'),context,{filename:path.join(stage,'main.cjs')});
  await new Promise(resolve=>setImmediate(resolve));
  assert.ok(handlers.has('hidez:profile'),errorBox||'Editor IPC did not initialize.');
  const event=()=>({sender:window.webContents,senderFrame:window.webContents.mainFrame});
  const invoke=(name,...args)=>handlers.get('hidez:'+name)(event(),...args);
  const loadedProfile=await invoke('profile');
  assert.equal(loadedProfile.imageEngines,true);
  assert.equal(loadedProfile.channel,process.platform==='win32'?'windows':'direct');
  await invoke('login','cliente@example.test','local-test-password');
  await assert.rejects(invoke('image-process',new Uint8Array(),{mode:'hide_image_2'}),/Inicie a exportação/);
  const input=fs.readFileSync(path.join(__dirname,'fixtures/complete-input.jpg'));
  await invoke('start','foto.png','png',input.length,0,randomUUID(),false,false,true);
  const output=await invoke('image-process',input,{mode:'hide_image_2',profile:'fast'});
  assert.ok(output.length>33);
  assert.notDeepEqual(Buffer.from(output),input);
  await invoke('append',output);
  const name=await invoke('finish');
  assert.match(name,/^foto-hidez-\d+\.png$/);
  assert.deepEqual(fs.readFileSync(path.join(dir,name)),Buffer.from(output));
  assert.equal(calls.filter(c=>c.action==='finish').length,1);
  assert.equal(calls.filter(c=>c.action==='cancel').length,0);
  assert.ok(calls.filter(c=>c.action==='reserve').every(c=>c.data.imageEdited===true));
  await invoke('start','cancelada.png','png',input.length,0,randomUUID(),false,false,true);
  const authorization=new Promise(resolve=>{accessStarted=resolve;});
  holdAccess=true;
  const processing=invoke('image-process',input,{mode:'hide_image_2',profile:'fast'});
  await authorization;
  await invoke('image-cancel');
  releaseAccess();
  await assert.rejects(processing,{name:'AbortError'});
  await invoke('abort');
  await invoke('start','fila-cancelada.png','png',input.length,0,randomUUID(),false,false,true);
  const profilePaused=new Promise(resolve=>{accessStarted=resolve;});holdAccess=true;
  const busyProfile=invoke('profile');await profilePaused;
  const queued=invoke('image-process',input,{mode:'hide_image_2',profile:'fast'});
  await invoke('image-cancel');releaseAccess();await busyProfile;
  await assert.rejects(queued,{name:'AbortError'});
  await invoke('abort');
});
