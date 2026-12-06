from urllib.parse import unquote, urlsplit

from django import template
from django.core.exceptions import SuspiciousFileOperation
from django.core.files.storage import default_storage
from django.templatetags.static import static
from django.utils.html import format_html

from catalogue_import.templatetags.product_image_tags import PROFILES, original_preview
from homepage.images import Asset, STATIC_IMAGES, category_asset, render_preview, static_asset

register = template.Library()


@register.simple_tag
def home_static(key):
    name, profile = STATIC_IMAGES[key]
    asset = static_asset(key)
    return render_preview(asset, profile) if asset else {'src': static(name)}


@register.simple_tag
def home_preview(field, profile):
    return render_preview(field, profile) if field else {}


@register.simple_tag
def category_preview(slug, override_url):
    asset = category_asset(slug)
    if override_url and override_url != asset.url:
        prefix = default_storage.url('')
        if not override_url.startswith(prefix):
            return {'src': override_url}
        name = unquote(urlsplit(override_url[len(prefix):]).path)
        asset = Asset(default_storage, name, override_url)
    preview = render_preview(asset, 'category')
    if not preview.get('srcset'):
        # Staff can select a catalogue photo uploaded after the homepage backfill.
        # Product uploads already generate their own versioned previews on commit.
        try:
            if default_storage.exists(asset.name):
                product = original_preview(asset, 'home-category')
                if product.get('srcset'):
                    preview = product
        except (SuspiciousFileOperation, ValueError, OSError):
            pass
    preview['sizes'] = PROFILES['home-category'][1]
    return preview


@register.simple_tag
def header_logo_sizes(compact=False):
    if compact:
        return '(max-width: 359px) 112px, (max-width: 1023px) 128px, 140px'
    return '(max-width: 359px) 124px, (max-width: 1023px) 148px, 166px'


@register.simple_tag
def brand_sizes(preview):
    # Same height-limited, object-fit:contain slot as the original artwork.
    ratio = preview.get('width', 210) / preview.get('height', 88)
    return (f'(max-width: 639px) min(calc(50vw - 34px), {64 * ratio:.2f}px), '
            f'(max-width: 767px) min(calc(50vw - 42px), {64 * ratio:.2f}px), '
            f'(max-width: 1023px) min(calc(25vw - 38px), {86 * ratio:.2f}px), '
            f'min(calc(25vw - 42px), {min(278, 86 * ratio):.2f}px)')


@register.simple_tag
def responsive_attrs(preview, sizes):
    if preview.get('srcset'):
        return format_html('src="{}" srcset="{}" sizes="{}" data-home-original="{}"',
                           preview['src'], preview['srcset'], sizes, preview['original'])
    return format_html('src="{}"', preview['src'])
