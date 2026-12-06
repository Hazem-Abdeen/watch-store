from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command, CommandError
from django.test import TestCase
from django.utils.datastructures import MultiValueDict
from PIL import Image

from homepage.forms import BrandLogoForm, HeroSlideForm, HeroVideoForm
from homepage.images import Asset, encode, location, read_index, render_preview
from homepage.models import BrandPresentation, HomeHeroVideo
from oscar.core.loading import get_model


def image_bytes(size, fmt='PNG', color=(15, 90, 220, 110)):
    data = BytesIO()
    Image.new('RGBA', size, color).save(data, fmt, lossless=True)
    return data.getvalue()


class HomepageImageTests(TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(self.settings(MEDIA_ROOT=directory))
        self.root = Path(directory)

    @staticmethod
    def asset(name, data):
        name = default_storage.save(name, ContentFile(data))
        return Asset(default_storage, name, default_storage.url(name))

    def test_lossless_logo_repair_source_identity_and_read_only_render(self):
        data = image_bytes((481, 222))
        asset = self.asset('logo.png', data)
        _, _, folder = location(asset, 'brand')
        encode(asset, 'brand', dry_run=True)
        self.assertFalse(folder.exists())
        self.assertEqual(encode(asset, 'brand'), 'optimized')
        index = read_index(folder)
        for width, size in index['variants'].items():
            with Image.open(folder / f'{width}.webp') as frame:
                self.assertEqual(frame.size, (int(width), round(int(width) * 222 / 481)))
                # Transparent pixels use premultiplied alpha during resampling.
                self.assertEqual(frame.getpixel((0, 0))[3], 110)
                self.assertLessEqual(int(width), 481)
                self.assertLess(size, len(data))
        first = next(folder.glob('*.webp'))
        stamp = first.stat().st_mtime_ns
        self.assertEqual(encode(asset, 'brand'), 'cached')
        self.assertEqual(first.stat().st_mtime_ns, stamp)
        first.write_bytes(b'x')
        self.assertEqual(encode(asset, 'brand'), 'optimized')
        self.assertEqual(Path(asset.path).read_bytes(), data)
        with patch('PIL.Image.open', side_effect=AssertionError('Request decoded an image')):
            preview = render_preview(asset, 'brand')
        self.assertIn('64w', preview['srcset'])
        Path(asset.path).write_bytes(image_bytes((480, 220)))
        self.assertEqual(render_preview(asset, 'brand')['src'], asset.url)
        encode(asset, 'brand')
        self.assertNotEqual(preview['src'], render_preview(asset, 'brand')['src'])
        self.assertTrue(first.exists())

    def test_small_suitable_webp_remains_original(self):
        asset = self.asset('small.webp', image_bytes((30, 16), 'WEBP'))
        encode(asset, 'brand')
        self.assertFalse(list(location(asset, 'brand')[2].glob('*.webp')))
        preview = render_preview(asset, 'brand')
        self.assertTrue(preview['src'].startswith(asset.url + '?v='))
        self.assertTrue(preview['srcset'].endswith(' 30w'))

    def test_committed_dashboard_upload_generates_both_artworks(self):
        def upload(name):
            return SimpleUploadedFile(name, image_bytes((512, 256)), 'image/png')

        files = MultiValueDict({'desktop_image': [upload('wide.png')], 'mobile_image': [upload('phone.png')]})
        form = HeroSlideForm({'display_order': 1}, files)
        self.assertTrue(form.is_valid(), form.errors)
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            slide = form.save()
            self.assertFalse(location(slide.mobile_image, 'slide')[2].exists())
        self.assertEqual(len(callbacks), 2)
        for field in (slide.desktop_image, slide.mobile_image):
            self.assertIn('480w', render_preview(field, 'slide')['srcset'])

    def test_crop_only_for_portrait_poster_and_keep_full_frame(self):
        asset = self.asset('poster.png', image_bytes((1024, 640)))
        for profile in ('poster', 'portrait'):
            encode(asset, profile)
        main = render_preview(asset, 'poster')
        phone = render_preview(asset, 'portrait')
        self.assertEqual((main['width'], main['height']), (1024, 640))
        self.assertEqual((phone['width'], phone['height']), (640, 640))
        self.assertNotIn('768w', phone['srcset'])

    def test_command_batches_and_continues_after_corrupt_source(self):
        bad = self.asset('broken.webp', b'bad')
        good = self.asset('logo.png', image_bytes((480, 128)))
        with patch('homepage.management.commands.optimize_homepage_images.assets',
                   return_value=[(a.name, a, 'brand') for a in (bad, good)]):
            log = StringIO()
            call_command('optimize_homepage_images', offset=1, batch_size=1, dry_run=True, stdout=log)
            self.assertIn('processed=1 next_offset=2', log.getvalue())
            self.assertFalse((self.root / 'cache').exists())
            with self.assertRaises(CommandError):
                call_command('optimize_homepage_images', stdout=log, stderr=StringIO())
        self.assertIn('failed=1', log.getvalue())
        self.assertIn('64w', render_preview(good, 'brand')['srcset'])

    def test_dashboard_brand_and_poster_updates_optimize_only_after_commit(self):
        category = get_model('catalogue', 'Category').add_root(name='Example')
        film = HomeHeroVideo.objects.get(bundled_video=True)
        brand = BrandPresentation(category=category)
        for form_type, instance, field, profile in (
                (BrandLogoForm, brand, 'logo', 'brand'), (HeroVideoForm, film, 'poster', 'poster')):
            with self.subTest(field=field):
                files = MultiValueDict({
                    field: [SimpleUploadedFile('new.png', image_bytes((900, 600)), 'image/png')],
                })
                form = form_type({'title': 'Film', 'display_order': 1, 'is_active': True}, files, instance=instance)
                self.assertTrue(form.is_valid(), form.errors)
                with self.captureOnCommitCallbacks(execute=True):
                    form.save()
                    self.assertFalse(location(getattr(instance, field), profile)[2].exists())
                self.assertTrue(render_preview(getattr(instance, field), profile)['srcset'])
