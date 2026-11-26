'use strict';
const fs=require('node:fs');
const path=require('node:path');
const {createHash}=require('node:crypto');
const {resolveEngine}=require('../product/image-engine.cjs');

function binaryTarget(file){
  const fd=fs.openSync(file,'r'),head=Buffer.alloc(64);
  try{
    if(fs.readSync(fd,head,0,head.length,0)<64)throw new Error('Executável nativo incompleto.');
    if(head.readUInt32LE(0)===0xfeedfacf){
      const arch=({0x0100000c:'arm64',0x01000007:'x64'})[head.readUInt32LE(4)];
      if(arch)return {platform:'darwin',arch};
    }
    if(head.toString('ascii',0,2)==='MZ'){
      const pe=Buffer.alloc(6);fs.readSync(fd,pe,0,6,head.readUInt32LE(60));
      if(pe.toString('binary',0,4)==='PE\0\0'&&pe.readUInt16LE(4)===0x8664)return {platform:'win32',arch:'x64'};
    }
    throw new Error('Formato ou arquitetura do executável nativo não suportados.');
  }finally{fs.closeSync(fd);}
}

async function digest(file){const h=createHash('sha256');for await(const block of fs.createReadStream(file))h.update(block);return h.digest('hex');}

async function verifyCompleteEngine(root,target,expectedModels){
  const engine=resolveEngine(root,target);
  const actual=binaryTarget(engine.binary);
  if(actual.platform!==target.platform||actual.arch!==target.arch)throw new Error('O executável Python pertence a outra plataforma ou arquitetura.');
  const byName=new Map(engine.manifest.models.map(m=>[m.file,m]));
  if(expectedModels.length!==8||byName.size!==8)throw new Error('São necessários os oito modelos completos.');
  for(const item of expectedModels){
    const declared=byName.get(item.file);
    if(!declared||declared.bytes!==item.bytes||declared.sha256!==item.sha256)throw new Error('O inventário do motor diverge dos modelos de referência.');
    if(await digest(path.join(engine.models,item.file))!==item.sha256)throw new Error('Modelo corrompido: '+item.file);
  }
  return engine;
}

module.exports={binaryTarget,verifyCompleteEngine};
