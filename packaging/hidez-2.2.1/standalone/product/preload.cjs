'use strict';
const {contextBridge,ipcRenderer}=require('electron');
const invoke=(name,...args)=>ipcRenderer.invoke('hidez:'+name,...args);
contextBridge.exposeInMainWorld('hidez',Object.freeze({
  profile:()=>invoke('profile'),
  login:(email,password)=>invoke('login',email,password),
  logout:()=>invoke('logout'),
  voices:()=>invoke('voices'),
  narration:input=>invoke('narration',input),
  portal:()=>invoke('portal'),
  processImage:(bytes,options)=>invoke('image-process',bytes,options),
  cancelImage:()=>invoke('image-cancel'),
  start:(name,ext,videoBytes,voiceBytes,entryId,colorAdjusted,faceFiltered=false,imageEdited=false)=>invoke('start',name,ext,videoBytes,voiceBytes,entryId,colorAdjusted,faceFiltered,imageEdited),
  append:bytes=>invoke('append',bytes),
  finish:()=>invoke('finish'),
  abort:()=>invoke('abort')
}));
