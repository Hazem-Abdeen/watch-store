"""Canonical storefront origin and the allowlist shared by metadata and sitemap."""
import re
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.flatpages.models import FlatPage
from django.contrib.sitemaps import Sitemap
from django.http import HttpResponse
from django.urls import Resolver404, resolve, reverse
from oscar.core.loading import get_model

from catalogue_import.legacy import public_detail_products


PUBLIC_HOST = 'abdeenwatches.com'
PUBLIC_ORIGIN = f'https://{PUBLIC_HOST}'
PRIVATE_ROOTS = ('admin', 'dashboard', 'basket', 'checkout', 'accounts', 'wishlists', 'password-reset', 'search')


def tracking_parameter(key):
    return key.startswith('utm_') or key in {'gclid', 'fbclid', 'msclkid'}


def indexable_flatpage(page):
    path = page.url
    segments = path.strip('/').split('/')
    if (page.registration_required or not re.fullmatch(r'/(?:[-\w.~]+/)*[-\w.~]+/?', path)
            or segments[0] in PRIVATE_ROOTS or any(part in ('.', '..') for part in segments)):
        return False
    for prefix in (settings.MEDIA_URL, settings.STATIC_URL):
        directory = urlsplit(prefix).path.strip('/')
        if directory and path.startswith(f'/{directory}/'):
            return False
    # Oscar routes have precedence over the flatpage fallback.
    try:
        resolve(path)
    except Resolver404:
        return True
    return False


class StorefrontSitemap(Sitemap):
    protocol = 'https'

    def get_domain(self, site=None):
        return PUBLIC_HOST

    def items(self):
        urls = [reverse('home'), reverse('catalogue:index')]
        Category = get_model('catalogue', 'Category')
        urls.extend(c.get_absolute_url() for c in Category.objects.browsable().order_by('path'))
        Range = get_model('offer', 'Range')
        urls.extend(r.get_absolute_url() for r in Range.objects.filter(is_public=True).order_by('slug'))
        urls.extend(p.get_absolute_url() for p in public_detail_products().only('slug', 'pk').order_by('pk'))
        urls.extend(page.get_absolute_url() for page in FlatPage.objects.filter(
            sites=settings.SITE_ID, registration_required=False,
        ).order_by('url') if indexable_flatpage(page))
        return urls

    def location(self, item):
        return item


def robots_txt(request):
    lines = ['User-agent: *', *(f'Disallow: /{root}/' for root in PRIVATE_ROOTS),
             '', f'Sitemap: {PUBLIC_ORIGIN}{reverse("storefront-sitemap")}', '']
    return HttpResponse('\n'.join(lines), content_type='text/plain; charset=utf-8')
