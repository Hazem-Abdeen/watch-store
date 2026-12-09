from urllib.parse import urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .seo import PUBLIC_HOST, PUBLIC_ORIGIN


class ArdTests(TestCase):
    def test_manifest_is_public_and_session_independent(self):
        path = reverse('ard-manifest')
        self.assertEqual(path, '/.well-known/ard.json')
        with self.assertNumQueries(0):
            anonymous = self.client.get(path, secure=True)
        self.client.force_login(get_user_model().objects.create_user('reader'))
        with self.assertNumQueries(0):
            authenticated = self.client.get(path, secure=True)
            head = self.client.head(path, secure=True)
        for response in (anonymous, authenticated, head):
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response['Content-Type'], 'application/json')
            self.assertEqual(set(response['Cache-Control'].split(', ')), {'public', 'max-age=3600'})
            self.assertNotIn('cookie', response.get('Vary', '').lower())
            self.assertFalse(response.cookies)
            self.assertFalse(response.wsgi_request.session.accessed)
        self.assertEqual(anonymous.content, authenticated.content)
        self.assertEqual(head.content, b'')

    def test_entry_identifies_the_public_html_catalogue(self):
        manifest = self.client.get(reverse('ard-manifest'), secure=True).json()
        entry, = manifest['entries']
        self.assertEqual(entry['identifier'], f'urn:air:{PUBLIC_HOST}:catalogue')
        self.assertEqual(entry['trustManifest']['identity'], PUBLIC_ORIGIN)
        self.assertEqual(entry['url'], PUBLIC_ORIGIN + reverse('catalogue:index'))
        self.assertNotIn('data', entry)
        self.assertTrue(entry['displayName'])
        queries = entry['representativeQueries']
        self.assertTrue(2 <= len(set(queries)) == len(queries) <= 5)
        self.assertTrue(all(isinstance(query, str) and query.strip() for query in queries))
        catalogue = self.client.get(urlsplit(entry['url']).path, secure=True)
        self.assertEqual(catalogue.status_code, 200)
        self.assertEqual(entry['type'], catalogue['Content-Type'].split(';')[0])

    def test_html_discovery_is_scoped_to_public_storefront(self):
        link = '<link rel="ard" type="application/json" href="/.well-known/ard.json">'
        for path in (reverse('home'), reverse('catalogue:index'), reverse('catalogue:index') + '?q=watch'):
            with self.subTest(path=path):
                response = self.client.get(path, secure=True)
                self.assertEqual(response.status_code, 200)
                head, end, _ = response.content.decode().partition('</head>')
                self.assertTrue(end)
                self.assertEqual(head.count(link), 1)
        self.assertNotContains(self.client.get(reverse('basket:summary'), secure=True), 'rel="ard"')
