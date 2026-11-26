'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const filename=path.resolve(__dirname,'../standalone/product/image-engine.cjs');
const engine=fs.existsSync(filename)?require(filename):{};

test('native inputs preserve original JPEG bytes and use worker bounds separately from output PNG bounds',()=>{
  assert.equal(typeof engine.validateInputImage,'function');
  const jpeg=Buffer.from([255,216,255,224,0,16,74,70,73,70,0,1,0,0,0,0]);
  const validated=engine.validateInputImage(jpeg);
  assert.equal(validated.extension,'jpg');
  assert.deepEqual(validated.bytes,jpeg);
  const wide=Buffer.alloc(33);Buffer.from('89504e470d0a1a0a','hex').copy(wide);
  wide.writeUInt32BE(13,8);wide.write('IHDR',12);wide.writeUInt32BE(8193,16);wide.writeUInt32BE(1,20);
  assert.doesNotThrow(()=>engine.validatePNG(wide));
  assert.throws(()=>engine.validateInputImage(wide),/8192|8.192/);
  assert.throws(()=>engine.validateInputImage(Buffer.alloc(20*1024*1024+1)),/20/);
});

test('PNG input rejects compressed images with oversized dimensions before starting Python',()=>{
  assert.equal(typeof engine.validatePNG,'function');
  const png=Buffer.alloc(33);Buffer.from('89504e470d0a1a0a','hex').copy(png);
  png.writeUInt32BE(13,8);png.write('IHDR',12);png.writeUInt32BE(100000,16);png.writeUInt32BE(100000,20);
  assert.throws(()=>engine.validatePNG(png),/dimens|megapixel/);
});

test('model bundle for Apple Silicon is rejected for Windows or Mac Intel',()=>{
  assert.equal(typeof engine.resolveEngine,'function');
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'hidez-target-test-'));
  try{
    fs.mkdirSync(path.join(root,'image-engine'));
    fs.writeFileSync(path.join(root,'image-engine/manifest.json'),JSON.stringify({format:1,platform:'darwin',arch:'arm64'}));
    assert.throws(()=>engine.resolveEngine(root,{platform:'win32',arch:'x64'}),/plataforma|arquitetura/);
    assert.throws(()=>engine.resolveEngine(root,{platform:'darwin',arch:'x64'}),/plataforma|arquitetura/);
  }finally{fs.rmSync(root,{recursive:true,force:true});}
});

test('image options accept only the two installed modes and valid processing profiles',()=>{
  assert.equal(typeof engine.validateOptions,'function');
  assert.throws(()=>engine.validateOptions({mode:'arbitrary_command'}),/motor/);
  assert.throws(()=>engine.validateOptions({mode:'hide_image_1',profile:'unknown'}),/perfil/);
  assert.deepEqual(engine.validateOptions({mode:'hide_image_2',profile:'fast'}),{mode:'hide_image_2',profile:'fast'});
});

test('worker failure is reported instead of returning the original photo as a successful export',async()=>{
  assert.equal(typeof engine.invokeWorker,'function');
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'hidez-worker-test-'));
  try{
    const worker=path.join(root,'worker.cjs');
    fs.writeFileSync(worker,"process.stdin.resume();process.stdin.on('end',()=>{console.log(JSON.stringify({type:'error',code:'MODELS_MISSING',message:'Modelos indisponíveis'}));process.exitCode=1;});");
    await assert.rejects(engine.invokeWorker({binary:process.execPath,args:[worker]},{op:'status'},{workRoot:root}),/Modelos indisponíveis/);
  }finally{fs.rmSync(root,{recursive:true,force:true});}
});

test('cancellation terminates an active worker without accepting a late result',async()=>{
  assert.equal(typeof engine.invokeWorker,'function');
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'hidez-cancel-test-'));
  try{
    const worker=path.join(root,'worker.cjs');
    fs.writeFileSync(worker,"process.stdin.resume();setInterval(()=>{},1000);");
    const controller=new AbortController();
    const promise=engine.invokeWorker({binary:process.execPath,args:[worker]},{op:'status'},{workRoot:root,signal:controller.signal});
    controller.abort();
    await assert.rejects(promise,{name:'AbortError'});
  }finally{fs.rmSync(root,{recursive:true,force:true});}
});
