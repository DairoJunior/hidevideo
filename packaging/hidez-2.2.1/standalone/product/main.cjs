'use strict';
const {app,BrowserWindow,ipcMain,dialog,session,shell,protocol,net}=require('electron');
const path=require('node:path');
const fs=require('node:fs');
const {randomUUID}=require('node:crypto');
const {pathToFileURL}=require('node:url');
const {resolveProfile,createAccess}=require('./access.cjs');
const {createOutputStore,createDeliveries}=require('./outputs.cjs');
const {resolveEngine,processImage}=require('./image-engine.cjs');

const edition = app.isPackaged ? app.getName() : 'HIDE-Z Desenvolvimento';
app.setName('HIDE-Z');
app.setPath('userData',path.join(app.getPath('appData'),edition));
protocol.registerSchemesAsPrivileged([{scheme:'hidez',privileges:{standard:true,secure:true,supportFetchAPI:true}}]);
const page='hidez://editor/index.html';
const voiceDir=app.isPackaged ? path.join(__dirname,'white-script') : path.join(__dirname,'../design/white-script');
const speech=require(app.isPackaged ? './native-voice.cjs' : '../desktop/white-script.cjs');
const assets = new Map(['index.html','editor.js','app.css','render.js','cosmetics.js','photo.js','pico/pico.js','pico/facefinder.bin'].map(name=>['/'+name,path.join(__dirname,name)]));
for(const name of ['white-script.css','white-script.mjs','roteiros.mjs'])
  assets.set('/white-script/'+name,path.join(voiceDir,name));
