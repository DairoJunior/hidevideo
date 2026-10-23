(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.PublicModeAvailability = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    const IMAGE_MODES = new Set(['hide_image_1', 'hide_image_2']);
    const UNCONFIRMED_MESSAGE = 'A disponibilidade deste processamento não pôde ser confirmada.';
    let confirmedAvailability = null;

    function isAdmin(user) {
        return user?.role === 'admin';
    }

    function sanitizeAvailability(payload) {
        if (!payload || payload.schema_version !== 1 || !payload.modules) return null;
        const modules = {};
        for (const mode of IMAGE_MODES) {
            const item = payload.modules[mode];
            if (!item || typeof item.runnable !== 'boolean') return null;
            modules[mode] = {
                runnable: item.runnable === true,
                reason: item.runnable === true ? 'ready' : (
                    item.reason === 'not_enabled' ? 'not_enabled' : 'temporarily_unavailable'
                ),
            };
        }
        return { schema_version: 1, modules };
    }

    async function refresh(user, fetchImpl) {
        if (isAdmin(user)) {
            confirmedAvailability = null;
            return null;
        }
        const request = fetchImpl || (
            typeof fetch === 'function' ? fetch.bind(globalThis) : null
        );
        if (!request) {
            confirmedAvailability = null;
            return null;
        }
        try {
            const response = await request('/api/runtime/module-availability', {
                credentials: 'same-origin',
                cache: 'no-store',
            });
            confirmedAvailability = response.ok
                ? sanitizeAvailability(await response.json())
                : null;
        } catch (_) {
            confirmedAvailability = null;
        }
        return confirmedAvailability;
    }

    function isModeBlocked(mode, user, availability) {
        if (isAdmin(user) || !IMAGE_MODES.has(mode)) return false;
        const state = availability === undefined ? confirmedAvailability : availability;
        return state?.modules?.[mode]?.runnable !== true;
    }

    function apply(scope, user, availability) {
        if (!scope || isAdmin(user)) return 0;
        const state = availability === undefined ? confirmedAvailability : availability;
        let guarded = 0;
        scope.querySelectorAll('.mode-card').forEach(card => {
            if (!IMAGE_MODES.has(card.dataset.mode)) return;
            const status = card.querySelector('[data-public-runtime-status]');
            const blocked = state?.modules?.[card.dataset.mode]?.runnable !== true;
            if (blocked) {
                card.classList.add('runtime-unavailable');
                card.setAttribute('aria-disabled', 'true');
                card.setAttribute('title', UNCONFIRMED_MESSAGE);
                if (status) {
                    status.textContent = 'Indisponível no momento';
                    status.hidden = false;
                }
                guarded += 1;
            } else {
                card.classList.remove('runtime-unavailable');
                card.setAttribute('aria-disabled', 'false');
                card.setAttribute('title', '');
                if (status) status.hidden = true;
            }
        });
        for (const [mode, buttonId] of [
            ['hide_image_1', 'btn-process-himg1'],
            ['hide_image_2', 'btn-process-himg2'],
        ]) {
            const button = scope.getElementById?.(buttonId);
            if (!button) continue;
            const blocked = state?.modules?.[mode]?.runnable !== true;
            if (blocked) {
                button.disabled = true;
                button.title = UNCONFIRMED_MESSAGE;
                button._runtimeUnavailable = true;
            } else {
                if (button._runtimeUnavailable) button.disabled = false;
                button.title = '';
                button._runtimeUnavailable = false;
            }
        }
        return guarded;
    }

    function isUnavailable(card) {
        return Boolean(card && (
            card.classList.contains('media-unavailable')
            || card.classList.contains('runtime-unavailable')
        ));
    }

    function showsSharedAudio(mode, user) {
        return ['hide_video_1', 'hide_video_2', 'hide_video_3', 'hide_video_7'].includes(mode);
    }

    function showsMetadata(mode, user, modeSupportsMetadata) {
        if (!modeSupportsMetadata) return false;
        return isAdmin(user) || !IMAGE_MODES.has(mode);
    }

    return Object.freeze({
        apply,
        isModeBlocked,
        isUnavailable,
        refresh,
        showsMetadata,
        showsSharedAudio,
    });
}));
