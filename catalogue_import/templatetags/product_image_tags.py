from django import template
from django.core.exceptions import SuspiciousFileOperation
from django.templatetags.static import static
from django.utils.html import format_html

from catalogue_import.visibility import PLACEHOLDER
from config.catalogue.product_images import Revision

register = template.Library()

# Requested source widths and the corresponding CSS slot. Actual descriptors
# always come from the encoded image (including small or very tall originals).
PROFILES = {
    'card': ((256, 384, 640, 960), '(max-width: 767px) 48vw, (max-width: 1199px) 32vw, 384px'),
    'home-card': ((192, 256, 384, 640, 960),
                  '(max-width: 299px) calc(100vw - 32px), (max-width: 639px) calc(50vw - 22px), '
                  '(max-width: 767px) calc(50vw - 36px), (max-width: 1023px) calc(33.333vw - 32px), '
                  '(max-width: 1279px) calc(25vw - 37px), 283px'),
    'home-category': ((192, 256, 384, 640, 960),
                      '(max-width: 639px) calc(66vw - 21px), (max-width: 1279px) calc(33vw - 25px), 391px'),
    'detail': ((384, 640, 960, 1600), '(max-width: 767px) 94vw, (max-width: 1399px) 52vw, 720px'),
    'gallery': ((96, 192), '80px'),
    'suggestion': ((64, 128), '56px'),
    'basket': ((96, 128, 256), '(max-width: 767px) 80px, 112px'),
    'drawer': ((96, 192), '86px'),
    'checkout': ((96, 192), '72px'),
}


@register.simple_tag
def product_preview(image, profile):
    return original_preview(getattr(image, 'original', None), profile)


def original_preview(original, profile):
    fallback = {'src': static('abdeen/images/watch-placeholder.svg')}
    if not original or PLACEHOLDER.search(original.name):
        return fallback
    try:
        revision = Revision.for_field(original)
        available = sorted(revision.variants())
        if not available:
            return {'src': original.url}
        targets, sizes = PROFILES[profile]
        widths = sorted({next((w for w in available if w >= target), available[-1]) for target in targets})
        urls = {w: original.storage.url(f'{revision.relative}/{w}.webp') for w in widths}
        return {'src': urls[widths[0]], 'srcset': ', '.join(f'{url} {w}w' for w, url in urls.items()),
                'sizes': sizes, 'original': original.url}
    except (OSError, ValueError, SuspiciousFileOperation):
        return fallback


@register.simple_tag
def preview_attrs(image, profile):
    preview = product_preview(image, profile)
    if 'srcset' in preview:
        return format_html('src="{}" srcset="{}" sizes="{}"', preview['src'], preview['srcset'], preview['sizes'])
    return format_html('src="{}"', preview['src'])
