from django.db import transaction
from django.db.models import Q
from django.db.models.signals import post_save
from django.dispatch import receiver
from haystack import connections
from oscar.core.loading import get_model

Product = get_model('catalogue', 'Product')


def refresh_product_index(product_ids):
    """Reconcile the affected documents with committed catalogue visibility."""
    product_ids = set(product_ids)

    def update():
        # A visible variant's SKU is indexed on its parent. Older image saves
        # could also have written an individual document for a child.
        affected = product_ids.copy()
        family = Product.objects.filter(Q(pk__in=product_ids) | Q(parent_id__in=product_ids))
        for pk, parent_id in family.values_list('pk', 'parent_id'):
            affected.add(pk)
            if parent_id:
                affected.add(parent_id)
        index = connections['default'].get_unified_index().get_index(Product)
        browsable = index.index_queryset().in_bulk(affected)
        for pk in affected.difference(browsable):
            index.remove_object(Product(pk=pk))
        for product in browsable.values():
            index.update_object(product)

    transaction.on_commit(update, robust=True)


@receiver(post_save, sender=get_model('catalogue', 'ProductImage'), dispatch_uid='storefront_image_search_update')
def image_saved(sender, instance, raw=False, **kwargs):
    if not raw:  # Transfers rebuild after the complete import.
        refresh_product_index([instance.product_id])
