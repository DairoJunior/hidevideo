(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.HV2Robustness = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';
    const profiles = new Set(['classic', 'lsb_dct', 'dct_qim_ecc']);

    function selectProfile(config, profile, role) {
        if (!profiles.has(profile)) throw new Error('Perfil desconhecido');
        if (role !== 'admin' && profile !== 'classic') throw new Error('Perfil exclusivo do administrador');
        const result = { ...config, hv2_robustness: profile };
        if (profile !== 'classic') Object.assign(result, {
            lsb_mode: 'cloak', lsb_intensity: 0.8, lsb_affect_bits: 1,
            face_attack: false, ocr_attack: false, visual_noise_enabled: false,
        });
        return result;
    }

    function sync(state) {
        const section = document.getElementById('hv2-test-evidence');
        if (!section) return; // Server omits the entire block for regular users.
        const profile = state.config.hv2_robustness || 'classic';
        const locked = state.hideMode === 'hide_video_2' && profile !== 'classic';
        if (locked) Object.assign(state.config, selectProfile(state.config, profile, 'admin'));
        section.querySelectorAll('[name="hv2-robustness"]').forEach(input => {
            input.checked = input.value === profile;
            input.closest('article').classList.toggle('selected', input.checked);
        });
        section.querySelector('[data-hv2-classic]').disabled = profile === 'classic';
        section.querySelector('#hv2-current-profile').textContent = profile === 'classic'
            ? 'Configuração atual: LSB clássico'
            : `Configuração atual: ${profile === 'lsb_dct' ? 'LSB + DCT' : 'DCT/QIM + ECC'} — parâmetros visuais fixos do teste`;
        document.querySelectorAll('#config-hv2 [data-field="lsb_mode"], #config-hv2 [data-field="lsb_affect_bits"], #lsb-intensity-slider, #hv2-ocr-attack-toggle, #hv2-face-attack-toggle, #ocr-attack-toggle, #face-attack-toggle, #visual-noise-toggle').forEach(control => {
            control.disabled = locked;
            if (locked && control.type === 'checkbox') control.checked = false;
            if (locked && control.dataset.field) control.classList.toggle('active', String(state.config[control.dataset.field]) === control.dataset.value);
        });
        if (locked) {
            const slider = document.getElementById('lsb-intensity-slider');
            if (slider) slider.value = '80';
            const label = document.getElementById('lsb-intensity-value');
            if (label) label.textContent = '80%';
            ['hv2-ocr-attack-config', 'hv2-face-attack-config', 'ocr-attack-config', 'face-attack-config', 'visual-noise-config'].forEach(id => document.getElementById(id)?.classList.add('hidden'));
        }
    }

    function init(state, onChange) {
        const section = document.getElementById('hv2-test-evidence');
        if (!section) return;
        const choose = profile => {
            Object.assign(state.config, selectProfile(state.config, profile, window.CURRENT_USER?.role));
            sync(state);
            onChange();
        };
        section.querySelectorAll('[name="hv2-robustness"]').forEach(input => {
            input.addEventListener('change', () => choose(input.value));
            input.closest('article').addEventListener('click', event => {
                if (event.target.closest('details, input, label')) return;
                input.click();
            });
        });
        section.querySelector('[data-hv2-classic]').addEventListener('click', () => choose('classic'));
        sync(state);
    }
    return { selectProfile, init, sync };
});
