"""Image visibility is a customer query rule, independent of publication/stock."""
import re

from django.db.models import Exists, OuterRef
from oscar.core.loading import get_model


PLACEHOLDER = re.compile(r'(^|/)(image_not_found\.[^/]+|watch-placeholder\.[^/]+)$', re.IGNORECASE)


def storefront_images():
    return get_model('catalogue', 'ProductImage').objects.exclude(
        original='',
    ).exclude(original__isnull=True).exclude(
        original__iregex=PLACEHOLDER.pattern,
    )


def with_storefront_image(queryset):
    return queryset.filter(Exists(storefront_images().filter(product_id=OuterRef('pk'))))


def storefront_listing_products():
    return with_storefront_image(get_model('catalogue', 'Product').objects.browsable())


def assigned_storefront_categories():
    """Public categories with direct assignments, independent of search and filters."""
    return get_model('catalogue', 'Category').objects.browsable().filter(
        Exists(storefront_listing_products().filter(categories=OuterRef('pk'))),
    )
