'use strict';
const fs=require('node:fs');
const fsp=require('node:fs/promises');
const path=require('node:path');
const os=require('node:os');
const {spawn}=require('node:child_process');
const MAX_PNG_BYTES=256*1024*1024;
const signature=Buffer.from('89504e470d0a1a0a','hex');

function validatePNG(value){
  if(!(value instanceof Uint8Array)||value.byteLength<33||value.byteLength>MAX_PNG_BYTES)throw new Error('Imagem PNG inválida.');
  const bytes=Buffer.from(value.buffer,value.byteOffset,value.byteLength);
  if(!bytes.subarray(0,8).equals(signature)||bytes.readUInt32BE(8)!==13||bytes.toString('ascii',12,16)!=='IHDR')throw new Error('Imagem PNG inválida.');
  const width=bytes.readUInt32BE(16),height=bytes.readUInt32BE(20);
  if(!width||!height||width>16384||height>16384||width*height>48000000)throw new Error('A imagem excede as dimensões ou os 48 megapixels permitidos.');
  return bytes;
}

function validateInputImage(value){
  if(!(value instanceof Uint8Array)||value.byteLength<12||value.byteLength>20*1024*1024)throw new Error('Os motores aceitam fotos de até 20 MiB.');
  const bytes=Buffer.from(value.buffer,value.byteOffset,value.byteLength);
  let extension;
  if(bytes.subarray(0,8).equals(signature)){
    validatePNG(bytes);
    if(bytes.readUInt32BE(16)>8192||bytes.readUInt32BE(20)>8192||bytes.readUInt32BE(16)*bytes.readUInt32BE(20)>40000000)throw new Error('Os motores aceitam até 40 megapixels e 8.192 pixels por lado.');
    extension='png';
  }else if(bytes[0]===255&&bytes[1]===216&&bytes[2]===255)extension='jpg';
  else if(bytes.toString('ascii',0,4)==='RIFF'&&bytes.toString('ascii',8,12)==='WEBP')extension='webp';
  else throw new Error('Escolha uma foto JPEG, PNG ou WebP válida.');
  // The worker reads JPEG/WebP headers and enforces dimensions before decoding pixels.
  return {bytes,extension};
}

function validateOptions(options={}){
  if(!options||typeof options!=='object'||Array.isArray(options)||!['hide_image_1','hide_image_2'].includes(options.mode))throw new Error('Escolha um motor de imagens válido.');
  const profile=options.profile||'strong';
  if(!['fast','strong'].includes(profile))throw new Error('Escolha um perfil de processamento válido.');
  return {mode:options.mode,profile};
}

function inside(root,relative){
  if(typeof relative!=='string'||!relative||path.isAbsolute(relative))throw new Error('Caminho inválido no motor de imagens.');
  const resolved=path.resolve(root,relative);
  if(!resolved.startsWith(path.resolve(root)+path.sep)||fs.realpathSync(resolved)!==resolved)throw new Error('Caminho inválido no motor de imagens.');
  return resolved;
}

function resolveEngine(resources,{platform=process.platform,arch=process.arch}={}){
  const root=fs.realpathSync(path.join(resources,'image-engine'));
  const manifest=JSON.parse(fs.readFileSync(path.join(root,'manifest.json'),'utf8'));
  if(manifest.format!==1||manifest.platform!==platform||manifest.arch!==arch)throw new Error('O motor não corresponde à plataforma ou arquitetura desta instalação.');
  const binary=inside(root,manifest.binary);
  if(!fs.statSync(binary).isFile())throw new Error('O executável do motor está ausente.');
  const models=inside(root,manifest.modelsRoot);
  if(!Array.isArray(manifest.models)||manifest.models.length!==8)throw new Error('O inventário dos oito modelos está incompleto.');
  const names=new Set();
  for(const item of manifest.models){
    if(names.has(item.file)||!/^[a-f0-9]{64}$/.test(item.sha256)||!Number.isSafeInteger(item.bytes)||item.bytes<1)throw new Error('Manifesto de modelos inválido.');
    names.add(item.file);
    const file=inside(models,item.file);
    if(!fs.statSync(file).isFile()||fs.statSync(file).size!==item.bytes)throw new Error('Modelo de imagens ausente ou incompleto: '+item.file);
  }
  if(manifest.kind!=='frozen')throw new Error('Formato de motor não suportado.');
  return {binary,args:[],models,manifest};
}

