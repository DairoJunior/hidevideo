(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.MediaResultReport = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    function escapeHTML(value) {
        return String(value == null ? '' : value)
            .replaceAll('&', '&amp;').replaceAll('<', '&lt;')
            .replaceAll('>', '&gt;').replaceAll('"', '&quot;').replaceAll("'", '&#039;');
    }

    function renderMediaTools(result, role) {
        const metadata = result.metadata || {};
        const noise = result.visual_noise || {};
        const metadataLabels = {
            preserve: 'Informações preservadas',
            strip: 'Metadados removidos',
            simulate_iphone: 'Perfil iPhone simulado',
            simulate_mobile: 'Perfil de celular simulado',
        };
        const noiseLabels = {
            gaussian: 'Gaussiano',
            uniform: 'Uniforme',
            salt_pepper: 'Sal e pimenta',
        };
        const metadataStatus = metadata.enabled
            ? (metadataLabels[metadata.mode] || 'Metadados processados')
            : 'Metadados preservados';
        const noiseStatus = noise.enabled
            ? (noiseLabels[noise.type] || 'Ruído visual')
            : 'Pixels preservados';
        const details = [
            '<span class="result-evidence__item"><strong>Concluído</strong><small>arquivo gerado</small></span>',
            `<span class="result-evidence__item"><strong>${escapeHTML(metadataStatus)}</strong><small>informações do arquivo</small></span>`,
            `<span class="result-evidence__item"><strong>${escapeHTML(noiseStatus)}</strong><small>camada visual</small></span>`,
            '<span class="result-evidence__item"><strong>Sem modelos</strong><small>nenhum HV ou classificador executado</small></span>',
        ];
        if (role === 'admin') {
            details.push(`<span class="result-evidence__admin"><strong>Diagnóstico técnico</strong><small>metadata_mode=${escapeHTML(metadata.mode || 'preserve')}; noise_type=${escapeHTML(noise.type || 'none')}; noise_intensity=${escapeHTML(noise.intensity ?? 0)}; model_processing=false</small></span>`);
        }
        return `<section class="result-evidence" aria-label="Evidências do processamento"><h3>Operações realizadas</h3><div class="result-evidence__grid">${details.join('')}</div></section>`;
    }

    function renderHV2(result, role) {
        const validation = result.delivery_validation || {};
        const signature = result.hv2_robustness;
        const duration = Number(validation.duration_sec || 0);
        const effectLabels = {
            retained: 'Ajuste preservado',
            degraded: 'Ajuste parcialmente preservado',
            not_retained: 'Ajuste não confirmado no arquivo final',
            not_measured: 'Ajuste não medido',
        };
        const effectStatus = signature
            ? (signature.payload_exact_match && signature.crc_valid !== false ? 'Assinatura recuperada' : 'Assinatura não recuperada')
            : (effectLabels[validation.effect_status] || 'Ajuste não medido');
        const audioStatus = validation.audio_expected
            ? (validation.audio_preserved ? 'Áudio preservado' : 'Áudio ausente')
            : 'Sem áudio na origem';
        const details = [
            '<span class="result-evidence__item"><strong>Arquivo validado</strong><small>MP4 final decodificável</small></span>',
            `<span class="result-evidence__item"><strong>${duration > 0 ? `${duration.toFixed(1)} s` : 'Concluído'}</strong><small>duração observada</small></span>`,
            `<span class="result-evidence__item"><strong>${escapeHTML(audioStatus)}</strong><small>comparação com a origem</small></span>`,
            `<span class="result-evidence__item"><strong>${escapeHTML(effectStatus)}</strong><small>medido depois da codificação</small></span>`,
        ];
        if (role === 'admin') {
            if (signature) {
                const accuracy = Number(signature.encoded_bit_accuracy || 0) * 100;
                details.push(`<span class="result-evidence__admin"><strong>Assinatura no arquivo final</strong><small>profile=${escapeHTML(signature.profile)}; bits=${accuracy.toFixed(1)}%; CRC=${signature.crc_valid == null ? 'não aplicável' : String(signature.crc_valid)}; frames=${escapeHTML(signature.sample_count ?? 'n/a')}. Medida deste arquivo, não garantia após upload.</small></span>`);
            }
            const retention = Number(validation.lsb_retention_ratio || 0) * 100;
            const psnr = validation.psnr_db == null ? 'n/a' : `${Number(validation.psnr_db).toFixed(1)} dB`;
            details.push(`<span class="result-evidence__admin"><strong>Diagnóstico técnico</strong><small>LSB retention=${retention.toFixed(1)}%; effect_status=${escapeHTML(validation.effect_status || 'not_measured')}; mean_delta=${escapeHTML(validation.mean_absolute_delta ?? 'n/a')}; PSNR=${psnr}; video_encode_passes=${escapeHTML(result.video_encode_passes ?? 'n/a')}</small></span>`);
        }
        return `<section class="result-evidence" aria-label="Evidências do processamento"><h3>Resultado observado</h3><div class="result-evidence__grid">${details.join('')}</div></section>`;
    }

    function render(result, role) {
        if (!result || typeof result !== 'object') return '';
        if (result.hide_mode === 'media_tools') return renderMediaTools(result, role);
        if (result.hide_mode === 'hide_video_2' && result.delivery_validation) return renderHV2(result, role);
        const validation = result.validation || {};
        const hv7 = result.hv7 || {};
        const execution = hv7.execution || result.execution || {};
        const audio = hv7.audio || {};
        const manifest = hv7.ab_manifest || {};
        const hasMeasuredStreams = Object.prototype.hasOwnProperty.call(validation, 'audio_streams');
        const streams = hasMeasuredStreams ? Number(validation.audio_streams) : null;
        const duration = Number(
            validation.duration
            || validation.duration_sec
            || result.video_info?.duration
            || result.video_info?.duration_sec
            || 0,
        );
        const isAdmin = role === 'admin';
        const isHV7 = result.hide_mode === 'hide_video_7';
        const status = validation.decodable === false ? 'Requer revisão' : 'Validado';
        const audioStatus = hasMeasuredStreams
            ? `${streams} ${streams === 1 ? 'faixa' : 'faixas'}`
            : 'Conforme a origem';
        const details = [
            `<span class="result-evidence__item"><strong>${escapeHTML(status)}</strong><small>arquivo decodificável</small></span>`,
            `<span class="result-evidence__item"><strong>${duration > 0 ? `${duration.toFixed(1)} s` : 'Concluído'}</strong><small>duração observada</small></span>`,
            `<span class="result-evidence__item"><strong>${audioStatus}</strong><small>áudio preservado</small></span>`,
            `<span class="result-evidence__item"><strong>${execution.cpu_only || execution.device === 'cpu' ? 'CPU' : 'Local'}</strong><small>rota executada</small></span>`,
        ];
        if (manifest.downmix_warning) {
            details.push('<span class="result-evidence__warning">A comparação A/B pode ser reduzida a estéreo por alguns reprodutores.</span>');
        }
        if (isAdmin && isHV7) {
            const modes = Array.isArray(audio.modes) ? audio.modes.join(', ') : audio.modes;
            details.push(`<span class="result-evidence__admin"><strong>Diagnóstico técnico</strong><small>profile=${escapeHTML(audio.profile)}; modes=${escapeHTML(modes)}; seed=${escapeHTML(audio.seed)}; layout=${escapeHTML(manifest.layout)}</small></span>`);
        }
        return `<section class="result-evidence" aria-label="Evidências do processamento"><h3>Resultado observado</h3><div class="result-evidence__grid">${details.join('')}</div></section>`;
    }

    return { render };
}));
