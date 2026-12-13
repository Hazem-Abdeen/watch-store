// Run against accounts_preview.py; all writes go to its disposable database.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const exerciseAccount = require('./account-management.cjs');
const base = 'http://127.0.0.1:8022';
const screenshots = process.env.SCREENSHOT_DIR || '/tmp/abdeen-account-screenshots';
fs.mkdirSync(screenshots, {recursive:true});
(async () => {
 const browser = await chromium.launch({executablePath:process.env.CHROME_PATH || '/usr/bin/google-chrome', headless:true});
 const results = [], errors = [];
 try {
  for (const width of [1440,768,390,320]) {
   const context = await browser.newContext({viewport:{width,height:1000}});
   // Exercise the bundled jQuery fallback without depending on an external CDN.
   await context.route('https://**', route=>route.abort());
   const page = await context.newPage();
   page.on('pageerror', error=>errors.push(error.message));
   const fixture = await (await context.request.get(`${base}/__account_fixture__/?width=${width}`)).json();
   const checked = [];
   async function check(name, {shared=false}={}) {
    await page.waitForLoadState('load');
    await page.evaluate(()=>document.fonts.ready);
    await page.screenshot({path:`${screenshots}/${name}-${width}.png`,fullPage:true});
    const dimensions = await page.evaluate(()=>({viewport:innerWidth, document:document.documentElement.scrollWidth, body:document.body.scrollWidth}));
    assert.equal(dimensions.document,width,`${name}: document overflow`);
    assert.equal(dimensions.body,width,`${name}: body overflow`);
    if (!shared) assert.equal(await page.locator('a[href*="wishlist"]').count(),0,`${name}: wishlist visible`);
    assert.equal(await page.locator(name.startsWith('checkout') ? '.cod-header' : '[data-home-header]').count(),1);
    assert.equal(await page.locator(name.startsWith('checkout') ? '.cod-footer' : '.abdeen-footer').count(),1);
    const duplicateIds = await page.locator('[id]').evaluateAll(nodes=>nodes.map(n=>n.id).filter((id,i,all)=>all.indexOf(id)!==i));
    assert.deepEqual(duplicateIds,[],`${name}: duplicate IDs`);
    const missingDescriptions = await page.locator('#main-content [aria-describedby]').evaluateAll(nodes=>
     nodes.flatMap(node=>(node.getAttribute('aria-describedby')||'').split(/\s+/).filter(id=>id&&!document.getElementById(id))));
    assert.deepEqual(missingDescriptions,[],`${name}: missing field descriptions`);
    checked.push(name);
   }
   await page.goto(base+'/accounts/login/');
   assert.equal(await page.locator('.abdeen-account-link').getAttribute('href'),'/accounts/login/');
   await check('login');
   const toggle = page.locator('#login_form .account-password button');
   await toggle.focus();
   await toggle.press('Space');
   assert.equal(await page.locator('[name="login-password"]').getAttribute('type'), 'text');
   await toggle.press('Enter');
   assert.equal(await page.locator('[name="login-password"]').getAttribute('type'), 'password');
   await page.locator('[name="login-username"]').fill(fixture.email);
   await page.locator('[name="login-password"]').fill('incorrect');
   await page.locator('[name="login_submit"]').click();
   await page.getByText('The email or password is incorrect.',{exact:true}).waitFor();
   await check('login-error');
   await page.goto(base+'/accounts/register/');
   assert.equal(await page.locator('#register_form input:not([type="hidden"])').count(),3);
   await check('register');
   await page.goto(base+'/password-reset/');
   await check('reset');
   await page.locator('[name="email"]').fill(fixture.email);
   await page.getByRole('button',{name:'Send reset link'}).click();
   await page.waitForURL('**/password-reset/done/');
   await check('reset-done');
   fixture.reset = (await (await context.request.get(base+'/__account_fixture__/?width='+width)).json()).reset;
   assert.ok(fixture.reset, 'reset message reached local outbox');
   await page.goto(base+fixture.reset);
   await check('reset-confirm');
   await page.locator('[name="new_password1"]').fill('Changed-browser-password-827!');
   await page.locator('[name="new_password2"]').fill('Changed-browser-password-827!');
   await page.getByRole('button',{name:'Save new password'}).click();
   await page.waitForURL('**/password-reset/complete/');
   await check('reset-complete');
   await page.goto(base+fixture.reset);
   await page.getByText('This link is no longer valid',{exact:true}).waitFor();
   await check('reset-expired');
   await page.goto(base+fixture.product);
   await page.locator('form[data-cart-add] button[type="submit"]').click();
   await page.locator('[data-cart-close]').click();
   await page.goto(base+'/basket/');
   await page.locator('.abdeen-basket-checkout').click();
   await page.locator('#cod-checkout').waitFor();
   await check('checkout');
   await page.getByRole('button',{name:'PLACE ORDER',exact:true}).click();
   await page.locator('#id_email_error').waitFor();
   await check('checkout-error');
   // Sign in through Oscar's native customer login and retain the basket.
   await page.getByRole('link',{name:'Sign in',exact:true}).click();
   await page.locator('[name="login-username"]').fill(fixture.email);
   await page.locator('[name="login-password"]').fill('Changed-browser-password-827!');
   await page.locator('[name="login_submit"]').click();
   await page.waitForURL('**/checkout/');
   await page.goto(base+'/accounts/');
   await page.waitForURL('**/accounts/profile/');
   await check('account');
   for (const [name,url] of [['orders','/accounts/orders/'],['order',fixture.order],['addresses','/accounts/addresses/'],['address-add','/accounts/addresses/add/'],['details','/accounts/profile/edit/'],['change-password','/accounts/change-password/']]) {
    await page.goto(base+url); await check(name);
   }
   await exerciseAccount(page, fixture, check);
   await page.getByRole('button',{name:'Sign out',exact:true}).click();
   await page.waitForURL(base+'/');
   await page.goto(base+'/accounts/register/?next=/checkout/shipping-address/');
   await page.locator('[name="email"]').fill(`registered-browser-${width}-${Date.now()}@example.test`);
   await page.locator('[name="password1"]').fill('Registration-browser-358!');
   await page.locator('[name="password2"]').fill('Registration-browser-358!');
   await page.getByRole('button',{name:'Create account',exact:true}).click();
   await page.waitForURL(/\/(checkout\/shipping-address|basket)\//);
   await page.goto(base+'/accounts/orders/');
   await page.getByText("You haven't placed any orders yet.").waitFor();
   await check('empty-orders');
   await page.goto(base+'/accounts/addresses/');
   await page.getByText('No saved addresses yet').waitFor();
   await check('empty-addresses');
   await page.goto(base+'/accounts/profile/delete/');
   await check('delete-profile');
   await page.locator('#delete_profile_form input[type=password]').fill('Registration-browser-358!');
   await page.locator('#delete_profile_form button[type=submit]').click();
   await page.waitForURL(base+'/');
   await page.goto(base+fixture.guest);
   await check('guest-order-verification');
   await page.locator('[name=email]').fill(fixture.email);
   await page.getByRole('button', {name:'View order'}).click();
   await page.waitForURL(base+fixture.guest);
   await check('guest-order');
   for (const path of ['/accounts/alerts/confirm/', '/accounts/alerts/cancel/key/']) {
    const response = await page.goto(base+path+fixture.alertKey+'/');
    assert.equal(response.status(),200);
    await page.waitForURL(base+fixture.product);
   }
   results.push({width,checked});
   await context.close();
  }
  // Guest entry and sign-in remain usable without JavaScript.
  const context = await browser.newContext({javaScriptEnabled:false,viewport:{width:320,height:900}});
  const page = await context.newPage();
  const fixture = await (await context.request.get(`${base}/__account_fixture__/`)).json();
  await page.goto(base+fixture.product);
  await page.locator('form[data-cart-add] button[type="submit"]').click();
  await page.goto(base+'/checkout/');
  await page.locator('#id_email').fill('no-js@example.test');
  await page.getByRole('button',{name:'PLACE ORDER',exact:true}).click();
  await page.locator('#id_phone_number_error').waitFor();
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),320);
  await page.goto(base+'/accounts/login/');
  assert.equal(await page.locator('.account-password button').count(),0);
  await page.locator('[name="login-username"]').fill(fixture.email);
  await page.locator('[name="login-password"]').fill('Updated-browser-password-358!');
  await page.locator('[name="login_submit"]').click();
  await page.goto(base+'/accounts/profile/');
  await page.locator('.abdeen-profile').waitFor();
  await page.getByRole('button',{name:'Sign out',exact:true}).click();
  await page.waitForURL(base+'/');
  await context.close();
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({results,noJavaScriptGuest:true,errors,status:'PASS'},null,2));
 } finally { await browser.close(); }
})().catch(error=>{console.error(error);process.exit(1);});
