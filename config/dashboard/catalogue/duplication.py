"""Copy a saved standalone catalogue item and its owned media as one operation."""
import logging
from pathlib import PurePosixPath
from uuid import uuid4

from django.apps import apps
from django.core.exceptions import PermissionDenied
from django.db import transaction
from oscar.core.loading import get_model
from oscar.views.decorators import check_permissions

from catalogue_import.templatetags.storefront_tags import customer_attributes
from catalogue_import.visibility import PLACEHOLDER
from .models import ProductCopy

Product = get_model('catalogue', 'Product')
logger = logging.getLogger(__name__)


class CopyError(Exception):
    """Safe to show to the catalogue editor."""


def can_duplicate(product, user, partner_ids=None, stocks=None) -> bool:
    dashboard = apps.get_app_config('catalogue_dashboard')
    if not (product.is_standalone and product.product_class_id and not product.parent_id
            and user.is_active and all(check_permissions(user, dashboard.get_permissions(name))
                                       for name in ('catalogue-product', 'catalogue-product-create'))):
        return False
    if user.is_staff:
        return True
    # The table prefetches stock records. The service always rechecks membership.
    if partner_ids is None:
        partner_ids = set(user.partners.values_list('pk', flat=True))
    if stocks is None:
        stocks = product.stockrecords.all()
    owners = {row.partner_id for row in stocks}
    return bool(owners) and owners <= partner_ids


def temporary_id() -> str:
    return f'DRAFT-{uuid4().hex}'


def copy_file(source, target, written):
    try:
        original = PurePosixPath(source.name)
        # Keep placeholder basenames recognizable to storefront visibility filters.
        name = uuid4().hex + ('/' + original.name if PLACEHOLDER.search(source.name) else original.suffix)
        with source.storage.open(source.name, 'rb') as stream:
            target.save(name, stream, save=False)
            written.append((target.storage, target.name))
    except Exception as exc:
        raise CopyError('A source image or attachment could not be copied. Check the files and try again.') from exc


def copy_attributes(source, product, written):
    rows = source.attribute_values.select_related('attribute', 'entity_content_type').prefetch_related(
        'value_multi_option',
    )
    # Use the storefront's existing exclusions for legacy/import provenance.
    for old in customer_attributes(rows):
        if old.attribute.code.lower() in {'external_id', 'external_system_id'}:
            continue
        value = product.attribute_values.model(product=product, attribute=old.attribute)
        if old.type == 'entity':
            if old.entity_content_type and old.entity_content_type.app_label in {
                'auth', 'customer', 'address', 'basket', 'order', 'payment', 'wishlists', 'analytics',
                'reviews', 'catalogue_import', 'offer', 'voucher', 'admin', 'communication',
            }:
                continue
            value.entity_content_type_id = old.entity_content_type_id
            value.entity_object_id = old.entity_object_id
        elif old.type in ('file', 'image'):
            field = 'value_' + old.type
            if getattr(old, field):
                copy_file(getattr(old, field), getattr(value, field), written)
        elif old.type != 'multi_option':
            field = 'value_option_id' if old.type == 'option' else 'value_' + old.type
            setattr(value, field, getattr(old, field))
        value.save()
        if old.type == 'multi_option':
            value.value_multi_option.set(old.value_multi_option.all())


def duplicate_product(source_id, user, request_id):
    """Serialize retries on the source. Own the commit so commit errors also clean up files."""
    written = []
    try:
        with transaction.atomic(durable=True):
            source = Product.objects.select_for_update().get(pk=source_id)
            stocks = list(source.stockrecords.select_for_update().order_by('pk'))
            if not can_duplicate(source, user, stocks=stocks):
                raise PermissionDenied
            if source.children.exists():
                raise CopyError('Products with variants cannot be duplicated.')
            receipt = ProductCopy.objects.select_related('product').filter(request_id=request_id).first()
            if receipt:
                if not can_duplicate(receipt.product, user):
                    raise PermissionDenied
                return receipt.product, False

            product = Product.objects.create(
                title=source.title[:248] + ' (Copy)', upc=temporary_id(), is_public=False,
                product_class_id=source.product_class_id, structure=Product.STANDALONE,
                description=source.description, meta_title=source.meta_title,
                meta_description=source.meta_description, is_discountable=source.is_discountable,
            )
            ProductCopy.objects.create(product=product, request_id=request_id)
            product.categories.set(source.categories.all())
            product.product_options.set(source.product_options.all())
            copy_attributes(source, product, written)
            for stock in stocks:
                product.stockrecords.create(
                    partner_id=stock.partner_id, partner_sku=temporary_id(),
                    price=stock.price, regular_price=stock.regular_price, price_currency=stock.price_currency,
                    availability_only=stock.availability_only, is_available=stock.is_available,
                    num_in_stock=None if stock.availability_only else 0, num_allocated=0,
                    low_stock_threshold=stock.low_stock_threshold,
                )
            for image in source.images.order_by('display_order', 'pk'):
                new = product.images.model(product=product, caption=image.caption, display_order=image.display_order)
                copy_file(image.original, new.original, written)
                new.save()
            return product, True
    except Exception:
        for storage, name in written:
            try:
                storage.delete(name)
            except Exception:
                logger.exception('Failed to clean up copied file %s', name)
        raise


def validate_publication(form, stockset, reviewed):
    """Check even omitted stock rows (including rows hidden by partner filtering)."""
    def temporary(value):
        return not value or value.upper().startswith('DRAFT-')

    if temporary(form.cleaned_data.get('upc')):
        form.add_error('upc', 'Replace the temporary UPC before publishing.')
    saved = set(form.instance.stockrecords.values_list('pk', flat=True))
    submitted = {row.instance.pk for row in stockset.initial_forms}
    if saved != submitted:
        form.add_error(None, 'Review all stock records before publishing. Ask a manager if records are hidden.')
    active = [row for row in stockset if row.cleaned_data and not row.cleaned_data.get('DELETE')]
    if not active:
        form.add_error(None, 'Add a partner SKU before publishing.')
    for row in active:
        if temporary(row.cleaned_data.get('partner_sku')):
            row.add_error('partner_sku', 'Replace the temporary SKU before publishing.')
            form.add_error(None, 'Review the SKU in Stock and pricing.')
    if not reviewed:
        form.add_error(None, 'Confirm you have reviewed prices and availability before publishing.')
    return not form.errors
