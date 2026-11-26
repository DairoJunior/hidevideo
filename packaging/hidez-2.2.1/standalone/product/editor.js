'use strict';
const el=id=>document.getElementById(id);
let entries=[],previewUrl,batch,selectedVoice,generatedSelection,voicePanel,updateVoiceSelection;
let selectedItem, photoBitmap, previewRevision=0, canSmooth=false, imageMode='none';
function settings() {
  return {light:Number(el('light').value),contrast:Number(el('contrast').value),volume:Number(el('volume').value),
    smoothing:Number(el('smoothing').value),rotation:Number(el('rotation').value),voice:selectedVoice,imageMode,imageProfile:el('imageProfile').value};
}
function clearFacePreview() {
  previewRevision++;
  el('framePreview').hidden=true;
  el('faceCount').hidden=true;
  el('framePanel').hidden=!canSmooth || !selectedItem || selectedItem.photo || !Number(el('smoothing').value);
}
function reportFaces(count) {
  el('faceCount').textContent=count ? 'Rostos detectados'+' · '+count : 'Nenhum rosto frontal detectado neste quadro.';
  el('faceCount').hidden=false;
}
async function paintPreview(bitmap,isFrame) {
  const revision=++previewRevision;
  const target=isFrame ? 'framePreview' : 'photoPreview';
  const surface=document.createElement('canvas');
  const opts=settings();
  const count=await window.hidezPhoto.draw(bitmap,surface,{...opts,rotation:isFrame ? 0 : opts.rotation},900);
  if(revision!==previewRevision)return;
  const view=el(target);
  view.width=surface.width;view.height=surface.height;
  view.getContext('2d').drawImage(surface,0,0);view.hidden=false;
  if(opts.smoothing)reportFaces(count);
}
async function prepareVoices(){
  if(voicePanel)return;
  const {mountWhiteScript}=await import('./white-script/white-script.mjs');
  if(el('workspace').hidden || el('voiceGenerator').hidden || voicePanel)return;
  let latest;
  voicePanel=mountWhiteScript(el('voiceGenerator'),{
    client:{voices:()=>window.hidez.voices(),generate:async input=>{
      const track=await window.hidez.narration(input);
      latest={...track,path:'/narracao/'+crypto.randomUUID()};
      return latest;
    }},
    getSelection:()=>generatedSelection,
    subscribe:callback=>{updateVoiceSelection=callback;return ()=>{updateVoiceSelection=null;};},
    onSelect:track=>{
      if(track && latest?.path!==track.path)throw new Error('Gere a narração novamente.');
      generatedSelection=track;
      selectedVoice=track?new Blob([latest.bytes],{type:'audio/wav'}):null;
      el('voice').value='';el('removeVoice').hidden=true;
    }
  });
}
function status(message){el('status').textContent=message;}
function message(error){return String(error?.message||error).replace(/^Error invoking remote method '[^']+': (?:Error: )?/,'');}
function show(profile){
  el('account').hidden=profile.active;
  el('workspace').hidden=!profile.active;
  el('logout').hidden=profile.channel==='mas'||!profile.email;
  el('portal').hidden=profile.channel==='mas';
  const canUse=key=>profile.active && (!profile.resources || profile.resources.includes(key));
  const narration=canUse('narration');
  // Older accounts services do not advertise the new resources. Only expose them after confirmation.
  const extra=key=>profile.active && (profile.channel==='mas' || profile.resources?.includes(key));
  canSmooth=!!extra('faceFilter');
  imageMode='none';
  for(const id of ['hideImage1','hideImage2']){el(id).disabled=!profile.imageEngines;el(id).setAttribute('aria-pressed','false');}
  const photos=!!extra('imageStudio');
  el('editorTitle').textContent=photos ? 'Editar vídeos e fotos' : 'Editar vídeos';
  el('empty').textContent=photos ? 'Selecione um vídeo ou uma foto para ver a prévia.' : 'Selecione um vídeo para ver a prévia.';
  el('photoPicker').hidden=el('photoHelp').hidden=el('imageEngines').hidden=!photos;
  el('smoothingControl').hidden=el('faceHelp').hidden=!canSmooth;
  if(!canSmooth){el('smoothing').value='0';el('smoothingValue').value='0%';}
  clearFacePreview();
  el('voiceTerms').hidden=!narration || !profile.macVoices;
  el('voiceGenerator').hidden=!narration;
  el('voice').closest('label').hidden=!narration;
  for(const id of ['light','contrast']){
    el(id).closest('label').hidden=!canUse('color');
    if(!canUse('color')) {el(id).value='100';el(id+'Value').value='100%';}
  }
  if(!canUse('color')) el('preview').style.filter='';
  if(!narration){selectedVoice=null;el('voice').value='';el('removeVoice').hidden=true;}
  if(narration)action(prepareVoices);
  else {voicePanel?.destroy();voicePanel=null;generatedSelection=null;}
  status(profile.active?'': profile.email?'Sua conta ainda não tem uma licença ativa. Acesse a área do cliente e entre novamente após a ativação.':'Entre com sua conta HIDE-Z.');
}
async function action(fn){try{await fn();}catch(e){status(message(e));}}
el('login').onsubmit=event=>{event.preventDefault();action(async()=>{
  const value=await window.hidez.login(el('email').value,el('password').value);
  el('password').value='';show(value);
});};
el('logout').onclick=()=>action(async()=>{try{await window.hidez.logout();}finally{
  entries=[];selectedItem=null;photoBitmap?.close();photoBitmap=null;
  el('photos').value='';el('photoPreview').hidden=true;el('rotationControl').hidden=true;
  el('rotation').value='0';el('smoothing').value='0';el('smoothingValue').value='0%';
  el('queue').replaceChildren();el('voice').value='';selectedVoice=null;el('removeVoice').hidden=true;
  el('files').value='';el('preview').pause();el('preview').removeAttribute('src');el('preview').load();el('preview').hidden=true;el('empty').hidden=false;
  if(previewUrl)URL.revokeObjectURL(previewUrl);previewUrl=null;el('process').disabled=true;
  show({active:false,email:null});}});
el('portal').onclick=()=>action(()=>window.hidez.portal());
async function select(item){
  selectedItem=item;
  clearFacePreview();
  const video=el('preview');video.pause();
  video.removeAttribute('src');video.load();
  if(previewUrl)URL.revokeObjectURL(previewUrl);
  previewUrl=null;
  photoBitmap?.close();photoBitmap=null;
  video.hidden=item.photo;el('photoPreview').hidden=true;el('empty').hidden=true;
  if(item.photo){
    const bitmap=await window.hidezPhoto.decode(item.file);
    if(selectedItem!==item){bitmap.close();return;}
    photoBitmap=bitmap;await paintPreview(bitmap,false);
  }else{
    previewUrl=URL.createObjectURL(item.file);video.src=previewUrl;
  }
}
el('previewEffect').onclick=()=>action(async()=>{
  const video=el('preview');
  if(!video.videoWidth)throw new Error('Aguarde o carregamento do vídeo.');
  video.pause();
  const bitmap=await createImageBitmap(video);
  try {await paintPreview(bitmap,true);} finally {bitmap.close();}
});
for(const event of ['play','seeking'])el('preview').addEventListener(event,clearFacePreview);
function refresh(){
  const queue=el('queue');queue.replaceChildren();
  for(const item of entries){
    const row=document.createElement('li'),button=document.createElement('button');
    button.textContent=item.file.name;button.onclick=()=>action(()=>select(item));
    row.append(button,document.createTextNode(item.state));queue.append(row);
  }
  el('rotationControl').hidden=!entries.some(e=>e.photo);
  el('process').disabled=!!batch||!entries.some(e=>!e.done);
}
for (const [id,photo] of [['files',false],['photos',true]]) el(id).onchange=()=>{
  const files=Array.from(el(id).files);el(id).value='';
  if(entries.every(e=>e.done))entries=[];
  if(files.length+entries.length>30){status('Escolha até 30 arquivos por lote.');return;}
  const added=files.map(file=>({file,photo,entryId:crypto.randomUUID(),state:'Pendente',done:false}));
  entries.push(...added);
  if(added.length)action(()=>select(added[0]));
  refresh();
};
for(const id of ['light','contrast','volume','smoothing','rotation'])el(id).oninput=()=>{
  if(id!=='rotation')el(id+'Value').value=el(id).value+'%';
  el('preview').style.filter='brightness('+el('light').value+'%) contrast('+el('contrast').value+'%)';
  el('preview').volume=Number(el('volume').value)/100;
  clearFacePreview();
  if(photoBitmap)action(()=>paintPreview(photoBitmap,false));
};
el('voice').onchange=()=>{generatedSelection=null;updateVoiceSelection?.();selectedVoice=el('voice').files[0];el('removeVoice').hidden=!selectedVoice;};
el('removeVoice').onclick=()=>{selectedVoice=null;el('voice').value='';el('removeVoice').hidden=true;};
for(const [id,mode] of [['hideImage1','hide_image_1'],['hideImage2','hide_image_2']])el(id).onclick=()=>{
  imageMode=imageMode===mode?'none':mode;
  el('hideImage1').setAttribute('aria-pressed',String(imageMode==='hide_image_1'));
  el('hideImage2').setAttribute('aria-pressed',String(imageMode==='hide_image_2'));
};
el('cancel').onclick=()=>batch?.abort();
el('process').onclick=async()=>{
  if(batch)return;
  batch=new AbortController();el('cancel').hidden=false;el('preview').pause();
  const opts=settings();
  const locked=['files','photos','voice','light','contrast','volume','smoothing','rotation','removeVoice','logout','imageProfile','hideImage1','hideImage2'];
  locked.forEach(id=>el(id).disabled=true);refresh();
  try {
    for(const item of entries.filter(e=>!e.done)){
      try{
        item.state='Em processamento';refresh();
        const render=item.photo ? window.hidezPhoto.exportPhoto : window.hidezRender.exportVideo;
        const name=await render(item.file,{...opts,entryId:item.entryId},batch.signal,
          pct=>status(item.file.name+' · '+pct+'%'));
        item.state='Salvo como '+name;item.done=true;refresh();
      }catch(error){
        item.state=batch.signal.aborted?'Cancelado':'Falha';throw error;
      }
    }
    status('Processamento concluído.');
  }catch(error){status(batch.signal.aborted?'Processamento cancelado.':message(error));}
  finally{batch=null;el('cancel').hidden=true;locked.forEach(id=>el(id).disabled=false);refresh();}
};
action(async()=>show(await window.hidez.profile()));
