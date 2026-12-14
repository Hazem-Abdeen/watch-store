import json
from datetime import timedelta
from html.parser import HTMLParser
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.flatpages.models import FlatPage
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from oscar.apps.search.views.base import BaseSearchView
from oscar.core.loading import get_model

from catalogue_import.catalogue import SOURCE
from catalogue_import.legacy import product_indexes, resolve_products
from catalogue_import.models import CatalogueSource, ExcelCatalogueEntry
from config.seo import PUBLIC_HOST, PUBLIC_ORIGIN, populated_category_urls
from config.shipping.methods import Delivery

Category = get_model('catalogue', 'Category')
Product = get_model('catalogue', 'Product')
Image = get_model('catalogue', 'ProductImage')
Stock = get_model('partner', 'StockRecord')
Partner = get_model('partner', 'Partner')


class Head(HTMLParser):
    def __init__(self, response):
        super().__init__()
        self.canonicals, self.meta = [], {}
        self.title, self.schema, self.field = '', '', ''
        self.feed(response.content.decode())

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'link' and attrs.get('rel') == 'canonical':
            self.canonicals.append(attrs['href'])
        if tag == 'meta' and 'name' in attrs:
            self.meta[attrs['name']] = attrs.get('content', '')
        if tag == 'title':
            self.field = 'title'
        if tag == 'script' and attrs.get('type') == 'application/ld+json':
            self.field = 'schema'

    def handle_data(self, data):
        if self.field:
            setattr(self, self.field, getattr(self, self.field) + data)

    def handle_endtag(self, tag):
        if tag in ('title', 'script'):
            self.field = ''


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.dummy.DummyCache'}})
class SEOMigrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.watch_class = get_model('catalogue', 'ProductClass').objects.create(name='Watch')
        cls.partner = Partner.objects.create(name='Store')
        cls.men = Category.add_root(name='Men')
        cls.women = Category.add_root(name='Women')
        brands = Category.add_root(name='Brands')
        cls.casio = brands.add_child(name='Casio')
        cls.shock = cls.casio.add_child(name='G-Shock')
        cls.lotus = brands.add_child(name='Lotus')
        cls.old = product_indexes()[0]['1020']
        cls.watch = cls.make_watch('Ducati & Corse', cls.old['replacement_sku'])
        stock = Stock.objects.create(product=cls.watch, partner=cls.partner, partner_sku=cls.watch.upc,
                                     price='125.50', price_currency='JOD', num_in_stock=0)
        ExcelCatalogueEntry.objects.create(sku=cls.watch.upc, product=cls.watch, stockrecord=stock)

    @classmethod
    def make_watch(cls, title, sku):
        watch = Product.objects.create(title=title, upc=sku, product_class=cls.watch_class)
        Image.objects.create(product=watch, original='products/watch.jpg')
        watch.categories.add(cls.men)
        return watch

    def assert_one_hop(self, old, target):
        redirect = self.client.get(old)
        self.assertEqual((redirect.status_code, redirect.get('Location')), (301, target), old)
        self.assertEqual(self.client.get(target).status_code, 200, target)

    def test_product_slug_source_query_and_replacement_sku_use_live_oscar_url(self):
        self.watch.slug = 'renamed-watch'
        self.watch.save()
        target = self.watch.get_absolute_url()
        slug, source_id = self.old['slug'], self.old['id']
        for old in (f'/product/{slug}', f'/product/{slug}/?utm_source=google', f'/?p={source_id}',
                    f'/index.php?post_type=product&p={source_id}', f'/?product={slug}'):
            with self.subTest(old=old):
                self.assert_one_hop(old, target)
        response = self.client.head(f'/product/{slug}/')
        self.assertEqual((response.status_code, response['Location']), (301, target))
        self.assertEqual(self.client.post(f'/product/{slug}/').status_code, 405)
        self.assertEqual(self.client.get(f'/catalogue/outdated-slug_{self.watch.pk}/')['Location'], target)

    def test_source_id_and_historical_slug_with_verified_ownership(self):
        old = product_indexes()[0]['333']
        product = self.make_watch('Imported Lotus', 'internal-upc')
        stock = Stock.objects.create(product=product, partner=self.partner, partner_sku=old['sku'])
        CatalogueSource.objects.create(source=SOURCE, source_id=old['id'], product=product, stockrecord=stock)
        self.assertEqual(resolve_products([old])[old['id']].reason, 'WooCommerce source ID')
        self.assert_one_hop('/product/' + old['aliases'][0] + '/', product.get_absolute_url())
        stock.partner_sku = 'conflicting-identity'
        stock.save()
        self.assertEqual(self.client.get(f"/?p={old['id']}").status_code, 404)

    def test_unique_original_sku_conflicts_and_historical_slug_reuse(self):
        by_id, by_slug, _ = product_indexes()
        old = by_id['347']
        matched = self.make_watch('Exact Original', old['sku'])
        retired_sku = dict(old, replacement_sku='absent-replacement-sku')
        self.assertEqual(resolve_products([retired_sku])[old['id']].reason, 'unique original SKU')
        self.assertEqual(by_slug[old['slug']]['id'], old['id'])
        self.assertIn(old['slug'], by_id['349']['aliases'])
        self.assert_one_hop('/product/' + old['slug'] + '/', matched.get_absolute_url())
        Stock.objects.create(product=self.watch, partner=Partner.objects.create(name='Second'), partner_sku=old['sku'])
        self.assertEqual(self.client.get('/product/' + old['slug'] + '/').status_code, 404)
        self.assertEqual(self.client.get('/product/lotus-chronograph-silver-with-black-dial-st-steel-for-men/').status_code, 404)

    def test_hidden_private_and_removed_products_do_not_redirect(self):
        path = '/product/' + self.old['slug'] + '/'
        self.watch.is_public = False
        self.watch.save()
        self.assertEqual(self.client.get(path).status_code, 404)
        self.watch.is_public = True
        self.watch.save()
        self.watch.images.update(original='watches/watch-placeholder.svg')
        self.assertEqual(self.client.get(path).status_code, 404)
        for url in ('/product/unknown/', '/?p=999999', '/?p=27', '/product/foo/bar/', '/gone/'):
            self.assertEqual(self.client.get(url).status_code, 404, url)

    def test_archive_roots_brand_taxonomy_and_real_gender_categories(self):
        Category.add_root(name='Casio')  # Same leaf outside the brand tree.
        self.lotus.add_child(name='G-Shock')
        for root in ('/shop', '/product/', '/product-category/', '/product-tag/', '/?post_type=product',
                     '/product-tag/watches/', '/product-category/all-watches/', '/?page_id=13'):
            self.assert_one_hop(root, reverse('catalogue:index'))
        for old, category in [
            ('/product-category/for-men/', self.men), ('/product-category/for-women/', self.women),
            ('/product-category/casio/', self.casio), ('/product-category/casio/g-shock/', self.shock),
            ('/product-category/g-shock/', self.shock), ('/product-tag/lotus-watches/', self.lotus),
            ('/?product_cat=for-women', self.women), ('/?product_tag=g-shock', self.shock),
        ]:
            self.assert_one_hop(old, category.get_absolute_url())
        for path in ('/product-category/lotus/g-shock/', '/product-category/sergio-tacchini/',
                     '/product-tag/jeans-2/', '/product-category/lotus/page/no/'):
            self.assertEqual(self.client.get(path).status_code, 404, path)
        self.casio.is_public = False
        self.casio.save()
        self.assertEqual(self.client.get('/product-category/casio/g-shock/').status_code, 404)
        self.assertEqual(self.client.get(self.shock.get_absolute_url()).status_code, 404)

    def test_only_equivalent_existing_pages_and_safe_redirect_targets(self):
        for page, target in [('/cart/', reverse('basket:summary')), ('/my-account/', reverse('customer:login')),
                             ('/abdeen-watches-home/', '/'), ('/index.php', '/'),
                             ('/elements/pages/our-stores/', '/#offers')]:
            self.assert_one_hop(page, target)
        self.assertContains(self.client.get('/'), 'id="offers"')
        self.assertEqual(self.client.get('/?page_id=363').status_code, 404)
        flat = FlatPage.objects.create(url='/privacy-policy/', title='Privacy policy', content='Our privacy statement')
        flat.sites.add(settings.SITE_ID)
        self.assert_one_hop('/?page_id=363', flat.url)
        self.assertIn('no-store', self.client.get('/my-account/')['Cache-Control'])
        self.client.force_login(get_user_model().objects.create_user('customer'))
        self.assert_one_hop('/my-account/', reverse('customer:profile-view'))
        for url in ('/shop/?next=https://example.org', '/?product_cat=casio&redirect_to=//example.org',
                    '/?post_type=post&p=1020', '/?p=1020&p=333', '/?product_cat=casio&p=1020',
                    '/shop/?filter_color=red', '/?paged=2', '/page/2/', '/track-order/', '/blog/'):
            self.assertEqual(self.client.get(url).status_code, 404, url)
        response = self.client.get('/shop/?utm_source=https://example.org')
        self.assertEqual(response['Location'], reverse('catalogue:index'))

    def test_wordpress_public_query_forms_and_obsolete_selectors(self):
        for path in ('/wp-sitemap.xml', '/sitemap_index.xml'):
            self.assert_one_hop(path, '/sitemap.xml')
        self.assert_one_hop('/?post_type=page&pagename=shop', reverse('catalogue:index'))
        self.assert_one_hop('/?post_type=page&p=13', reverse('catalogue:index'))
        self.assert_one_hop('/?post_type=product&name=' + self.old['slug'], self.watch.get_absolute_url())
        self.assert_one_hop('/?s=Ducati+Corse&post_type=product', reverse('search:search') + '?q=Ducati+Corse')
        self.assert_one_hop('/shop/?orderby=price', reverse('catalogue:index') + '?sort_by=price-asc')
        self.assert_one_hop('/?page=1', '/')
        carousel = self.client.get('/?carousel=best-sellers&page=2')
        self.assertIn('next_page', carousel.json())
        for path in ('/?attachment_id=1020', '/?cat=5', '/?author=1', '/?s=blog', '/?pagename=missing',
                     '/?page=2', '/shop/?orderby=popularity', '/?post_type=page&product=' + self.old['slug']):
            self.assertEqual(self.client.get(path).status_code, 404, path)

    @override_settings(SECURE_SSL_REDIRECT=True, ALLOWED_HOSTS=[PUBLIC_HOST, 'www.' + PUBLIC_HOST])
    def test_http_and_www_redirect_directly_to_the_canonical_https_destination(self):
        for scheme, host in [(False, PUBLIC_HOST), (False, 'www.' + PUBLIC_HOST), (True, 'www.' + PUBLIC_HOST)]:
            for old, target in [('/product/' + self.old['slug'], self.watch.get_absolute_url()),
                                ('/index.php?p=1020', self.watch.get_absolute_url()),
                                ('/?product_cat=for-men', self.men.get_absolute_url()), ('/shop/', reverse('catalogue:index'))]:
                response = self.client.head(old, secure=scheme, HTTP_HOST=host)
                self.assertEqual((response.status_code, response['Location']), (301, PUBLIC_ORIGIN + target))
                final = self.client.get(target, secure=True, HTTP_HOST=PUBLIC_HOST)
                self.assertEqual(final.status_code, 200, target)
            native = self.client.get('/basket/', HTTP_HOST=host)
            self.assertEqual(native['Location'], 'https://' + host + '/basket/')

    def test_home_brand_and_gender_metadata_are_distinct(self):
        home = self.assert_one_canonical('/')
        self.assertEqual(home.title.strip(), 'Watches in Jordan with Free Delivery | Abdeen Watches')
        self.assertIn('free delivery across Jordan in 1–2 business days', home.meta['description'])
        self.watch.categories.add(self.women, self.shock, self.lotus)
        descriptions = set()
        for category, query, collection in [
            (self.men, '', "Men's watches"), (self.women, '', "Women's watches"),
            (self.casio, '', 'Casio watches'), (self.lotus, '', 'Lotus watches'),
            (self.casio, '?gender=women', "Women's Casio watches"),
        ]:
            with self.subTest(collection=collection):
                head = self.assert_one_canonical(category.get_absolute_url() + query)
                self.assertEqual(head.title.strip(), f'{collection} in Jordan | Abdeen Watches')
                self.assertIn('Free delivery across Jordan in 1–2 business days', head.meta['description'])
                self.assertNotIn(head.meta['description'], descriptions)
                descriptions.add(head.meta['description'])
        other = self.assert_one_canonical(self.shock.get_absolute_url())
        self.assertEqual(other.title.strip(), 'G-Shock | Abdeen Watches')

    def test_category_dashboard_overrides_take_precedence_independently(self):
        self.watch.categories.add(self.casio)
        self.casio.meta_title = 'Selected Casio timepieces'
        self.casio.save()
        url = self.casio.get_absolute_url()
        head = self.assert_one_canonical(url)
        self.assertEqual(head.title.strip(), 'Selected Casio timepieces | Abdeen Watches')
        self.assertIn('Casio watches', head.meta['description'])
        self.casio.meta_title = ''
        self.casio.meta_description = '<p>Selected by our Aqaba shop.</p>'
        self.casio.save()
        head = self.assert_one_canonical(url)
        self.assertEqual(head.title.strip(), 'Casio watches in Jordan | Abdeen Watches')
        self.assertEqual(head.meta['description'], 'Selected by our Aqaba shop.')

    def test_pagination_checks_current_results_within_each_collection(self):
        self.make_watch('Watch two', 'two')
        self.make_watch('Watch three', 'three')
        call_command('rebuild_index', interactive=False, verbosity=0, stdout=StringIO())
        with patch.object(BaseSearchView, 'paginate_by', 2):
            shop = reverse('catalogue:index')
            men = self.men.get_absolute_url()
            for old in ('/shop/page/2/', '/product/page/2/', '/shop/?paged=2', '/?post_type=product&product-page=2'):
                self.assert_one_hop(old, shop + '?page=2')
            self.assert_one_hop('/product-category/for-men/page/2/', men + '?page=2')
            self.assert_one_hop('/shop/page/1/', shop)
            for url in ('/shop/page/0/', '/shop/page/3/', '/shop/?paged=-1', '/shop/page/2/?paged=1',
                        '/shop/?page=99999999999', '/shop/?page=2&page=2', '/product-category/for-women/page/2/',
                        shop + '?page=3', men + '?page=0', men + '?page=2&page=1'):
                self.assertEqual(self.client.get(url).status_code, 404, url)
            page = self.client.get(men + '?utm_source=test&page=2')
            self.assertEqual(Head(page).canonicals, [PUBLIC_ORIGIN + men + '?page=2'])
            self.assertIn('Page 2', Head(page).title)
            self.assertIn('Page 2', Head(page).meta['description'])
            self.assertContains(page, 'rel="prev" href="?utm_source=test"')
            self.assertContains(self.client.get(men + '?page=2'), f'rel="prev" href="{men}"')
            self.assertEqual(Head(self.client.get(shop + '?page=1')).canonicals, [PUBLIC_ORIGIN + shop])
            self.assertIn('noindex', Head(self.client.get(shop + '?sort_by=price-asc')).meta['robots'])

    def test_empty_brand_and_descendants_follow_live_visibility(self):
        brand = self.casio.get_parent().add_child(name='Tissot')
        collection = brand.add_child(name='Classic')

        def check(populated):
            sitemap = self.client.get('/sitemap.xml')
            for category in (brand, collection):
                path = category.get_absolute_url()
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                head = Head(response)
                self.assertEqual(head.canonicals, [PUBLIC_ORIGIN + path])
                self.assertEqual(PUBLIC_ORIGIN + path in sitemap.content.decode(), populated)
                if populated:
                    self.assertNotIn('noindex', head.meta.get('robots', ''))
                    self.assertNotContains(response, 'This collection is currently empty.')
                else:
                    self.assertEqual(head.meta['robots'], 'noindex,follow')
                    self.assertContains(response, 'This collection is currently empty.')
                    self.assertContains(response, 'Browse all watches')

        check(False)
        self.watch.categories.add(collection)
        check(True)
        self.watch.images.update(original='products/watch-placeholder.jpg')
        check(False)
        self.watch.images.update(original='products/watch.jpg')
        check(True)
        Product.objects.filter(pk=self.watch.pk).update(is_public=False)
        check(False)
        Product.objects.filter(pk=self.watch.pk).update(is_public=True)
        check(True)
        self.watch.categories.remove(collection)
        check(False)

    def test_filtered_zero_results_do_not_make_a_brand_empty(self):
        self.watch.categories.add(self.shock)
        call_command('rebuild_index', interactive=False, verbosity=0, stdout=StringIO())
        path = self.casio.get_absolute_url()
        filtered = self.client.get(path + '?gender=women')
        self.assertContains(filtered, 'No products found.')
        self.assertNotIn('noindex', Head(filtered).meta.get('robots', ''))
        self.assert_one_canonical(path)
        self.assertContains(self.client.get('/sitemap.xml'), PUBLIC_ORIGIN + path)

    def test_category_sitemap_queries_are_batched_and_ignore_private_branches(self):
        hidden = self.lotus.add_child(name='Private', is_public=False)
        self.watch.categories.add(self.shock, hidden)
        with self.assertNumQueries(2):
            urls = list(populated_category_urls())
        self.assertCountEqual(urls, [c.get_absolute_url() for c in (
            self.men, self.casio.get_parent(), self.casio, self.shock,
        )])

    def test_sitemap_robots_and_private_or_shadowed_destinations(self):
        hidden = self.make_watch('Photo pending', 'pending')
        hidden.images.all().delete()
        parent = Product.objects.create(title='Private parent', structure=Product.PARENT,
                                        product_class=self.watch_class, is_public=False)
        child = Product.objects.create(title='Child', structure=Product.CHILD, parent=parent)
        Image.objects.create(product=child, original='products/child.jpg')
        hidden_cat = Category.add_root(name='Private', is_public=False)
        subcategory = hidden_cat.add_child(name='Subcollection')
        ranges = get_model('offer', 'Range')
        public_range = ranges.objects.create(name='Our selection', is_public=True)
        ranges.objects.create(name='Internal selection', is_public=False)
        for path, private in [('/care/', False), ('/care.v2/~watches/', False), ('/staff-info/', True), ('/checkout/extra/', False),
                              ('/static/staff/', False), ('/media/staff/', False), ('/shop/', False),
                              ('/care/../admin/', False), ('//outside.example/', False)]:
            FlatPage.objects.create(url=path, title='Watch care', registration_required=private).sites.add(settings.SITE_ID)
        response = self.client.get('/sitemap.xml')
        self.assertEqual(response.status_code, 200)
        locs = [item.text for item in ElementTree.fromstring(response.content).findall('.//{*}loc')]
        expected = ['/', reverse('catalogue:index'), self.watch.get_absolute_url(), public_range.get_absolute_url(),
                    '/care/', '/care.v2/~watches/', self.men.get_absolute_url()]
        self.assertCountEqual(locs, [PUBLIC_ORIGIN + path for path in expected])
        for path in expected:
            self.assert_one_canonical(path)
        for item in (child, hidden, parent, hidden_cat, subcategory):
            self.assertEqual(self.client.get(item.get_absolute_url()).status_code, 404)
        robots = self.client.get('/robots.txt')
        self.assertTrue(robots['Content-Type'].startswith('text/plain'))
        for prefix in ('dashboard', 'admin', 'basket', 'checkout', 'accounts'):
            self.assertContains(robots, f'Disallow: /{prefix}/')
        self.assertContains(robots, f'Sitemap: {PUBLIC_ORIGIN}/sitemap.xml')
        self.assertNotContains(robots, 'Disallow: /product/')
        self.assertIn('noindex', Head(self.client.get(reverse('basket:summary'))).meta['robots'])
        reviews = reverse('catalogue:reviews-list', kwargs={'product_slug': self.watch.slug, 'product_pk': self.watch.pk})
        self.assertIn('noindex', Head(self.client.get(reviews)).meta['robots'])

    def assert_one_canonical(self, path):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, path)
        head = Head(response)
        self.assertEqual(head.canonicals, [PUBLIC_ORIGIN + path], path)
        self.assertTrue(head.title.strip() and head.meta.get('description', '').strip(), path)
        self.assertNotIn('noindex', head.meta.get('robots', ''), path)
        return head

    def test_canonical_and_structured_data_use_customer_visible_facts(self):
        self.watch.categories.add(self.lotus)
        head = self.assert_one_canonical(self.watch.get_absolute_url())
        self.assertIn(self.watch.title, head.title)
        self.assertIn(self.watch.title, head.meta['description'])
        schema = json.loads(head.schema)
        self.assertEqual((schema['@type'], schema['name'], schema['sku']), ('Product', self.watch.title, self.watch.upc))
        self.assertEqual(schema['image'], PUBLIC_ORIGIN + '/media/products/watch.jpg')
        self.assertEqual(schema['offers']['availability'], 'https://schema.org/OutOfStock')
        self.assertEqual(schema['offers']['priceCurrency'], 'JOD')
        self.assertEqual(float(schema['offers']['price']), 125.5)
        self.assertNotIn('aggregateRating', schema)
        self.assertEqual(Head(self.client.get(self.watch.get_absolute_url() + '?utm_medium=referral')).canonicals,
                         head.canonicals)
        self.assertNotEqual(self.assert_one_canonical('/').title, self.assert_one_canonical(reverse('catalogue:index')).title)

    def rendered_product(self, product=None):
        response = self.client.get((product or self.watch).get_absolute_url())
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertNotRegex(html, r'''(?i)(?:itemtype|typeof)\s*=\s*["'][^"']*\b(?:Product|Offer)\b''')
        schema = json.loads(Head(response).schema)
        self.assertEqual(schema['@type'], 'Product')
        return schema

    def test_offer_tracks_stock_allocations_and_staff_availability(self):
        stock = self.watch.stockrecords.all()
        for fields, expected in [
            ({'num_in_stock': 1}, 'InStock'),
            ({'num_allocated': 1}, 'OutOfStock'),
            ({'availability_only': True, 'num_in_stock': None, 'num_allocated': 0,
              'is_available': True}, 'LimitedAvailability'),
            ({'is_available': False}, 'OutOfStock'),
        ]:
            with self.subTest(fields=fields):
                stock.update(**fields)
                offer = self.rendered_product()['offers']
                self.assertEqual(offer['availability'], 'https://schema.org/' + expected)
                self.assertEqual((offer['price'], offer['priceCurrency']), ('125.50', 'JOD'))
                self.assertNotIn('priceSpecification', offer)

    def test_offer_includes_jordan_shipping_and_standard_return_policy(self):
        offer = self.rendered_product()['offers']
        shipping = offer['shippingDetails']
        self.assertEqual(shipping['@type'], 'OfferShippingDetails')
        self.assertEqual(shipping['shippingDestination'], {'@type': 'DefinedRegion', 'addressCountry': 'JO'})
        self.assertEqual(shipping['shippingRate'], {'@type': 'MonetaryAmount', 'value': '0.00', 'currency': 'JOD'})
        self.assertEqual(offer['hasMerchantReturnPolicy'], {
            '@type': 'MerchantReturnPolicy', 'applicableCountry': 'JO',
            'returnPolicyCategory': 'https://schema.org/MerchantReturnNotPermitted',
        })

    def test_delivery_time_on_existing_and_new_product_offers(self):
        new_watch = self.make_watch('New arrival', 'NEW-ARRIVAL')
        Stock.objects.create(product=new_watch, partner=self.partner, partner_sku=new_watch.upc,
                             price='75.00', price_currency='JOD', num_in_stock=1)
        for product in (self.watch, new_watch):
            with self.subTest(product=product.pk):
                shipping = self.rendered_product(product)['offers']['shippingDetails']
                self.assertEqual(shipping['deliveryTime'], {
                    '@type': 'ShippingDeliveryTime',
                    'description': 'Estimated delivery within 1–2 business days.',
                    'handlingTime': {'@type': 'QuantitativeValue', 'minValue': 0, 'maxValue': 0, 'unitCode': 'DAY'},
                    'transitTime': {'@type': 'QuantitativeValue', 'minValue': 1, 'maxValue': 2, 'unitCode': 'DAY'},
                })

    def test_shipping_markup_follows_checkout_rate(self):
        with patch.object(Delivery, 'charge_incl_tax', 5):
            rate = self.rendered_product()['offers']['shippingDetails']['shippingRate']
        self.assertEqual(rate['value'], '5')

    def test_gtin_uses_only_the_products_valid_barcode_and_preserves_leading_zeros(self):
        self.watch.stockrecords.update(partner_sku='036000291452')
        valid = {'96385074': 'gtin8', '036000291452': 'gtin12',
                 '4006381333931': 'gtin13', '10012345000017': 'gtin14'}
        invalid = (None, 'wc-abdeen-1020', '12345', '0000000000000', '4006381333932',
                   '４００６３８１３３３９３１', '0201234567899', '9901234567899', '10412345678900')
        for barcode, field in [*valid.items(), *dict.fromkeys(invalid).items()]:
            with self.subTest(barcode=barcode):
                Product.objects.filter(pk=self.watch.pk).update(upc=barcode)
                schema = self.rendered_product()
                gtins = {key: value for key, value in schema.items() if key.startswith('gtin')}
                self.assertEqual(gtins, {field: barcode} if field else {})
                self.assertEqual(schema['sku'], '036000291452')

    def test_product_without_stockrecord_has_no_offer_or_supplier_sku(self):
        watch = self.make_watch('Watch without supplier', 'NO-SUPPLIER')
        schema = self.rendered_product(watch)
        self.assertNotIn('offers', schema)
        self.assertNotIn('sku', schema)

    def test_foreign_price_does_not_become_a_jod_offer(self):
        self.watch.stockrecords.update(price_currency='USD')
        self.assertNotIn('offers', self.rendered_product())

    def test_schema_uses_visible_prose_or_displayed_specifications(self):
        self.watch.description = '<p>Brushed steel &amp; blue dial.</p>'
        self.watch.save()
        self.assertEqual(self.rendered_product()['description'], 'Brushed steel & blue dial.')
        self.watch.description = ''
        self.watch.save()
        attribute = get_model('catalogue', 'ProductAttribute').objects.create(
            product_class=self.watch_class, code='movement', name='Movement', type='text')
        get_model('catalogue', 'ProductAttributeValue').objects.create(
            product=self.watch, attribute=attribute, value_text='Quartz')
        schema = self.rendered_product()
        self.assertIn('Movement: Quartz', schema['description'])
        self.assertIn(self.watch.title, schema['description'])

    def test_undated_markdown_with_and_without_a_dated_basket_promotion(self):
        self.watch.stockrecords.update(price='100', regular_price='125.50')
        offer = self.rendered_product()['offers']
        self.assertEqual(offer['price'], '100.00')
        self.assertEqual(offer['priceSpecification'], {
            '@type': 'UnitPriceSpecification', 'priceType': 'https://schema.org/StrikethroughPrice',
            'price': '125.50', 'priceCurrency': 'JOD',
        })
        self.assertTrue({'validFrom', 'validThrough', 'priceValidUntil'}.isdisjoint(offer))
        products = get_model('offer', 'Range').objects.create(name='Selected watches')
        products.add_product(self.watch)
        now = timezone.now()
        get_model('offer', 'ConditionalOffer').objects.create(
            name='Ten percent in basket', start_datetime=now - timedelta(days=1),
            end_datetime=now + timedelta(days=1),
            condition=get_model('offer', 'Condition').objects.create(range=products, type='Count', value=1),
            benefit=get_model('offer', 'Benefit').objects.create(range=products, type='Percentage', value=10),
        )
        self.assertEqual(self.rendered_product()['offers'], offer)

    def test_read_only_audit_lists_reasons_and_verified_destinations(self):
        with TemporaryDirectory() as directory:
            unmatched = Path(directory) / 'unmatched.csv'
            all_urls = Path(directory) / 'all.csv'
            call_command('audit_legacy_urls', output=all_urls, unmatched=unmatched, stdout=StringIO())
            self.assertIn(self.watch.get_absolute_url(), all_urls.read_text())
            self.assertNotIn(self.old['slug'], unmatched.read_text())
            self.assertIn('/product-category/sergio-tacchini/', unmatched.read_text())
            self.assertIn('no confirmed replacement', unmatched.read_text())
