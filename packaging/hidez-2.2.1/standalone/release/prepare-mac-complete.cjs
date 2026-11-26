'use strict';
// Stage the approved editor and native resources without loading electron-builder.
const fs=require('node:fs');
const path=require('node:path');
const {createHash}=require('node:crypto');
const {execFileSync}=require('node:child_process');
const {stageProduct,verifyPayload}=require('./staging.cjs');
const {verifyCompleteEngine,binaryTarget}=require('./native-engine-package.cjs');

async function main(){
  const input=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
  const target={platform:'darwin',arch:input.arch};
  const models=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../image-engine/modelos-desabilitados/manifesto.json')));
  if(!models.features.hide_image_1.enabled||!models.features.hide_image_2.enabled)throw new Error('Os dois motores precisam estar habilitados.');
  await verifyCompleteEngine(input.engineRoot,target,models.models);
  const resources=path.join(input.app,'Contents/Resources');
  for(const tool of ['ffmpeg','ffprobe']){
    const actual=binaryTarget(path.join(input.mediaBin,tool));
    if(actual.platform!==target.platform||actual.arch!==target.arch)throw new Error('FFmpeg/FFprobe não correspondem à arquitetura selecionada.');
  }
  stageProduct(path.resolve(__dirname,'../product'),input.stage,
    {channel:'direct',serviceOrigin:input.serviceOrigin,preview:true,nativeMedia:true,nativeImage:true},'HIDE-Z','HIDE-Z Preview');
  const asar=await import('@electron/asar');
  const archive=path.join(resources,'app.asar');
  await asar.createPackage(input.stage,archive);
  await verifyPayload(archive,input.stage);
  fs.rmSync(path.join(resources,'default_app.asar'),{force:true});
  execFileSync('/bin/cp',['-cR',path.join(input.engineRoot,'image-engine'),path.join(resources,'image-engine')]);
  const bin=path.join(resources,'media-tools/bin');fs.mkdirSync(bin,{recursive:true});
  for(const tool of ['ffmpeg','ffprobe']){fs.copyFileSync(path.join(input.mediaBin,tool),path.join(bin,tool));fs.chmodSync(path.join(bin,tool),0o755);}
  fs.copyFileSync(path.join(__dirname,'resources/FFmpeg-LICENSE.txt'),path.join(resources,'media-tools/LICENSE.txt'));
  await verifyCompleteEngine(resources,target,models.models);
  const {flipFuses,FuseVersion,FuseV1Options}=require('@electron/fuses');
  await flipFuses(input.app,{version:FuseVersion.V1,
    [FuseV1Options.RunAsNode]:false,[FuseV1Options.EnableNodeOptionsEnvironmentVariable]:false,
    [FuseV1Options.EnableNodeCliInspectArguments]:false,[FuseV1Options.EnableEmbeddedAsarIntegrityValidation]:true,
    [FuseV1Options.OnlyLoadAppFromAsar]:true});
  const headerHash=createHash('sha256').update(asar.getRawHeader(archive).headerString).digest('hex');
  fs.writeFileSync(input.evidence,JSON.stringify({headerHash,target,models:models.models.length}));
}
main().catch(error=>{console.error(error.message);process.exitCode=1;});
