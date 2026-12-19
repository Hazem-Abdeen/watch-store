from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from oscar.core.loading import get_class, get_model


class StockPricingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_superuser('pricing')
        cls.kind = get_model('catalogue', 'ProductClass').objects.create(name='Watch', track_stock=True)
        cls.product = get_model('catalogue', 'Product').objects.create(title='Watch', product_class=cls.kind)
        cls.partner = get_model('partner', 'Partner').objects.create(name='Supplier')

    def rows(self, *items, existing=0):
        data = {'stockrecords-TOTAL_FORMS': len(items), 'stockrecords-INITIAL_FORMS': existing}
        for i, item in enumerate(items):
            data[f'initial-stockrecords-{i}-price_currency'] = 'JOD'
            row = dict(price_currency='JOD', discount='', price='', regular_price='')
            if item is not None:
                row.update(partner=self.partner.pk, partner_sku=f'M-{i}', num_in_stock=8)
                row.update(item)
            data.update({f'stockrecords-{i}-{key}': value for key, value in row.items()})
        return get_class('dashboard.catalogue.formsets', 'StockRecordFormSet')(
            self.kind, self.user, instance=self.product, data=data)

    def save(self, *items, existing=0):
        rows = self.rows(*items, existing=existing)
        self.assertTrue(rows.is_valid(), rows.errors)
        rows.save()
        return list(self.product.stockrecords.order_by('pk'))

    def test_multiple_records_and_empty_extra(self):
        a, b = self.save(dict(regular_price='150.35'),
                         dict(regular_price='200', discount='30', price='1'), None)
        self.assertEqual((a.price, a.regular_price, a.num_in_stock), (Decimal('150.35'), None, 8))
        self.assertEqual((b.price, b.regular_price), (140, 200))
        self.save(dict(id=a.pk, DELETE='on'), dict(id=b.pk, regular_price='200', price='140'), existing=2)
        self.assertEqual(self.product.stockrecords.count(), 1)

    def test_floor_only_automatic_discounts(self):
        for _ in range(3):
            rows = self.rows(dict(regular_price='86', discount='25', price='64.50'))
            self.assertTrue(rows.is_valid(), rows.errors)
            self.assertNotIn('rounding', rows.forms[0].fields)
            self.assertEqual(rows.forms[0].cleaned_data['price'], 64)
        manual, custom, full = self.save(dict(regular_price='86', price='64.50'),
                                         dict(regular_price='200', discount='12.75'),
                                         dict(regular_price='10.99', discount='0'))
        self.assertEqual((manual.price, custom.price, full.price), (Decimal('64.50'), 174, Decimal('10.99')))
        self.assertIsNone(full.regular_price)

    def test_reject_invalid(self):
        for field, bad in [('discount', ['-1', '100', '101', '1.12345', 'NaN']),
                           ('price', ['-1', '0', '201', '1.005', 'Infinity', 'oops']),
                           ('regular_price', ['-1', '0', '1.234', 'bad'])]:
            for value in bad:
                with self.subTest(field=field, value=value):
                    row = {'regular_price': '200', field: value}
                    self.assertIn(field, self.rows(row).errors[0])
        self.assertIn('price', self.rows(dict(regular_price='1', discount='99')).errors[0])
        self.assertIn('price', self.rows({}).errors[0])

    def test_edit_preserve_clear_and_availability(self):
        stock, = self.save(dict(regular_price='319', price='255.21'))
        self.product.stockrecords.update(availability_only=True, num_in_stock=None, low_stock_threshold=3)
        row = dict(id=stock.pk, regular_price='319', price='255.21', is_available='on', low_stock_threshold=88)
        saved, = self.save(row, existing=1)
        self.assertEqual((saved.price, saved.regular_price), (Decimal('255.21'), 319))
        self.assertEqual((saved.is_available, saved.num_in_stock, saved.low_stock_threshold), (True, None, 3))
        saved, = self.save(dict(row, discount='0'), existing=1)
        self.assertEqual((saved.price, saved.regular_price), (319, None))
        saved, = self.save(dict(row, price='319'), existing=1)
        self.assertEqual((saved.price, saved.regular_price), (319, None))
        self.product.stockrecords.update(regular_price=300)
        saved, = self.save(dict(row, price='319'), existing=1)
        self.assertEqual((saved.price, saved.regular_price), (319, 300))

    def test_dashboard_create_and_edit_pending_copy(self):
        from uuid import uuid4
        from config.dashboard.catalogue.duplication import duplicate_product

        self.client.force_login(self.user)
        category = get_model('catalogue', 'Category').add_root(name='Watches')
        url = reverse('dashboard:catalogue-product-create', args=[self.kind.slug])
        context = self.client.get(url).context
        for sku, rate, price, reference in [('FULL', '', 200, None), ('SALE', '30', 140, 200)]:
            data = {'title': sku, 'structure': 'standalone', 'productcategory_set-0-category': category.pk}
            for name in context['view'].formsets:
                group = context[name]
                data[group.prefix + '-INITIAL_FORMS'] = 0
                data[group.prefix + '-TOTAL_FORMS'] = int(name == 'category_formset')
            data.update(self.rows(dict(partner_sku=sku, regular_price='200', discount=rate), None).data)
            self.assertEqual(self.client.post(url, data).status_code, 302)
            stock = self.partner.stockrecords.get(partner_sku=sku)
            self.assertEqual((stock.price, stock.regular_price), (price, reference))

        copy, _ = duplicate_product(stock.product_id, self.user, uuid4())
        self.product = copy
        draft = copy.stockrecords.get()
        updated, = self.save(dict(id=draft.pk, partner_sku='COPY', regular_price='200', discount='20'),
                             existing=1)
        self.assertEqual((updated.price, updated.regular_price), (160, 200))
        stock.refresh_from_db()
        self.assertEqual(stock.price, 140)
        self.assertTrue(copy.productcopy.pending)
