const assert = require('node:assert/strict');
const path = require('node:path');

const moduleControls = require(path.join(
  __dirname, '..', 'frontend', 'js', 'admin-modules.js'
));

const expected = [
  ['hide_video_1', 'Hide Video 1', 'video'],
  ['hide_video_2', 'Hide Video 2', 'video'],
  ['hide_video_3', 'Hide Video 3', 'video'],
  ['hide_video_4', 'Hide Video 4', 'video'],
  ['hide_video_5', 'Hide Video 5', 'video'],
  ['hide_video_6', 'Hide Video 6', 'video'],
  ['hide_video_7', 'Hide Video 7', 'video'],
  ['hide_image_1', 'Hide Image 1', 'image'],
  ['hide_image_2', 'Hide Image 2', 'image'],
  ['media_tools', 'Hide — Edição de arquivo', 'media'],
];

assert.deepEqual(
  moduleControls.MODULES.map(({ id, label, kind }) => [id, label, kind]),
  expected,
  'admin module controls must expose all video and image permissions'
);

assert.deepEqual(
  moduleControls.groupModules(moduleControls.MODULES).map(group => [
    group.label,
    group.modules.map(module => module.id),
  ]),
  [
    ['Vídeo', ['hide_video_1', 'hide_video_2', 'hide_video_3', 'hide_video_4', 'hide_video_5', 'hide_video_6', 'hide_video_7']],
    ['Imagem', ['hide_image_1', 'hide_image_2']],
    ['Ferramentas', ['media_tools']],
  ],
  'permissions must be grouped without changing their canonical IDs'
);
