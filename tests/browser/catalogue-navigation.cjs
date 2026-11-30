// Run against the local storefront, with its real category tree and search index.
// PLAYWRIGHT_MODULE and CHROME_PATH may point to existing browser tooling.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const origin = process.env.CATALOGUE_ORIGIN || 'http://127.0.0.1:8000';
const screenshots = process.env.SCREENSHOT_DIR || '/tmp/abdeen-catalogue-navigation';
const baseline = process.env.CATALOGUE_BASELINE_HTML && fs.readFileSync(process.env.CATALOGUE_BASELINE_HTML, 'utf8');
fs.mkdirSync(screenshots, {recursive: true});
(async () => {
    const browser = await chromium.launch({executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome', headless: true});
    try {
        const results = [];
        for (const width of [1440, 768, 390, 320]) {
            const context = await browser.newContext({viewport: {width, height: 1000}});
            const page = await context.newPage();
            const errors = [];
            page.on('pageerror', error => errors.push(error.message));
            assert.equal((await page.goto(origin + '/catalogue/')).status(), 200);
            await page.evaluate(() => document.fonts.ready);
            const tree = page.locator('.abdeen-category-navigation');
            const gender = tree.locator('.abdeen-gender-filter');
            const genderToggle = gender.locator('summary');
            const dialog = page.locator('[data-filter-dialog]');
            const trigger = page.locator('[data-filter-open]');
            const close = page.locator('[data-filter-close]');
            const overflow = async () => {
                assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth && document.body.scrollWidth <= innerWidth));
            };
            async function captureListing(name) {
                const grid = page.locator('.abdeen-catalogue-grid');
                await grid.locator('img').evaluateAll(images => Promise.all(
                    images.filter(image => image.getBoundingClientRect().top < innerHeight)
                        .map(image => image.decode())
                ));
                const cards = await grid.locator('li').evaluateAll(nodes => nodes.map(node => {
                    const panel = node.querySelector('.abdeen-product-image');
                    const image = panel.getBoundingClientRect();
                    const style = getComputedStyle(panel);
                    return {
                        row: image.top, square: Math.abs(image.width - image.height) < 1,
                        background: style.backgroundColor, border: style.borderTopWidth,
                        title: node.querySelector('.abdeen-product-title').getBoundingClientRect().top,
                        price: node.querySelector('.abdeen-product-price').getBoundingClientRect().top,
                    };
                }));
                assert.ok(cards.length > 0);
                const rows = new Map();
                for (const {row, square, background, border, title, price} of cards) {
                    assert.ok(square);
                    assert.ok(['rgba(0, 0, 0, 0)', 'rgb(255, 255, 255)'].includes(background));
                    assert.equal(border, '0px');
                    if (rows.has(row)) assert.deepEqual([title, price], rows.get(row));
                    rows.set(row, [title, price]);
                }
                await page.screenshot({path: `${screenshots}/${name}-${width}.png`});
            }
            const open = async () => {
                if (width < 1024) {
                    await trigger.click();
                    assert.equal(await dialog.evaluate(el => el.matches(':modal')), true);
                    assert.equal(await trigger.getAttribute('aria-expanded'), 'true');
                    assert.equal(await close.evaluate(el => el === document.activeElement), true);
                }
            };
            assert.equal(await tree.count(), 1);
            assert.equal(await page.getByText('SHOW RESULTS FOR', {exact:true}).count(), 0);
            assert.equal(await page.locator('.abdeen-catalogue-sidebar').isVisible(), width >= 1024);
            assert.equal(await trigger.isVisible(), width < 1024);
            if (baseline) {
                assert.equal(await page.evaluate(oldHTML => {
                    const before = new DOMParser().parseFromString(oldHTML, 'text/html');
                    const oldLinks = [...before.querySelectorAll('.side_categories a')].map(a => a.getAttribute('href'));
                    const currentLinks = [...document.querySelectorAll('[data-category-navigation] a')].map(a => a.getAttribute('href'));
                    return oldLinks.every(url => currentLinks.includes(url));
                }, baseline), true, 'Every original category URL remains available');
            }
            await overflow();
            const sort = page.getByLabel('Sort by', {exact: true});
            assert.deepEqual(await sort.locator('option').allTextContents(), [
                'Featured', 'Newest arrivals', 'Price: Low to High', 'Price: High to Low', 'Name: A–Z', 'Name: Z–A',
            ]);
            assert.equal(await sort.inputValue(), 'featured');
            if (width === 1440) {
                const paths = await tree.locator('a').evaluateAll(nodes => nodes.map(node => node.pathname));
                for (const path of new Set(paths)) {
                    assert.equal((await context.request.get(origin + path, {maxRedirects: 0})).status(), 200, path);
                }
            }
            const countLabel = page.locator('.abdeen-result-count');
            const total = (await countLabel.locator('strong').textContent()).trim();
            assert.equal((await countLabel.innerText()).trim(), `${total} products`);
            if (width < 1024) {
                const buttonRect = await trigger.boundingBox();
                const sortRect = await page.locator('.abdeen-catalogue-sort').boundingBox();
                assert.equal(buttonRect.y, sortRect.y);
                assert.ok(buttonRect.x + buttonRect.width < sortRect.x);
            }
            await captureListing('catalogue');
            await open();
            if (width < 1024) {
                await page.keyboard.press('Shift+Tab');
                assert.equal(await dialog.evaluate(el => el.contains(document.activeElement)), true, 'Backward focus stays inside drawer');
                await page.keyboard.press('Tab');
                assert.equal(await close.evaluate(el => el === document.activeElement), true);
                await page.keyboard.press('Escape');
                assert.equal(await dialog.isVisible(), false);
                assert.equal(await trigger.evaluate(el => el === document.activeElement), true);
                await open();
                await close.click();
                await page.waitForFunction(() => document.querySelector('[data-filter-open]').getAttribute('aria-expanded') === 'false');
                assert.equal(await trigger.getAttribute('aria-expanded'), 'false');
                await open();
                const rect = await dialog.boundingBox();
                const clientWidth = await page.evaluate(() => document.documentElement.clientWidth);
                await page.mouse.click((rect.x + rect.width + clientWidth) / 2, 100);
                assert.equal(await dialog.isVisible(), false);
                await open();
            }
            assert.equal(await genderToggle.innerText(), 'Gender');
            assert.equal(await gender.evaluate(el => el.open), false);
            await genderToggle.click();
            for (const name of ['Men', 'Women']) {
                assert.equal(await gender.getByRole('link', {name, exact: true}).isVisible(), true);
            }
            await genderToggle.press('Space');
            assert.equal(await gender.evaluate(el => el.open), false);
            assert.equal(await gender.getByRole('link', {name: 'Men', exact: true}).isVisible(), false);
            const brandsToggle = page.getByRole('button', {name: 'Toggle Brands categories', exact:true});
            await brandsToggle.click();
            assert.equal(await tree.getByRole('link', {name: 'Casio', exact:true}).isVisible(), false);
            await brandsToggle.focus();
            await page.keyboard.press('Enter');
            const casioToggle = page.getByRole('button', {name: 'Toggle Casio categories', exact:true});
            assert.equal(await casioToggle.getAttribute('aria-expanded'), 'false');
            await casioToggle.click();
            assert.equal(await casioToggle.getAttribute('aria-expanded'), 'true');
            const childNames = ['G-SHOCK', 'CASIO ANALOG', 'CASIO DIGITAL', 'Edifice'];
            for (const name of childNames) {
                const link = tree.getByRole('link', {name, exact:true});
                assert.equal(await link.isVisible(), true);
            }
            if (width < 1024) await dialog.evaluate(el => { el.scrollTop = 0; });
            await page.screenshot({path: `${screenshots}/navigation-${width}.png`});
            await overflow();
            // Follow a real child category; its ancestor groups must reopen on arrival.
            const gshock = tree.getByRole('link', {name:'G-SHOCK', exact:true});
            const gshockURL = await gshock.getAttribute('href');
            await gshock.click();
            await page.waitForURL(origin + gshockURL);
            await open();
            assert.equal(await tree.locator('[aria-current="page"]').textContent(), 'G-SHOCK');
            assert.equal(await page.getByRole('button', {name:'Toggle Casio categories', exact:true}).getAttribute('aria-expanded'), 'true');
            await overflow();
            await page.screenshot({path: `${screenshots}/active-category-${width}.png`});
            await genderToggle.press('Enter');
            for (const name of ['Men', 'Women', 'Casio']) {
                const link = tree.getByRole('link', {name, exact:true});
                const url = await link.getAttribute('href');
                await link.click();
                await page.waitForURL(origin + url);
                await open();
                assert.equal(await tree.locator('[aria-current="page"]').textContent(), name);
                assert.equal(await tree.locator('[aria-current="page"]').isVisible(), true);
            }
            const guy = tree.getByRole('link', {name: 'GUY LAROCHE', exact: true});
            const brandPath = await guy.getAttribute('href');
            await guy.click();
            await page.waitForURL(origin + brandPath);
            await overflow();
            await captureListing('guy-laroche');
            await open();
            const jewellery = tree.getByRole('link', {name: 'Jewellery & Accessories', exact: true});
            const jewelleryPath = await jewellery.getAttribute('href');
            await jewellery.click();
            await page.waitForURL(origin + jewelleryPath);
            assert.equal(await page.locator('h1').innerText(), 'Jewellery & Accessories');
            await overflow();
            await captureListing('jewellery');
            const cardLinks = () => page.locator('.abdeen-catalogue-grid .abdeen-product-link')
                .evaluateAll(nodes => nodes.map(node => node.pathname));
            async function allCardLinks() {
                const links = await cardLinks();
                const next = page.locator('.abdeen-pagination [rel="next"]');
                while (await next.count()) {
                    const url = new URL(await next.getAttribute('href'), page.url());
                    await next.click();
                    await page.waitForURL(url.href);
                    links.push(...await cardLinks());
                    await overflow();
                }
                assert.equal(new Set(links).size, links.length, 'Every product appears exactly once');
                return links;
            }
            const accessories = await allCardLinks();
            await page.goto(origin + brandPath);
            const brandProducts = await allCardLinks();
            assert.ok(accessories.length > 0 && brandProducts.length > accessories.length);
            assert.deepEqual(new Set(brandProducts.slice(-accessories.length)), new Set(accessories));
            // Sorting and pagination remain Oscar GET requests with real result counts.
            await page.goto(origin + '/catalogue/');
            await page.locator('#id_sort_by').selectOption('price-asc');
            await page.waitForURL(url => url.searchParams.get('sort_by') === 'price-asc');
            assert.equal((await page.locator('.abdeen-result-count strong').textContent()).trim(), total);
            const prices = await page.locator('.abdeen-product-price').evaluateAll(nodes => nodes.map(el => (el.querySelector('.abdeen-price-current') || el).textContent));
            const numericPrices = prices.map(text => Number(text.replace(/[^\d.]/g, '')));
            assert.ok(numericPrices.length > 1);
            assert.deepEqual(numericPrices, [...numericPrices].sort((a,b) => a-b));
            await page.locator('.abdeen-pagination [rel="next"]').click();
            await page.waitForURL(url => url.searchParams.get('page') === '2' && url.searchParams.get('sort_by') === 'price-asc');
            assert.equal(await page.locator('.abdeen-pagination [aria-current]').textContent(), '2');
            assert.equal((await countLabel.innerText()).trim(), `${total} products`);
            assert.equal(await page.locator('#id_sort_by').inputValue(), 'price-asc');
            await page.locator('.abdeen-pagination [rel="prev"]').click();
            await page.waitForURL(url => !url.searchParams.has('page') && url.searchParams.get('sort_by') === 'price-asc');
            const pager = page.getByRole('navigation', {name: 'Catalogue pagination'});
            const last = Number(await pager.locator('a.abdeen-page-number').last().innerText());
            const middle = Math.ceil(last / 2);
            await page.goto(origin + '/catalogue/?sort_by=price-asc&page=' + middle + '&tag=one&tag=two');
            assert.equal(await pager.locator('[aria-current]').innerText(), String(middle));
            await pager.scrollIntoViewIfNeeded();
            const layout = await pager.locator('.abdeen-page-numbers').evaluate(list => ({
                rows: new Set(Array.from(list.children, item => item.getBoundingClientRect().top)).size,
                marker: getComputedStyle(list.firstElementChild).listStyleType,
                active: getComputedStyle(list.querySelector('[aria-current]')).backgroundColor,
                inactive: getComputedStyle(list.querySelector('a')).backgroundColor,
            }));
            assert.equal(layout.rows, 1, 'Page numbers share a horizontal row');
            assert.equal(layout.marker, 'none', 'Page numbers have no bullet markers');
            assert.notEqual(layout.active, layout.inactive, 'The current page has a distinct fill');
            await pager.screenshot({path: `${screenshots}/pagination-${width}.png`});
            await overflow();
            await pager.getByRole('link', {name: 'Page ' + last, exact: true}).click();
            await page.waitForURL(url => url.searchParams.get('page') === String(last));
            assert.deepEqual(new URL(page.url()).searchParams.getAll('tag'), ['one', 'two']);
            assert.equal(await pager.locator('.abdeen-page-next').getAttribute('aria-disabled'), 'true');
            await sort.selectOption('newest');
            await page.waitForURL(url => url.searchParams.get('sort_by') === 'newest' && !url.searchParams.has('page'));
            assert.deepEqual(new URL(page.url()).searchParams.getAll('tag'), ['one', 'two']);
            await overflow();
            if (width === 768) {
                await open();
                await page.setViewportSize({width:1440,height:1000});
                assert.equal(await dialog.isVisible(), false);
                assert.equal(await page.locator('.abdeen-catalogue-sidebar').isVisible(), true);
                assert.equal(await page.evaluate(() => document.documentElement.classList.contains('abdeen-filter-open')), false);
                assert.equal(await tree.count(), 1);
            }
            assert.deepEqual(errors, []);
            results.push({width, brandProducts: brandProducts.length, accessories: accessories.length,
                navigation: true, drawer: width < 1024, sorting: true, pagination: true, noOverflow: true});
            await context.close();
        }
        // Native disclosure and server-side sort submission remain usable without JS.
        const fallback = await browser.newContext({javaScriptEnabled:false, viewport:{width:320,height:1000}});
        const page = await fallback.newPage();
        await page.goto(origin + '/catalogue/');
        assert.equal(await page.locator('.abdeen-browse-navigation').getAttribute('open'), null);
        await page.locator('.abdeen-browse-navigation > summary').click();
        const gender = page.locator('.abdeen-gender-filter');
        await gender.locator('summary').press('Enter');
        assert.equal(await gender.getByRole('link', {name:'Women',exact:true}).isVisible(), true);
        await gender.locator('summary').click();
        assert.equal(await gender.evaluate(el => el.open), false);
        assert.equal(await page.getByRole('link', {name:'G-SHOCK',exact:true}).isVisible(),true);
        await page.locator('#id_sort_by').selectOption('title-asc');
        await page.getByRole('button',{name:'Apply',exact:true}).click();
        await page.waitForURL(url=>url.searchParams.get('sort_by')==='title-asc');
        await fallback.close();
        console.log(JSON.stringify({status:'PASS',results,noJavaScriptFallback:true},null,2));
    } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exit(1);});
