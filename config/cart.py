"""Oscar basket hooks for operations that can change several lines at once."""
from django import forms
from django.contrib import messages
from django.db import connection, transaction
from django.db.models import prefetch_related_objects
from django.shortcuts import redirect
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from oscar.apps.basket.forms import BasketLineForm as OscarLineForm
from oscar.apps.basket.formsets import BaseBasketLineFormSet
from oscar.apps.basket.middleware import BasketMiddleware as OscarBasketMiddleware
from oscar.apps.basket.views import BasketView as OscarBasketView, SavedView as OscarSavedView
from oscar.apps.customer.views import OrderDetailView as OscarOrderDetailView
from oscar.core.loading import get_model

from config.partner.strategy import AvailableToOrder, basket_quantity_error, manual_product_totals

Basket = get_model('basket', 'Basket')


class BasketLineForm(OscarLineForm):
    @property
    def can_increment(self):
        try:
            quantity = self.instance.quantity + 1
            self.check_max_allowed_quantity(quantity)
            self.check_permission(quantity)
        except forms.ValidationError:
            return False
        return True

    def check_max_allowed_quantity(self, qty):
        line = self.instance
        if not line.stockrecord or not line.stockrecord.availability_only:
            return super().check_max_allowed_quantity(qty)
        # Keep Oscar's basket-wide threshold. Its tracked-stock error formatter
        # requires num_available, which manual inventory deliberately lacks.
        allowed, reason = line.basket.is_quantity_allowed(qty - line.quantity)
        if not allowed:
            raise forms.ValidationError(reason)


class BasketLineFormSet(BaseBasketLineFormSet):
    def clean(self):
        super().clean()
        # Project edits onto persisted rows, including rows omitted from POST.
        # ModelForm.clean has already updated the in-memory line instances.
        edits = {}
        for form in self.forms_with_instances:
            line = form.instance
            if not line.stockrecord or not line.stockrecord.availability_only or form.errors:
                continue
            if line.pk in edits:
                if not self._should_delete_form(form):
                    form.add_error('quantity', 'Please submit each basket line only once.')
                continue
            quantity = 0 if self._should_delete_form(form) else form.cleaned_data['quantity']
            edits[line.pk] = (form, quantity - form.initial['quantity'])
        if not edits:
            return
        totals = manual_product_totals(self.get_queryset().all())
        for form, delta in edits.values():
            totals[form.instance.product_id] += delta
        for form, delta in edits.values():
            if delta > 0:
                allowed, reason = AvailableToOrder().is_purchase_permitted(totals[form.instance.product_id])
                if not allowed:
                    form.add_error('quantity', reason)


class BasketView(OscarBasketView):
    form_class = BasketLineForm
    formset_class = BasketLineFormSet


@method_decorator(never_cache, name='dispatch')
class CartDrawerView(BasketView):
    http_method_names = ['get', 'head', 'options']
    template_name = 'oscar/basket/partials/drawer_content.html'


class SavedView(OscarSavedView):
    def formset_valid(self, formset):
        totals = manual_product_totals(self.request.basket.all_lines())
        for form in formset:
            line = form.instance
            if form.cleaned_data.get('move_to_basket') and line.stockrecord and line.stockrecord.availability_only:
                totals[line.product_id] += line.quantity
                policy = self.request.strategy.availability_policy(line.product, line.stockrecord)
                allowed, reason = policy.is_purchase_permitted(totals[line.product_id])
                if not allowed:
                    messages.error(self.request, reason)
                    return redirect('basket:summary')
        return super().formset_valid(formset)


class OrderDetailView(OscarOrderDetailView):
    def get_context_data(self, **kwargs):
        prefetch_related_objects(
            [self.object], 'lines__product__images', 'lines__product__parent__images',
            'lines__attributes__option', 'shipping_events__event_type',
        )
        return super().get_context_data(**kwargs)

    def do_reorder(self, order):
        # Oscar checks all order lines before it adds any of them. Include
        # earlier option lines in the same reorder in the permission check.
        totals = manual_product_totals(self.request.basket.all_lines())
        for line in order.lines.select_related("product"):
            if not line.product_id:
                continue
            policy = self.request.strategy.fetch_for_product(line.product).availability
            if not isinstance(policy, AvailableToOrder):
                continue
            totals[line.product_id] += line.quantity
            allowed, reason = policy.is_purchase_permitted(totals[line.product_id])
            if not allowed:
                messages.warning(self.request, reason)
                self.response = redirect("basket:summary")
                return
        super().do_reorder(order)


class MergeRejected(Exception):
    def __init__(self, master, slave, reason):
        self.master = master
        self.slave = slave
        super().__init__(reason)


class BasketMiddleware(OscarBasketMiddleware):
    def __call__(self, request):
        # Oscar's strategy reads request.user, which would vary discovery documents by cookie.
        if request.path_info in ('/llms.txt', '/.well-known/ard.json'):
            return self.get_response(request)
        return super().__call__(request)

    def merge_baskets(self, master, slave):
        # Let Oscar decide which line quantities survive a merge. Validate the
        # actual result in a savepoint so a rejected merge preserves both bags.
        with transaction.atomic():
            open_ids = set(Basket.open.select_for_update().filter(
                pk__in=(master.pk, slave.pk)).order_by('pk').values_list('pk', flat=True))
            if master.pk not in open_ids:
                # Checkout claimed the account basket. Repeat Oscar's lookup
                # before it marks the guest cookie for deletion.
                raise Basket.DoesNotExist
            if slave.pk not in open_ids:
                return
            if slave.lines.filter(stockrecord__availability_only=True, stockrecord__is_available=False).exists():
                raise MergeRejected(master, slave, "This item is no longer available to order.")
            super().merge_baskets(master, slave)
            error = basket_quantity_error(master.all_lines())
            if error:
                raise MergeRejected(master, slave, error)

    def get_cookie_basket(self, cookie_key, request, manager):
        basket = super().get_cookie_basket(cookie_key, request, manager)
        if basket and request.user.is_authenticated and request.session.get('unmerged_guest_basket') == basket.pk:
            return None
        return basket

    def get_basket(self, request):
        if request._basket_cache is not None:
            return request._basket_cache
        try:
            basket = super().get_basket(request)
        except Basket.DoesNotExist:
            return self.get_basket(request)
        except MergeRejected as error:
            basket = error.master
            basket.reset_offer_applications()
            messages.warning(request, f'{error} Your previous basket was kept separate. Sign out to adjust it before signing in again.')
            if error.slave.owner_id is None:
                request.session['unmerged_guest_basket'] = error.slave.pk
        # Basket POST views run under ATOMIC_REQUESTS. Serialize edits before
        # Oscar loads lines, applies offers and validates the requested changes.
        if request.method == 'POST' and basket.pk and connection.in_atomic_block:
            current = Basket.open.select_for_update().filter(pk=basket.pk).first()
            if current is None:
                request._basket_cache = None
                return self.get_basket(request)
            basket = current
        request._basket_cache = basket
        return basket
