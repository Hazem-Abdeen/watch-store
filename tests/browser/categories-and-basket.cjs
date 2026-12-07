// Run against messages_preview.py: a temporary DB copy with real Oscar routes.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const origin = process.env.STOREFRONT_ORIGIN || 'http://127.0.0.1:8020';
const screenshots = process.env.SCREENSHOT_DIR || '/tmp/abdeen-editorial-screenshots';
const categoriesOnly = process.argv.includes('--categories-only');
fs.mkdirSync(screenshots, {recursive:true});
(async () => {
 const browser = await chromium.launch({executablePath:process.env.CHROME_PATH || '/usr/bin/google-chrome',headless:true});
 try {
  const results = [];
  for (const width of [1440,768,640,390,320]) {
   const context = await browser.newContext({viewport:{width,height:1000}});
   const page = await context.newPage();
   const errors = [];
   page.on('pageerror', error=>errors.push(error.message));
   await page.goto(origin);
   assert.equal(await page.locator('#categories').count(), 0);
   assert.equal(await page.getByRole('heading', {name: 'Shop by Gender'}).count(), 0);
   assert.ok(await page.locator('#brands').isVisible());
   const products = await page.locator('.abdeen-product-link').evaluateAll(links => links.map(link => link.pathname));
   if (!categoriesOnly) {
    // Actual product form, CSRF, redirect, Django message and persisted basket line.
    let availableProduct = false;
    for (const product of products) {
     await page.goto(origin+product);
     if (await page.locator('#add_to_basket_form').count()) {availableProduct=true;break;}
    }
    assert.ok(availableProduct,'At least one homepage product must be available for the live browser flow.');
    assert.equal(await page.locator('#add_to_basket_form [name="quantity"]').inputValue(),'1');
    await page.locator('#add_to_basket_form button[type="submit"]').click();
    await page.locator('.abdeen-basket-confirmation').waitFor();
    const success = page.locator('#messages .alert-success').filter({has:page.locator('.abdeen-basket-confirmation')});
    assert.match(await success.innerText(),/has been added to your (cart|basket)/);
    assert.equal(await success.getAttribute('role'),'status');
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
    await success.screenshot({path:`${screenshots}/added-to-basket-${width}.png`});
    await success.locator('button[data-dismiss="alert"]').focus();
    await page.keyboard.press('Enter');
    await success.waitFor({state:'detached'});
    await page.goto(origin+'/basket/');
    assert.equal(await page.locator('[name="form-0-quantity"]').inputValue(),'1');
   }
   assert.deepEqual(errors,[]);
   results.push({width,addToBasket:!categoriesOnly,errors});
   await context.close();
  }
  console.log(JSON.stringify({status:'PASS',results},null,2));
 } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exit(1)});
