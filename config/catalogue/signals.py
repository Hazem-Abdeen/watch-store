import logging
from functools import partial

from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver
from oscar.core.loading import get_model

from catalogue_import.visibility import PLACEHOLDER
from .product_images import optimize

logger = logging.getLogger(__name__)


def _generate(original):
    try:
        optimize(original)
    except Exception:
        # Image bytes and decoder/storage errors are outside our control. The
        # catalogue save has committed and its original is still the fallback.
        logger.exception('Could not optimize catalogue image %s', original.name)


@receiver(post_save, sender=get_model('catalogue', 'ProductImage'), dispatch_uid='abdeen_product_previews')
def generate_product_previews(instance, using, update_fields=None, **kwargs):
    if (instance.original and not PLACEHOLDER.search(instance.original.name)
            and (update_fields is None or 'original' in update_fields)):
        # Raw transfer imports have already staged the originals. No DB reads
        # or writes are needed, including for shared Excel image references.
        transaction.on_commit(partial(_generate, instance.original), using=using, robust=True)
