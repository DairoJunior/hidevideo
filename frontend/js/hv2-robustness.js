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
        return { ...config, hv2_robustness: profile };
    }

    function sync(state) {
        const section = document.getElementById('hv2-test-evidence');
        if (!section) return; // Server omits the entire block for regular users.
        const profile = state.config.hv2_robustness || 'classic';
        section.querySelectorAll('[name="hv2-robustness"]').forEach(input => {
            input.checked = input.value === profile;
            input.closest('article').classList.toggle('selected', input.checked);
        });
        section.querySelector('[data-hv2-classic]').disabled = profile === 'classic';
        section.querySelector('#hv2-current-profile').textContent = profile === 'classic'
            ? 'Configuração atual: LSB clássico'
            : `Configuração atual: ${profile === 'lsb_dct' ? 'LSB + DCT' : 'DCT/QIM + ECC'} — módulos selecionados preservados`;
        document.querySelectorAll('#config-hv2 [data-field="lsb_mode"], #config-hv2 [data-field="lsb_affect_bits"], #lsb-intensity-slider, #hv2-ocr-attack-toggle, #hv2-face-attack-toggle, #ocr-attack-toggle, #face-attack-toggle, #visual-noise-toggle').forEach(control => {
            control.disabled = false;
            if (control.dataset.field) control.classList.toggle('active', String(state.config[control.dataset.field]) === control.dataset.value);
        });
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
