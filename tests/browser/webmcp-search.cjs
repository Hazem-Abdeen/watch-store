// Run against a local, populated storefront with WebMCP search enabled.
const assert = require('node:assert/strict');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const origin = process.env.CATALOGUE_ORIGIN || 'http://127.0.0.1:8000';
const query = process.env.SEARCH_QUERY || 'roche';

async function run() {
    const browser = await chromium.launch({
        executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome',
        args: ['--enable-features=WebMCPTesting', '--enable-blink-features=WebMCP,WebMCPTesting'],
    });
    try {
        const page = await browser.newPage();
        await page.route('**/*', route => new URL(route.request().url()).origin === origin
            ? route.continue() : route.abort());
        const navigations = [];
        const suggestions = [];
        page.on('request', request => {
            if (request.isNavigationRequest()) navigations.push(request.url());
            if (new URL(request.url()).pathname === '/search/suggestions/') suggestions.push(request.url());
        });
        await page.goto(origin);
        const schema = await page.evaluate(async () => {
            const tools = await document.modelContext.getTools();
            const matches = tools.filter(tool => tool.name === 'search_products');
            if (matches.length !== 1) throw new Error('Expected one registered search_products tool');
            return matches[0].inputSchema;
        });
        console.log(browser.version(), schema);
        assert.deepEqual(Object.keys(schema.properties), ['q']);
        assert.deepEqual(schema.required, ['q']);
        assert.equal(schema.properties.q.type, 'string');
        navigations.length = 0;
        for (const invalid of ['', '   ', 'a'.repeat(256)]) {
            await page.evaluate(async q => {
                const tool = (await document.modelContext.getTools()).find(t => t.name === 'search_products');
                try {
                    await document.modelContext.executeTool(tool, {q});
                } catch (error) {
                    // Chromium versions differ in how they report invalid native form input.
                    if (!(error instanceof DOMException || error instanceof TypeError)) throw error;
                }
            }, invalid);
            assert.equal(new URL(page.url()).pathname, '/');
            assert.deepEqual(navigations, []);
        }
        const expected = new URL(await page.locator('form[toolname="search_products"]').getAttribute('action'), origin);
        expected.searchParams.set('q', query);
        const navigation = page.waitForURL(expected.href);
        await page.evaluate(async q => {
            const tool = (await document.modelContext.getTools()).find(t => t.name === 'search_products');
            void document.modelContext.executeTool(tool, {q});
        }, query);
        await navigation;
        assert.deepEqual(navigations, [expected.href]);
        assert.deepEqual(suggestions, []);
        const results = () => page.locator('.abdeen-catalogue-grid .abdeen-product-link')
            .evaluateAll(links => links.map(link => link.href));
        const toolResults = await results();
        assert.ok(toolResults.length, 'Use SEARCH_QUERY to select a populated catalogue term');
        await page.goto(origin);
        await page.locator('.abdeen-search summary').click();
        const input = page.locator('.abdeen-search input[name="q"]');
        await input.fill(query);
        await input.press('Enter');
        await page.waitForURL(expected.href);
        assert.deepEqual(await results(), toolResults);
        console.log('PASS native tool validation, single navigation and ordered search result parity');
    } finally {
        await browser.close();
    }
}

run().catch(error => { console.error(error); process.exitCode = 1; });
