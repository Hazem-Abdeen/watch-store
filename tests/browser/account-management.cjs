// Run inside the isolated, authenticated account created by accounts_preview.py.
const assert = require('node:assert/strict');

module.exports = async function exerciseAccount(page, fixture, check) {
    const base = new URL(page.url()).origin;
    const visit = path => page.goto(base + path);
    const link = name => page.getByRole('link', {name, exact: true});
    const button = name => page.getByRole('button', {name, exact: true});
    await visit('/accounts/orders/');
    await page.locator('.abdeen-orders-filters summary').click();
    await page.locator('[name=order_number]').fill('missing-order');
    await button('Apply filters').click();
    await page.getByText('No orders match your search.').waitFor();
    await link('View all orders').click();
    await link('View order ' + fixture.order.split('/').at(-2)).click();
    await page.getByText('Dispatched', {exact:true}).waitFor();
    await page.getByText('Shipment reference: REF-'+page.viewportSize().width).waitFor();
    await link('Item details').click();
    await check('order-item');

    await visit('/accounts/addresses/add/');
    for (const [name, value] of Object.entries({
        first_name:'Browser', last_name:'Customer', line1:'Browser Street', line4:'Amman', postcode:'11118',
    })) await page.locator('[name='+name+']').fill(value);
    await page.locator('[name=country]').selectOption('JO');
    await button('Save address').click();
    const card = page.locator('.abdeen-address-panel').filter({hasText:'Browser Street'});
    await card.getByText('Edit address', {exact:true}).click();
    await check('edit-address');
    await page.locator('[name=line1]').fill('Updated Browser Street');
    await button('Save address').click();
    for (const label of ['Set as default delivery address','Set as default billing address']) {
        await card.getByText(label,{exact:true}).click();
    }
    await card.getByText('Default billing',{exact:true}).waitFor();
    await card.getByText('Delete address',{exact:true}).click();
    await check('delete-address');
    await button('Delete').click();
    assert.equal(await card.count(),0);
    await visit('/accounts/profile/edit/');
    await page.locator('[name=first_name]').fill('Browser');
    await button('Save details').click();
    await page.locator('.account-identity strong').getByText('Browser').waitFor({state:'attached'});
    await visit('/accounts/change-password/');
    await page.locator('[name=old_password]').fill('Changed-browser-password-827!');
    for (const field of ['new_password1','new_password2'])
        await page.locator('[name='+field+']').fill('Updated-browser-password-358!');
    await button('Update password').click();
    await page.waitForURL('**/accounts/profile/');
    await page.locator('.account-activity summary').click();
    await link('Email history').click();
    await check('email-history');
    await page.getByRole('link',{name:/Order update/}).click();
    await check('email-details');
    await page.frameLocator('iframe').getByText('Your order update').waitFor();
    await visit('/accounts/notifications/');
    await check('notifications');
    await link('Order message').click();
    await check('notification-details');
    await visit('/accounts/notifications/inbox/');
    await page.locator('[name=selected_notification]').check();
    await button('Archive selected').click();
    await link('Archive').click();
    await check('notification-archive');
    await page.locator('[name=selected_notification]').check();
    await button('Delete selected').click();
    await page.getByText('No notifications in this folder.').waitFor();

    const csrf = (await page.context().cookies()).find(cookie=>cookie.name==='csrftoken').value;
    const subscribe = '/accounts/alerts/create/'+fixture.productId+'/';
    assert.equal((await page.request.post(base+subscribe,{form:{csrfmiddlewaretoken:csrf}})).status(),200);
    await visit('/accounts/alerts/');
    await check('stock-alerts');
    await link('Cancel').click();
    await page.getByText('Cancelled',{exact:true}).waitFor();

    await visit('/wishlists/'+fixture.wishlist+'/');
    await page.locator('.account-shared-products').waitFor();
    await check('shared-list',{shared:true});
    const wish = '/accounts/wishlists/';
    const list = wish+fixture.wishlist+'/';
    for (const path of [wish, wish+'create/', wish+'create/with-product/'+fixture.productId+'/', list,
        list+'update/', list+'delete/', list+'lines/'+fixture.wishLine+'/delete/',
        list+'products/'+fixture.productId+'/delete/']) {
        const response = await visit(path);
        assert.equal(response.status(),200,path);
        await page.getByText('This feature is currently unavailable.').waitFor();
    }
    for (const path of [wish+'add/'+fixture.productId+'/',list+'add/'+fixture.productId+'/',
        list+'lines/'+fixture.wishLine+'/move-to/'+fixture.otherList+'/']) {
        assert.equal((await visit(path)).status(),200,path);
    }
    await visit('/accounts/profile/');
};
