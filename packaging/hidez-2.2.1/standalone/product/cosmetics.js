'use strict';
(() => {
  const msg = (pt, en) => document.documentElement.lang === 'en-US' ? en : pt;
  const noFaces = () => new Error(msg('Nenhum rosto frontal detectado. Tente outra mídia ou desligue a suavização.',
    'No front-facing face detected. Try another file or turn smoothing off.'));
  let cascade;
  async function loadDetector() {
    if (!cascade) cascade = (async () => {
      const response = await fetch('pico/facefinder.bin');
      if (!response.ok) throw new Error();
      const bytes = new Int8Array(await response.arrayBuffer());
      if (bytes.length !== 239632) throw new Error();
      return pico.unpack_cascade(bytes);
    })().catch(() => {
      cascade = null;
      throw new Error(msg('O detector facial local está indisponível. Reinstale o aplicativo.',
        'The local face detector is unavailable. Reinstall the app.'));
    });
    return cascade;
  }
  function canvas(width, height) {
    const surface = document.createElement('canvas');
    surface.width = width;
    surface.height = height;
    return surface;
  }
  async function createSmoother() {
    const classify = await loadDetector();
    const thumbnail = canvas(1, 1), patch = canvas(1, 1);
    const scan = thumbnail.getContext('2d', {willReadFrequently:true});
    const layer = patch.getContext('2d');
    const params = {shiftfactor:0.1, scalefactor:1.13, minsize:28};
    function detect(source) {
      const scale = Math.min(1, 384 / Math.max(source.width, source.height));
      const w = Math.max(1, Math.round(scale * source.width));
      const h = Math.max(1, Math.round(scale * source.height));
      if (thumbnail.width !== w || thumbnail.height !== h) {
        thumbnail.width = w;
        thumbnail.height = h;
      }
      scan.drawImage(source, 0, 0, w, h);
      const rgba = scan.getImageData(0, 0, w, h).data;
      const pixels = new Uint8Array(w * h);
      for (let i = 0; i < pixels.length; i++) {
        pixels[i] = (rgba[i*4]*77 + rgba[i*4+1]*150 + rgba[i*4+2]*29) >> 8;
      }
      const hits = pico.run_cascade({pixels, nrows:h, ncols:w, ldim:w}, classify, {...params, maxsize:Math.min(w,h)});
      return pico.cluster_detections(hits, 0.2).filter(hit => hit[3] >= 30)
        .map(([row, col, size]) => ({x:col/scale, y:row/scale, size:size/scale}));
    }
    // Blend a soft layer over each complete facial oval. The feathered edge preserves the surrounding frame.
    function apply(ctx, faces, strength) {
      for (const {x, y, size} of faces) {
        const rx = size * 0.51, ry = size * 0.65;
        const left = Math.max(0, Math.floor(x-rx)), top = Math.max(0, Math.floor(y-ry));
        const width = Math.min(ctx.canvas.width-left, Math.ceil(x+rx)-left);
        const height = Math.min(ctx.canvas.height-top, Math.ceil(y+ry)-top);
        if (width < 1 || height < 1) continue;
        patch.width = width;
        patch.height = height;
        layer.filter = 'blur(' + Math.max(1, size * 0.025) + 'px)';
        layer.drawImage(ctx.canvas, -left, -top);
        layer.filter = 'none';
        layer.save();
        layer.translate(x-left, y-top);
        layer.scale(rx, ry);
        const fade = layer.createRadialGradient(0,0,0,0,0,1);
        fade.addColorStop(0.68, 'white');
        fade.addColorStop(1, 'transparent');
        layer.globalCompositeOperation = 'destination-in';
        layer.fillStyle = fade;
        layer.fillRect(-1,-1,2,2);
        layer.restore();
        ctx.save();
        ctx.filter = 'none';
        ctx.globalAlpha = 0.8*strength/100;
        ctx.drawImage(patch, left, top);
        ctx.restore();
      }
    }
    return {detect, apply};
  }
  window.hidezCosmetics = Object.freeze({createSmoother, noFaces});
})();
