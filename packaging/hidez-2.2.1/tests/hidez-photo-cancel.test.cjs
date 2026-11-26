'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

test('cancelling while the original file is read never queues native processing or delivery',async()=>{
  let release,starts=0,aborts=0,cancels=0,closed=0;
  const bitmap={width:96,height:96,close:()=>closed++};
  const context={window:{hidez:{start:async()=>null,abort:async()=>{aborts++;},cancelImage:async()=>{cancels++;},processImage:async()=>{starts++;throw new Error('Unexpected worker start');}}},
    document:{documentElement:{lang:'pt-BR'},createElement:()=>{throw new Error('Unexpected export after cancellation');}},
    createImageBitmap:async()=>bitmap,Blob,Uint8Array};
  vm.runInNewContext(fs.readFileSync(path.resolve(__dirname,'../standalone/product/photo.js'),'utf8'),context);
  const file={name:'foto.jpg',size:16,arrayBuffer:()=>new Promise(resolve=>{release=resolve;})};
  const controller=new AbortController();
  const pending=context.window.hidezPhoto.exportPhoto(file,{imageMode:'hide_image_1',imageProfile:'fast'},controller.signal,()=>{});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(typeof release,'function');
  controller.abort();release(new ArrayBuffer(16));
  await assert.rejects(pending,{name:'AbortError'});
  assert.equal(starts,0);assert.equal(aborts,1);assert.equal(cancels,1);assert.equal(closed,1);
});
