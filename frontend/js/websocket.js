/**
 * WebSocket client for real-time progress updates.
 */

let ws = null;

function connectProgress(jobId) {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${protocol}//${window.location.host}/ws/progress/${jobId}`;

    ws = new WebSocket(wsUrl);

    const progressFill = document.getElementById('process-fill');
    const progressPercent = document.getElementById('progress-percent');
    const progressStage = document.getElementById('progress-stage');

    ws.onopen = () => {
        console.log(`WebSocket connected for job ${jobId}`);
    };

    ws.onmessage = (event) => {
        try {
            const data = JSON.parse(event.data);
            updateProgress(data, progressFill, progressPercent, progressStage);

            if (data.status === 'completed') {
                ws.close();
                onProcessingComplete(jobId);
            } else if (data.status === 'failed') {
                ws.close();
                if (progressStage) progressStage.textContent = `Erro: ${data.error || 'Falha no processamento'}`;
                if (progressPercent) progressPercent.style.color = '#ef4444';

                // Re-enable buttons
                const btnHV1 = document.getElementById('btn-process-hv1');
                const btnHV2 = document.getElementById('btn-process-hv2');
                if (btnHV1) { btnHV1.disabled = false; btnHV1.textContent = 'Processar com Hide Video 1'; }
                if (btnHV2) { btnHV2.disabled = false; btnHV2.textContent = 'Processar com Hide Video 2'; }
            }
        } catch (err) {
            console.error('WebSocket message parse error:', err);
        }
    };

    ws.onerror = (err) => {
        console.error('WebSocket error:', err);
        // Fall back to polling
        startPolling(jobId);
    };

    ws.onclose = () => {
        console.log('WebSocket closed');
    };
}

function updateProgress(data, fillEl, percentEl, stageEl) {
    const percent = Math.round(data.percent || 0);

    if (fillEl) fillEl.style.width = `${percent}%`;
    if (percentEl) percentEl.textContent = `${percent}%`;
    if (stageEl) stageEl.textContent = data.stage || data.message || '';
}

// Fallback polling if WebSocket fails
function startPolling(jobId) {
    const progressFill = document.getElementById('process-fill');
    const progressPercent = document.getElementById('progress-percent');
    const progressStage = document.getElementById('progress-stage');

    const interval = setInterval(async () => {
        try {
            const response = await fetch(`/api/status/${jobId}`);
            const data = await response.json();

            updateProgress(
                { percent: data.progress.percent, stage: data.progress.stage },
                progressFill,
                progressPercent,
                progressStage,
            );

            if (data.status === 'completed') {
                clearInterval(interval);
                onProcessingComplete(jobId);
            } else if (data.status === 'failed') {
                clearInterval(interval);
                if (progressStage) progressStage.textContent = `Erro: ${data.error}`;

                const btnHV1 = document.getElementById('btn-process-hv1');
                const btnHV2 = document.getElementById('btn-process-hv2');
                if (btnHV1) { btnHV1.disabled = false; btnHV1.textContent = 'Processar com Hide Video 1'; }
                if (btnHV2) { btnHV2.disabled = false; btnHV2.textContent = 'Processar com Hide Video 2'; }
            }
        } catch (err) {
            console.error('Polling error:', err);
        }
    }, 1000);
}
