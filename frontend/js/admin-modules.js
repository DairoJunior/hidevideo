(function (root, factory) {
    const controls = factory();
    if (typeof module === 'object' && module.exports) module.exports = controls;
    if (root) root.AdminModuleControls = controls;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    const MODULES = Object.freeze([
        Object.freeze({ id: 'hide_video_1', label: 'Hide Video 1', kind: 'video' }),
        Object.freeze({ id: 'hide_video_2', label: 'Hide Video 2', kind: 'video' }),
        Object.freeze({ id: 'hide_video_3', label: 'Hide Video 3', kind: 'video' }),
        Object.freeze({ id: 'hide_video_4', label: 'Hide Video 4', kind: 'video' }),
        Object.freeze({ id: 'hide_video_5', label: 'Hide Video 5', kind: 'video' }),
        Object.freeze({ id: 'hide_video_6', label: 'Hide Video 6', kind: 'video' }),
        Object.freeze({ id: 'hide_video_7', label: 'Hide Video 7', kind: 'video' }),
        Object.freeze({ id: 'hide_image_1', label: 'Hide Image 1', kind: 'image' }),
        Object.freeze({ id: 'hide_image_2', label: 'Hide Image 2', kind: 'image' }),
        Object.freeze({ id: 'media_tools', label: 'Hide — Edição de arquivo', kind: 'media' }),
    ]);

    function groupModules(modules) {
        const groups = [
            { kind: 'video', label: 'Vídeo', modules: [] },
            { kind: 'image', label: 'Imagem', modules: [] },
            { kind: 'media', label: 'Ferramentas', modules: [] },
        ];
        const byKind = new Map(groups.map(group => [group.kind, group]));
        for (const item of modules || []) {
            const group = byKind.get(item.kind);
            if (group) group.modules.push(item);
        }
        return groups.filter(group => group.modules.length);
    }

    return { MODULES, groupModules };
}));
