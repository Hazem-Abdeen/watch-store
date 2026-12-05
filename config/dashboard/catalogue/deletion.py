from django.db import OperationalError, transaction
from django.db.models import F, Q
from django.db.models.deletion import ProtectedError, RestrictedError
from django.utils.translation import gettext as _
from oscar.core.loading import get_model

from catalogue_import.models import CatalogueSource, ExcelCatalogueEntry
from config.search.signals import refresh_product_index

Product = get_model('catalogue', 'Product')


class ProductDeletionBlocked(Exception):
    pass


def prepare_deletion(product, user):
    # Lock the family root first so new variants and other last-child deletions
    # serialize with Oscar's parent-to-standalone conversion.
    locked = Product.objects.select_for_update(nowait=True)
    root_id = product.parent_id or product.pk
    if not locked.filter(pk=root_id).exists():
        raise ProductDeletionBlocked(_('The product is no longer available.'))
    family = dict(locked.filter(Q(pk=product.pk) | Q(parent_id=product.pk))
                  .order_by('pk').values_list('pk', 'parent_id'))
    if product.pk not in family or family[product.pk] != product.parent_id:
        raise ProductDeletionBlocked(_('The product family changed. Reload before deleting.'))
    if Product.objects.filter(parent_id__in=family).exclude(pk__in=family).exists():
        raise ProductDeletionBlocked(_('A variant has variants of its own. Review the product family before deleting.'))

    stocks = get_model('partner', 'StockRecord').objects.filter(product_id__in=family)
    # Checkout can already hold a stock lock while committing its order links.
    allocations = dict(stocks.select_for_update(nowait=True).order_by('pk').values_list('pk', 'num_allocated'))
    if not user.is_staff and stocks.exclude(partner__users=user).exists():
        raise ProductDeletionBlocked(_('This product or one of its variants has stock managed by another partner.'))

    # Both order links are nullable. Either link, or the basket retained by
    # a historical order, must survive even after an allocation was fulfilled.
    lines = Q(product_id__in=family) | Q(stockrecord_id__in=allocations)
    if (get_model('order', 'Line').objects.filter(lines).exists()
            or get_model('basket', 'Line').objects.filter(lines, basket__order__isnull=False).exists()):
        raise ProductDeletionBlocked(_('This product or one of its variants is linked to an order.'))
    if any(allocations.values()):
        raise ProductDeletionBlocked(_('This product or one of its variants has allocated stock.'))

    # Remove only mappings whose product and stock record agree. A conflicting
    # mapping stays protected and the transaction rolls back. Oscar cascades
    # the stock records, catalogue memberships and other owned rows itself.
    for mapping in (ExcelCatalogueEntry, CatalogueSource):
        mapping.objects.filter(product_id__in=family, stockrecord__product_id=F('product_id')).delete()
    return {*family, root_id}


def delete_product(product, user, queryset):
    """Delete one product atomically after checking its family and current access."""
    try:
        with transaction.atomic():
            product_ids = prepare_deletion(product, user)
            # Recheck partner visibility after taking the catalogue and stock locks.
            current = queryset.filter(pk=product.pk).first()
            if current is None:
                raise ProductDeletionBlocked(_('The product is no longer available.'))
            parent = current.parent if current.is_child else None
            current.delete()
            if parent and not parent.children.exists():
                parent.structure = Product.STANDALONE
                parent.save()
            refresh_product_index(product_ids)
    except (ProtectedError, RestrictedError) as exc:
        raise ProductDeletionBlocked(_('Another record still depends on this product or its stock records.')) from exc
    except OperationalError as exc:
        cause = exc.__cause__
        if (getattr(cause, 'sqlstate', None) not in ('55P03', '40P01')
                and not getattr(cause, 'sqlite_errorname', '').startswith(('SQLITE_BUSY', 'SQLITE_LOCKED'))):
            raise
        raise ProductDeletionBlocked(_('Another transaction is updating the catalogue or stock. Please try again.')) from exc
