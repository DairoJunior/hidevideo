(function (root) {
    'use strict';

    const CHOICES = [
        { id: 'auto', label: 'Automático', recommended: true },
        { id: 'local', label: 'Este computador', recommended: false },
        { id: 'cloud', label: 'Nuvem', recommended: false },
    ];

    function decisionText(decision) {
        if (!decision) return 'Analisando recursos e disponibilidade…';
        const route = decision.selected_route === 'local' ? 'Este computador' : 'Nuvem';
        return `${route}: ${(decision.reasons || []).join(' ')}`.trim();
    }

    function createExecutionRouting() {
        return {
            choices: CHOICES.map(choice => ({ ...choice })),
            requestedRoute: 'auto',
            decision: null,
            applyDecision(decision) {
                this.decision = { ...decision };
                return this.decision;
            },
            select(route) {
                if (!CHOICES.some(choice => choice.id === route)) throw new Error('Rota inválida.');
                if (route === 'local' && this.decision && !this.decision.local_supported) {
                    throw new Error('O processamento local não está disponível para este módulo.');
                }
                this.requestedRoute = route;
                return route;
            },
        };
    }

    function processRoutePayload(config, route) {
        return { ...config, execution_route: route || 'auto' };
    }

    function apiErrorMessage(data, fallback) {
        const detail = data && data.detail;
        if (typeof detail === 'string' && detail) return detail;
        if (detail && typeof detail.message === 'string' && detail.message) {
            return detail.message;
        }
        if (Array.isArray(detail) && detail.length) {
            const first = detail.find(item => item && typeof item.msg === 'string');
            if (first) {
                const location = Array.isArray(first.loc)
                    ? first.loc.filter(part => part !== 'body').join('.')
                    : '';
                return location
                    ? `Configuração inválida em ${location}: ${first.msg}`
                    : `Configuração inválida: ${first.msg}`;
            }
        }
        return fallback;
    }

    function isConfigurationAvailable(uploadState) {
        return ['selected', 'uploading', 'uploaded'].includes(uploadState);
    }

    const routing = createExecutionRouting();

    function render() {
        document.querySelectorAll('[data-execution-route]').forEach(card => {
            const route = card.dataset.executionRoute;
            card.classList.toggle('active', route === routing.requestedRoute);
            card.setAttribute('aria-pressed', route === routing.requestedRoute ? 'true' : 'false');
            card.disabled = route === 'local' && routing.decision && !routing.decision.local_supported;
        });
        const explanation = document.getElementById('execution-route-explanation');
        if (explanation) explanation.textContent = decisionText(routing.decision);
        if (root.APP_STATE) root.APP_STATE.executionRoute = routing.requestedRoute;
    }

    async function refreshRecommendation(moduleId) {
        const response = await fetch('/api/runtime/recommend', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            credentials: 'same-origin',
            body: JSON.stringify({ module_id: moduleId, requested_route: routing.requestedRoute }),
        });
        const data = await response.json();
        if (!response.ok) {
            const message = typeof data.detail === 'object' ? data.detail.message : data.detail;
            throw new Error(message || 'Não foi possível avaliar a rota.');
        }
        routing.applyDecision(data);
        render();
        return data;
    }

    function initExecutionRouting(moduleId) {
        document.querySelectorAll('[data-execution-route]').forEach(card => {
            card.addEventListener('click', async () => {
                try {
                    routing.select(card.dataset.executionRoute);
                    render();
                    await refreshRecommendation(root.APP_STATE?.hideMode || moduleId);
                } catch (error) {
                    const explanation = document.getElementById('execution-route-explanation');
                    if (explanation) explanation.textContent = error.message;
                }
            });
        });
        render();
        refreshRecommendation(moduleId).catch(() => render());
    }

    const api = {
        createExecutionRouting,
        decisionText,
        isConfigurationAvailable,
        processRoutePayload,
        apiErrorMessage,
        initExecutionRouting,
        refreshRecommendation,
        routing,
    };
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
    root.ExecutionRouting = api;
})(typeof globalThis !== 'undefined' ? globalThis : window);
