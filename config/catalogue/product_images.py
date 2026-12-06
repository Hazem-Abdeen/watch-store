"""Responsive previews for Oscar ProductImage on the store's shared media filesystem."""
import hashlib
import json
from contextlib import ExitStack
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from stat import S_ISREG
from tempfile import TemporaryDirectory

from django.conf import settings
from django.core.exceptions import SuspiciousFileOperation
from PIL import Image, ImageCms, ImageOps


# Increment when changing encoding, colour handling or geometry. Old URLs stay valid.
CACHE_ROOT = 'cache/product-images/v1'
WIDTHS = (64, 96, 128, 192, 256, 384, 640, 960, 1600)
EXTENSIONS = {'JPEG': 'jpg', 'PNG': 'png', 'WEBP': 'webp', 'AVIF': 'avif',
              'GIF': 'gif', 'TIFF': 'tif', 'BMP': 'bmp'}
FORMATS = tuple(EXTENSIONS)
QUALITY = 88


def check_bounds(byte_count, image=None):
    if byte_count > settings.PRODUCT_IMAGE_MAX_BYTES:
        raise ValueError(f'Image exceeds {settings.PRODUCT_IMAGE_MAX_BYTES:,} bytes.')
    if image is not None and image.width * image.height > settings.PRODUCT_IMAGE_MAX_PIXELS:
        raise ValueError(f'Image exceeds {settings.PRODUCT_IMAGE_MAX_PIXELS:,} pixels.')


@dataclass(frozen=True)
class Revision:
    source: Path
    original_bytes: int
    folder: Path
    relative: str

    @classmethod
    def for_field(cls, original):
        root = Path(original.storage.path('')).resolve()
        source = Path(original.path).resolve()
        if not source.is_relative_to(root):
            raise SuspiciousFileOperation('Image path outside media storage.')
        stat = source.stat()
        if not S_ISREG(stat.st_mode):
            raise ValueError('Expected a regular image file.')
        # Include inode and ctime to detect replacements that preserve size/mtime.
        stamp = (original.name, stat.st_dev, stat.st_ino, stat.st_size,
                 stat.st_mtime_ns, stat.st_ctime_ns)
        key = hashlib.sha256(json.dumps(stamp).encode()).hexdigest()
        relative = f'{CACHE_ROOT}/{key[:2]}/{key}'
        return cls(source, stat.st_size, root / relative, relative)

    def variants(self):
        try:
            with (self.folder / 'index.json').open('rb') as index:
                pairs = json.loads(index.read(1024))
            variants = dict(pairs)
            if (not variants or len(variants) > len(WIDTHS)
                    or not all(type(w) is int and 0 < w <= WIDTHS[-1] and
                               type(n) is int and n > 0 for w, n in variants.items())):
                return {}
            return variants
        except (FileNotFoundError, ValueError, TypeError):
            return {}


def preview_pixels(image: Image.Image, max_edge=WIDTHS[-1]) -> tuple[Image.Image, bytes]:
    # Convert palette transparency before Lanczos resampling. Palette and bilevel
    # images would otherwise be reduced with nearest-neighbour sampling.
    transparency = image.info.get('transparency')
    if image.mode.startswith('I;16'):
        # Pillow's direct 16-bit -> RGBA conversion clips values above 255.
        # Match the transparent sample at full precision before scaling to WebP.
        if image.mode != 'I;16':
            image = image.convert('I')
        gray = image.point(lambda value: value / 257).convert('L')
        if transparency is not None:
            alpha = [255] * 65536
            alpha[transparency] = 0
            gray.putalpha(image.convert('I').point(alpha, 'L'))
            gray.info.pop('transparency', None)
        image = gray
    elif image.mode == 'L' and isinstance(transparency, int):
        alpha = [0 if value == transparency else 255 for value in range(256)]
        image.putalpha(image.point(alpha))
        image.info.pop('transparency', None)
    elif image.mode in ('P', 'PA', '1') or transparency is not None:
        image = image.convert('RGBA' if image.has_transparency_data else 'RGB')
    if max_edge:
        image.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
    ImageOps.exif_transpose(image, in_place=True)
    profile = image.info.get('icc_profile')
    if profile and image.mode not in ('RGB', 'RGBA'):
        # WebP stores RGB pixels. A CMYK/gray/Lab profile cannot label those pixels.
        alpha = image.getchannel('A') if image.mode == 'LA' else None
        base = image.getchannel('L') if alpha is not None else image
        transform = ImageCms.buildTransform(BytesIO(profile), ImageCms.createProfile('sRGB'), base.mode, 'RGB')
        image = transform.apply(base)
        if alpha is not None:
            image.putalpha(alpha)
    return image, image.info.get('icc_profile', b'')


@dataclass(frozen=True)
class Result:
    status: str
    original_bytes: int
    largest_bytes: int
    total_bytes: int


def optimize(original, *, dry_run=False):
    revision = Revision.for_field(original)
    check_bounds(revision.original_bytes)
    if revision.folder.resolve() != revision.folder:
        raise SuspiciousFileOperation('Unexpected symlink in product image cache path.')
    sizes = revision.variants()
    if sizes and all((revision.folder / f'{w}.webp').is_file() and
                     (revision.folder / f'{w}.webp').stat().st_size == n for w, n in sizes.items()):
        return Result('cached', revision.original_bytes, sizes[max(sizes)], sum(sizes.values()))

    # Stage the entire set before touching any published URL. A source replaced
    # during a slow encode must never publish new pixels under its old revision.
    with ExitStack() as stack:
        staged = None
        if not dry_run:
            revision.folder.parent.mkdir(parents=True, exist_ok=True)
            staged = Path(stack.enter_context(TemporaryDirectory(dir=revision.folder.parent)))
        with Image.open(revision.source, formats=FORMATS) as source:
            check_bounds(revision.original_bytes, source)
            preview, profile = preview_pixels(source)
            sizes = _encode_variants(preview, profile, staged)
        if Revision.for_field(original) != revision:
            raise ValueError('Original changed during optimization. Retry.')
        if staged is not None:
            (staged / 'index.json').write_text(json.dumps(list(sizes.items())))
            revision.folder.mkdir(exist_ok=True)
            # Atomic renames on the same filesystem. Readers only discover the
            # sizes after all WebPs exist, even if two workers finish together.
            for name in [*(f'{w}.webp' for w in sizes), 'index.json']:
                path = staged / name
                path.chmod(settings.FILE_UPLOAD_PERMISSIONS or 0o644)
                path.replace(revision.folder / name)
    return Result('would-optimize' if dry_run else 'optimized', revision.original_bytes,
                  sizes[max(sizes)], sum(sizes.values()))


def _encode_variants(preview, profile, directory):
    sizes = {}
    for width in sorted({min(target, preview.width) for target in WIDTHS}):
        height = max(1, round(preview.height * width / preview.width))
        frame = preview.resize((width, height), Image.Resampling.LANCZOS)
        encoded = BytesIO()
        frame.save(encoded, 'WEBP', quality=QUALITY, method=4, icc_profile=profile)
        sizes[width] = encoded.tell()
        if directory is not None:
            (directory / f'{width}.webp').write_bytes(encoded.getbuffer())
    return sizes
