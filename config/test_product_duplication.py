from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.db import connection
from django.test import Client, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone
from haystack import connections
from oscar.core.loading import get_model

from catalogue_import.visibility import storefront_listing_products
from config.dashboard.catalogue.duplication import Product, duplicate_product
from config.dashboard.catalogue.templatetags.product_copy import duplicate_token
from config.image_test_fixtures import ImageFixtureMedia, add_real_image
from config.partner.strategy import Default
from config.test_dashboard_access import grant


class CopyTests(ImageFixtureMedia, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_superuser('merchant')
        cls.kind = get_model('catalogue', 'ProductClass').objects.create(name='Watch', track_stock=True)
        cls.source = Product.objects.create(title='Jaguar J1001/1', product_class=cls.kind, upc='J1001',
                                            description='<p>Diver</p>', meta_title='Jaguar', rating=4)
        cls.brand = get_model('catalogue', 'Category').add_root(name='Jaguar')
        cls.source.categories.add(cls.brand, get_model('catalogue', 'Category').add_root(name='Men'))
        cls.partner = get_model('partner', 'Partner').objects.create(name='Abdeen')
        cls.stock = cls.source.stockrecords.create(partner=cls.partner, partner_sku='J1001', price_currency='JOD',
                                                   price=150, regular_price=180, num_in_stock=5, num_allocated=3)

    def setUp(self):
        self.client.force_login(self.user)
        self.url = reverse('dashboard:catalogue-product-duplicate', args=[self.source.pk])
        self.list_url = reverse('dashboard:catalogue-product-list')

    def copy(self):
        return duplicate_product(self.source.pk, self.user, uuid4())[0]

    def test_endpoint_and_replay(self):
        self.assertContains(self.client.get(self.list_url), self.url)
        self.assertContains(self.client.get(reverse('dashboard:catalogue-product', args=[self.source.pk])),
                            'Only saved details')
        self.assertEqual(self.client.get(self.url).status_code, 405)
        data = {'token': duplicate_token(self.source, self.user)}
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(self.user)
        self.assertEqual(csrf.post(self.url, data).status_code, 403)
        self.client.post(self.url, {'token': 'invalid'})
        self.assertEqual(Product.objects.count(), 1)
        response = self.client.post(self.url, data)
        new = Product.objects.exclude(pk=self.source.pk).get()
        edit = reverse('dashboard:catalogue-product', args=[new.pk])
        self.assertRedirects(response, edit)
        self.assertContains(self.client.get(edit), 'Unpublished copy')
        self.assertRedirects(self.client.post(self.url, data), edit)
        other = self.copy()
        self.assertNotEqual(new.upc, other.upc)
        self.assertNotEqual(new.stockrecords.get().partner_sku, other.stockrecords.get().partner_sku)

    def test_access_and_partner_scope(self):
        user = get_user_model().objects.create_user('restricted', is_staff=True)
        grant(user, 'catalogue.view_product')
        self.client.force_login(user)
        self.assertNotContains(self.client.get(self.list_url), self.url)
        self.assertIn(self.client.post(self.url).status_code, (302, 403))
        user.is_staff = False
        user.save()
        grant(user, 'partner.dashboard_access')
        user = get_user_model().objects.get(pk=user.pk)
        with self.assertRaises(PermissionDenied):
            duplicate_product(self.source.pk, user, uuid4())
        self.partner.users.add(user)
        token = duplicate_token(self.source, user)
        self.assertTrue(token)
        self.source.stockrecords.create(partner=get_model('partner', 'Partner').objects.create(name='Other'),
                                        partner_sku='Other')
        self.assertEqual(self.client.post(self.url, {'token': token}).status_code, 403)
        self.assertEqual(Product.objects.count(), 1)
        self.source.stockrecords.exclude(pk=self.stock.pk).delete()
        self.assertEqual(self.client.post(self.url, {'token': token}).status_code, 302)
        self.assertEqual(Product.objects.count(), 2)

    def test_owned_rows_and_history(self):
        legacy = self.kind.attributes.create(name='WooCommerce ID', code='wc_id', type='text')
        self.source.attribute_values.create(attribute=legacy, value_text='12345')
        customer = self.kind.attributes.create(name='Owner', code='owner', type='entity')
        self.source.attribute_values.create(attribute=customer, value_entity=self.user)
        self.source.reviews.create(score=4, title='Good', body='Great')
        get_model('analytics', 'ProductRecord').objects.create(product=self.source, num_purchases=3)
        for name in ('Best Sellers', 'New Arrivals'):
            get_model('offer', 'Range').objects.create(name=name).add_product(self.source)
        new = self.copy()
        self.assertFalse(new.is_public)
        self.assertNotEqual(new.pk, self.source.pk)
        self.assertNotEqual(new.get_absolute_url(), self.source.get_absolute_url())
        self.assertGreater(new.date_created, self.source.date_created)
        self.assertEqual(new.title, 'Jaguar J1001/1 (Copy)')
        self.assertEqual(new.product_class, self.kind)
        self.assertEqual(new.description, self.source.description)
        self.assertEqual(new.meta_title, self.source.meta_title)
        self.assertEqual(set(new.categories.all()), set(self.source.categories.all()))
        self.assertFalse(new.images.exists())
        self.assertFalse(new.attribute_values.exists())
        self.assertIsNone(new.rating)
        self.assertFalse(new.reviews.exists() or hasattr(new, 'stats'))
        self.assertFalse(get_model('offer', 'RangeProduct').objects.filter(product=new).exists())
        stock = new.stockrecords.get()
        self.assertTrue(new.upc.startswith('DRAFT-') and stock.partner_sku.startswith('DRAFT-'))
        self.assertNotEqual(stock.pk, self.stock.pk)
        self.assertEqual((stock.partner, stock.price_currency, stock.price, stock.regular_price),
                         (self.partner, 'JOD', 150, 180))
        self.assertEqual((stock.num_allocated, stock.num_in_stock), (0, 0))
        new.categories.clear()
        new.delete()
        self.stock.refresh_from_db()
        self.assertEqual((self.stock.num_allocated, self.stock.num_in_stock), (3, 5))
        self.assertEqual(self.source.categories.count(), 2)

    def test_attribute_types(self):
        group = get_model('catalogue', 'AttributeOptionGroup').objects.create(name='Dial')
        blue = group.options.create(option='Blue')
        values = dict(text='Jaguar', richtext='<b>Steel</b>', integer=42, float=3.5, boolean=False,
                      date=date.today(), datetime=timezone.now(), entity=self.brand, option=blue,
                      file=ContentFile(b'guide', name='guide.pdf'), image=add_real_image(self.source).original)
        for kind, value in values.items():
            attr = self.kind.attributes.create(name=kind, code='brand' if kind == 'text' else 'a_'+kind,
                                               type=kind, option_group=group if kind == 'option' else None)
            self.source.attribute_values.create(attribute=attr, **{'value_'+kind: value})
        multi = self.kind.attributes.create(name='Colors', code='colors', type='multi_option', option_group=group)
        self.source.attribute_values.create(attribute=multi).value_multi_option.set([blue, group.options.create(option='Red')])
        new = self.copy()
        self.assertEqual(new.attr.brand, 'Jaguar')
        for old in self.source.attribute_values.all():
            row = new.attribute_values.get(attribute=old.attribute)
            self.assertNotEqual(row.pk, old.pk)
            if old.type in ('image', 'file'):
                self.assertNotEqual(row.value.name, old.value.name)
                self.assertEqual(row.value.read(), old.value.read())
            elif old.type == 'multi_option':
                self.assertEqual(set(row.value), set(old.value))
                row.value_multi_option.clear()
                self.assertEqual(old.value.count(), 2)
            else:
                self.assertEqual(row.value, old.value)

    def test_images_and_privacy(self):
        first = add_real_image(self.source)
        first.display_order = 1
        first.save()
        main = add_real_image(self.source)
        main.caption = 'Front'
        main.save()
        self.stock.num_in_stock = None
        self.stock.num_allocated = 0
        self.stock.availability_only = self.stock.is_available = True
        self.stock.save()
        new = self.copy()
        stock = new.stockrecords.get()
        self.assertTrue(stock.availability_only and stock.is_available)
        self.assertIsNone(stock.num_in_stock)
        self.assertFalse(Default().fetch_for_product(new).availability.is_available_to_buy)
        self.assertFalse(storefront_listing_products().filter(pk=new.pk).exists())
        index = connections['default'].get_unified_index().get_index(Product)
        self.assertFalse(index.index_queryset().filter(pk=new.pk).exists())
        guest = Client()
        self.assertEqual(guest.get(new.get_absolute_url()).status_code, 404)
        for route in ('basket:add', 'customer:alert-create', 'customer:wishlists-add-product',
                      'customer:wishlists-create-with-product'):
            self.assertEqual(guest.post(reverse(route, args=[new.pk])).status_code, 404)
        self.assertNotContains(guest.get('/sitemap.xml'), new.get_absolute_url())
        self.assertNotContains(guest.get('/'), new.title)
        copied, second = new.images.order_by('display_order')
        self.assertEqual((copied.caption, copied.display_order, second.display_order), ('Front', 0, 1))
        self.assertNotEqual(copied.original.name, main.original.name)
        self.assertEqual(copied.original.read(), main.original.read())
        second.original.delete(save=False)
        second.delete()
        copied.original.save('replacement.png', ContentFile(b'new'))
        self.assertTrue(first.original.storage.exists(first.original.name))
        self.assertTrue(main.original.storage.exists(main.original.name))

    def test_deleting_either_product_preserves_other_files(self):
        self.source.stockrecords.update(num_allocated=0)
        original = add_real_image(self.source).original
        expected = original.read()
        first = self.copy()
        second = self.copy()
        self.assertEqual(len({original.name, first.images.get().original.name,
                              second.images.get().original.name}), 3)
        for deleted, survivor in [(first, self.source), (self.source, second)]:
            url = reverse('dashboard:catalogue-product-delete', args=[deleted.pk])
            self.assertEqual(self.client.post(url).status_code, 302)
            self.assertFalse(Product.objects.filter(pk=deleted.pk).exists())
            with survivor.images.get().original.open('rb') as remaining:
                self.assertEqual(remaining.read(), expected)

    def test_private_policy_queries_and_redirects(self):
        add_real_image(self.source)
        new = self.copy()
        self.source.is_public = False
        self.source.save()
        guest = Client()
        for product, status in [(self.source, 301), (new, 404)]:
            wrong = product.get_absolute_url().replace(product.slug, 'wrong')
            self.assertEqual(guest.get(wrong).status_code, status)
        strategy = Default()
        stock = new.stockrecords.get()
        stock.availability_only = stock.is_available = True
        with self.assertNumQueries(1):
            self.assertTrue(strategy.availability_policy(self.source, self.stock).is_available_to_buy)
            self.assertFalse(strategy.availability_policy(new, stock).is_available_to_buy)

    def test_failure_cleans_files(self):
        original = add_real_image(self.source).original
        self.source.images.create(original='missing.png', display_order=2)
        storage = original.storage
        directory = original.name.rsplit('/', 1)[0]
        before = set(storage.listdir(directory)[1])
        with self.assertLogs('config.dashboard.catalogue.views', level='ERROR'):
            response = self.client.post(self.url, {'token': duplicate_token(self.source, self.user)}, follow=True)
        self.assertContains(response, 'source image or attachment')
        self.assertEqual(set(storage.listdir(directory)[1]), before)
        self.assertEqual(Product.objects.count(), 1)

    def test_variants_rejected(self):
        self.source.structure = Product.PARENT
        self.source.save()
        child = self.source.children.create(structure=Product.CHILD)
        for item in (child, self.source):
            self.assertFalse(duplicate_token(item, self.user))
            with self.assertRaises(PermissionDenied):
                duplicate_product(item.pk, self.user, uuid4())

    def test_existing_create_flow(self):
        url = reverse('dashboard:catalogue-product-create', args=[self.kind.slug])
        response = self.client.get(url)
        self.assertNotContains(response, 'Unpublished copy')
        data = {'title': 'Classic', 'structure': 'standalone', 'is_public': 'on',
                'productcategory_set-0-category': self.brand.pk}
        for name in response.context['view'].formsets:
            group = response.context[name]
            data[group.prefix+'-INITIAL_FORMS'] = 0
            data[group.prefix+'-TOTAL_FORMS'] = int(name == 'category_formset')
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertTrue(Product.objects.get(title='Classic').is_public)

    def test_publication(self):
        new = self.copy()
        confirm = self.client.post(self.list_url, {'action': 'make_products_public', 'selected_product': new.pk})
        self.client.post(confirm['Location'], {'selected_products': new.pk})
        new.refresh_from_db()
        self.assertFalse(new.is_public)
        url = reverse('dashboard:catalogue-product', args=[new.pk])
        context = self.client.get(url).context
        data = {}
        forms = [context['form']]
        for name in context['view'].formsets:
            group = context[name]
            forms.extend([group.management_form, *group.initial_forms])
        for form in forms:
            for field in form:
                value = field.value()
                if value is not False:
                    data[field.html_name] = 'on' if value is True else (value if value is not None else '')
        for name in context['view'].formsets:
            group = context[name]
            data[group.prefix+'-TOTAL_FORMS'] = group.initial_form_count()
        self.assertEqual(self.client.post(url, data).status_code, 302)
        data.update(is_public='on', title='New Jaguar')
        self.assertContains(self.client.post(url, data), 'temporary UPC')
        data.update(upc='FINAL')
        self.assertContains(self.client.post(url, data), 'temporary SKU')
        data['stockrecords-0-partner_sku'] = 'FINAL'
        self.assertContains(self.client.post(url, data), 'Confirm you have reviewed')
        # Saving permanent IDs privately must not clear the review requirement.
        data.pop('is_public')
        self.assertEqual(self.client.post(url, data).status_code, 302)
        new.refresh_from_db()
        self.assertEqual(new.upc, 'FINAL')
        self.assertEqual(new.stockrecords.get().partner_sku, 'FINAL')
        self.assertTrue(new.productcopy.pending)
        confirm = self.client.post(self.list_url, {'action': 'make_products_public', 'selected_product': new.pk})
        self.client.post(confirm['Location'], {'selected_products': new.pk})
        new.refresh_from_db()
        self.assertFalse(new.is_public)
        data.update(is_public='on', slug=new.slug)
        self.assertContains(self.client.post(url, data), 'Confirm you have reviewed')
        data.update(availability_reviewed='on')
        self.assertEqual(self.client.post(url, data).status_code, 302)
        new.refresh_from_db()
        self.source.refresh_from_db()
        self.assertTrue(new.is_public)
        self.assertEqual(new.slug, 'new-jaguar')
        self.assertFalse(new.productcopy.pending)
        stock = new.stockrecords.get()
        stock.availability_only = stock.is_available = True
        with self.assertNumQueries(0):
            policy = Default().availability_policy(new, stock)
            self.assertTrue(policy.is_purchase_permitted(4)[0])
            self.assertFalse(policy.is_purchase_permitted(5)[0])
        duplicate_url = reverse('dashboard:catalogue-product-duplicate', args=[new.pk])
        response = self.client.post(duplicate_url, {'token': duplicate_token(new, self.user)})
        next_copy = Product.objects.get(productcopy__pending=True)
        self.assertRedirects(response, reverse('dashboard:catalogue-product', args=[next_copy.pk]))
        self.assertFalse(next_copy.is_public)
        self.assertEqual(next_copy.title, 'New Jaguar (Copy)')
        self.assertNotEqual(next_copy.upc, new.upc)
        self.assertNotEqual(next_copy.stockrecords.get().partner_sku, 'FINAL')
        self.assertEqual(self.source.title, 'Jaguar J1001/1')


class ConcurrentCopyTests(TransactionTestCase):
    @skipUnlessDBFeature('has_select_for_update')
    def test_double_click_creates_one_copy(self):
        user = get_user_model().objects.create_superuser('merchant')
        kind = get_model('catalogue', 'ProductClass').objects.create(name='Watch')
        source = Product.objects.create(title='Jaguar', product_class=kind)
        request_id = uuid4()
        ready = Barrier(2, timeout=10)

        def submit():
            try:
                ready.wait()
                product, created = duplicate_product(source.pk, user, request_id)
                return product.pk, created
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = [job.result(timeout=15) for job in [pool.submit(submit), pool.submit(submit)]]
        self.assertEqual(first[0], second[0])
        self.assertNotEqual(first[1], second[1])
        self.assertEqual(Product.objects.count(), 2)
