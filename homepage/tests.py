"""Hero integration tests use real uploads in temporary MEDIA storage."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.staticfiles import finders
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile, TemporaryUploadedFile
from django.templatetags.static import static
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils.datastructures import MultiValueDict

from .forms import HeroSlideForm, HeroVideoForm
from .models import HomeHeroSlide, HomeHeroVideo


def campaign_image(name='campaign.png', size=(1200, 500)):
    image = BytesIO()
    Image.new('RGB', size, 'navy').save(image, 'PNG')
    return SimpleUploadedFile(name, image.getvalue(), content_type='image/png')


class HeroTestCase(TestCase):
    def setUp(self):
        media = TemporaryDirectory()
        self.addCleanup(media.cleanup)
        override = override_settings(MEDIA_ROOT=media.name)
        override.enable()
        self.addCleanup(override.disable)

    def slide(self, **kwargs):
        kwargs.setdefault('desktop_image', campaign_image())
        return HomeHeroSlide.objects.create(**kwargs)


class VideoHeroTests(HeroTestCase):
    def test_film_replaces_only_homepage_campaign(self):
        HomeHeroVideo.objects.update(is_active=True)
        slide = self.slide()
        response = self.client.get('/')
        self.assertTemplateUsed(response, 'oscar/partials/home/video_hero.html')
        self.assertTemplateNotUsed(response, 'oscar/partials/home/hero.html')
        self.assertNotContains(response, slide.desktop_image.url)
        self.assertContains(response, 'abdeen-film-header')
        self.assertContains(response, 'muted loop playsinline')
        self.assertContains(response, reverse('catalogue:index'))
        self.assertNotContains(self.client.get(reverse('catalogue:index')), 'abdeen-film-header')

    def test_image_mode_omits_all_film_assets(self):
        HomeHeroVideo.objects.update(is_active=False)
        self.slide()
        response = self.client.get('/')
        self.assertTemplateUsed(response, 'oscar/partials/home/hero.html')
        for asset in ('hero.mp4', 'hero-poster.webp', 'video-hero.js', 'abdeen-film-header'):
            self.assertNotContains(response, asset)


class HeroTests(HeroTestCase):
    @classmethod
    def setUpTestData(cls):
        HomeHeroVideo.objects.update(is_active=False)

    def test_ordering_including_ties(self):
        last = self.slide(display_order=20)
        first = self.slide(display_order=1)
        tied = self.slide(display_order=1)
        response = self.client.get('/')
        self.assertEqual(response.context['hero_slides'], [first, tied, last])
        html = response.content.decode()
        self.assertLess(html.index(first.desktop_image.url), html.index(tied.desktop_image.url))
        self.assertLess(html.index(tied.desktop_image.url), html.index(last.desktop_image.url))

    def test_inactive_and_missing_artwork_are_excluded(self):
        active = self.slide()
        inactive = self.slide(is_active=False, title='Hidden campaign')
        self.slide(desktop_image='')
        response = self.client.get('/')
        self.assertEqual(response.context['hero_slides'], [active])
        self.assertNotContains(response, inactive.desktop_image.url)
        self.assertNotContains(response, 'Hidden campaign')

    def test_empty_and_all_inactive_hide_the_entire_carousel(self):
        for inactive in (False, True):
            with self.subTest(inactive=inactive):
                if inactive:
                    self.slide(is_active=False)
                response = self.client.get('/')
                self.assertContains(response, 'id="categories"')
                self.assertNotContains(response, 'data-hero-carousel')
                self.assertNotContains(response, 'data-hero-controls')
                self.assertNotContains(response, 'hero-watch.jpg')

    def test_desktop_and_mobile_use_media_storage(self):
        slide = self.slide(mobile_image=campaign_image('mobile.png', (600, 800)), image_alt='Campaign offer')
        self.assertTrue(slide.desktop_image.storage.exists(slide.desktop_image.name))
        self.assertTrue(slide.mobile_image.storage.exists(slide.mobile_image.name))
        response = self.client.get('/')
        self.assertContains(response, f'src="{slide.desktop_image.url}"')
        self.assertContains(response, f'<source media="(max-width: 767px)" srcset="{slide.mobile_image.url}">', html=True)
        self.assertContains(response, 'alt="Campaign offer"')
        self.assertContains(response, '/media/homepage/hero/')

    def test_desktop_fallback_and_image_only_slide(self):
        slide = self.slide()
        response = self.client.get('/')
        self.assertContains(response, slide.desktop_image.url)
        self.assertNotContains(response, '<source media=')
        self.assertNotContains(response, 'campaign-hero-copy')
        self.assertNotContains(response, 'data-hero-controls')
        self.assertContains(response, 'fetchpriority="high"', count=1)

    def test_multiple_slides_have_controls_and_only_first_visible(self):
        self.slide()
        self.slide()
        response = self.client.get('/')
        self.assertContains(response, 'data-hero-controls')
        self.assertContains(response, 'data-hero-dot ', count=2)
        self.assertContains(response, 'aria-label="2 of 2" hidden')
        self.assertContains(response, 'loading="lazy"')
        self.assertContains(response, 'aria-label="Previous campaign"')
        self.assertContains(response, 'aria-label="Next campaign"')
        self.assertNotContains(response, 'data-hero-rotation')
        self.assertNotContains(response, '>Pause rotation<')

    def test_compact_header_is_scoped_to_homepage(self):
        self.assertContains(self.client.get('/'), 'abdeen-header-compact')
        self.assertNotContains(self.client.get(reverse('catalogue:index')), 'abdeen-header-compact')

    def test_optional_text_is_escaped_and_links_render(self):
        slide = self.slide(title='<script>Title</script>', subtitle='New campaign',
                           button_label='Shop campaign', button_url='/catalogue/?campaign=hero&sort=new')
        response = self.client.get('/')
        self.assertContains(response, '&lt;script&gt;Title&lt;/script&gt;')
        self.assertContains(response, 'New campaign')
        self.assertContains(response, 'href="/catalogue/?campaign=hero&amp;sort=new"')
        slide.button_url = 'https://example.com/campaign/'
        slide.save()
        self.assertContains(self.client.get('/'), 'href="https://example.com/campaign/"')

    def test_unsafe_urls_are_rejected_and_never_rendered(self):
        for url in ['javascript:alert(1)', 'data:text/html,hello', '//example.com', '/\\example.com',
                    'ftp://example.com', '/\n/example.com', ' https://example.com']:
            with self.subTest(url=url):
                slide = self.slide(button_label='Unsafe CTA', button_url=url)
                with self.assertRaises(ValidationError):
                    slide.full_clean()
                self.assertFalse(slide.has_button)
                self.assertNotContains(self.client.get('/'), 'Unsafe CTA')
                slide.delete()

    def test_button_label_requires_destination(self):
        slide = self.slide(button_label='Shop')
        with self.assertRaises(ValidationError):
            slide.full_clean()
        self.assertFalse(slide.has_button)

    def test_destination_without_button(self):
        slide = self.slide(button_url='/catalogue/', image_alt='Jaguar campaign')
        slide.full_clean()
        response = self.client.get('/')
        self.assertContains(response, 'class="campaign-hero-link" href="/catalogue/" aria-label="Jaguar campaign"')
        self.assertNotContains(response, 'campaign-hero-copy')
        slide.button_url = ''
        slide.save()
        self.assertNotContains(self.client.get('/'), 'class="campaign-hero-link"')

    def test_destinations_are_independent_and_have_accessible_names(self):
        self.slide(button_url='/catalogue/jaguar_123/', image_alt='Jaguar Special Edition')
        self.slide(button_url='/catalogue/category/watches_4/', title='Watch collection')
        self.slide(title='Unlinked campaign')
        response = self.client.get('/')
        self.assertContains(response, 'class="campaign-hero-link"', count=2)
        self.assertContains(response, 'href="/catalogue/jaguar_123/" aria-label="Jaguar Special Edition"')
        self.assertContains(response, 'href="/catalogue/category/watches_4/" aria-label="Watch collection"')

    def test_banner_and_optional_button_are_sibling_links(self):
        from html.parser import HTMLParser

        class LinkParser(HTMLParser):
            open_links = 0
            nested = False

            def handle_starttag(self, tag, attrs):
                if tag == 'a':
                    self.nested |= self.open_links > 0
                    self.open_links += 1

            def handle_endtag(self, tag):
                if tag == 'a':
                    self.open_links -= 1

        self.slide(title='Campaign', button_label='Explore', button_url='/catalogue/')
        parser = LinkParser()
        parser.feed(self.client.get('/').content.decode())
        self.assertFalse(parser.nested)
        self.assertEqual(parser.open_links, 0)

    def test_bad_upload_and_negative_order_are_rejected(self):
        form = HeroSlideForm(data={'display_order': -1, 'is_active': True}, files={
            'desktop_image': SimpleUploadedFile('fake.png', b'not an image', content_type='image/png'),
        })
        self.assertFalse(form.is_valid())
        self.assertIn('desktop_image', form.errors)
        self.assertIn('display_order', form.errors)


class HeroDashboardTests(HeroTestCase):
    def staff_login(self):
        staff = get_user_model().objects.create_user(username='hero-editor', is_staff=True)
        self.client.force_login(staff)

    def test_dashboard_destination_without_label(self):
        self.staff_login()
        slide = self.slide()
        url = reverse('dashboard:hero-slide-update', args=[slide.pk])
        self.assertContains(self.client.get(url), 'Destination URL (optional)')
        response = self.client.post(url, {'button_url': '/catalogue/', 'display_order': 0, 'is_active': True})
        self.assertRedirects(response, reverse('dashboard:hero-slide-list'))
        slide.refresh_from_db()
        self.assertEqual(slide.destination_url, '/catalogue/')
        self.assertFalse(slide.has_button)

    def test_dashboard_rejects_unsafe_destination_and_can_clear_link(self):
        self.staff_login()
        slide = self.slide(button_url='/catalogue/')
        url = reverse('dashboard:hero-slide-update', args=[slide.pk])
        response = self.client.post(url, {'button_url': 'javascript:alert(1)', 'display_order': 0})
        self.assertEqual(response.status_code, 200)
        self.assertIn('button_url', response.context['form'].errors)
        slide.refresh_from_db()
        self.assertEqual(slide.button_url, '/catalogue/')
        response = self.client.post(url, {'button_url': '', 'display_order': 0})
        self.assertRedirects(response, reverse('dashboard:hero-slide-list'))
        slide.refresh_from_db()
        self.assertEqual(slide.destination_url, '')

    def test_dashboard_navigation_and_forms(self):
        self.staff_login()
        response = self.client.get(reverse('dashboard:hero-slide-list'))
        self.assertContains(response, 'Homepage')
        self.assertContains(response, 'Hero Slides')
        self.assertContains(response, 'No hero slides yet')
        response = self.client.get(reverse('dashboard:hero-slide-create'))
        self.assertContains(response, 'enctype="multipart/form-data"')
        self.assertNotContains(response, 'abdeen/css/tailwind.css')

    def test_create_edit_clear_mobile_and_delete(self):
        self.staff_login()
        list_url = reverse('dashboard:hero-slide-list')
        response = self.client.post(reverse('dashboard:hero-slide-create'), {
            'desktop_image': campaign_image(), 'mobile_image': campaign_image('mobile.png'),
            'display_order': 10, 'is_active': 'on', 'title': 'Launch',
            'button_label': 'Shop', 'button_url': '/catalogue/',
        })
        self.assertRedirects(response, list_url)
        slide = HomeHeroSlide.objects.get()
        self.assertTrue(slide.desktop_image.storage.exists(slide.desktop_image.name))
        self.assertTrue(slide.mobile_image)
        response = self.client.post(reverse('dashboard:hero-slide-update', args=[slide.pk]), {
            'display_order': 5, 'title': 'Revised', 'mobile_image-clear': 'on',
        })
        self.assertRedirects(response, list_url)
        slide.refresh_from_db()
        self.assertEqual(slide.title, 'Revised')
        self.assertFalse(slide.is_active)
        self.assertFalse(slide.mobile_image)
        self.assertTrue(slide.desktop_image)
        delete_url = reverse('dashboard:hero-slide-delete', args=[slide.pk])
        self.assertEqual(self.client.get(delete_url).status_code, 200)
        self.assertTrue(HomeHeroSlide.objects.filter(pk=slide.pk).exists())
        self.assertRedirects(self.client.post(delete_url), list_url)
        self.assertFalse(HomeHeroSlide.objects.exists())

    def test_bulk_reorder_and_activation(self):
        self.staff_login()
        first, second = self.slide(), self.slide(is_active=False)
        response = self.client.post(reverse('dashboard:hero-slide-list'), {
            'form-TOTAL_FORMS': 2, 'form-INITIAL_FORMS': 2,
            'form-0-id': first.pk, 'form-0-display_order': 20,
            'form-1-id': second.pk, 'form-1-display_order': 1, 'form-1-is_active': 'on',
        })
        self.assertRedirects(response, reverse('dashboard:hero-slide-list'))
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertFalse(first.is_active)
        self.assertTrue(second.is_active)
        self.assertEqual(list(HomeHeroSlide.objects.all()), [second, first])
        HomeHeroVideo.objects.update(is_active=False)
        self.assertEqual(self.client.get('/').context['hero_slides'], [second])

    def test_invalid_reorder_is_atomic(self):
        self.staff_login()
        first, second = self.slide(), self.slide()
        response = self.client.post(reverse('dashboard:hero-slide-list'), {
            'form-TOTAL_FORMS': 2, 'form-INITIAL_FORMS': 2,
            'form-0-id': first.pk, 'form-0-display_order': 20,
            'form-1-id': second.pk, 'form-1-display_order': -1,
        })
        self.assertEqual(response.status_code, 200)
        first.refresh_from_db()
        self.assertEqual(first.display_order, 0)
        self.assertTrue(first.is_active)

    def test_anonymous_and_nonstaff_cannot_read_or_write(self):
        slide = self.slide()
        routes = [reverse('dashboard:hero-slide-list'), reverse('dashboard:hero-slide-create'),
                  reverse('dashboard:hero-slide-update', args=[slide.pk]),
                  reverse('dashboard:hero-slide-delete', args=[slide.pk])]
        for url in routes:
            self.assertEqual(self.client.get(url).status_code, 302)
            self.assertEqual(self.client.post(url).status_code, 302)
        user = get_user_model().objects.create_user(username='customer')
        self.client.force_login(user)
        for url in routes:
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.post(url).status_code, 403)
        self.assertTrue(HomeHeroSlide.objects.filter(pk=slide.pk).exists())

    def test_csrf_is_required(self):
        self.staff_login()
        client = Client(enforce_csrf_checks=True)
        client.force_login(get_user_model().objects.get(username='hero-editor'))
        slide = self.slide()
        self.assertEqual(client.post(reverse('dashboard:hero-slide-delete', args=[slide.pk])).status_code, 403)
        self.assertTrue(HomeHeroSlide.objects.filter(pk=slide.pk).exists())


class HeroVideoDashboardTests(HeroTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(get_user_model().objects.create_user('film-editor', is_staff=True))
        self.original = HomeHeroVideo.objects.get(bundled_video=True)
        self.assertEqual(self.original.is_active, settings.HOMEPAGE_HERO_MODE == 'video')
        HomeHeroVideo.objects.filter(pk=self.original.pk).update(is_active=True)
        self.list_url = reverse('dashboard:hero-slide-list')

    @staticmethod
    def upload(name):
        path = finders.find('abdeen/videos/hero.mp4')
        assert path is not None
        return SimpleUploadedFile(name, Path(path).read_bytes(), content_type='video/mp4')

    def test_original_and_uploaded_playlist_lifecycle(self):
        self.assertEqual(self.original.desktop_url, static('abdeen/videos/hero.mp4'))
        self.assertContains(self.client.get(self.list_url), self.original.title)
        data = {'title': 'Spring', 'display_order': 2, 'is_active': 'on',
                'desktop_video': self.upload('spring.mp4'), 'mobile_video': self.upload('phone.mp4'),
                'poster': campaign_image('spring.png')}
        self.assertRedirects(self.client.post(reverse('dashboard:hero-video-create'), data), self.list_url)
        clip = HomeHeroVideo.objects.get(title='Spring')
        home = self.client.get('/')
        self.assertEqual(home.context['hero_videos'], [self.original, clip])
        self.assertContains(home, f'data-mobile-src="{clip.mobile_video.url}"')
        self.assertNotContains(home, 'muted loop playsinline')

        edit = reverse('dashboard:hero-video-update', args=[self.original.pk])
        self.assertRedirects(self.client.post(edit, {'title': 'Original', 'display_order': 3, 'is_active': 'on'}),
                             self.list_url)
        self.assertEqual(self.client.get('/').context['hero_videos'], [clip, self.original])
        self.assertContains(self.client.get('/'), f'href="{clip.poster.url}" fetchpriority="high"')
        self.client.post(edit, {'title': 'Original', 'display_order': 3})
        self.assertContains(self.client.get('/'), 'muted loop playsinline')

        old_video, old_mobile = clip.desktop_video, clip.mobile_video
        edit_clip = reverse('dashboard:hero-video-update', args=[clip.pk])
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.client.post(edit_clip, {
                'title': 'Summer', 'desktop_video': self.upload('summer.mp4'),
                'mobile_video-clear': 'on', 'display_order': 1, 'is_active': 'on',
            }), self.list_url)
        clip.refresh_from_db()
        self.assertFalse(old_video.storage.exists(str(old_video)))
        self.assertFalse(old_mobile.storage.exists(str(old_mobile)))
        self.assertContains(self.client.get('/'), clip.desktop_url)
        self.assertNotContains(self.client.get('/'), 'data-mobile-src')
        self.slide()
        delete = reverse('dashboard:hero-video-delete', args=[clip.pk])
        self.assertContains(self.client.get(delete), 'Summer')
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRedirects(self.client.post(delete), self.list_url)
        self.assertFalse(clip.desktop_video.storage.exists(str(clip.desktop_video)))
        self.assertFalse(clip.poster.storage.exists(str(clip.poster)))
        self.assertTemplateUsed(self.client.get('/'), 'oscar/partials/home/hero.html')

    def test_invalid_uploads_do_not_replace_the_original(self):
        url = reverse('dashboard:hero-video-update', args=[self.original.pk])
        for name, content in [('film.exe', b'bad'), ('empty.mp4', b''), ('fake.mp4', b'not a video'),
                              ('truncated.mp4', b'\x00\x00\x00\x18ftypisom')]:
            with self.subTest(name=name):
                response = self.client.post(url, {'title': 'Invalid', 'display_order': 0,
                                                  'desktop_video': SimpleUploadedFile(name, content)})
                self.assertIn('desktop_video', response.context['form'].errors)
        self.original.refresh_from_db()
        self.assertTrue(self.original.is_active)
        self.assertEqual(self.original.desktop_url, static('abdeen/videos/hero.mp4'))
        create = reverse('dashboard:hero-video-create')
        response = self.client.post(create, {'title': 'Missing', 'display_order': -1})
        self.assertIn('desktop_video', response.context['form'].errors)
        self.assertIn('display_order', response.context['form'].errors)

    def test_size_boundary_for_main_and_optional_mobile_uploads(self):
        limit = 80 * 1024 * 1024
        for field in ('desktop_video', 'mobile_video'):
            for size in (limit, limit + 1):
                with self.subTest(field=field, size=size), TemporaryUploadedFile('film.mp4', 'video/mp4', size, None) as clip:
                    # Pad the real film with a sparse MP4 free-space box.
                    clip.write(self.upload('original.mp4').read())
                    padding = size - clip.tell()
                    clip.write(padding.to_bytes(4, 'big') + b'free')
                    clip.file.truncate(size)
                    clip.seek(0)
                    form = HeroVideoForm(
                        data={'title': 'Boundary test', 'display_order': 0},
                        files=MultiValueDict({field: [clip]}),
                        instance=HomeHeroVideo.objects.get(pk=self.original.pk),
                    )
                    if size == limit:
                        self.assertTrue(form.is_valid(), form.errors)
                    else:
                        self.assertIn('Video files must be 80 MB or smaller.', form.errors[field])

    def test_main_video_alone_is_sufficient_for_both_devices(self):
        create = reverse('dashboard:hero-video-create')
        page = self.client.get(create)
        self.assertContains(page, 'data-max-bytes="83886080"', count=2)
        self.assertContains(page, 'hero-video-upload.js')
        self.assertTrue(page.context['form'].fields['desktop_video'].required)
        self.assertFalse(page.context['form'].fields['mobile_video'].required)
        self.assertRedirects(self.client.post(create, {
            'title': 'One film', 'display_order': 1, 'is_active': 'on', 'desktop_video': self.upload('main.mp4'),
        }), self.list_url)
        video = HomeHeroVideo.objects.get(title='One film')
        home = self.client.get('/')
        self.assertContains(home, f'data-film-src="{video.desktop_url}"')
        self.assertContains(home, f'data-film-src="{self.original.desktop_url}"')
        self.assertNotContains(home, 'data-mobile-src')
        edit = self.client.get(reverse('dashboard:hero-video-update', args=[self.original.pk]))
        self.assertFalse(edit.context['form'].fields['desktop_video'].required)

    def test_partner_and_csrf_protections(self):
        partner = get_user_model().objects.create_user('film-supplier')
        partner.user_permissions.add(Permission.objects.get(codename='dashboard_access', content_type__app_label='partner'))
        self.client.force_login(partner)
        for route in ['hero-video-create', 'hero-video-update', 'hero-video-delete']:
            url = reverse('dashboard:' + route, args=[] if route.endswith('create') else [self.original.pk])
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.post(url).status_code, 403)
        client = Client(enforce_csrf_checks=True)
        client.force_login(get_user_model().objects.get(username='film-editor'))
        self.assertEqual(client.post(reverse('dashboard:hero-video-delete', args=[self.original.pk])).status_code, 403)
        self.original.refresh_from_db()
