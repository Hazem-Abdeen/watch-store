"""Brand collections and live gender options in at most three database queries."""
from urllib.parse import urlencode

from django import template
from django.db.models import Q
from django.utils.translation import gettext_lazy as _
from oscar.core.loading import get_model

from config.catalogue.gender import GENDER_CHOICES, gender_products
from homepage.brands import BRANDS_ROOT_SLUG

register = template.Library()


@register.simple_tag
def brand_navigation(category=None):
    Category = get_model('catalogue', 'Category')
    categories = list(Category.objects.filter(
        Q(depth__lte=2) | Q(depth=3, slug__in=('jewellery-accessories', 'accessories'),
                            is_public=True, ancestors_are_public=True, exclude_from_menu=False),
    ).order_by('path'))
    roots = {c.slug: c for c in categories if c.depth == 1 and c.is_public and not c.exclude_from_menu}
    direct = {slug: roots[slug].get_absolute_url() for slug in ('men', 'women', 'accessories') if slug in roots}
    current = next((slug for slug, c in roots.items() if category and category.path.startswith(c.path)
                    and (slug in direct or slug == BRANDS_ROOT_SLUG)), None)
    menu = {'direct': direct, 'current': current, 'brands': [], 'url': None}
    root = roots.get(BRANDS_ROOT_SLUG)
    if root is None:
        return menu
    brands = sorted((c for c in categories if c.depth == 2 and c.path.startswith(root.path)
                     and c.is_public and c.ancestors_are_public and not c.exclude_from_menu),
                    key=lambda c: (c.name.casefold(), c.pk))
    accessories_by_brand = {
        c.path[:-Category.steplen]: c for c in categories if c.depth == 3
    }
    # A watch can be assigned to a brand or any of its collection descendants.
    # Read the distinct brand paths for each gender in bulk, never per brand.
    paths_by_gender = {
        gender: set(gender_products(gender).filter(categories__path__startswith=root.path)
                    .order_by().values_list('categories__path', flat=True).distinct())
        for gender, _label in GENDER_CHOICES
    } if brands else {}
    result = []
    for brand in brands:
        url = brand._get_absolute_url(parent_slug=root.slug)
        links = [{'name': label, 'url': f'{url}?{urlencode({"gender": gender})}'}
                   for gender, label in GENDER_CHOICES
                   if any(path.startswith(brand.path) for path in paths_by_gender[gender])]
        accessories = accessories_by_brand.get(brand.path)
        if accessories:
            links.append({
                'name': _('Accessories'),
                'url': accessories._get_absolute_url(parent_slug=brand.get_full_slug(parent_slug=root.slug)),
                'current': accessories.pk == getattr(category, 'pk', None),
            })
        result.append({'name': brand.name, 'pk': brand.pk, 'url': url, 'collections': links})
    return {**menu, 'brands': result, 'url': root.get_absolute_url()}
