"""Exercise Oscar's real views against a disposable, populated Whoosh index."""
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.core.management import call_command
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils.html import format_html
from haystack import connections
from haystack.query import SearchQuerySet
from oscar.core.loading import get_class, get_model
from oscar.apps.search.views.base import BaseSearchView
from catalogue_import.templatetags.storefront_tags import card_currency as currency
from config.catalogue.product_images import optimize
from catalogue_import.templatetags.product_image_tags import product_preview
from config.image_test_fixtures import ImageFixtureMedia, add_real_image

Product = get_model('catalogue', 'Product')
ProductClass = get_model('catalogue', 'ProductClass')
Category = get_model('catalogue', 'Category')
Partner = get_model('partner', 'Partner')
StockRecord = get_model('partner', 'StockRecord')
ProductImage = get_model('catalogue', 'ProductImage')
base_sqs = get_class('search.facets', 'base_sqs')


class IndexedCatalogueTests(ImageFixtureMedia, TestCase):
    @classmethod
    def setUpTestData(cls):
        watches = ProductClass.objects.create(name='Watch', track_stock=True)
        accessories = ProductClass.objects.create(name='Accessory', track_stock=True)
        partner = Partner.objects.create(name='Search test supplier')
        brands = Category.add_root(name='Brands', slug='brands')
        cls.category = brands.add_child(name='GUY LAROCHE')
        cls.subcategory = cls.category.add_child(name='Classic')
        cls.jewellery = cls.category.add_child(name='Jewellery & Accessories')
        cls.other_category = brands.add_child(name='Other')
        cls.empty_category = Category.add_root(name='Empty')
        cls.products = []

        def stock(product, price, quantity=3):
            StockRecord.objects.create(product=product, partner=partner,
                                       partner_sku=f'SEARCH-{product.pk}',
                                       price_currency='JOD', price=Decimal(price),
                                       num_in_stock=quantity)

        for number in range(25):
            title = f'Needle watch {number:02}' if number < 2 else f'Studio watch {number:02}'
            product = Product.objects.create(title=title, product_class=watches)
            product.categories.add(cls.subcategory if number % 2 == 0 else cls.category)
            stock(product, str(30 + number // 2), quantity=0 if number == 24 else 3)
            cls.products.append(product)
        cls.products[0].categories.add(cls.other_category)
        cls.accessory = Product.objects.create(title='alpha WATCH case', product_class=accessories)
        cls.accessory.categories.add(cls.category, cls.jewellery, cls.other_category)
        stock(cls.accessory, '12.50')
        StockRecord.objects.filter(product=cls.accessory).update(regular_price=Decimal('250'))
        oldest = cls.products[0].date_created
        Product.objects.filter(pk=cls.accessory.pk).update(date_created=oldest - timedelta(days=1))
        Product.objects.filter(pk=cls.products[1].pk).update(date_created=oldest)
        Product.objects.filter(pk=cls.products[2].pk).update(title=cls.products[3].title.swapcase())
        cls.parent = Product.objects.create(title='Variant family', structure=Product.PARENT, product_class=watches)
        cls.parent.categories.add(cls.category)
        cls.child = Product.objects.create(title='Private-to-listings variant', structure=Product.CHILD, parent=cls.parent)
        stock(cls.child, '210')
        cls.hidden = Product.objects.create(title='Hidden watch', is_public=False, product_class=watches)
        stock(cls.hidden, '999')
        cls.image = add_real_image(cls.products[0])
        optimize(cls.image.original)
        ProductImage.objects.bulk_create(
            ProductImage(product=product, original=cls.image.original.name)
            for product in [*cls.products[1:], cls.accessory, cls.parent, cls.child, cls.hidden]
        )

    def setUp(self):
        # Refuse to clear an index unless Django's test runner isolated it.
        self.assertNotEqual(Path(settings.HAYSTACK_CONNECTIONS['default']['PATH']),
                            settings.BASE_DIR / 'var' / 'whoosh_index')
        call_command('rebuild_index', interactive=False, verbosity=0, stdout=StringIO())
        self.addCleanup(connections['default'].get_backend().clear)

    def result_ids(self, response):
        self.assertEqual(response.status_code, 200)
        return [int(result.pk) for result in response.context['products']]

    def all_page_ids(self, url, params):
        first = self.client.get(url, params)
        ids = self.result_ids(first)
        for page in range(2, first.context['paginator'].num_pages + 1):
            ids.extend(self.result_ids(self.client.get(url, {**params, 'page': page})))
        return ids

    def test_featured_places_every_watch_before_accessories_across_pages(self):
        url = self.category.get_absolute_url()
        watches = Product.objects.browsable().filter(product_class__name='Watch')
        expected = [p.pk for p in sorted(watches, key=lambda p: (p.date_created, str(p.pk)))]
        expected.append(self.accessory.pk)
        self.assertGreater(len(watches), settings.OSCAR_PRODUCTS_PER_PAGE)
        for params in ({}, {'sort_by': 'featured'}, {'sort_by': 'relevancy'}, {'sort_by': 'rating'}):
            with self.subTest(params=params):
                self.assertEqual(self.all_page_ids(url, params), expected)
        self.assertEqual(self.all_page_ids(self.other_category.get_absolute_url(), {}),
                         [self.products[0].pk, self.accessory.pk])
        self.assertEqual(self.all_page_ids(self.jewellery.get_absolute_url(), {}), [self.accessory.pk])
        # On the main catalogue, the earliest item keeps its position.
        self.assertEqual(self.all_page_ids(reverse('catalogue:index'), {})[0], self.accessory.pk)

    def test_new_brand_products_follow_group_and_selected_sort_across_pages(self):
        # Add products to an already populated index through the normal image-save hook.
        for title, product_class, price in [('Zulu bracelet', self.accessory.product_class, '220'),
                                            ('Alpha timepiece', self.products[0].product_class, '10')]:
            product = Product.objects.create(title=title, product_class=product_class)
            product.categories.add(self.category, self.other_category)
            if product_class == self.accessory.product_class:
                product.categories.add(self.jewellery)
            StockRecord.objects.create(product=product, partner=self.child.stockrecords.get().partner,
                                       partner_sku=f'SEARCH-{product.pk}', price_currency='JOD',
                                       price=Decimal(price), num_in_stock=3)
            with self.captureOnCommitCallbacks(execute=True):
                add_real_image(product)
        products = list(Product.objects.browsable())
        prices = dict(StockRecord.objects.values_list('product_id', 'price'))
        prices[self.parent.pk] = prices[self.child.pk]
        sorts = {
            'featured': (lambda p: p.date_created, False),
            'newest': (lambda p: p.date_created, True),
            'price-asc': (lambda p: prices[p.pk], False),
            'price-desc': (lambda p: prices[p.pk], True),
            'title-asc': (lambda p: p.get_title().casefold(), False),
            'title-desc': (lambda p: p.get_title().casefold(), True),
        }
        for sort, (key, descending) in sorts.items():
            ordered = sorted(products, key=lambda p: (key(p), str(p.pk)), reverse=descending)
            brand_order = sorted(ordered, key=lambda p: p.product_class_id == self.accessory.product_class_id)
            with self.subTest(sort=sort):
                self.assertEqual(self.all_page_ids(self.category.get_absolute_url(), {'sort_by': sort}),
                                 [p.pk for p in brand_order])
                self.assertEqual(self.all_page_ids(reverse('catalogue:index'), {'sort_by': sort}),
                                 [p.pk for p in ordered])
                self.assertEqual(self.all_page_ids(self.jewellery.get_absolute_url(), {'sort_by': sort}),
                                 [p.pk for p in ordered if p.product_class_id == self.accessory.product_class_id])
                if sort != 'featured':
                    other_ids = set(self.other_category.product_set.values_list('pk', flat=True))
                    self.assertEqual(self.all_page_ids(self.other_category.get_absolute_url(), {'sort_by': sort}),
                                     [p.pk for p in ordered if p.pk in other_ids])

    def test_unpriced_cards_follow_priced_cards_in_both_price_sorts(self):
        unpriced = self.products[0]
        StockRecord.objects.filter(product=unpriced).delete()
        call_command('rebuild_index', interactive=False, verbosity=0, stdout=StringIO())
        for sort in ('price-asc', 'price-desc'):
            with self.subTest(sort=sort):
                ids = self.all_page_ids(self.category.get_absolute_url(), {'sort_by': sort})
                self.assertEqual(ids[-2:], [unpriced.pk, self.accessory.pk])

    def test_category_text_query_keeps_membership_for_every_sort(self):
        for sort in ('featured', 'newest', 'price-asc', 'price-desc', 'title-asc', 'title-desc'):
            response = self.client.get(self.other_category.get_absolute_url(), {'q': 'Needle', 'sort_by': sort})
            self.assertEqual(self.result_ids(response), [self.products[0].pk], sort)

    def test_database_reads_do_not_grow_with_the_number_of_listing_cards(self):
        url = self.category.get_absolute_url()
        self.client.get(url)  # Warm Oscar's category URL and template caches.
        counts = []
        for size in (3, 20):
            with patch.object(BaseSearchView, 'paginate_by', size), CaptureQueriesContext(connection) as queries:
                response = self.client.get(url)
                self.assertContains(response, 'class="abdeen-product-card"', count=size)
            counts.append(len(queries))
        self.assertLessEqual(counts[1], counts[0] + 1)

    def test_index_and_catalogue_include_only_browsable_products(self):
        expected = set(Product.objects.browsable().values_list('pk', flat=True))
        self.assertEqual(len(expected), 27)
        self.assertEqual(SearchQuerySet().all().count(), len(expected))
        self.assertEqual({int(p.pk) for p in base_sqs()}, expected)
        response = self.client.get(reverse('catalogue:index'))
        self.assertEqual(response.context['paginator'].count, 27)
        self.assertEqual(len(self.result_ids(response)), settings.OSCAR_PRODUCTS_PER_PAGE)
        self.assertContains(response, 'abdeen-product-card')
        self.assertContains(response, 'abdeen-header')
        self.assertContains(response, 'id="id_sort_by"')

    def test_category_membership_includes_descendants_and_empty_category(self):
        for category in [self.category, self.subcategory, self.jewellery, self.other_category, self.empty_category]:
            with self.subTest(category=category.name):
                expected = set(Product.objects.browsable().filter(
                    categories__in=category.get_descendants_and_self()).values_list('pk', flat=True))
                response = self.client.get(category.get_absolute_url())
                self.assertEqual(response.context['paginator'].count, len(expected))
                found = set(self.result_ids(response))
                for page in range(2, response.context['paginator'].num_pages + 1):
                    found.update(self.result_ids(self.client.get(category.get_absolute_url(), {'page': page})))
                self.assertEqual(found, expected)
                self.assertContains(response, format_html('<h1>{}</h1>', category.name), html=True)

    def test_pagination_has_no_missing_or_duplicate_products(self):
        first = self.client.get(reverse('catalogue:index'), {'sort_by': 'price-asc'})
        second = self.client.get(reverse('catalogue:index'), {'sort_by': 'price-asc', 'page': 2})
        first_ids, second_ids = self.result_ids(first), self.result_ids(second)
        self.assertEqual(len(first_ids), 20)
        self.assertEqual(len(second_ids), 7)
        self.assertFalse(set(first_ids) & set(second_ids))
        self.assertEqual(set(first_ids + second_ids), set(Product.objects.browsable().values_list('pk', flat=True)))
        self.assertContains(first, 'sort_by=price-asc&amp;page=2')
        self.assertEqual(self.client.get(reverse('catalogue:index'), {'page': 999}).status_code, 404)

    def test_search_matches_real_titles_and_excludes_private_and_child_products(self):
        response = self.client.get(reverse('catalogue:index'), {'q': 'Needle'})
        self.assertEqual(set(self.result_ids(response)), {p.pk for p in self.products[:2]})
        response = self.client.get(reverse('search:search'), {'q': 'Needle'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual({int(r.pk) for r in response.context['results']}, {p.pk for p in self.products[:2]})
        self.assertEqual(self.result_ids(self.client.get(reverse('catalogue:index'), {'q': 'Hidden'})), [])
        self.assertEqual(self.result_ids(self.client.get(reverse('catalogue:index'), {'q': 'Private-to-listings'})), [])

    def test_live_search_partial_terms_match_the_full_catalogue(self):
        model = get_model('catalogue', 'ProductAttribute').objects.create(
            product_class=self.accessory.product_class, name='Model reference',
            code='model_reference', type='text',
        )
        get_model('catalogue', 'ProductAttributeValue').objects.create(
            product=self.accessory, attribute=model, value_text='GL.84-AX 71',
        )
        self.accessory.stockrecords.update(partner_sku='BR-9876-A')
        self.child.stockrecords.update(partner_sku='VRT-382')
        call_command('update_index', 'catalogue.Product', verbosity=0, stdout=StringIO())
        for query, product in [('edl', self.products[0]), ('laro edl', self.products[0]),
                               ('84ax7', self.accessory), ('r-987', self.accessory),
                               ('rt38', self.parent)]:
            with self.subTest(query=query):
                response = self.client.get(reverse('product-suggestions'), {'q': query})
                self.assertContains(response, product.get_absolute_url())
                suggestions = {int(hit.pk) for hit in response.context['matches']}
                results = self.all_page_ids(reverse('catalogue:index'), {'q': query})
                self.assertTrue(suggestions.issubset(results))
        self.assertNotContains(response, self.child.title)
        sale = self.client.get(reverse('product-suggestions'), {'q': '84AX'})
        self.assertContains(sale, '<s class="abdeen-price-regular">250 JOD</s>', html=True)
        self.assertContains(sale, '<strong class="abdeen-price-current">12.5 JOD</strong>', html=True)
        self.assertContains(sale, '/cache/')
        self.assertNotContains(sale, 'src="' + self.image.original.url + '"')
        # Display the live price even if the stock record changed after indexing.
        self.accessory.stockrecords.update(price=Decimal('250'))
        regular = self.client.get(reverse('product-suggestions'), {'q': '84AX'})
        self.assertContains(regular, '250 JOD')
        self.assertNotContains(regular, '<s ')

    def test_live_search_bounds_and_current_visibility(self):
        url = reverse('product-suggestions')
        for q in ['', ' a ', '  ', '??', 'a' * 256]:
            self.assertNotContains(self.client.get(url, {'q': q}), 'role="option"')
        self.assertContains(self.client.get(url, {'q': 'st'}), 'role="option"', count=6)
        # Stale index entries must disappear as soon as publication or images change.
        Product.objects.filter(pk=self.products[0].pk).update(is_public=False)
        self.products[1].images.update(original='images/watch-placeholder.svg')
        self.assertNotContains(self.client.get(url, {'q': 'eedl'}), 'role="option"')
        self.assertNotContains(self.client.get(url, {'q': 'Hidd'}), 'role="option"')
        self.assertEqual(self.client.post(url, {'q': 'studio'}).status_code, 405)

    def test_sorting_and_field_facets_use_the_real_index(self):
        response = self.client.get(reverse('catalogue:index'), {'sort_by': 'price-desc'})
        ids = self.result_ids(response)
        self.assertEqual(ids[:2], [self.parent.pk, self.products[-1].pk])
        response = self.client.get(reverse('catalogue:index'), {'sort_by': 'title-asc'})
        titles = [p.object.title for p in response.context['products']]
        self.assertEqual(titles, sorted(titles, key=str.casefold))
        response = self.client.get(reverse('catalogue:index'), {'selected_facets': 'product_class:Accessory'})
        self.assertEqual(self.result_ids(response), [self.accessory.pk])
        response = self.client.get(reverse('catalogue:index'), {'selected_facets': ['product_class:Accessory', 'product_class:Watch']})
        self.assertEqual(response.context['paginator'].count, 27)

    def test_result_cards_keep_oscar_prices_availability_images_and_links(self):
        response = self.client.get(reverse('catalogue:index'), {'q': 'Needle'})
        self.assertContains(response, self.products[0].get_absolute_url())
        self.assertContains(response, product_preview(self.image, 'card')['src'])
        self.assertNotContains(response, 'src="' + self.image.original.url + '"')
        self.assertContains(response, str(currency(Decimal('30'), 'JOD')))
        self.assertNotContains(response, '>Sold out<')
        response = self.client.get(reverse('catalogue:index'), {'q': '"Studio watch 24"'})
        self.assertEqual(self.result_ids(response), [self.products[-1].pk])
        self.assertContains(response, '>Sold out<')
        response = self.client.get(reverse('catalogue:index'), {'q': '"Variant family"'})
        self.assertEqual(self.result_ids(response), [self.parent.pk])
        self.assertContains(response, 'Choose options')
        self.assertContains(response, str(currency(Decimal('210'), 'JOD')))

    def test_rebuild_reflects_catalogue_and_related_stock_changes(self):
        product = self.products[0]
        product.categories.set([self.other_category])
        StockRecord.objects.filter(product=product).update(price=Decimal('500'))
        self.hidden.is_public = True
        self.hidden.save()
        call_command('rebuild_index', interactive=False, verbosity=0, stdout=StringIO())
        self.assertEqual(base_sqs().count(), 28)
        response = self.client.get(self.other_category.get_absolute_url())
        self.assertEqual(set(self.result_ids(response)), {product.pk, self.accessory.pk})
        response = self.client.get(reverse('catalogue:index'), {'q': 'Needle', 'sort_by': 'price-desc'})
        self.assertEqual(self.result_ids(response)[0], product.pk)
        self.assertContains(response, str(currency(Decimal('500'), 'JOD')))
