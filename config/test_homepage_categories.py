"""Homepage collection cards and their catalogue photographs."""

from django.template.loader import render_to_string
from django.test import TestCase
from django.urls import reverse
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

    def test_homepage_offers_gender_links_in_navigation_without_a_showcase(self):
        response = self.client.get(reverse('home'))
        self.assertNotContains(response, 'Shop by Gender')
        self.assertNotContains(response, 'id="categories"')
        for category in (self.men, self.women):
            self.assertContains(response, f'href="{category.get_absolute_url()}">{category.name}</a>')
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
