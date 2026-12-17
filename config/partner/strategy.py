"""Staff-controlled availability without fabricated inventory quantities."""
from collections import Counter
from functools import cached_property

from django.conf import settings
from django.utils.translation import gettext as _
from oscar.apps.partner.availability import Available, Unavailable
from oscar.apps.partner.strategy import Default as OscarDefault
from oscar.apps.partner.strategy import Selector as OscarSelector


class AvailableToOrder(Available):
    code = 'available_to_order'
    message = 'Available to order; availability confirmed before dispatch'

    @property
    def order_limit(self):
        return settings.ABDEEN_AVAILABILITY_ONLY_MAX_QUANTITY

    @property
    def limit_message(self):
        return _('You can purchase up to %(limit)d units of this product per order. '
                 'For larger quantities, please contact us.') % {'limit': self.order_limit}

    def is_purchase_permitted(self, quantity):
        if quantity > self.order_limit:
            return False, self.limit_message
        return super().is_purchase_permitted(quantity)


def manual_product_totals(lines):
    totals = Counter()
    for line in lines:
        if line.stockrecord and line.stockrecord.availability_only:
            totals[line.product_id] += line.quantity
    return totals


def basket_quantity_error(lines):
    totals = manual_product_totals(lines)
    policy = AvailableToOrder()
    permitted, reason = policy.is_purchase_permitted(max(totals.values(), default=0))
    return None if permitted else reason


class Default(OscarDefault):
    @cached_property
    def _pending_copy_ids(self):
        # Oscar shares a strategy across the request. Only a private product
        # needs this lookup, even if a basket contains several unpublished lines.
        from config.dashboard.catalogue.models import ProductCopy
        return set(ProductCopy.objects.filter(pending=True).values_list('product_id', flat=True))

    def availability_policy(self, product, stockrecord):
        if not product.is_public and product.pk in self._pending_copy_ids:
            return Unavailable()
        if stockrecord and stockrecord.availability_only:
            return AvailableToOrder() if stockrecord.is_available else Unavailable()
        return super().availability_policy(product, stockrecord)


class Selector(OscarSelector):
    def strategy(self, request=None, user=None, **kwargs):
        return Default(request)
