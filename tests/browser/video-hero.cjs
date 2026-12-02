// Run against the local storefront with HOMEPAGE_HERO_MODE=video.
const assert = require('node:assert/strict');
const { chromium, devices } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const origin = process.env.CATALOGUE_ORIGIN || 'http://127.0.0.1:8000';

(async () => {
    const browser = await chromium.launch({executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome'});
    try {
        const page = await browser.newPage();
        const errors = [];
        page.on('pageerror', error => errors.push(error.message));
        page.on('console', message => {
            if (message.type() === 'error') errors.push(message.text());
        });
        const sound = page.getByRole('button', {name: 'Video sound'});
        const whatsapp = page.locator('.abdeen-whatsapp-fab');
        for (const [width, height] of [[1920,1080],[1440,900],[1024,768],[768,1024],
            [430,932],[390,844],[375,812],[320,568],[844,390]]) {
            await page.setViewportSize({width, height});
            await page.goto(origin);
            await sound.waitFor();
            const layout = await page.evaluate(() => {
                const rect = selector => document.querySelector(selector).getBoundingClientRect();
                const video = document.querySelector('.abdeen-film video');
                return {
                    width: document.documentElement.scrollWidth, top: rect('#hero').top,
                    height: rect('#hero').height, next: rect('#categories').top,
                    leftOffset: rect('.abdeen-film-cta').left - rect('header .abdeen-logo').left,
                    rightOffset: rect('.abdeen-film-sound').right - rect('header .abdeen-bag-link').right,
                    ctaClearance: rect('.abdeen-film-sound').left - rect('.abdeen-film-cta').right,
                    playing: !video.paused && video.muted && video.loop && !video.controls,
                };
            });
            assert.deepEqual([layout.width, layout.top, layout.height, layout.next], [width, 0, height, height]);
            assert.deepEqual([layout.leftOffset, layout.rightOffset], [0, 0]);
            assert.ok(layout.ctaClearance > 0 && layout.playing);
            assert.ok(await whatsapp.isHidden());
            await page.evaluate(() => window.scrollTo(0, innerHeight));
            await page.waitForSelector('header.abdeen-film-header:not(.is-over-film)');
            assert.ok(await whatsapp.isVisible());
            await page.evaluate(() => window.scrollTo(0, 0));
            await page.waitForSelector('header.is-over-film');
            assert.ok(await whatsapp.isHidden());
            console.log('PASS', width, height);
        }
        const video = page.locator('.abdeen-film video');
        const before = await video.evaluate(el => el.currentTime);
        await sound.click();
        await page.waitForFunction(() => !document.querySelector('video').muted);
        assert.equal(await sound.getAttribute('aria-pressed'), 'true');
        assert.ok(await video.evaluate((el, t) => !el.paused && el.currentTime >= t, before));
        await sound.press('Space');
        assert.equal(await sound.getAttribute('aria-pressed'), 'false');
        await video.evaluate(el => { el.currentTime = el.duration - 0.25; });
        await page.waitForFunction(() => document.querySelector('video').currentTime < 1);
        const still = page.getByRole('button', {name: 'Show still image'});
        await still.focus();
        await still.press('Enter');
        assert.ok(await video.isHidden());
        assert.deepEqual(errors, []);

        let downloads = 0;
        page.on('request', req => { if (req.url().includes('/videos/hero.mp4')) downloads++; });
        await page.emulateMedia({reducedMotion:'reduce'});
        await page.reload();
        assert.ok(await video.isHidden());
        await page.locator('.abdeen-film img').evaluate(el => el.decode());
        assert.equal(downloads, 0);

        await page.route('**/videos/hero.mp4', route => route.abort());
        const failed = page.waitForEvent('requestfailed', req => req.url().endsWith('/videos/hero.mp4'));
        await page.emulateMedia({reducedMotion:'no-preference'});
        await failed;
        await page.waitForSelector('.abdeen-film video[hidden]', {state:'attached'});
        assert.equal(downloads, 1);
        assert.ok(await sound.isHidden());
        const restricted = await browser.newPage();
        await restricted.addInitScript(() => {
            HTMLMediaElement.prototype.play = () => Promise.reject(new DOMException('Blocked', 'NotAllowedError'));
        });
        await restricted.goto(origin);
        await restricted.locator('.abdeen-film img').evaluate(el => el.decode());
        assert.ok(await restricted.locator('.abdeen-film video').isHidden());
        assert.ok(await restricted.getByRole('link', {name: 'Explore Collection', exact: true}).isVisible());
        const phone = await browser.newPage({...devices['Pixel 5']});
        await phone.goto(origin);
        await phone.getByRole('button', {name:'Video sound'}).tap();
        assert.equal(await phone.locator('video').evaluate(el => el.muted), false);
        await phone.goto(origin + '/catalogue/');
        assert.ok(await phone.locator('.abdeen-whatsapp-fab').isVisible());
        console.log('PASS autoplay restriction and emulated Android touch');
        console.log('PASS sound, loop, still image, reduced motion and asset failure');
    } finally {
        await browser.close();
    }
})().catch(error => { console.error(error); process.exitCode = 1; });
