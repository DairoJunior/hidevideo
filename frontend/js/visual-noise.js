(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.VisualNoise = api;
})(typeof window !== 'undefined' ? window : globalThis, function () {
    const TYPES = new Set(['gaussian', 'uniform', 'salt_pepper']);

    function buildVisualNoiseFields(values) {
        return {
            visual_noise_enabled: Boolean(values.enabled),
            visual_noise_type: values.type || 'gaussian',
            visual_noise_intensity: Number(values.intensity) / 100,
        };
    }

    function validateVisualNoiseConfig(config) {
        if (!config.visual_noise_enabled) return null;
        if (!TYPES.has(config.visual_noise_type)) return 'Selecione um tipo de ruído válido.';
        const intensity = Number(config.visual_noise_intensity);
        if (!Number.isFinite(intensity) || intensity < 0 || intensity > 1) {
            return 'A intensidade do ruído deve ficar entre baixa e alta.';
        }
        return null;
    }

    return { buildVisualNoiseFields, validateVisualNoiseConfig };
});
