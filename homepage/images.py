"""Offline homepage previews on the shared filesystem used by the storefront."""
import json
from dataclasses import dataclass
from functools import partial
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.conf import settings
from django.contrib.staticfiles import finders
from django.core.exceptions import SuspiciousFileOperation
from django.core.files.storage import FileSystemStorage, Storage, default_storage
from django.db import transaction
from django.templatetags.static import static
from PIL import Image

from config.catalogue.product_images import FORMATS, Revision, check_bounds, preview_pixels

STATIC_IMAGES = {
    'black': ('abdeen/images/black.png', 'logo'),
    'white': ('abdeen/images/white.png', 'logo'),
    'storefront': ('abdeen/images/home/abdeen-storefront.png', 'store'),
    'showroom': ('abdeen/images/home/abdeen-showroom.png', 'store'),
    'film': ('abdeen/videos/hero-poster.webp', 'poster'),
    'watch': ('abdeen/images/home/hero-watch.jpg', 'poster'),
}
CATEGORY_IMAGES = {
    'men': 'images/catalogue-excel/b37138c89ca14cfca8635a726007af3742908aa96a570173191b6213a75bdfd6.webp',
    'women': 'images/catalogue-excel/5710917e6dbfd20654a07bcdbfe01aed5718f8f53e6d3aa958e8698313e546b1.webp',
}
WIDTHS = {
    'logo': (112, 128, 140, 166, 200, 256, 280, 332, 400, 500, 600),
    'brand': (64, 96, 144, 192, 256, 320, 448, 600, 896),
    'category': (192, 256, 384, 512, 768, 1200),
    'store': (320, 480, 640, 960, 1440),
    'poster': (480, 768, 960, 1280, 1600, 1920, 2560),
    'portrait': (480, 640, 768, 960, 1280, 1600),
    'slide': (480, 768, 960, 1280, 1600, 1920, 2560),
}
FIELDS = {'BrandPresentation': {'logo': 'brand'}, 'HomeHeroVideo': {'poster': 'poster'},
          'HomeHeroSlide': {'desktop_image': 'slide', 'mobile_image': 'slide'}}
ENCODING_ERRORS = (OSError, ValueError, SyntaxError, Image.DecompressionBombError, SuspiciousFileOperation)


@dataclass(frozen=True)
class Asset:
    storage: Storage
    name: str
    url: str

    @property
    def path(self):
        return self.storage.path(self.name)


def static_asset(key):
    name, _ = STATIC_IMAGES[key]
    path = finders.find(name)
    if path:
        return Asset(FileSystemStorage(location=Path(path).parent), Path(path).name, static(name))
    return None


def category_asset(slug):
    name = CATEGORY_IMAGES[slug]
    return Asset(default_storage, name, default_storage.url(name))


def location(asset, profile):
    revision = Revision.for_field(asset)
    key = revision.folder.name
    relative = f'cache/homepage-images/v1/{profile}/{key[:2]}/{key}'
    folder = Path(default_storage.path(relative))
    if folder.resolve() != Path(settings.MEDIA_ROOT).resolve() / relative:
        raise SuspiciousFileOperation('Unexpected homepage cache path.')
    return revision, relative, folder


def read_index(folder):
    try:
        with (folder / 'index.json').open('rb') as stream:
            data = json.loads(stream.read(8192))
        if (isinstance(data, dict) and all(type(data.get(key)) is int and data[key] > 0
                                           for key in ('width', 'height'))
                and isinstance(data.get('variants'), dict)
                and all(w.isdecimal() and 0 < int(w) <= data['width'] and type(n) is int and n > 0
                        for w, n in data['variants'].items())):
            return data
    except (OSError, ValueError):
        pass
    return None


