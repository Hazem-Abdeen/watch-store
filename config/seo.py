"""Canonical storefront origin and the allowlist shared by metadata and sitemap."""
import re
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.flatpages.models import FlatPage
from django.contrib.sitemaps import Sitemap
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.template.loader import render_to_string
from django.urls import Resolver404, resolve, reverse
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_safe
from oscar.core.loading import get_model

from catalogue_import.legacy import public_detail_products
from catalogue_import.visibility import assigned_storefront_categories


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


def populated_category_urls():
    Category = get_model('catalogue', 'Category')
    # Treebeard stores each ancestor as a fixed-width prefix of the path.
    paths = assigned_storefront_categories().values_list('path', flat=True)
    populated = {
        path[:end] for path in paths
        for end in range(Category.steplen, len(path) + 1, Category.steplen)
    }
    # Parents come first, so Oscar can build nested URLs without fetching ancestors.
    slugs = {}
    for category in Category.objects.browsable().order_by('path'):
        if category.path in populated:
            parent_slug = slugs.get(category.path[:-Category.steplen])
            slugs[category.path] = category.get_full_slug(parent_slug=parent_slug)
            yield category._get_absolute_url(parent_slug=parent_slug)


class StorefrontSitemap(Sitemap):
    protocol = 'https'

    def get_domain(self, site=None):
        return PUBLIC_HOST

    def items(self):
        urls = [reverse('home'), reverse('catalogue:index')]
        urls.extend(populated_category_urls())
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


@transaction.non_atomic_requests
@require_safe
@cache_control(public=True, max_age=3600)
def llms_txt(request):
    content = render_to_string('llms.txt', {'origin': PUBLIC_ORIGIN})
    return HttpResponse(content, content_type='text/plain; charset=utf-8')


@transaction.non_atomic_requests
@require_safe
@cache_control(public=True, max_age=3600)
def ard_manifest(request):
    catalogue = {
        'identifier': f'urn:air:{PUBLIC_HOST}:catalogue',
        'displayName': 'Abdeen Watches catalogue',
        'type': 'text/html',
        'url': PUBLIC_ORIGIN + reverse('catalogue:index'),
        'description': 'Browse watches or search the catalogue by brand or model reference.',
        'representativeQueries': [
            'Which watches does Abdeen Watches carry?',
            'Where can I look up a watch by its model reference?',
            'How can I find watches from a particular brand?',
        ],
        'trustManifest': {'identity': PUBLIC_ORIGIN},
    }
    return JsonResponse({'entries': [catalogue]})
