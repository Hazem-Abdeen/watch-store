// Compare a prepared storefront with the original revision using identical media.
const assert = require('node:assert/strict');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const origin = process.env.CATALOGUE_ORIGIN || 'http://127.0.0.1:8000';

async function inspect(browser, url, width, height, label) {
    const page = await browser.newPage({viewport: {width, height}, deviceScaleFactor: width < 500 ? 2 : 1,
        reducedMotion: 'reduce'});
    await page.route('https://ajax.googleapis.com/**', route => route.abort());
    const videos = [];
    page.on('request', request => { if (request.resourceType() === 'media') videos.push(request.url()); });
    try {
        await page.goto(url);
        await page.evaluate(() => document.fonts.ready);
        const hero = page.locator('#hero');
        await hero.locator('img').evaluate(img => img.decode());
        assert.equal((await hero.boundingBox()).height, height);
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
        if (process.env.SCREENSHOT_DIR) {
            await page.screenshot({path: process.env.SCREENSHOT_DIR + '/' + label + '-' + width + '.png'});
        }
        const logos = page.locator('[data-brand-logo-image]');
        await logos.first().scrollIntoViewIfNeeded();
        await logos.evaluateAll(images => Promise.all(images.map(img => {
            img.loading = 'eager';
            return img.decode();
        })));
        const artwork = await logos.evaluateAll(images => images.map(img => {
            const rect = img.getBoundingClientRect();
            const resource = performance.getEntriesByName(img.currentSrc).at(-1);
            return {name: img.alt, width: rect.width, height: rect.height, bytes: resource?.encodedBodySize};
        }));
        assert.deepEqual(videos, []);
        return artwork;
    } finally {
        await page.context().close();
    }
}

(async () => {
    const browser = await chromium.launch({executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome'});
    try {
        for (const [width, height] of [[390, 844], [1440, 900]]) {
            const after = await inspect(browser, origin, width, height, 'updated');
            if (process.env.BASELINE_ORIGIN) {
                const before = await inspect(browser, process.env.BASELINE_ORIGIN, width, height, 'original');
                assert.deepEqual(after.map(i => i.name), before.map(i => i.name));
                after.forEach((logo, i) => {
                    assert.ok(Math.abs(logo.width - before[i].width) < 0.1, logo.name + ' width changed');
                    assert.equal(logo.height, before[i].height);
                });
                const bytes = logos => logos.reduce((total, logo) => total + logo.bytes, 0);
                console.log(width, 'brand image bytes', bytes(before), '->', bytes(after));
                assert.ok(bytes(after) < bytes(before));
            }
            console.log(width, JSON.stringify(after));
        }
    } finally {
        await browser.close();
    }
})().catch(error => { console.error(error); process.exitCode = 1; });
