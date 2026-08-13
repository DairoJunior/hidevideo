const assert = require('assert');
const { buildVisualNoiseFields, validateVisualNoiseConfig } = require('../frontend/js/visual-noise.js');

assert.deepStrictEqual(
    buildVisualNoiseFields({ enabled: true, type: 'uniform', intensity: '65' }),
    {
        visual_noise_enabled: true,
        visual_noise_type: 'uniform',
        visual_noise_intensity: 0.65,
    },
);
assert.strictEqual(validateVisualNoiseConfig({
    visual_noise_enabled: true,
    visual_noise_type: 'salt_pepper',
    visual_noise_intensity: 1,
}), null);
assert.match(validateVisualNoiseConfig({
    visual_noise_enabled: true,
    visual_noise_type: 'speckle',
    visual_noise_intensity: 0.5,
}), /tipo/i);
assert.match(validateVisualNoiseConfig({
    visual_noise_enabled: true,
    visual_noise_type: 'gaussian',
    visual_noise_intensity: 1.2,
}), /intensidade/i);

console.log('Visual noise frontend behavior: OK');
