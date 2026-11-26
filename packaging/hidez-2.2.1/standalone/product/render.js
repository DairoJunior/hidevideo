'use strict';
(() => {
  const codecs = ['video/mp4;codecs=avc1.42E01E,mp4a.40.2','video/mp4','video/webm;codecs=vp9,opus','video/webm;codecs=vp8,opus'];
  function loaded(el) {
    return new Promise((resolve,reject)=>{
      const timeout=setTimeout(()=>done(new Error('O vídeo demorou para carregar.')),30000);
      function done(err){clearTimeout(timeout);el.onloadeddata=el.onerror=null;err?reject(err):resolve();}
      el.onloadeddata=()=>done();
      el.onerror=()=>done(new Error('O formato deste vídeo não pôde ser lido.'));
    });
  }
  async function exportVideo(file, options, signal, progress) {
    const mime=codecs.find(c=>MediaRecorder.isTypeSupported(c));
    if(!mime) throw new Error('Este sistema não oferece um codificador de vídeo compatível.');
    const video=document.createElement('video');
    const url=URL.createObjectURL(file);
    const audio=new AudioContext();
    let frame, stream, recorder, started=false, completed=false, queued=Promise.resolve(), writeError;
    const abortRecording=()=>{if(recorder?.state==='recording')recorder.stop();};
    signal.addEventListener('abort',abortRecording,{once:true});
    try {
      await audio.resume();
      const ready=loaded(video);
      video.preload='auto';video.src=url;
      await ready; signal.throwIfAborted();
      if(!video.videoWidth || !video.videoHeight) throw new Error('Selecione um arquivo com imagem de vídeo.');
      const recovered=await window.hidez.start(file.name,mime.startsWith('video/mp4')?'mp4':'webm',file.size,options.voice?.size || 0,options.entryId,options.light!==100 || options.contrast!==100,options.smoothing>0,false);
      if(recovered)return recovered;
      started=true; signal.throwIfAborted();
      const canvas=document.createElement('canvas');
      canvas.width=video.videoWidth;canvas.height=video.videoHeight;
      const ctx=canvas.getContext('2d',{alpha:false});
      ctx.filter='brightness('+options.light+'%) contrast('+options.contrast+'%)';
      const bus=audio.createMediaStreamDestination(),original=audio.createMediaElementSource(video),gain=audio.createGain();
      gain.gain.value=options.volume/100; original.connect(gain).connect(bus);
      let voice;
      if(options.voice){
        const decoded=await audio.decodeAudioData(await options.voice.arrayBuffer());
        voice=audio.createBufferSource();voice.buffer=decoded;voice.connect(bus);
        gain.gain.value=options.volume/100*.35;
        voice.onended=()=>gain.gain.setTargetAtTime(options.volume/100,audio.currentTime,.08);
      }
      signal.throwIfAborted();
      const smoother=options.smoothing ? await window.hidezCosmetics.createSmoother() : null;
      let faceSeen=false, lastScan=-Infinity, faces=[];
      function paint(){
        ctx.drawImage(video,0,0);
        if(!smoother)return;
        if(video.currentTime-lastScan>=0.1){
          faces=smoother.detect(canvas);
          lastScan=video.currentTime;
          if(faces.length)faceSeen=true;
        }
        smoother.apply(ctx,faces,options.smoothing);
      }
      signal.throwIfAborted();
      paint();
      stream=canvas.captureStream(30);
      for(const track of bus.stream.getAudioTracks()) stream.addTrack(track);
      recorder=new MediaRecorder(stream,{mimeType:mime,videoBitsPerSecond:8_000_000});
      const stopped=new Promise((resolve,reject)=>{
        recorder.onstop=resolve;
        recorder.onerror=event=>reject(event.error || new Error('Falha ao codificar o vídeo.'));
        video.onerror=()=>{abortRecording();reject(new Error('A leitura do vídeo foi interrompida.'));};
      });
      recorder.ondataavailable=event=>{
        const blob=event.data;
        queued=queued.then(async()=>{
          if(writeError || signal.aborted)return;
          for(let at=0;at<blob.size;at+=1024*1024){
            const bytes=new Uint8Array(await blob.slice(at,at+1024*1024).arrayBuffer());
            await window.hidez.append(bytes);
          }
        }).catch(error=>{writeError=error;abortRecording();});
      };
      function draw(){
        try {paint();} catch(error) {writeError=error;abortRecording();return;}
        if(Number.isFinite(video.duration) && video.duration>0)progress(Math.floor(100*video.currentTime/video.duration));
        frame=requestAnimationFrame(draw);
      }
      video.onended=abortRecording;
      recorder.start(500);
      await video.play();voice?.start();draw();
      await stopped;await queued;signal.throwIfAborted();
      if(writeError)throw writeError;
      if(smoother && !faceSeen)throw window.hidezCosmetics.noFaces();
      const filename=await window.hidez.finish();
      completed=true;
      return filename;
    } finally {
      signal.removeEventListener('abort',abortRecording);
      abortRecording();cancelAnimationFrame(frame);
      video.pause();video.removeAttribute('src');video.load();
      stream?.getTracks().forEach(track=>track.stop());
      await audio.close().catch(()=>{});
      URL.revokeObjectURL(url);
      if(started && !completed){await queued;await window.hidez.abort();}
    }
  }
  window.hidezRender=Object.freeze({exportVideo});
})();