const englishErrors = require('./errors.en.json');
let locale;
let win, profile, access, output, deliveries, destination, reservation, busy=Promise.resolve();
let imageEngine, imageController;
async function abortExport() {
  imageController?.abort();
  const job=reservation;reservation=null;destination=null;
  try {await output?.abort();}
  finally {if(job)await access.usage('cancel',{jobId:job.data.jobId}).catch(()=>{});}
}
async function renewExport() {
  await access.usage('reserve',reservation.data);
  reservation.renewAt=Date.now()+30*60*1000;
}
function deliver(email) {
  return deliveries.settle(email, async jobId => {
    try { return await access.usage('finish',{jobId}); }
    catch (error) {
      if (error.status === 403) await access.usage('cancel',{jobId}).catch(()=>{});
      throw error;
    }
  });
}
function serial(fn) {
  const pending=busy.then(fn);
  busy=pending.catch(()=>{});
  return pending;
}
function handle(name,fn) {
  ipcMain.handle('hidez:'+name,(event,...args)=>{
    if (!win || win.isDestroyed() || event.sender !== win.webContents ||
        event.senderFrame !== win.webContents.mainFrame || event.senderFrame.url !== page)
      throw new Error('Janela inválida.');
    let controller;
    if(name==='image-process'){
      if(imageController)throw new Error('Já existe uma exportação em andamento.');
      controller=new AbortController();imageController=controller;
    }
    const execute=()=>{controller?.signal.throwIfAborted();return fn(...args);};
    return (name==='image-cancel' ? Promise.resolve().then(execute) : serial(execute)).finally(()=>{
      if(controller && imageController===controller)imageController=null;
    }).catch(error => {
      if (locale === 'en-US' && Object.hasOwn(englishErrors, error.message)) throw new Error(englishErrors[error.message]);
      throw error;
    });
  });
}
async function openEditor() {
  win=new BrowserWindow({title:'HIDE-Z',width:1080,height:790,minWidth:560,minHeight:560,
    backgroundColor:'#101214',autoHideMenuBar:true,webPreferences:{
      preload:path.join(__dirname,'preload.cjs'),contextIsolation:true,sandbox:true,nodeIntegration:false,
      webviewTag:false,backgroundThrottling:false,devTools:!app.isPackaged
    }});
  win.webContents.setWindowOpenHandler(()=>({action:'deny'}));
  win.webContents.on('will-navigate',event=>event.preventDefault());
  win.webContents.on('will-attach-webview',event=>event.preventDefault());
  win.on('closed',()=>{imageController?.abort();win=null;serial(abortExport).catch(()=>{});});
  await win.loadURL(page);
}
if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on('second-instance',()=>{if(win){if(win.isMinimized())win.restore();win.focus();}});
  app.whenReady().then(async()=>{
    const config=app.isPackaged ? JSON.parse(fs.readFileSync(path.join(__dirname,'release-config.json'),'utf8')) : undefined;
    profile=resolveProfile({config,edition,packaged:app.isPackaged,platform:process.platform,mas:!!process.mas,devOrigin:process.env.HIDEZ_DEV_SERVICE_ORIGIN});
    if(config?.nativeImage)imageEngine=resolveEngine(process.resourcesPath);

    const systemLanguage = app.getPreferredSystemLanguages()[0] || app.getLocale();
    locale = /^pt(?:-|$)/i.test(systemLanguage) ? 'pt-BR' : 'en-US';
    if (profile.serviceOrigin) {
      try {
        const response = await fetch(profile.serviceOrigin + '/api/locale', {
          headers:{'Accept-Language':systemLanguage}, redirect:'error', signal:AbortSignal.timeout(1600)
        });
        if (response.ok) {
          const result = await response.json();
          if (['pt-BR','en-US'].includes(result.locale)) locale = result.locale;
        }
      } catch { /* Offline launches use the language of the operating system. */ }
    }
    access=createAccess(profile, fetch, locale);
    if (locale === 'en-US') {
      for (const name of ['index.html','editor.js','render.js','white-script/white-script.mjs'])
        assets.set('/'+name, path.join(__dirname,'en',name));
    }
    protocol.handle('hidez',req=>{
      const url=new URL(req.url), file=assets.get(url.pathname);
      if(req.method!=='GET'||url.host!=='editor'||!file)return new Response(null,{status:404});
      return net.fetch(pathToFileURL(file).href);
    });
    output=createOutputStore(app.getPath('temp'),app.isPackaged ? (config?.nativeMedia ? path.join(process.resourcesPath,'media-tools','bin') : undefined) : process.env.HIDEZ_DEV_MEDIA_BIN);
    deliveries=createDeliveries(path.join(app.getPath('userData'),'entregas'));
    session.defaultSession.setPermissionRequestHandler((_wc,_perm,respond)=>respond(false));
    session.defaultSession.setPermissionCheckHandler(()=>false);
    handle('profile',async()=>({channel:profile.channel,macVoices:process.platform==='darwin',imageEngines:!!imageEngine,...await access.status()}));
    handle('login',async(email,password)=>{
      const account=await access.login(email,password);
      if(account.email)await deliver(account.email);
      return {...account,channel:profile.channel,macVoices:process.platform==='darwin',imageEngines:!!imageEngine};
    });
    handle('logout',async()=>{await abortExport();await access.logout();});
    handle('voices',async()=>{await access.authorize('narration');return speech.listVoices();});
    handle('narration',async input=>{
      const account=await access.status();
      if(!account.active)throw new Error('É necessário ter uma licença ativa para gerar narração.');
      if(account.resources && !account.resources.includes('narration')) throw new Error('O plano não libera os recursos selecionados.');
      const track=await speech.generateVoice(input,{
        directory:path.join(app.getPath('userData'),'narracoes'),scope:account.email||'local',
        registry:{allow:file=>file},checkAccess(){}
      });
      await access.authorize('narration');
      return {name:track.name,bytes:track.bytes};
    });
    handle('portal',async()=>{if(profile.serviceOrigin) await shell.openExternal(profile.serviceOrigin+'/conta');});
    handle('image-cancel',()=>{imageController?.abort();});
    handle('image-process',async(bytes,options)=>{
      const controller=imageController;
      if(!imageEngine)throw new Error('O motor de imagens não está incluído nesta instalação.');
      if(!destination || (profile.channel!=='mas' && !reservation?.data.imageEdited))throw new Error('Inicie a exportação da foto antes do processamento.');
      await access.authorize('imageStudio');
      controller.signal.throwIfAborted();
      const result=await processImage(imageEngine,bytes,options,{tempRoot:app.getPath('temp'),signal:controller.signal});
      await access.authorize('imageStudio');
      controller.signal.throwIfAborted();
      return new Uint8Array(result);
    });
    handle('start',async(name,ext,videoBytes,voiceBytes,entryId,colorAdjusted,faceFiltered=false,imageEdited=false)=>{
      if(destination || reservation)throw new Error('Já existe uma exportação em andamento.');
      const account=await access.status();
      if(!account.active)throw new Error('É necessário ter uma licença ativa para exportar.');
      if (typeof faceFiltered!=='boolean' || typeof imageEdited!=='boolean' || imageEdited!==(ext==='png') || (imageEdited && voiceBytes!==0))
        throw new Error('Formato inválido.');
      if (profile.channel!=='mas' && ((faceFiltered && !account.resources?.includes('faceFilter')) || (imageEdited && !account.resources?.includes('imageStudio'))))
        throw new Error('O plano não libera os recursos selecionados.');
      let directory=app.getPath('downloads');
      if(profile.channel==='mas'){
        const picked=await dialog.showOpenDialog(win,{title:locale === 'en-US' ? 'Save exports in this folder' : 'Salvar exportação nesta pasta',properties:['openDirectory','createDirectory']});
        if(picked.canceled)throw new Error('Exportação cancelada.');
        directory=picked.filePaths[0];
      }
      try {
        if(profile.channel!=='mas'){
          if(typeof entryId!=='string' || !/^[0-9a-f-]{36}$/i.test(entryId))throw new Error('Vídeo da fila inválido.');
          const ready=await deliver(account.email);
          if(ready?.entryId===entryId)return ready.name;
          reservation={email:account.email,entryId,data:{jobId:randomUUID(),videoBytes,voiceBytes,colorAdjusted,faceFiltered,imageEdited}};
          await renewExport();
        }
        await output.start(name,ext);
        destination=directory;
      } catch(error) {await abortExport();throw error;}
    });
    handle('append',async bytes=>{
      if(reservation && Date.now()>=reservation.renewAt)await renewExport();
      await output.append(bytes);
    });
    handle('finish',async()=>{
      try {
        if(profile.channel==='mas')return await output.finish(destination);
        const {email,data,entryId}=reservation;
        await renewExport();
        await output.stage(destination,data.jobId,item=>deliveries.save(email,{...item,entryId}));
        // The journal owns this completed video, including retries after a lost response.
        reservation=null;
        return (await deliver(email)).name;
      } finally {destination=null;}
    });
    handle('abort',abortExport);
    await openEditor();
    app.on('activate',()=>{if(!win)openEditor().catch(()=>app.quit());});
  }).catch(()=>{dialog.showErrorBox('HIDE-Z','O editor não conseguiu abrir. Confira a configuração desta instalação.');app.quit();});
}
app.on('window-all-closed',()=>{serial(async()=>{await abortExport();app.quit();}).catch(()=>app.quit());});
