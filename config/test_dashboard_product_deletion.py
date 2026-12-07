from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from io import StringIO
from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection, transaction
from django.test import Client, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse
from haystack import connections
from haystack.query import SearchQuerySet
from oscar.core.loading import get_model
from oscar.test.factories import OrderFactory, OrderLineFactory

from catalogue_import.legacy import product_indexes
from catalogue_import.models import CatalogueSource, ExcelCatalogueEntry
from config.image_test_fixtures import ImageFixtureMedia, add_real_image
from config.test_dashboard_access import grant

Product = get_model('catalogue', 'Product')
StockRecord = get_model('partner', 'StockRecord')


class DashboardProductDeletionTests(ImageFixtureMedia, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = get_user_model().objects.create_superuser(username='merchant')
        cls.partner = get_model('partner', 'Partner').objects.create(name='Supplier')
        cls.product_class = get_model('catalogue', 'ProductClass').objects.create(name='Watch')
        cls.category = get_model('catalogue', 'Category').add_root(name='Men')
        legacy = product_indexes()[0]['1020']
        cls.legacy_url = '/product/' + legacy['slug'] + '/'
        cls.product = Product.objects.create(product_class=cls.product_class, title='Meridian Chronograph',
                                             upc=legacy['replacement_sku'])
        cls.product.categories.add(cls.category)
        cls.stock = StockRecord.objects.create(product=cls.product, partner=cls.partner, partner_sku=cls.product.upc,
                                              price=Decimal('30'), regular_price=Decimal('40'), price_currency='JOD',
                                              availability_only=True, is_available=True, num_allocated=0)
        cls.entry = ExcelCatalogueEntry.objects.create(product=cls.product, stockrecord=cls.stock, sku=cls.product.upc)
        cls.image = add_real_image(cls.product)
        cls.other = Product.objects.create(product_class=cls.product_class, title='Classic Diver')
        cls.other.images.create(original=cls.image.original.name)

    def setUp(self):
        self.client.force_login(self.staff)
        self.storefront = Client()
        self.addCleanup(connections['default'].get_backend().clear)

    def rebuild(self):
        call_command('rebuild_index', interactive=False, verbosity=0, stdout=StringIO())

    def submit(self, product, action='delete'):
        # The unmodified Oscar confirmation submits only the CSRF token.
        data = {} if action == 'delete' else {'action': action}
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse('dashboard:catalogue-product-delete', args=[product.pk]), data)

    def assert_discoverable(self, visible):
        query = {'q': 'Meridian'}
        suggestions = self.storefront.get(reverse('product-suggestions'), query)
        results = self.storefront.get(reverse('search:search'), query)
        expected = [self.product.pk] if visible else []
        self.assertEqual([int(hit.pk) for hit in suggestions.context['matches']], expected)
        self.assertEqual([int(hit.pk) for hit in results.context['results']], expected)
        # Query Whoosh directly as well as the live, database-filtered storefront.
        self.assertEqual(SearchQuerySet().filter(django_id=self.product.pk).count(), int(visible))
        url = self.product.get_absolute_url()
        self.assertEqual(self.storefront.get(url).status_code, 200 if visible else 404)
        legacy = self.storefront.get(self.legacy_url)
        self.assertEqual((legacy.status_code, legacy.get('Location')), (301, url) if visible else (404, None))
        self.assertEqual(url in self.storefront.get('/sitemap.xml').content.decode(), visible)

    def make_family(self):
        parent = Product.objects.create(product_class=self.product_class, title='Racing family', structure=Product.PARENT)
        parent.categories.add(self.category)
        add_real_image(parent)
        self.product.categories.clear()
        self.product.structure, self.product.parent, self.product.product_class = Product.CHILD, parent, None
        self.product.save()
        return parent

    def test_delete_cleans_mappings_stock_and_memberships_and_preserves_shared_records(self):
        extra = StockRecord.objects.create(product=self.product, partner=self.partner, partner_sku='EXTRA',
                                           num_in_stock=5)
        source = CatalogueSource.objects.create(product=self.product, stockrecord=extra, source='woocommerce',
                                                source_id=1, image=self.image)
        collection = get_model('offer', 'Range').objects.create(name='Featured')
        collection.included_products.add(self.product, self.other)
        self.other.recommended_products.add(self.product)
        basket = get_model('basket', 'Basket').objects.create()
        basket.lines.create(product=self.product, stockrecord=self.stock, line_reference='watch')
        self.rebuild()
        self.assert_discoverable(True)

        self.assertRedirects(self.submit(self.product), reverse('dashboard:catalogue-product-list'))
        self.assert_discoverable(False)
        for row in (self.product, self.entry, source, self.stock, extra, self.image):
            self.assertFalse(type(row).objects.filter(pk=row.pk).exists())
        self.assertFalse(basket.lines.exists())
        self.assertFalse(self.other.recommended_products.exists())
        self.assertEqual(list(collection.included_products.all()), [self.other])
        self.assertTrue(type(self.category).objects.filter(pk=self.category.pk).exists())
        self.assertTrue(self.image.original.storage.exists(self.other.images.get().original.name))
        self.assertEqual(SearchQuerySet().filter(django_id=self.other.pk).count(), 1)

    def test_order_blocks_deletion_and_explicit_unpublish_preserves_history_and_inventory(self):
        line = OrderLineFactory(product=self.product, stockrecord=self.stock, num_allocated=0)
        snapshot = type(line).objects.values().get(pk=line.pk)
        order = type(line.order).objects.values().get(pk=line.order_id)
        stock = StockRecord.objects.values().get(pk=self.stock.pk)
        self.rebuild()
        response = self.submit(self.product)
        self.assertContains(response, 'linked to an order')
        self.assertContains(response, 'value="unpublish"')
        self.assert_discoverable(True)

        self.assertRedirects(self.submit(self.product, 'unpublish'), reverse('dashboard:catalogue-product-list'))
        self.assert_discoverable(False)
        self.assertEqual(type(line).objects.values().get(pk=line.pk), snapshot)
        self.assertEqual(type(line.order).objects.values().get(pk=line.order_id), order)
        self.assertEqual(StockRecord.objects.values().get(pk=self.stock.pk), stock)
        self.entry.refresh_from_db()
        self.assertFalse(self.entry.product.is_public)
        self.assertEqual(list(self.product.categories.all()), [self.category])
        with self.captureOnCommitCallbacks(execute=True):
            self.image.save()
        self.assertEqual(SearchQuerySet().filter(django_id=self.product.pk).count(), 0)

    def test_parent_delete_checks_both_order_links_on_variants(self):
        parent = self.make_family()
        line = OrderLineFactory(product=self.product, stockrecord=self.stock, num_allocated=0)
        for product, stock in [(self.product, None), (None, self.stock)]:
            with self.subTest(product=product, stock=stock):
                type(line).objects.filter(pk=line.pk).update(product=product, stockrecord=stock)
                self.assertContains(self.submit(parent), 'linked to an order')
                line.refresh_from_db()
                self.assertEqual((line.product, line.stockrecord), (product, stock))
                self.entry.refresh_from_db()
                self.assertEqual(self.entry.product.parent, parent)

    def test_allocation_without_an_order_blocks_deletion(self):
        StockRecord.objects.filter(pk=self.stock.pk).update(availability_only=False, num_in_stock=4, num_allocated=2)
        self.assertContains(self.submit(self.product), 'allocated stock')
        self.submit(self.product, 'unpublish')
        self.stock.refresh_from_db()
        self.assertEqual((self.stock.num_in_stock, self.stock.num_allocated), (4, 2))
        self.entry.refresh_from_db()
        self.assertFalse(self.entry.product.is_public)

    def test_basket_retained_by_an_order_is_preserved(self):
        order = OrderFactory()
        line = order.basket.lines.create(product=self.product, stockrecord=self.stock, line_reference='ordered-watch')
        self.assertContains(self.submit(self.product), 'linked to an order')
        line.refresh_from_db()
        self.assertEqual((line.basket, line.product, line.stockrecord), (order.basket, self.product, self.stock))

    def test_unexpected_protection_rolls_back_valid_mapping_cleanup(self):
        conflict = CatalogueSource.objects.create(product=self.other, stockrecord=self.stock, source='woocommerce',
                                                  source_id=1)
        self.assertContains(self.submit(self.product), 'Another record still depends')
        self.entry.refresh_from_db()
        conflict.refresh_from_db()
        self.assertEqual(self.entry.product, self.product)
        self.assertEqual(conflict.stockrecord, self.stock)
        self.assertTrue(self.entry.product.is_public)

    def test_malformed_nested_variants_cannot_cascade_past_the_order_check(self):
        parent = self.make_family()
        nested = Product.objects.create(structure=Product.CHILD, parent=self.product)
        stock = StockRecord.objects.create(product=nested, partner=self.partner, partner_sku='NESTED',
                                           price=Decimal('10'))
        line = OrderLineFactory(product=nested, stockrecord=stock, partner_sku=stock.partner_sku)
        self.assertContains(self.submit(parent), 'Review the product family')
        line.refresh_from_db()
        self.assertEqual((line.product, line.stockrecord), (nested, stock))

    def test_variant_changes_refresh_parent_terms_and_preserve_last_child_behavior(self):
        parent = self.make_family()
        self.stock.partner_sku = 'GLX-907'
        self.stock.save()
        self.rebuild()
        url = reverse('product-suggestions')
        query = {'q': 'glx907'}
        self.assertContains(self.storefront.get(url, query), parent.get_absolute_url())
        self.submit(self.product, 'unpublish')
        self.assertNotContains(self.storefront.get(url, query), 'role="option"')
        self.assertEqual(SearchQuerySet().filter(django_id=parent.pk).count(), 1)

        # Republish through Oscar's bulk action, then delete the visible variant.
        confirmation = self.client.post(reverse('dashboard:catalogue-product-list'),
                                        {'action': 'make_products_public', 'selected_product': parent.pk})
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(confirmation['Location'], {'selected_products': self.product.pk})
        self.assertContains(self.storefront.get(url, query), parent.get_absolute_url())
        self.assertRedirects(self.submit(self.product), reverse('dashboard:catalogue-product', args=[parent.pk]))
        self.assertNotContains(self.storefront.get(url, query), 'role="option"')
        parent.refresh_from_db()
        self.assertTrue(parent.is_standalone)

    def test_deleting_parent_removes_imported_variant_but_rollback_preserves_files_and_index(self):
        parent = self.make_family()
        photo = parent.images.get().original
        self.rebuild()
        url = reverse('dashboard:catalogue-product-delete', args=[parent.pk])
        with self.captureOnCommitCallbacks(execute=True):
            with transaction.atomic():
                self.assertEqual(self.client.post(url).status_code, 302)
                self.assertFalse(Product.objects.filter(pk=parent.pk).exists())
                transaction.set_rollback(True)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.product.parent, parent)
        self.assertTrue(photo.storage.exists(photo.name))
        self.assertEqual(SearchQuerySet().filter(django_id=parent.pk).count(), 1)

        self.assertEqual(self.submit(parent).status_code, 302)
        self.assertFalse(Product.objects.filter(pk__in=[parent.pk, self.product.pk]).exists())
        self.assertFalse(StockRecord.objects.filter(pk=self.stock.pk).exists())
        self.assertFalse(ExcelCatalogueEntry.objects.filter(pk=self.entry.pk).exists())
        self.assertFalse(photo.storage.exists(photo.name))
        self.assertEqual(SearchQuerySet().filter(django_id=parent.pk).count(), 0)

    def test_unpublish_respects_change_permission_partner_scope_and_csrf(self):
        url = reverse('dashboard:catalogue-product-delete', args=[self.product.pk])
        staff = get_user_model().objects.create_user('cataloguer', is_staff=True)
        grant(staff, 'catalogue.view_product', 'catalogue.delete_product')
        self.client.force_login(staff)
        self.assertNotContains(self.client.get(url), 'value="unpublish"')
        self.assertEqual(self.client.post(url, {'action': 'unpublish'}).status_code, 403)
        partner_user = get_user_model().objects.create_user('supplier')
        grant(partner_user, 'partner.dashboard_access')
        self.client.force_login(partner_user)
        self.assertEqual(self.client.post(url, {'action': 'unpublish'}).status_code, 404)
        self.assertEqual(self.client.post(url).status_code, 404)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.staff)
        self.assertEqual(csrf_client.post(url, {'action': 'unpublish'}).status_code, 403)
        self.product.refresh_from_db()
        self.assertTrue(self.product.is_public)


    def test_bulk_deletion_confirms_exact_selection_and_reports_partial_success(self):
        listing = reverse('dashboard:catalogue-product-list')
        line = OrderLineFactory(product=self.product, stockrecord=self.stock)
        snapshot = type(line).objects.values().get(pk=line.pk)
        self.assertContains(self.client.get(listing), 'Delete selected products')
        response = self.client.post(listing, {
            'action': 'delete_products', 'selected_product': [self.product.pk, self.other.pk],
        })
        confirm_url = response['Location']
        preview = self.client.get(confirm_url)
        self.assertContains(preview, '2 products selected.')
        for product in (self.product, self.other):
            self.assertContains(preview, product.title)
        self.assertEqual(self.client.post(confirm_url).status_code, 200)
        self.other.refresh_from_db()
        result = self.client.post(confirm_url, {'confirm': '1'}, follow=True)
        self.assertContains(result, 'Deleted 1 product.')
        self.assertContains(result, 'linked to an order')
        self.assertContains(result, self.product.title)
        self.assertFalse(Product.objects.filter(pk=self.other.pk).exists())
        self.assertEqual(type(line).objects.values().get(pk=line.pk), snapshot)
        self.entry.refresh_from_db()
        self.assertContains(self.client.post(confirm_url, {'confirm': '1'}, follow=True), 'No pending bulk action')

    def test_single_delete_returns_to_the_filtered_list(self):
        listing = reverse('dashboard:catalogue-product-list')
        query = 'title=Classic&sort=title&per_page=50&page=2'
        delete_url = reverse('dashboard:catalogue-product-delete', args=[self.other.pk])
        confirm_url = f'{delete_url}?{urlencode({"return_query": query})}'
        result_url = f'{listing}?{query}#product-results'
        self.assertContains(self.client.get(f'{listing}?{query}'), confirm_url)
        self.assertEqual(self.client.get(confirm_url).context['return_url'], result_url)
        self.assertRedirects(self.client.post(confirm_url), result_url)

    def test_bulk_delete_returns_to_the_filtered_list(self):
        listing = reverse('dashboard:catalogue-product-list')
        query = 'title=Classic&sort=title&per_page=50&page=2'
        intermediate = self.client.post(f'{listing}?{query}', {
            'action': 'delete_products', 'selected_product': self.other.pk,
        })
        confirm_url = intermediate['Location']
        result_url = f'{listing}?{query}#product-results'
        self.assertEqual(self.client.get(confirm_url).context['cancel_url'], result_url)
        self.assertRedirects(self.client.post(confirm_url, {'confirm': '1'}), result_url)

    def test_bulk_delete_rechecks_permissions_at_confirmation(self):
        user = get_user_model().objects.create_user('cataloguer', is_staff=True)
        grant(user, 'catalogue.view_product', 'catalogue.delete_product')
        self.client.force_login(user)
        listing = reverse('dashboard:catalogue-product-list')
        url = self.client.post(listing, {'action': 'delete_products', 'selected_product': self.other.pk})['Location']
        self.assertContains(self.client.get(url), '1 product selected.')
        user.user_permissions.remove(user.user_permissions.get(codename='delete_product'))
        grant(user, 'catalogue.change_product')
        self.assertNotContains(self.client.get(listing), 'Delete selected products')
        self.assertEqual(self.client.post(url, {'confirm': '1'}).status_code, 403)
        self.other.refresh_from_db()

    def test_bulk_delete_rechecks_partner_scope_after_selection(self):
        partner_user = get_user_model().objects.create_user('supplier')
        grant(partner_user, 'partner.dashboard_access')
        self.partner.users.add(partner_user)
        self.client.force_login(partner_user)
        response = self.client.post(reverse('dashboard:catalogue-product-list'), {
            'action': 'delete_products', 'select_across': '1',
        })
        url = response['Location']
        self.assertContains(self.client.get(url), '1 product selected.')
        self.partner.users.remove(partner_user)
        result = self.client.post(url, {'confirm': '1'}, follow=True)
        self.assertContains(result, 'no longer available')
        self.product.refresh_from_db()
        self.other.refresh_from_db()


class ConcurrentProductDeletionTests(TransactionTestCase):
    @skipUnlessDBFeature('has_select_for_update_nowait')
    def test_deletion_during_checkout_leaves_stock_available_to_the_order(self):
        staff = get_user_model().objects.create_superuser(username='merchant')
        self.client.force_login(staff)
        product_class = get_model('catalogue', 'ProductClass').objects.create(name='Watch')
        product = Product.objects.create(product_class=product_class, title='Racing watch')
        partner = get_model('partner', 'Partner').objects.create(name='Supplier')
        stock = StockRecord.objects.create(product=product, partner=partner, partner_sku='RACE', price=Decimal('10'))
        url = reverse('dashboard:catalogue-product-delete', args=[product.pk])

        def dashboard_delete():
            try:
                return self.client.post(url)
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=1) as worker:
            with transaction.atomic():
                StockRecord.objects.select_for_update().get(pk=stock.pk)
                self.assertContains(worker.submit(dashboard_delete).result(timeout=5), 'Please try again')
                line = OrderLineFactory(product=product, stockrecord=stock, partner_sku=stock.partner_sku)
        self.assertContains(self.client.post(url), 'linked to an order')
        line.refresh_from_db()
        self.assertEqual((line.product, line.stockrecord), (product, stock))
