from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.flatpages.models import FlatPage
from django.test import Client, TestCase
from django.urls import URLResolver, get_resolver, reverse
from django.utils.cache import has_vary_header
from oscar.core.loading import get_model
from oscar.test.factories import OrderFactory, OrderLineFactory

from config.image_test_fixtures import ImageFixtureMedia, add_real_image


def named_urls(namespace, patterns, excluded):
    for entry in patterns:
        if isinstance(entry, URLResolver):
            yield from named_urls(namespace, entry.url_patterns, excluded)
        elif entry.name and entry.name not in excluded:
            # Authentication runs before object lookup. All current object IDs,
            # slugs and order numbers accept "1" in the URL pattern.
            kwargs = dict.fromkeys(entry.pattern.regex.groupindex, '1')
            if 'app_label' in kwargs:
                kwargs['app_label'] = 'catalogue'
            yield reverse(f'{namespace}:{entry.name}', kwargs=kwargs)


def grant(user, *permissions):
    for permission in permissions:
        app_label, codename = permission.split('.')
        user.user_permissions.add(Permission.objects.get(content_type__app_label=app_label, codename=codename))


class DashboardAccessTests(ImageFixtureMedia, TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.customer = user_model.objects.create_user('customer')
        cls.staff = user_model.objects.create_user('editor', is_staff=True)
        cls.superuser = user_model.objects.create_superuser('admin')
        cls.partner_user = user_model.objects.create_user('supplier')
        grant(cls.partner_user, 'partner.dashboard_access')
        cls.category = get_model('catalogue', 'Category').add_root(name='Casio')
        product_class = get_model('catalogue', 'ProductClass').objects.create(name='Watches')
        cls.product = get_model('catalogue', 'Product').objects.create(title='Test watch', product_class=product_class)
        cls.product.categories.add(cls.category)
        add_real_image(cls.product)
        cls.page = FlatPage.objects.create(url='/store-information/', title='Store information', content='Our store')
        cls.page.sites.add(settings.SITE_ID)

    def test_storefront_for_each_role(self):
        for user in (self.staff, self.superuser, self.partner_user, self.customer, None):
            client = Client()
            if user:
                client.force_login(user)
            for url in (self.category.get_absolute_url(), self.product.get_absolute_url(), self.page.url):
                with self.subTest(user=user, url=url):
                    response = client.get(url)
                    self.assertNotContains(response, reverse('dashboard:index'))
                    self.assertNotContains(response, reverse('admin:index'))
                    for label in ('Edit this category', 'Edit this product', 'Edit this page'):
                        self.assertNotContains(response, label)
                    self.assertTrue(has_vary_header(response, 'Cookie'))
                    if url == self.page.url:
                        self.assertContains(response, self.page.content)
                        account = 'customer:summary' if user else 'customer:login'
                        self.assertContains(response, reverse(account))

    def test_all_restricted_dashboard_routes_require_access_for_get_and_post(self):
        resolver = get_resolver().namespace_dict['dashboard'][1]
        urls = list(named_urls('dashboard', resolver.url_patterns, {'login', 'logout'}))
        self.assertIn(reverse('dashboard:index'), urls)
        self.assertIn(reverse('dashboard:hero-slide-create'), urls)
        for user in (None, self.customer):
            if user:
                self.client.force_login(user)
            for url in urls:
                for method in ('get', 'post'):
                    with self.subTest(user=user, url=url, method=method):
                        response = getattr(self.client, method)(url)
                        if user:
                            self.assertEqual(response.status_code, 403)
                        else:
                            self.assertRedirects(response, f"{reverse('dashboard:login')}?next={url}",
                                                 fetch_redirect_response=False)

    def test_admin_routes_require_active_staff(self):
        resolver = get_resolver().namespace_dict['admin'][1]
        # Treebeard's javascript-catalog serves only static translations.
        urls = list(named_urls('admin', resolver.url_patterns, {'login', 'logout', 'javascript-catalog'}))
        # Treebeard registers the category move action without a route name.
        urls.append(reverse('admin:catalogue_category_changelist') + 'move/')
        for user in (None, self.customer):
            if user:
                self.client.force_login(user)
            for url in urls:
                for method in ('get', 'post'):
                    with self.subTest(user=user, url=url, method=method):
                        response = getattr(self.client, method)(url)
                        self.assertRedirects(response, f"{reverse('admin:login')}?next={url}",
                                             fetch_redirect_response=False)

    def test_admin_category_deletion_requires_model_permission(self):
        url = reverse('admin:catalogue_category_delete', args=[self.category.pk])
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(reverse('admin:index')).status_code, 200)
        self.assertEqual(self.client.post(url, {'post': 'yes'}).status_code, 403)
        self.category.refresh_from_db()
        self.client.force_login(self.superuser)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_category_editor_permissions_and_csrf(self):
        url = reverse('dashboard:catalogue-category-list')
        update = reverse('dashboard:catalogue-category-update', args=[self.category.pk])
        data = {'action': 'make_non_public', 'selected_category': self.category.pk}
        grant(self.customer, 'catalogue.view_category', 'catalogue.change_category')
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(update).status_code, 403)
        self.assertEqual(self.client.post(url, data).status_code, 403)

        grant(self.staff, 'catalogue.view_category')
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(update).status_code, 403)
        self.assertEqual(self.client.post(url, data).status_code, 403)
        self.category.refresh_from_db()
        self.assertTrue(self.category.is_public)

        grant(self.staff, 'catalogue.change_category')
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.staff)
        self.assertEqual(csrf_client.get(update).status_code, 200)
        self.assertEqual(csrf_client.post(url, data).status_code, 403)
        response = csrf_client.post(url, data, HTTP_X_CSRFTOKEN=csrf_client.cookies['csrftoken'].value)
        self.assertEqual(response.status_code, 302)
        self.category.refresh_from_db()
        self.assertFalse(self.category.is_public)

    def test_partner_access_and_superuser_product_edit(self):
        self.client.force_login(self.partner_user)
        self.assertEqual(self.client.get(reverse('dashboard:index')).status_code, 200)
        self.assertEqual(self.client.get(reverse('dashboard:catalogue-product-list')).status_code, 200)
        self.assertEqual(self.client.get(reverse('dashboard:hero-slide-list')).status_code, 403)
        self.client.force_login(self.superuser)
        self.assertEqual(self.client.get(reverse('dashboard:catalogue-product', args=[self.product.pk])).status_code, 200)

    def test_partner_can_manage_own_order_only(self):
        supplier = get_model('partner', 'Partner').objects.create(name='Supplier')
        supplier.users.add(self.partner_user)
        order = OrderFactory()
        OrderLineFactory(order=order, partner=supplier)
        other_order = OrderFactory()
        self.client.force_login(self.partner_user)
        note = {'order_action': 'save_note', 'message': 'Ready for dispatch'}
        own_url = reverse('dashboard:order-detail', args=[order.number])
        self.assertEqual(self.client.post(own_url, note).status_code, 302)
        self.assertTrue(order.notes.filter(message=note['message']).exists())
        other_url = reverse('dashboard:order-detail', args=[other_order.number])
        self.assertEqual(self.client.post(other_url, note).status_code, 404)
        self.assertFalse(other_order.notes.exists())

    def test_view_only_permissions_for_other_dashboard_forms(self):
        routes = (
            ('catalogue-category-detail-list', [1], 'catalogue.view_category'),
            ('users-index', [], 'auth.view_user'),
            ('reviews-list', [], 'reviews.view_productreview'),
            ('offer-detail', [1], 'offer.view_conditionaloffer'),
            ('partner-manage', [1], 'partner.view_partner'),
            ('shipping-method-detail', [1], 'shipping.view_weightbased'),
            ('order-list', [], 'order.view_order'),
            ('order-detail', [1], 'order.view_order'),
            ('order-shipping-address', [1], 'order.view_order'),
        )
        self.client.force_login(self.staff)
        for name, args, permission in routes:
            with self.subTest(name=name):
                grant(self.staff, permission)
                self.assertEqual(self.client.post(reverse(f'dashboard:{name}', args=args)).status_code, 403)
        response = self.client.post(reverse('dashboard:order-list'), {'action': 'download_selected_orders'})
        # Oscar redirects to the list when no rows have been selected.
        self.assertEqual(response.status_code, 302)
