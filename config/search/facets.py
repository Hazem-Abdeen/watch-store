from oscar.apps.search.facets import *  # noqa: F401,F403
from oscar.apps.search.facets import base_sqs as oscar_base_sqs
from oscar.core.loading import get_model
from catalogue_import.visibility import with_storefront_image
from .query import StorefrontSearchQuerySet


def base_sqs(with_facets=True):
    # Current DB visibility filters results BEFORE pagination and facets. Index
    # all public canonical records so image changes need no bulk index rebuild.
    ids = list(with_storefront_image(get_model('catalogue', 'Product').objects.browsable()).values_list('pk', flat=True))
    # Autocomplete needs the same live visibility check, without facet counts.
    qs = StorefrontSearchQuerySet(query=oscar_base_sqs().query if with_facets else None)
    return qs.filter(django_id__in=ids) if ids else qs.none()
