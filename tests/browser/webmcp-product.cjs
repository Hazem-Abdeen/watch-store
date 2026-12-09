// Run against product_detail_preview.py, which uses a disposable catalogue.
const assert = require('node:assert/strict');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const origin = process.env.STOREFRONT_ORIGIN || 'http://127.0.0.1:8021';
const name = 'get_product_details';

async function run() {
    const browser = await chromium.launch({
        executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome',
        args: ['--enable-features=WebMCPTesting', '--enable-blink-features=WebMCP,WebMCPTesting'],
    });
    try {
        const page = await browser.newPage();
        await page.route('**/*', route => new URL(route.request().url()).origin === origin
            ? route.continue() : route.abort());
        const urls = await (await page.request.get(origin + '/__detail_fixture__/')).json();
        const requests = [];
        page.on('request', request => requests.push(request.url()));
        for (const role of ['sale', 'to_order', 'in_stock', 'out_of_stock', 'parent', 'missing_price']) {
            await page.goto(origin + urls[role], {waitUntil: 'networkidle'});
            requests.length = 0;
            const {details, product} = await page.evaluate(async name => {
                const matches = (await document.modelContext.getTools()).filter(tool => tool.name === name);
                if (matches.length !== 1) throw Error('Expected one product details tool');
                const [tool] = matches;
                if (tool.inputSchema.additionalProperties !== false || Object.keys(tool.inputSchema.properties).length ||
                    !tool.annotations.readOnlyHint || !tool.annotations.untrustedContentHint) {
                    throw Error('Unexpected product tool contract');
                }
                const result = await document.modelContext.executeTool(tool, {});
                return {
                    details: JSON.parse(result),
                    product: JSON.parse(document.querySelector('[data-webmcp-product]').textContent),
                };
            }, name);
            assert.deepEqual(requests, [], role);
            const expected = {
                name: product.name, url: product.url, image: product.image,
                note: 'Pricing and availability reflect the currently rendered product page.',
            };
            if (product.brand) expected.brand = product.brand.name;
            if (product.sku) expected.sku = product.sku;
            if (!['parent', 'missing_price'].includes(role)) {
                expected.price = product.offers.price;
                expected.currency = 'JOD';
                expected.availability = role === 'to_order' ? 'Available to order; availability confirmed before dispatch'
                    : role === 'out_of_stock' ? 'Out of stock' : 'In stock';
            }
            if (role === 'sale') Object.assign(expected, {price: '95.00', regularPrice: '120.00', discountPercent: 21});
            assert.deepEqual(details, expected, role);
            if (role === 'sale') console.log(browser.version(), JSON.stringify(details));
        }
        // Simulate loading the detail bundle twice. A pending or completed registration owns the marker.
        await page.evaluate(() => {
            window.extraRegistrations = 0;
            document.modelContext.registerTool = () => { window.extraRegistrations++; };
        });
        await page.addScriptTag({path: require.resolve('../../static/abdeen/js/product-detail.js')});
        assert.equal(await page.evaluate(() => window.extraRegistrations), 0);
        await page.goto(origin + '/basket/');
        assert.equal(await page.evaluate(async name =>
            (await document.modelContext.getTools()).some(tool => tool.name === name), name), false);

        // Unsupported browsers and rejected registration still get native storefront controls.
        await page.addInitScript(() => {
            const mode = sessionStorage.getItem('product-tool-test-mode');
            Object.defineProperty(document, 'modelContext', {
                value: mode === 'unsupported' ? undefined : {
                    registerTool: () => Promise.reject(new Error('Registration unavailable')),
                },
            });
        });
        const errors = [];
        page.on('pageerror', error => errors.push(error.message));
        for (const mode of ['unsupported', 'rejected']) {
            await page.evaluate(mode => sessionStorage.setItem('product-tool-test-mode', mode), mode);
            await page.goto(origin + urls.mixed);
            const quantity = page.locator('[data-detail-quantity] input[type="number"]');
            await page.locator('[data-quantity-step="1"]').click();
            assert.equal(await quantity.inputValue(), '2');
            await page.locator('[data-gallery-thumbnail]').last().click();
            assert.equal(await page.locator('[data-gallery-thumbnail]').last().getAttribute('aria-current'), 'true');
            assert.ok(await page.locator('#add_to_basket_form').isVisible());
        }
        assert.deepEqual(errors, []);
        console.log('PASS product projections, zero invocation requests, private route and storefront controls');
    } finally {
        await browser.close();
    }
}

run().catch(error => { console.error(error); process.exitCode = 1; });
