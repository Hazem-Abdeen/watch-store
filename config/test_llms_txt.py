import re
from urllib.parse import urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .seo import PUBLIC_ORIGIN


class LlmsTxtTests(TestCase):
    def test_public_response_is_session_independent_and_query_free(self):
        path = reverse('llms-txt')
        self.assertEqual(path, '/llms.txt')
        with self.assertNumQueries(0):
            anonymous = self.client.get(path, secure=True)
        self.client.force_login(get_user_model().objects.create_user('reader'))
        with self.assertNumQueries(0):
            signed_in = self.client.get(path, secure=True)
        self.assertEqual(signed_in.content, anonymous.content)
        for response in (anonymous, signed_in):
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response['Content-Type'], 'text/plain; charset=utf-8')
            self.assertEqual(set(response['Cache-Control'].split(', ')), {'public', 'max-age=3600'})
            self.assertNotIn('cookie', response.get('Vary', '').lower())
            self.assertFalse(response.cookies)

    def test_guide_links_reach_public_pages_and_sections(self):
        guide = self.client.get('/llms.txt', secure=True).content.decode('utf-8')
        self.assertTrue(guide.startswith('# Abdeen Watches\n\n> '))
        urls = re.findall(r'^- \[[^]]+]\(([^)]+)\)$', guide, re.MULTILINE)
        home = PUBLIC_ORIGIN + reverse('home')
        expected = [PUBLIC_ORIGIN + reverse('catalogue:index'),
                    *(home + '#' + section for section in
                      ('brands', 'best-sellers', 'new-arrivals', 'why-choose', 'offers')),
                    PUBLIC_ORIGIN + reverse('storefront-sitemap')]
        self.assertCountEqual(urls, expected)
        pages = {}
        for url in urls:
            with self.subTest(url=url):
                parts = urlsplit(url)
                self.assertEqual((parts.scheme, parts.netloc), ('https', 'abdeenwatches.com'))
                if parts.path not in pages:
                    pages[parts.path] = self.client.get(parts.path, secure=True)
                response = pages[parts.path]
                self.assertEqual(response.status_code, 200)
                if parts.fragment:
                    self.assertContains(response, f'id="{parts.fragment}"')
