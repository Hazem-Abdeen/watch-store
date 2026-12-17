from django.http import Http404
from django.utils.deprecation import MiddlewareMixin

from config.dashboard.catalogue.models import ProductCopy


class PrivateCopyMiddleware(MiddlewareMixin):
    """Oscar's direct basket, alert and wishlist lookups bypass the public catalogue."""

    product_keys = {
        'basket:add': 'pk',
        'customer:alert-create': 'pk',
        'customer:wishlists-add-product': 'product_pk',
        'customer:wishlists-create-with-product': 'product_pk',
    }

    def process_view(self, request, view_func, view_args, view_kwargs):
        key = self.product_keys.get(request.resolver_match.view_name)
        if key and ProductCopy.objects.filter(product_id=view_kwargs[key], pending=True).exists():
            raise Http404
