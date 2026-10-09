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
            } else if (data.status === 'failed' || data.status === 'blocked') {
                ws.close();
                showProcessError(data.error || 'Falha no processamento');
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
    const status = data.status || 'processing';
    const stage = data.stage || data.message || (
        status === 'processing' && percent === 0
            ? 'Worker GPU ativo — aguardando retorno do processamento'
            : ''
    );

    if (fillEl) fillEl.style.width = `${percent}%`;
    if (percentEl) percentEl.textContent = `${percent}%`;
    if (stageEl) stageEl.textContent = stage;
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
            } else if (data.status === 'failed' || data.status === 'blocked') {
                clearInterval(interval);
                showProcessError(data.error || 'Falha no processamento');
            }
        } catch (err) {
            console.error('Polling error:', err);
        }
    }, 1000);
}
