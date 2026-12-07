from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse
from oscar.core.loading import get_model


class DashboardProductSearchTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        Product = get_model('catalogue', 'Product')
        product_class = get_model('catalogue', 'ProductClass').objects.create(name='Watches')
        cls.watch = Product.objects.create(title='Classic watch', upc='WATCH-UPC', product_class=product_class)
        cls.other = Product.objects.create(title='Other watch', product_class=product_class)
        cls.parent = Product.objects.create(title='Variant watch', structure=Product.PARENT, product_class=product_class)
        cls.child = Product.objects.create(parent=cls.parent, structure=Product.CHILD)
        Category = get_model('catalogue', 'Category')
        brands = Category.add_root(name='Brands', slug='brands')
        cls.brand = brands.add_child(name='Studio Watch Co')
        collection = cls.brand.add_child(name='Sport')
        cls.watch.categories.add(cls.brand)
        cls.child.categories.add(collection)
        partner = get_model('partner', 'Partner').objects.create(name='Supplier')
        StockRecord = get_model('partner', 'StockRecord')
        for product, sku in [(cls.watch, 'ABC-123'), (cls.child, 'VAR-456')]:
            StockRecord.objects.create(product=product, partner=partner, partner_sku=sku)
        StockRecord.objects.create(product=cls.watch, partner=partner, partner_sku='ABC-124')
        cls.staff = get_user_model().objects.create_user(username='search-admin', is_staff=True)
        cls.staff.user_permissions.add(Permission.objects.get(content_type__app_label='catalogue',
                                                              codename='view_product'))

    def setUp(self):
        self.client.force_login(self.staff)
        self.url = reverse('dashboard:catalogue-product-list')

    def results(self, params):
        response = self.client.get(self.url, params)
        self.assertEqual(response.status_code, 200)
        return response, list(response.context['object_list'])

    def test_form_renders_new_fields(self):
        response, products = self.results({})
        self.assertContains(response, 'name="sku"')
        self.assertContains(response, 'name="product_id"')
        self.assertContains(response, 'Studio Watch Co')
        self.assertCountEqual(products, [self.watch, self.other, self.parent])

    def test_partial_case_insensitive_sku_without_duplicates(self):
        self.assertEqual(self.results({'sku': ' abc-12 '})[1], [self.watch])

    def test_exact_product_id(self):
        self.assertEqual(self.results({'product_id': self.watch.pk})[1], [self.watch])

    def test_variant_search_returns_parent(self):
        for params in [{'sku': 'var-456'}, {'product_id': self.child.pk}]:
            with self.subTest(params=params):
                self.assertEqual(self.results(params)[1], [self.parent])

    def test_brand_uses_category_assignments_and_combines_with_title(self):
        self.assertCountEqual(self.results({'brand': self.brand.pk})[1], [self.watch, self.parent])
        self.assertEqual(self.results({'brand': self.brand.pk, 'title': 'Classic'})[1], [self.watch])
        response, products = self.results({'brand': self.brand.get_parent().pk})
        self.assertIn('brand', response.context['form'].errors)
        self.assertEqual(products, [])

    def test_filters_combine_with_existing_fields(self):
        self.assertEqual(self.results({
            'sku': 'ABC', 'product_id': self.watch.pk, 'title': 'Classic', 'upc': 'WATCH-UPC',
        })[1], [self.watch])
        self.assertEqual(self.results({'sku': 'ABC', 'title': 'Other'})[1], [])

    def test_unknown_values_return_no_results(self):
        for params in [{'sku': 'missing'}, {'product_id': 999999}]:
            with self.subTest(params=params):
                self.assertEqual(self.results(params)[1], [])

    def test_invalid_ids_show_validation_errors(self):
        for value in ['invalid', '0', '-1', '1.5', '9' * 30]:
            with self.subTest(value=value):
                response, products = self.results({'product_id': value})
                self.assertIn('product_id', response.context['form'].errors)
                self.assertEqual(products, [])

    def test_numbered_navigation_keeps_search_sort_and_page_size(self):
        product_model = type(self.watch)
        product_model.objects.bulk_create([
            product_model(title=f'Test watch {i:03}', product_class=self.watch.product_class)
            for i in range(102)
        ])
        query = {'title': 'Test watch', 'sort': '-title', 'per_page': '50', 'page': '2'}
        response = self.client.get(self.url, query)
        table = response.context['products']
        self.assertEqual(table.paginator.count, 102)
        self.assertEqual(table.page.number, 2)
        self.assertContains(response, 'Test watch 051')
        self.assertNotContains(response, 'Test watch 052')
        self.assertContains(response, 'aria-current="page"><span class="page-link">2</span>')
        for label, page in [('First', 1), ('Previous', 1), ('Next', 3), ('Last', 3), ('3', 3)]:
            self.assertContains(response, f'href="?title=Test+watch&amp;sort=-title&amp;per_page=50&amp;page={page}">{label}</a>')
        self.assertContains(response, '<option value="50" selected>50</option>')

    def test_allowed_page_sizes_and_invalid_fallback(self):
        for size, expected in [(None, 20), ('20', 20), ('50', 50), ('100', 100), ('0', 20), ('999', 20), ('bad', 20)]:
            with self.subTest(size=size):
                response = self.client.get(self.url, {'per_page': size} if size else {})
                self.assertEqual(response.context['products'].paginator.per_page, expected)