def render_preview(asset, profile: str):
    """Request path reads file metadata only. Missing derivatives use the original."""
    fallback = {'src': asset.url, 'srcset': ''}
    try:
        revision, relative, folder = location(asset, profile)
        data = read_index(folder)
        if not data:
            return fallback
        urls = {int(w): default_storage.url(f'{relative}/{w}.webp') for w in data['variants']}
        # A smaller original can serve the largest slot without another encode.
        if profile == 'portrait' and not urls:
            return fallback
        if profile != 'portrait' and data['width'] not in urls and (not urls or max(urls) < WIDTHS[profile][-1]):
            urls[data['width']] = f'{asset.url}?v={revision.folder.name[:16]}'
        ordered = sorted(urls)
        return {'src': urls[ordered[0]], 'original': asset.url, 'srcset': ', '.join(f'{urls[w]} {w}w' for w in ordered),
                'width': data['width'], 'height': data['height']}
    except ENCODING_ERRORS:
        return fallback


def poster_preview(clip):
    fallback_key = 'film' if clip.bundled_video and not clip.desktop_video else 'watch'
    fallback_url = static(STATIC_IMAGES[fallback_key][0])
    try:
        use_upload = clip.poster and clip.poster.storage.exists(clip.poster.name)
    except (OSError, ValueError):
        use_upload = False
    asset = clip.poster if use_upload else static_asset(fallback_key)
    if not asset:
        return {'src': fallback_url, 'srcset': ''}
    preview = render_preview(asset, 'poster')
    preview['portrait'] = render_preview(asset, 'portrait').get('srcset', '')
    preview['fallback'] = fallback_url
    return preview


def encode(asset, profile: str, *, dry_run=False):
    revision, _, folder = location(asset, profile)
    if asset.name.lower().endswith('.svg'):
        return 'vector'
    data = read_index(folder)
    if data and all((folder / f'{w}.webp').is_file() and (folder / f'{w}.webp').stat().st_size == size
                    for w, size in data['variants'].items()):
        return 'cached'
    check_bounds(revision.original_bytes)
    if not dry_run:
        folder.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=None if dry_run else folder.parent) as tmp:
        staged = Path(tmp)
        with Image.open(revision.source, formats=FORMATS) as original:
            check_bounds(revision.original_bytes, original)
            if getattr(original, 'is_animated', False):
                return 'animated'
            pixels, icc = preview_pixels(original, max_edge=None)
            if profile == 'portrait':
                # For portrait viewports a landscape cover image only shows its
                # central square. Keep the full vertical field and CSS positioning.
                if pixels.width <= pixels.height:
                    return 'uncropped'
                left = (pixels.width - pixels.height) // 2
                pixels = pixels.crop((left, 0, left + pixels.height, pixels.height))
            sizes = {}
            for width in sorted({min(w, pixels.width) for w in WIDTHS[profile]}):
                # Keep an already optimized WebP at its native dimensions.
                if width == pixels.width and original.format == 'WEBP' and profile != 'portrait':
                    continue
                frame = pixels.resize((width, max(1, round(width * pixels.height / pixels.width))),
                                      Image.Resampling.LANCZOS)
                buffer = BytesIO()
                frame.save(buffer, 'WEBP', lossless=profile in ('logo', 'brand'), quality=88, icc_profile=icc)
                if buffer.tell() < revision.original_bytes:
                    sizes[str(width)] = buffer.tell()
                    if not dry_run:
                        (staged / f'{width}.webp').write_bytes(buffer.getbuffer())
            data = {'width': pixels.width, 'height': pixels.height, 'variants': sizes}
        if Revision.for_field(asset) != revision:
            raise ValueError('Original changed during encoding. Retry.')
        if not dry_run:
            (staged / 'index.json').write_text(json.dumps(data))
            folder.mkdir(exist_ok=True)
            for name in [*(f'{w}.webp' for w in sizes), 'index.json']:
                path = staged / name
                path.chmod(settings.FILE_UPLOAD_PERMISSIONS or 0o644)
                path.replace(folder / name)
    return 'would-optimize' if dry_run else 'optimized'


def encode_asset(asset, profile, *, dry_run=False):
    statuses = [encode(asset, profile, dry_run=dry_run)]
    if profile == 'poster':
        statuses.append(encode(asset, 'portrait', dry_run=dry_run))
    return ','.join(dict.fromkeys(statuses))


def schedule_uploads(form, instance):
    for name, profile in FIELDS[type(instance).__name__].items():
        field = getattr(instance, name)
        if name in form.changed_data and field:
            transaction.on_commit(partial(encode_asset, field, profile), using=instance._state.db, robust=True)
