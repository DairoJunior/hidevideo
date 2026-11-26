'use strict';

const {execFile} = require('node:child_process');
const {promisify} = require('node:util');
const path = require('node:path');
const {randomUUID} = require('node:crypto');
const execute = promisify(execFile);

async function finalizeVideo(draft, extension, bin) {
  if (!['mp4','webm'].includes(extension)) throw new Error('Formato inválido.');
  const suffix = process.platform === 'win32' ? '.exe' : '';
  const args = ['-nostdin','-v','error','-n','-protocol_whitelist','file',
    '-f',extension === 'mp4' ? 'mov' : 'matroska','-i',draft,
    '-map','0:v:0','-map','0:a?','-c','copy'];
  if (extension === 'mp4') args.push('-movflags','+faststart');
  const result = path.join(path.dirname(draft),randomUUID()+'.'+extension);
  const options = {timeout:300000,windowsHide:true,maxBuffer:262144};
  try {
    await execute(path.join(bin,'ffmpeg'+suffix), [...args,result], options);
    const {stdout} = await execute(path.join(bin,'ffprobe'+suffix),
      ['-v','error','-protocol_whitelist','file','-select_streams','v:0',
        '-show_entries','stream=width,height','-of','json',result],options);
    const [video] = JSON.parse(stdout).streams;
    if (!(video?.width > 0 && video.height > 0)) throw new Error('invalid stream');
  } catch {
    throw new Error('Não foi possível finalizar o vídeo com as ferramentas locais.');
  }
  return result;
}
module.exports = {finalizeVideo};
