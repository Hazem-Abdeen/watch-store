from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from oscar.core.loading import get_model


@override_settings(ABDEEN_WEBMCP_SEARCH_ENABLED=True)
class WebMCPSearchTests(TestCase):
    def test_one_declarative_tool_on_public_search_pages(self):
        for name in ('home', 'catalogue:index'):
            with self.subTest(name=name):
                response = self.client.get(reverse(name))
                self.assertContains(response, 'toolname=', count=1)
                self.assertContains(response, 'toolname="search_products"')
                self.assertContains(response, 'toolautosubmit', count=1)
                self.assertContains(response, 'toolparamdescription=', count=1)

    def test_private_routes_never_advertise_tools(self):
        staff = get_user_model().objects.create_superuser('admin', 'admin@example.test', 'password')
        response = self.client.get(reverse('customer:login'))
        self.assertNotContains(response, 'toolname=')
        self.client.force_login(staff)
        for name in ('basket:summary', 'customer:summary', 'checkout:index', 'dashboard:index'):
            with self.subTest(name=name):
                response = self.client.get(reverse(name), follow=True)
                self.assertNotContains(response, 'toolname=')

    def test_staff_category_preview_excludes_the_tool(self):
        category = get_model('catalogue', 'Category').add_root(name='Preview collection', is_public=False)
        self.client.force_login(get_user_model().objects.create_user('editor', is_staff=True))
        self.assertNotContains(self.client.get(category.get_absolute_url()), 'toolname=')
        category.is_public = True
        category.save()
        self.assertContains(self.client.get(category.get_absolute_url()), 'toolname="search_products"', count=1)

    @override_settings(ABDEEN_WEBMCP_SEARCH_ENABLED=False)
    def test_switch_removes_annotations_and_preserves_native_search(self):
        response = self.client.get(reverse('home'))
        for attribute in ('toolname=', 'tooldescription=', 'toolautosubmit', 'toolparamdescription='):
            self.assertNotContains(response, attribute)
        self.assertContains(response, 'role="search" method="get" action="' + reverse('catalogue:index') + '"')
        self.assertContains(response, 'type="search" name="q"')
