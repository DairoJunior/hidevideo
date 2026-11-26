'use strict';
const fs=require('node:fs/promises');
const {constants}=require('node:fs');
const path=require('node:path');
const {createHash,randomUUID}=require('node:crypto');

async function reserveFilename(dir,base,ext) {
  for(let i=1; ; i++) {
    const target=path.join(dir,base+'-hidez-'+String(i).padStart(3,'0')+'.'+ext);
    let file;
    try { file=await fs.open(target,'wx',0o600); }
    catch(error) { if(error.code==='EEXIST')continue;throw error; }
    try {
      const {dev,ino}=await file.stat();
      return {target,dev,ino};
    } finally { await file.close(); }
  }
}
async function ownsPlaceholder(receipt) {
  try {
    const stat=await fs.lstat(receipt.target);
    return stat.isFile() && stat.size===0 && stat.dev===receipt.dev && stat.ino===receipt.ino;
  } catch(error) { if(error.code==='ENOENT')return false;throw error; }
}
function createDeliveries(dir) {
  const filename=email=>path.join(dir,createHash('sha256').update(email).digest('hex')+'.json');
  async function save(email,item) {
    await fs.mkdir(dir,{recursive:true,mode:0o700});
    const target=filename(email), draft=target+'.'+randomUUID();
    try {
      await fs.writeFile(draft,JSON.stringify(item),{flag:'wx',mode:0o600});
      await fs.rename(draft,target);
    } finally {await fs.rm(draft,{force:true});}
  }
  async function settle(email,confirm) {
    let receipt;
    try { receipt=JSON.parse(await fs.readFile(filename(email),'utf8')); }
    catch(error) { if(error.code==='ENOENT')return;throw error; }
    try {
      await confirm(receipt.jobId);
    } catch(error) {
      if(error.status===403 || error.status===409) {
        if(await ownsPlaceholder(receipt))await fs.unlink(receipt.target);
        await fs.rm(receipt.staged,{force:true});
        await fs.rm(filename(email),{force:true});
      }
      throw error;
    }
    try {
      await fs.access(receipt.staged);
    } catch(error) {
      if(error.code!=='ENOENT')throw error;
      // A restart after the atomic rename only needs to acknowledge the delivery.
      await fs.rm(filename(email),{force:true});
      return {name:path.basename(receipt.target),entryId:receipt.entryId};
    }
    if(!await ownsPlaceholder(receipt)) {
      Object.assign(receipt,await reserveFilename(path.dirname(receipt.staged),receipt.base,receipt.ext));
      await save(email,receipt);
    }
    await fs.rename(receipt.staged,receipt.target);
    await fs.rm(filename(email),{force:true});
    return {name:path.basename(receipt.target),entryId:receipt.entryId};
  }
  return {save,settle};
}

function createOutputStore(temp, nativeBin) {
  let current;
  async function closeDraft(item) {
    if (!(await item.file.stat()).size) throw new Error('O vídeo está vazio.');
    await item.file.close();
    item.file = null;
    if (nativeBin && item.ext !== 'png') {
      item.draft = await require('./native-export.cjs').finalizeVideo(item.draft,item.ext,nativeBin);
    }
  }
  async function abort() {
    const item=current;
    if (!item) return;
    current=undefined;
    try { await item.file?.close(); }
    finally { if (item.folder) await fs.rm(item.folder,{recursive:true,force:true}); }
  }
  return {
    abort,
    async start(name, ext) {
      if (current) throw new Error('Já existe uma exportação em andamento.');
      if (typeof name!=='string' || !['mp4','webm','png'].includes(ext)) throw new Error('Formato inválido.');
      const base=path.parse(path.win32.basename(name)).name.replace(/[^\p{L}\p{N} _.-]/gu,'_').trim().slice(0,90) || 'video';
      const item=current={base,ext};
      try {
        item.folder=await fs.mkdtemp(path.join(temp,'hidez-video-'));
        item.draft=path.join(item.folder,'export.'+ext);
        item.file=await fs.open(item.draft,'wx',0o600);
      } catch(e) { await abort(); throw e; }
    },
    async append(chunk) {
      if (!current?.file || !(chunk instanceof Uint8Array) || !chunk.byteLength || chunk.byteLength>8*1024*1024)
        throw new Error('Trecho de vídeo inválido.');
      await current.file.writeFile(chunk);
    },
    async stage(dir,jobId,save) {
      const item=current;
      if(!item?.file)throw new Error('A exportação não começou.');
      const staged=path.join(dir,'.hidez-'+randomUUID()+'.part');
      let slot;
      try {
        await closeDraft(item);
        await fs.copyFile(item.draft,staged,constants.COPYFILE_EXCL);
        slot=await reserveFilename(dir,item.base,item.ext);
        await save({jobId,staged,...slot,base:item.base,ext:item.ext});
      } catch(error) {
        await fs.rm(staged,{force:true});
        if(slot && await ownsPlaceholder(slot))await fs.unlink(slot.target);
        throw error;
      } finally { await abort(); }
    },
    async finish(dir) {
      const item=current;
      if (!item?.file) throw new Error('A exportação não começou.');
      try {
        await closeDraft(item);
        for (let i=1; ; i++) {
          const name=item.base+'-hidez-'+String(i).padStart(3,'0')+'.'+item.ext;
          try { await fs.copyFile(item.draft,path.join(dir,name),constants.COPYFILE_EXCL);return name; }
          catch(e) { if (e.code!=='EEXIST') throw e; }
        }
      } finally { await abort(); }
    }
  };
}
module.exports={createOutputStore,createDeliveries};
