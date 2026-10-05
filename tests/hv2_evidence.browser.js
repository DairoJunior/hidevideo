// Uses a dedicated tab in the authenticated test context, never the user's
// current page. No media upload or processing job is submitted.
async (currentPage) => {
    const page = await currentPage.context().newPage();
    try {
    await page.goto('http://127.0.0.1:8000/');
    await page.waitForFunction(() => window.CURRENT_USER?.role === 'admin');
    await page.evaluate(() => showSection('mode-section'));
    await page.locator('.mode-card[data-mode="hide_video_1"]').click();
    await page.locator('#face-attack-toggle').evaluate(input => { input.checked = true; input.dispatchEvent(new Event('change', { bubbles: true })); });
    await page.locator('#ocr-attack-toggle').evaluate(input => { input.checked = true; input.dispatchEvent(new Event('change', { bubbles: true })); });
    await page.locator('.mode-card[data-mode="hide_video_2"]').click();
    await page.locator('[data-hv2-classic]').evaluate(button => { if (!button.disabled) button.click(); });
    const cards = page.locator('#hv2-test-evidence article');
    if (await cards.count() !== 3) throw new Error('Missing three HV2 cards');
    const classicButton = cards.first().getByRole('button', { name: 'Usar LSB clássico' });
    if (await classicButton.count() !== 1) throw new Error('Classic reset must be inside its own card');
    for (let i = 0; i < 3; i++) {
        const card = cards.nth(i);
        const details = card.locator('details');
        if (await details.getAttribute('open') !== null) await details.locator('summary').click();
        await card.getByText('Ver mais', { exact: true }).click();
        if (await details.getAttribute('open') === null) throw new Error('Details did not open');
        await details.locator('summary').focus();
        await page.keyboard.press('Enter');
        if (await details.getAttribute('open') !== null) throw new Error('Keyboard did not close details');
        if (await page.evaluate(() => APP_STATE.config.hv2_robustness) !== 'classic') throw new Error('Details changed selected profile');
    }
    for (const profile of ['lsb_dct', 'dct_qim_ecc']) {
        await page.locator(`[name="hv2-robustness"][value="${profile}"]`).check();
        const sent = await page.evaluate(() => ProcessRequest.buildLegacyRequest(APP_STATE.videoId, APP_STATE.hideMode, 'auto', APP_STATE.config));
        if (sent.hv2_robustness !== profile || sent.lsb_affect_bits !== 1 || !sent.face_attack || !sent.ocr_attack) throw new Error('Selected modules were not preserved');
        if (await page.locator('#lsb-intensity-slider').isDisabled()) throw new Error('Profile silently disabled visual controls');
        await classicButton.click();
        if (await page.locator('[name="hv2-robustness"]:checked').count() !== 0) throw new Error('Classic reset left another profile selected');
        if (await page.locator('#lsb-intensity-slider').isDisabled()) throw new Error('In-card reset did not unlock manual controls');
        await page.locator(`[name="hv2-robustness"][value="${profile}"]`).check();
    }
    await page.locator('.mode-card[data-mode="hide_video_1"]').click();
    if (!await page.locator('#face-attack-toggle').isChecked() || !await page.locator('#ocr-attack-toggle').isChecked()) throw new Error('Shared selected modules were silently cleared');
    if (await page.locator('#visual-noise-toggle').isDisabled()) throw new Error('HV2 state leaked to another mode');
    await page.locator('.mode-card[data-mode="hide_video_2"]').click();
    if (await page.locator('#lsb-intensity-slider').isDisabled()) throw new Error('Profile disabled controls on return');
    await page.locator('[data-hv2-classic]').click();
    if (await page.locator('#lsb-intensity-slider').isDisabled()) throw new Error('Classic controls did not unlock');
    await page.setViewportSize({ width: 390, height: 844 });
    for (const card of await cards.all()) {
        const bounds = await card.boundingBox();
        if (!bounds || bounds.x < 0 || bounds.x + bounds.width > 390) throw new Error('Card overflows mobile viewport');
    }
    await page.setViewportSize({ width: 1280, height: 900 });
    return 'PASS: disclosure, exclusive selection, outgoing payload, cross-mode state, classic reset, mobile layout';
    } finally {
        await page.close();
    }
}
