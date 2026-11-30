"""Image visibility is a customer query rule, independent of publication/stock."""
from django.db.models import Exists, OuterRef
from oscar.core.loading import get_model


def storefront_images():
    return get_model('catalogue', 'ProductImage').objects.exclude(
        original='',
    ).exclude(original__isnull=True).exclude(
        original__iregex=r'(^|/)(image_not_found\.[^/]+|watch-placeholder\.[^/]+)$',
    )


def with_storefront_image(queryset):
    return queryset.filter(Exists(storefront_images().filter(product_id=OuterRef('pk'))))
