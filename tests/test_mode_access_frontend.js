const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const appSource = fs.readFileSync(path.resolve(__dirname, '../frontend/js/app.js'), 'utf8');
const uploadSource = fs.readFileSync(path.resolve(__dirname, '../frontend/js/upload.js'), 'utf8');
const html = fs.readFileSync(path.resolve(__dirname, '../frontend/index.html'), 'utf8');
const css = fs.readFileSync(path.resolve(__dirname, '../frontend/css/styles.css'), 'utf8');

test('HV2 is the preferred mode after a compatible upload', () => {
  assert.match(appSource, /preferredMode[^\n]*['"]hide_video_2['"]/);
});

test('mode selection waits for upload completion', () => {
  assert.doesNotMatch(uploadSource, /document\.getElementById\(['"]mode-section['"]\)\?\.classList\.remove/);
  assert.match(appSource, /showSection\(['"]mode-section['"]\)/);
});

test('workflow has separate options and final processing stages', () => {
  assert.match(html, /id="options-stage"[\s\S]*?4\. Complementos do arquivo/);
  assert.match(html, /id="options-stage"[\s\S]*?5\. Ajustes complementares/);
  assert.match(html, /id="process-stage"[\s\S]*?6\. Revisar e processar/);
  assert.match(appSource, /function mountProcessStage\(mode\)/);
  assert.match(appSource, /showSection\(['"]options-stage['"]\)/);
  assert.match(appSource, /showSection\(['"]process-stage['"]\)/);
});

test('Hide editor is complementary and not a primary mode tile', () => {
  assert.doesNotMatch(html, /class="mode-card mode-card-tool"[^>]*data-mode="media_tools"/);
  assert.match(html, /id="config-media-tools"[\s\S]*?Hide/);
  assert.match(html, /id="hide-editor-enabled"/);
  assert.match(appSource, /hide_editor_enabled/);
  assert.match(html, /id="hv2-user-profile"/);
  assert.match(css, /\.mode-card\s*\{[\s\S]*?aspect-ratio:\s*1\s*\/\s*1/);
});
