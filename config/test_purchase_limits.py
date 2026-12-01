from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from oscar.apps.order.exceptions import UnableToPlaceOrder
from oscar.core.loading import get_class, get_model

from config.image_test_fixtures import ImageFixtureMedia, add_real_image

Basket = get_model('basket', 'Basket')
Product = get_model('catalogue', 'Product')
Stock = get_model('partner', 'StockRecord')

MESSAGE = 'You can purchase up to 4 units of this product per order. For larger quantities, please contact us.'


class PurchaseLimitTests(ImageFixtureMedia, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.watch_class = get_model('catalogue', 'ProductClass').objects.create(name='Watch')
        cls.partner = get_model('partner', 'Partner').objects.create(name='Store')
        cls.watch = cls.make_watch('Manual')

    @classmethod
    def make_watch(cls, name, manual=True):
        product = Product.objects.create(title=name, product_class=cls.watch_class)
        add_real_image(product)
        Stock.objects.create(product=product, partner=cls.partner, partner_sku=name,
                             availability_only=manual, is_available=manual,
                             num_in_stock=None if manual else 8, price='10.00', price_currency='JOD')
        return product

    def add(self, quantity, *, client=None, product=None, **options):
        return (client or self.client).post(reverse('basket:add', args=[(product or self.watch).pk]),
                                            {'quantity': quantity, **options}, follow=True)

    def options(self):
        option = get_model('catalogue', 'Option').objects.create(name='Engraving', code='engraving', type='text')
        self.watch.product_options.add(option)

    def update(self, quantities, ajax=False):
        formset = self.client.get(reverse('cart-drawer')).context['formset']
        data = {field.html_name: field.value() for field in formset.management_form}
        for form, quantity in zip(formset, quantities, strict=True):
            data[form['id'].html_name] = form.instance.pk
            data[form['quantity'].html_name] = quantity
        headers = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'} if ajax else {}
        return self.client.post(reverse('basket:summary'), data, **headers)

    def test_first_add_quantities_and_rejection(self):
        for qty in (1, 2, 3, 4, 5):
            with self.subTest(quantity=qty):
                client = Client()
                response = self.add(qty, client=client)
                basket = response.context['basket']
                self.assertEqual(basket.num_items, qty if qty <= 4 else 0)
                if qty == 5:
                    self.assertContains(response, MESSAGE)

    def test_repeat_add_and_controls_reflect_existing_lines(self):
        self.options()
        self.add(3, engraving='A')
        self.assertContains(self.add(2, engraving='B'), MESSAGE)
        page = self.client.get(self.watch.get_absolute_url())
        self.assertContains(page, 'max="1"')
        self.add(1, engraving='B')
        self.assertContains(self.client.get(self.watch.get_absolute_url()), 'max="0"')
        self.assertContains(self.client.get(reverse('cart-drawer')), 'data-cart-step="1" disabled', count=2)

    def test_direct_and_ajax_formset_edits_check_final_total(self):
        self.options()
        self.add(1, engraving='A')
        self.add(1, engraving='B')
        for ajax in (False, True):
            response = self.update([3, 3], ajax)
            html = response.json()['content_html'] if ajax else response.content.decode()
            self.assertIn(MESSAGE, html)
            self.assertEqual(Basket.open.get().num_items, 2)
        self.update([2, 2])
        self.assertEqual(Basket.open.get().num_items, 4)
        self.update([1, 3])  # Redistributing units is valid in either order.
        self.assertEqual(list(Basket.open.get().lines.order_by('pk').values_list('quantity', flat=True)), [1, 3])

    def test_four_to_five_update(self):
        self.add(4)
        self.assertContains(self.update([5]), MESSAGE)
        self.assertEqual(Basket.open.get().num_items, 4)

    def test_normal_oscar_login_merge_and_rejected_option_merge(self):
        self.options()
        user = get_user_model().objects.create_user('buyer', 'buyer@example.test', 'password')
        self.client.force_login(user)
        self.add(3, engraving='A')
        guest = Client()
        self.add(2, client=guest, engraving='A')
        guest.force_login(user)
        guest.get(reverse('basket:summary'))
        self.assertEqual(Basket.open.get(owner=user).num_items, 3)  # Oscar takes max for matching lines.
        guest = Client()
        self.add(2, client=guest, engraving='B')
        guest.force_login(user)
        response = guest.get(reverse('basket:summary'))
        self.assertContains(response, MESSAGE)
        self.assertEqual(Basket.open.get(owner=user).num_items, 3)
        self.assertEqual(Basket.open.get(owner=None).num_items, 2)
        guest.get(reverse('customer:logout'))
        self.assertEqual(guest.get(reverse('basket:summary')).context['basket'].num_items, 2)

    def test_legacy_basket_blocked_on_checkout_get_post_and_final_placement(self):
        self.options()
        self.add(2, engraving='A')
        self.add(2, engraving='B')
        basket = Basket.open.get()
        basket.lines.update(quantity=3)
        checkout = reverse('checkout:index')
        self.assertContains(self.client.get(checkout, follow=True), MESSAGE)
        self.assertContains(self.client.post(checkout, {'action': 'place_order'}, follow=True), MESSAGE)
        with self.assertRaisesMessage(UnableToPlaceOrder, MESSAGE):
            get_class('order.utils', 'OrderCreator')().place_order(basket, None, None, None)
        self.assertFalse(get_model('order', 'Order').objects.exists())

    @override_settings(ABDEEN_AVAILABILITY_ONLY_MAX_QUANTITY=2)
    def test_configured_limit_independent_products_and_manual_withdrawal(self):
        second = self.make_watch('Second')
        self.add(2)
        self.add(2, product=second)
        self.assertContains(self.add(1), 'up to 2 units')
        self.watch.stockrecords.update(is_available=False)
        self.assertEqual(self.client.get(reverse('checkout:index')).status_code, 302)
        self.add(1)
        self.assertEqual(Basket.open.get().num_items, 4)
        stock = self.watch.stockrecords.get()
        self.assertIsNone(stock.num_in_stock)
        self.assertFalse(stock.num_allocated)

    def test_tracked_stock_keeps_native_allowance_and_allocation_validation(self):
        tracked = self.make_watch('Tracked', manual=False)
        self.add(6, product=tracked)
        tracked.stockrecords.update(num_allocated=2)
        self.add(1, product=tracked)
        self.assertEqual(Basket.open.get().num_items, 6)

    def test_bulk_saved_restore_checks_combined_total_before_moving_lines(self):
        self.options()
        user = get_user_model().objects.create_user('saved', 'saved@example.test')
        self.client.force_login(user)
        self.add(2, engraving='A')
        self.add(2, engraving='B')
        saved = Basket.saved.create(owner=user)
        active = Basket.open.get(owner=user)
        for line in active.lines.all():
            saved.merge_line(line)
        self.add(1, engraving='C')
        formset = self.client.get(reverse('basket:summary')).context['saved_formset']
        data = {field.html_name: field.value() for field in formset.management_form}
        for form in formset:
            data[form['id'].html_name] = form.instance.pk
            data[form['move_to_basket'].html_name] = 'on'
        response = self.client.post(reverse('basket:saved'), data, follow=True)
        self.assertContains(response, MESSAGE)
        self.assertEqual(Basket.open.get(owner=user).num_items, 1)
        self.assertEqual(Basket.saved.get(owner=user).num_items, 4)

    def test_bulk_reorder_cannot_add_two_individually_valid_quantities(self):
        from oscar.test.factories.order import OrderFactory, OrderLineFactory
        user = get_user_model().objects.create_user('returning', 'returning@example.test')
        order = OrderFactory(user=user)
        for _ in range(2):
            OrderLineFactory(order=order, product=self.watch, partner_sku='Manual', quantity=2)
        self.client.force_login(user)
        self.add(1)
        response = self.client.post(reverse('customer:order', args=[order.number]), {'action': 'reorder'}, follow=True)
        self.assertContains(response, MESSAGE)
        self.assertEqual(Basket.open.get(owner=user).num_items, 1)