function invokeWorker(engine,request,{workRoot,signal,onProgress=()=>{},timeout=30*60*1000}={}){
  return new Promise((resolve,reject)=>{
    if(signal?.aborted){reject(signal.reason instanceof Error?signal.reason:new DOMException('Processamento cancelado.','AbortError'));return;}
    const env={HOME:os.homedir(),LANG:'pt_BR.UTF-8',HIDEZ_IMAGE_WORKROOT:workRoot,TMPDIR:workRoot,TEMP:workRoot,TMP:workRoot,OMP_NUM_THREADS:'4',MKL_NUM_THREADS:'4',PYTORCH_ENABLE_MPS_FALLBACK:'1'};
    for(const key of ['PATH','SystemRoot','SYSTEMROOT','WINDIR','USERPROFILE','LOCALAPPDATA','APPDATA'])if(process.env[key])env[key]=process.env[key];
    if(engine.models)env.HIDEZ_IMAGE_MODELS=engine.models;
    let child,pending='',result,workerError,total=0,settled=false;
    const stop=()=>child?.kill('SIGKILL');
    const finish=(error,value)=>{if(settled)return;settled=true;clearTimeout(timer);signal?.removeEventListener('abort',cancel);if(error)reject(error);else resolve(value);};
    const cancel=()=>stop();
    const timer=setTimeout(()=>{workerError=new Error('O motor excedeu o tempo de processamento.');stop();},timeout);timer.unref?.();
    try{child=spawn(engine.binary,engine.args||[],{cwd:workRoot,env,windowsHide:true,stdio:['pipe','pipe','pipe']});}
    catch(error){finish(error);return;}
    signal?.addEventListener('abort',cancel,{once:true});
    if(signal?.aborted)cancel();
    function line(value){
      if(!value.trim())return;
      let message;try{message=JSON.parse(value);}catch{return;}
      if(message.type==='result')result=message.data;
      if(message.type==='error')workerError=new Error(String(message.message||'O motor não conseguiu processar a imagem.'));
      if(message.type==='progress')onProgress(message);
    }
    child.stdout.on('data',chunk=>{
      total+=chunk.length;if(total>8*1024*1024){workerError=new Error('Resposta do motor excedeu o limite.');stop();return;}
      pending+=chunk.toString('utf8');let at;while((at=pending.indexOf('\n'))>=0){line(pending.slice(0,at));pending=pending.slice(at+1);}
    });
    // Consume diagnostics without exposing local paths or buffering unlimited output.
    child.stderr.on('data',()=>{});
    child.stdin.on('error',error=>{if(error.code!=='EPIPE')workerError=error;});
    child.once('error',error=>finish(error));
    child.once('close',code=>{
      if(pending)line(pending);
      if(signal?.aborted){finish(new DOMException('Processamento cancelado.','AbortError'));return;}
      if(workerError){finish(workerError);return;}
      if(code!==0||result===undefined){finish(new Error('O motor encerrou sem concluir o processamento.'));return;}
      finish(null,result);
    });
    child.stdin.end(JSON.stringify(request)+'\n');
  });
}

async function processImage(engine,input,options,{tempRoot=os.tmpdir(),signal,onProgress}={}){
  const {bytes,extension}=validateInputImage(input),settings=validateOptions(options);
  const folder=await fsp.mkdtemp(path.join(tempRoot,'hidez-image-'));
  try{
    const source=path.join(folder,'input.'+extension),output=path.join(folder,'output.png');
    await fsp.writeFile(source,bytes,{flag:'wx',mode:0o600});
    const result=await invokeWorker(engine,{op:'process',input:source,output,options:settings},{workRoot:folder,signal,onProgress});
    signal?.throwIfAborted();
    if(result.output!==output)throw new Error('O motor retornou um destino inválido.');
    const stat=await fsp.lstat(output);
    if(!stat.isFile()||stat.isSymbolicLink()||stat.size>MAX_PNG_BYTES)throw new Error('O motor gerou uma imagem inválida.');
    return validatePNG(await fsp.readFile(output));
  }finally{await fsp.rm(folder,{recursive:true,force:true});}
}

module.exports={validatePNG,validateInputImage,validateOptions,resolveEngine,invokeWorker,processImage};
