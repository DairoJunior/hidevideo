'use strict';
(() => {
  const msg = (pt, en) => document.documentElement.lang === 'en-US' ? en : pt;
  async function decode(file) {
    const bitmap = await createImageBitmap(file).catch(() => {
      throw new Error(msg('A foto não pôde ser lida. Escolha um arquivo JPEG, PNG ou WebP.',
        'Could not read this photo. Choose a JPEG, PNG or WebP file.'));
    });
    if (bitmap.width * bitmap.height > 48000000 || Math.max(bitmap.width, bitmap.height) > 16384) {
      bitmap.close();
      throw new Error(msg('Escolha uma foto com até 48 megapixels e 16.384 pixels por lado.',
        'Choose a photo up to 48 megapixels and 16,384 pixels per side.'));
    }
    return bitmap;
  }
  async function draw(bitmap, surface, options, maxSide = Infinity) {
    const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
    const width = Math.max(1, Math.round(scale*bitmap.width));
    const height = Math.max(1, Math.round(scale*bitmap.height));
    const source = options.rotation ? document.createElement('canvas') : surface;
    source.width = width;
    source.height = height;
    const original = source.getContext('2d');
    original.save();
    original.filter = 'brightness('+options.light+'%) contrast('+options.contrast+'%)';
    original.drawImage(bitmap,0,0,width,height);
    original.restore();
    let faces = [], smoother;
    if (options.smoothing) {
      smoother = await window.hidezCosmetics.createSmoother();
      faces = smoother.detect(source);
      smoother.apply(original,faces,options.smoothing);
    }
    if (options.rotation) {
      const swap = options.rotation % 180 !== 0;
      surface.width = swap ? height : width;
      surface.height = swap ? width : height;
      const rotated = surface.getContext('2d');
      rotated.save();
      rotated.translate(surface.width/2,surface.height/2);
      rotated.rotate(options.rotation*Math.PI/180);
      rotated.drawImage(source,-width/2,-height/2);
      rotated.restore();
      // Rotation can also correct a sideways original and bring a face upright.
      if (smoother && !faces.length) {
        faces = smoother.detect(surface);
        smoother.apply(rotated,faces,options.smoothing);
      }
    }
    return faces.length;
  }
  async function exportPhoto(file, options, signal, progress) {
    const recovered = await window.hidez.start(file.name,'png',file.size,0,options.entryId,
      options.light!==100 || options.contrast!==100,options.smoothing>0,true);
    if (recovered) return recovered;
    let finished = false, bitmap;
    try {
      signal.throwIfAborted();
      bitmap = await decode(file);
      const native=!!options.imageMode && options.imageMode!=='none';
      if(native){
        if(file.size>20*1024*1024 || bitmap.width*bitmap.height>40000000 || Math.max(bitmap.width,bitmap.height)>8192)
          throw new Error(msg('Os motores aceitam fotos de até 20 MiB, 40 megapixels e 8.192 pixels por lado.','Image engines accept photos up to 20 MiB, 40 megapixels and 8,192 pixels per side.'));
        const cancel=()=>{window.hidez.cancelImage().catch(()=>{});};
        signal.addEventListener('abort',cancel,{once:true});
        try{
          const original=new Uint8Array(await file.arrayBuffer());
          signal.throwIfAborted();progress(5);
          const processed=await window.hidez.processImage(original,{mode:options.imageMode,profile:options.imageProfile});
          signal.throwIfAborted();
          bitmap.close();bitmap=await decode(new Blob([processed],{type:'image/png'}));progress(60);
        }finally{signal.removeEventListener('abort',cancel);}
      }
      const surface = document.createElement('canvas');
      const faces = await draw(bitmap, surface, options);
      if (options.smoothing && !faces) throw window.hidezCosmetics.noFaces();
      signal.throwIfAborted();
      let blob = await new Promise(resolve => surface.toBlob(resolve,'image/png'));
      if (!blob) throw new Error(msg('A imagem PNG não pôde ser gerada.', 'Could not encode the PNG image.'));
      for (let offset = 0; offset < blob.size; offset += 1024*1024) {
        signal.throwIfAborted();
        await window.hidez.append(new Uint8Array(await blob.slice(offset,offset+1024*1024).arrayBuffer()));
        progress(Math.min(99,Math.round((native?60:0)+(native?40:100)*Math.min(1,(offset+1024*1024)/blob.size))));
      }
      signal.throwIfAborted();
      const name = await window.hidez.finish();
      finished = true;
      return name;
    } finally {
      bitmap?.close();
      if (!finished) await window.hidez.abort();
    }
  }
  window.hidezPhoto = Object.freeze({decode, draw, exportPhoto});
})();
