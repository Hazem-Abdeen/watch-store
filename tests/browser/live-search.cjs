// Run against the local Abdeen catalogue. SEARCH_QUERY can select another populated brand.
const assert = require('node:assert/strict');
const {mkdirSync} = require('node:fs');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const origin = process.env.CATALOGUE_ORIGIN || 'http://127.0.0.1:8000';
const query = process.env.SEARCH_QUERY || 'roche';

async function check(browser, width, height) {
    const mobile = width < 1024;
    const context = await browser.newContext({viewport: {width, height}, hasTouch: mobile, isMobile: mobile});
    const page = await context.newPage();
    const errors = [];
    const requests = [];
    page.on('pageerror', error => errors.push(error.message));
    const interact = locator => mobile ? locator.tap() : locator.click();
    const panel = page.locator('.abdeen-search');
    const trigger = panel.locator('summary');
    const input = panel.getByRole('combobox');
    const options = panel.getByRole('option');
    const all = panel.getByRole('link', {name: 'View all results'});

    let release;
    const gate = new Promise(resolve => { release = resolve; });
    let releaseStale;
    const staleGate = new Promise(resolve => { releaseStale = resolve; });
    await page.route('**/search/suggestions/?*', async route => {
        const term = new URL(route.request().url()).searchParams.get('q');
        requests.push(term);
        if (term === query) await gate;
        if (term === 'outdated') await staleGate;
        if (term === 'offline') await route.fulfill({status: 503, body: ''});
        else await route.continue();
    });

    try {
        await page.goto(origin);
        await page.evaluate(() => document.fonts.ready);
        const header = page.locator('[data-home-header]');
        const hero = page.locator('.abdeen-film, #hero').first();
        const before = await header.boundingBox();
        const heroBefore = await hero.boundingBox();
        await interact(trigger);
        await input.waitFor();
        assert.equal(await input.getAttribute('placeholder'), 'Search watches...');
        await panel.getByRole('heading', {name: 'Search', exact: true}).waitFor();
        await page.waitForFunction(() => document.activeElement.name === 'q');
        assert.deepEqual(await header.boundingBox(), before);
        assert.deepEqual(await hero.boundingBox(), heroBefore);
        await input.fill(query[0]);
        await page.waitForTimeout(350);
        assert.deepEqual(requests, []);
        await input.pressSequentially(query.slice(1), {delay: 30});
        await panel.getByRole('status').getByText('Searching…').waitFor();
        release();
        await options.first().waitFor();
        assert.deepEqual(requests, [query], 'One request for the completed term');
        assert.ok(await options.count() <= 6);
        const box = await panel.locator('section').boundingBox();
        assert.ok(box.x >= 0 && box.x + box.width <= width + 1);
        if (mobile) assert.equal(box.width, width);
        assert.ok(box.y + box.height <= height);
        assert.ok((await options.first().boundingBox()).height >= 44);
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        await page.waitForFunction(() => [...document.querySelectorAll('.abdeen-search-option img')]
            .every(image => image.complete && image.naturalWidth > 0));
        assert.match(await options.first().innerText(), /JOD/);
        assert.equal(await options.locator('.abdeen-price-discount').count(), 0);
        if (process.env.SCREENSHOT_DIR) {
            mkdirSync(process.env.SCREENSHOT_DIR, {recursive: true});
            await page.screenshot({path: process.env.SCREENSHOT_DIR + '/' + width + '.png'});
        }
        const destination = await options.first().getAttribute('href');
        if (mobile) {
            await interact(options.first());
        } else {
            await input.press('ArrowUp');
            assert.equal(await options.last().getAttribute('aria-selected'), 'true');
            await input.press('ArrowDown');
            assert.equal(await options.first().getAttribute('id'), await input.getAttribute('aria-activedescendant'));
            await input.press('Enter');
        }
        await page.waitForURL(origin + destination);

        await interact(trigger);
        await input.fill(query);
        await options.first().waitFor();
        await interact(panel.getByRole('button', {name: 'Clear search', exact: true}));
        assert.equal(await input.inputValue(), '');
        assert.equal(await input.getAttribute('aria-expanded'), 'false');
        assert.equal(await options.count(), 0);
        assert.equal(await all.count(), 0);
        await input.fill('zzzzxyzznomatch');
        await panel.getByText('No results found.', {exact: true}).waitFor();
        await input.fill('offline');
        await panel.getByText('Suggestions are unavailable.', {exact: false}).waitFor();
        assert.equal(new URL(await all.getAttribute('href')).searchParams.get('q'), 'offline');
        await input.press('Escape');
        await input.waitFor({state: 'hidden'});
        assert.ok(await trigger.evaluate(el => document.activeElement === el));
        await interact(trigger);
        // Dismiss by clicking header whitespace outside the disclosure.
        await header.click({position: {x: 2, y: 2}});
        await input.waitFor({state: 'hidden'});
        await interact(trigger);
        const staleStarted = page.waitForRequest(request => new URL(request.url()).searchParams.get('q') === 'outdated');
        await input.fill('outdated');
        await staleStarted;
        await input.fill(query);
        await options.first().waitFor();
        releaseStale();
        assert.equal(await options.first().getAttribute('href'), destination);
        await interact(all);
        await page.waitForURL('**/catalogue/?q=*');
        assert.equal(new URL(page.url()).searchParams.get('q'), query);
        assert.ok(await page.locator('.abdeen-catalogue-grid .abdeen-product-link').count());
        assert.deepEqual(errors, []);
        console.log('PASS', width + '×' + height, mobile ? 'touch' : 'keyboard');
    } finally {
        release();
        releaseStale();
        await context.close();
    }
}

(async () => {
    const browser = await chromium.launch({executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome'});
    try {
        for (const [width, height] of [[1440, 900], [768, 1024], [390, 844], [320, 568]]) {
            await check(browser, width, height);
        }
        const page = await browser.newPage({javaScriptEnabled: false});
        await page.goto(origin);
        await page.locator('.abdeen-search summary').click();
        await page.locator('.abdeen-search input').fill(query);
        await page.locator('.abdeen-search input').press('Enter');
        await page.waitForURL('**/catalogue/?q=*');
        assert.ok(await page.locator('.abdeen-catalogue-grid .abdeen-product-link').count());
        console.log('PASS native search submission with JavaScript disabled');
    } finally {
        await browser.close();
    }
})().catch(error => { console.error(error); process.exitCode = 1; });
