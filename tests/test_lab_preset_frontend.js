const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');

test('laboratory preset initialization has no stale platform identifier', () => {
    const source = fs.readFileSync('frontend/js/app.js', 'utf8');
    assert.doesNotMatch(source, /\bplatform\s*===\s*['"]custom['"]/);
    assert.match(source, /presetId\s*===\s*['"]custom['"]/);
});

test('laboratory preset cards expose technical names with short explanations', () => {
    const html = fs.readFileSync('frontend/index.html', 'utf8');
    const source = fs.readFileSync('frontend/js/app.js', 'utf8');

    assert.match(html, /PGD \+ UAP multimodelo/);
    assert.match(html, /\(perturbação visual combinada para YOLO, CLIP, hash e ensemble\)/);
    assert.match(html, /CLIP\/NSFW \+ áudio/);
    assert.match(html, /\(ênfase em análise semântica, conteúdo sensível e transformações sonoras\)/);
    assert.match(html, /Robustez H\.264/);
    assert.match(html, /\(teste de persistência após recodificação do vídeo\)/);
    assert.match(html, /Configuração manual/);
    assert.match(html, /\(controle individual dos parâmetros técnicos\)/);

    assert.match(source, /PGD \+ UAP multimodelo/);
    assert.match(source, /CLIP\/NSFW \+ áudio/);
    assert.match(source, /Robustez H\.264/);
    assert.match(source, /PGD\/UAP \(perturbação iterativa e universal\)/);
    assert.match(source, /Embedding diversity \(variação das representações internas\)/);
    assert.match(source, /Psychoacoustic masking \(mascaramento sonoro\)/);
    assert.match(source, /adminName:\s*'PGD \+ UAP multimodelo'/);
    assert.match(source, /userName:\s*'Equilibrado'/);
    assert.match(source, /CURRENT_USER\?\.role\s*===\s*'admin'/);
    assert.match(source, /window\.refreshLabPresetPresentation\s*=/);
    assert.match(html, /refreshLabPresetPresentation/);
});
