from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command, CommandError
from django.test import TestCase, override_settings
from oscar.core.loading import get_model
from PIL import Image, ImageCms

from catalogue_import.templatetags.product_image_tags import product_preview
from config.catalogue.product_images import CACHE_ROOT, FORMATS, Revision, optimize
from config.dashboard.catalogue.forms import ProductImageForm
from config.image_test_fixtures import ImageFixtureMedia


ProductImage = get_model('catalogue', 'ProductImage')


def upload(fmt='PNG', mode='RGB', size=(321, 160), color: str | tuple = 'red', **options):
    data = BytesIO()
    Image.new(mode, size, color).save(data, fmt, **options)
    return SimpleUploadedFile(f'watch.{fmt.lower()}', data.getvalue())


class ProductImageTests(ImageFixtureMedia, TestCase):
    @classmethod
    def setUpTestData(cls):
        watch = get_model('catalogue', 'ProductClass').objects.create(name='Watches')
        cls.product = get_model('catalogue', 'Product').objects.create(title='Watch', product_class=watch)

    def photo(self, file):
        return ProductImage.objects.create(product=self.product, original=file)

    def test_all_dashboard_formats_generate_after_commit_without_upscaling(self):
        field = ProductImageForm.base_fields['original']
        for fmt in FORMATS:
            with self.subTest(fmt=fmt):
                file = upload(fmt, size=(31, 47))
                before = file.read()
                file.seek(0)
                with self.captureOnCommitCallbacks(execute=True):
                    row = self.photo(field.clean(file))
                    rev = Revision.for_field(row.original)
                    self.assertFalse(rev.folder.exists())
                self.assertEqual(rev.source.read_bytes(), before)
                self.assertEqual(list(rev.variants()), [31])
                with Image.open(rev.folder / '31.webp') as frame:
                    self.assertEqual((frame.format, frame.size), ('WEBP', (31, 47)))

    def test_orientation_colour_profile_and_alpha(self):
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
        exif = Image.Exif()
        exif[274] = 6
        image = self.photo(upload('PNG', 'RGBA', color=(10, 90, 140, 123),
                                  icc_profile=profile, exif=exif))
        optimize(image.original)
        rev = Revision.for_field(image.original)
        with Image.open(rev.folder / '160.webp') as frame:
            self.assertEqual(frame.size, (160, 321))
            self.assertEqual(frame.info['icc_profile'], profile)
            self.assertEqual(frame.getpixel((80, 160))[3], 123)
            self.assertNotIn(274, frame.getexif())
        for url_width in product_preview(image, 'gallery')['srcset'].split(', '):
            url, width = url_width.split()
            self.assertTrue(url.endswith(f"/{width[:-1]}.webp"))

    def test_replacement_under_same_name_and_repair(self):
        row = self.photo(upload())
        optimize(row.original)
        old = Revision.for_field(row.original)
        old_bytes = (old.folder / '321.webp').read_bytes()
        old.source.write_bytes(upload(color='blue').read())
        self.assertEqual(product_preview(row, 'card'), {'src': row.original.url})
        optimize(row.original)
        new = Revision.for_field(row.original)
        self.assertNotEqual(old.relative, new.relative)
        self.assertEqual((old.folder / '321.webp').read_bytes(), old_bytes)
        self.assertNotEqual((new.folder / '321.webp').read_bytes(), old_bytes)
        (new.folder / '96.webp').unlink()
        self.assertEqual(optimize(row.original).status, 'optimized')
        with patch('PIL.Image.open', side_effect=AssertionError('unexpected decode')):
            self.assertEqual(optimize(row.original).status, 'cached')
            for profile in ('card', 'gallery', 'detail', 'suggestion', 'basket', 'drawer', 'checkout'):
                preview = product_preview(row, profile)
                self.assertIn(new.relative, preview['src'])
                self.assertTrue(preview['sizes'])

    def test_16bit_png_midtones_and_transparent_sample(self):
        source = Image.new('I;16', (48, 16), 32768)
        source.paste(Image.new('I;16', (16, 16), 16384), (16, 0))
        source.paste(Image.new('I;16', (16, 16), 65535), (32, 0))
        data = BytesIO()
        source.save(data, 'PNG', transparency=16384)
        row = self.photo(SimpleUploadedFile('16bit.png', data.getvalue()))
        optimize(row.original)
        with Image.open(Revision.for_field(row.original).folder / '48.webp') as frame:
            self.assertAlmostEqual(frame.getpixel((8, 8))[0], 128, delta=3)
            self.assertEqual(frame.getpixel((24, 8))[3], 0)
            self.assertEqual(frame.getpixel((40, 8))[3], 255)

    def test_audit_shared_references_cursor_and_isolated_failure(self):
        row = self.photo(upload())
        duplicate = self.photo(row.original.name)
        cache = Path(settings.MEDIA_ROOT) / CACHE_ROOT
        before = set(cache.rglob('*'))
        report = StringIO()
        call_command('optimize_product_images', '--dry-run', '--product-id', str(self.product.pk),
                     '--batch-size', '2', stdout=report)
        self.assertIn('processed=1 skipped=1 failed=0', report.getvalue())
        self.assertIn(f'last_image_id={duplicate.pk}', report.getvalue())
        self.assertFalse(Revision.for_field(row.original).folder.exists())
        self.assertEqual(set(cache.rglob('*')), before)
        self.photo(SimpleUploadedFile('bad.png', b'corrupt'))
        self.photo('images/missing.png')
        good = self.photo(upload(color='blue'))
        report, errors = StringIO(), StringIO()
        with self.assertRaises(CommandError):
            call_command('optimize_product_images', '--after-id', str(duplicate.pk),
                         stdout=report, stderr=errors)
        self.assertIn('processed=1 skipped=0 failed=2', report.getvalue())
        self.assertIn('bad.png', errors.getvalue())
        self.assertIn('missing.png', errors.getvalue())
        self.assertTrue(Revision.for_field(good.original).variants())
        other = get_model('catalogue', 'Product').objects.create(title='Other')
        self.assertFalse(Revision.for_field(row.original).folder.exists())
        report = StringIO()
        call_command('optimize_product_images', '--product-id', str(other.pk), stdout=report)
        self.assertIn('processed=0 skipped=0 failed=0', report.getvalue())

    def test_size_limits_apply_to_uploads_and_existing_files(self):
        row = self.photo(upload())
        field = ProductImageForm.base_fields['original']
        for limits in ({'PRODUCT_IMAGE_MAX_BYTES': 16}, {'PRODUCT_IMAGE_MAX_PIXELS': 16}):
            with self.subTest(limits=limits), override_settings(**limits):
                with self.assertRaisesRegex(ValidationError, 'exceeds'):
                    field.clean(upload())
                with self.assertRaisesRegex(ValueError, 'exceeds'):
                    optimize(row.original)
                self.assertFalse(Revision.for_field(row.original).folder.exists())

    def test_interrupted_encoding_can_retry_without_publishing_partial_set(self):
        row = self.photo(upload())
        revision = Revision.for_field(row.original)
        before = revision.source.read_bytes()
        encode = Image.Image.save

        def fail_second(frame, *args, **kwargs):
            if frame.width == 96:
                raise OSError('simulated full disk')
            return encode(frame, *args, **kwargs)

        with patch.object(Image.Image, 'save', fail_second), self.assertRaisesRegex(OSError, 'full disk'):
            optimize(row.original)
        self.assertFalse(revision.folder.exists())
        self.assertEqual(revision.source.read_bytes(), before)
        self.assertEqual(product_preview(row, 'card')['src'], row.original.url)
        self.assertEqual(optimize(row.original).status, 'optimized')

    def test_gallery_displays_previews_and_keeps_original_zoom_and_schema(self):
        for color in ('red', 'green'):
            row = self.photo(upload(color=color))
            optimize(row.original)
        response = self.client.get(self.product.get_absolute_url())
        self.assertContains(response, 'data-gallery-srcset=', count=2)
        self.assertContains(response, 'href="' + row.original.url + '"')
        self.assertContains(response, product_preview(row, 'gallery')['src'])
        self.assertContains(response, product_preview(row, 'detail')['src'])
        self.assertContains(response, 'fetchpriority="high"')
        self.assertContains(response, '"image": "https://abdeenwatches.com' + self.product.primary_image().original.url)
        for row in self.product.images.all():
            self.assertNotContains(response, 'src="' + row.original.url + '"')
