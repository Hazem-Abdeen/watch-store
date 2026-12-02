"""Homepage collection cards and their catalogue photographs."""
import re

from django.template.loader import render_to_string
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils.html import strip_tags
from oscar.core.loading import get_model


class HomepageCategoryPresentationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        Category = get_model('catalogue', 'Category')
        cls.other = Category.add_root(name='Accessories', slug='accessories')
        # Both collections can sit beyond the four roots used by the homepage footer.
        for name in ('Clocks', 'Straps', 'Gifts'):
            Category.add_root(name=name)
        cls.women = Category.add_root(name='Women', slug='women')
        cls.men = Category.add_root(name='Men', slug='men')

    @override_settings(MEDIA_URL='/store-media/')
    def test_homepage_pairs_real_collection_links_with_catalogue_photos(self):
        response = self.client.get(reverse('home'))
        cards = re.findall(r'<a class="abdeen-category-card".*?</a>', response.content.decode(), re.S)
        self.assertEqual(len(cards), 2)
        photos = set()
        for card, category in zip(cards, (self.men, self.women)):
            self.assertIn(f'href="{category.get_absolute_url()}"', card)
            heading = f"{category.name}'s Watches"
            self.assertIn(f'id="category-title-{category.pk}">{heading}</h3>', card)
            self.assertEqual(' '.join(strip_tags(card).split()), f'{heading} Explore Collection')
            photo, = re.findall(r'<img src="(/store-media/images/[^"]+)"', card)
            photos.add(photo)
            self.assertEqual(self.client.get(category.get_absolute_url()).status_code, 200)
        self.assertEqual(len(photos), 2)
        self.assertIn(self.other, response.context['homepage_categories'])
        for section in ('brands', 'best-sellers', 'new-arrivals'):
            self.assertContains(response, f'id="{section}"')

    def test_missing_categories_never_create_fake_links(self):
        for categories in ([], [self.other]):
            html = render_to_string('oscar/partials/home/categories.html', {'homepage_categories': categories})
            self.assertNotIn('class="abdeen-category-card"', html)
            self.assertIn('Browse all watches', html)
            self.assertIn(f'href="{reverse("catalogue:index")}"', html)

    def test_each_watch_photo_can_be_changed_from_context(self):
        for category in (self.men, self.women):
            with self.subTest(collection=category.slug):
                category.image = 'categories/old-banner.jpg'
                photo = f'/media/products/{category.slug}-watch.webp'
                html = render_to_string('oscar/partials/home/categories.html', {
                    'homepage_categories': [category], f'{category.slug}_watch_photo_url': photo,
                })
                self.assertIn(f'<img src="{photo}"', html)
                self.assertIn(f'href="{category.get_absolute_url()}"', html)
                self.assertNotIn('old-banner.jpg', html)
