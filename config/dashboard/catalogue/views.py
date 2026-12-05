from typing import cast

from django.apps import apps
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import OperationalError, transaction
from django.db.models import F, Q
from django.db.models.deletion import ProtectedError, RestrictedError
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect
from django.utils.translation import gettext as _
from oscar.apps.dashboard.catalogue import views as oscar_views
from oscar.core.loading import get_model
from oscar.views.decorators import check_permissions

from catalogue_import.models import CatalogueSource, ExcelCatalogueEntry
from config.search.signals import refresh_product_index
from .apps import CatalogueDashboardConfig
from .forms import ProductSearchForm


class ProductListView(oscar_views.ProductListView):
    form_class = ProductSearchForm

    def apply_search(self, queryset):
        queryset = super().apply_search(queryset)
        if not self.form.is_valid():
            return queryset.none()

        sku = self.form.cleaned_data.get('sku')
        if sku:
            queryset = queryset.filter(
                Q(stockrecords__partner_sku__icontains=sku)
                | Q(children__stockrecords__partner_sku__icontains=sku)
            )

        product_id = self.form.cleaned_data.get('product_id')
        if product_id:
            # Oscar lists parents, so searches for variants show their parent.
            queryset = queryset.filter(Q(pk=product_id) | Q(children__pk=product_id))

        return queryset.distinct()


class ProductDeletionBlocked(Exception):
    pass


class ProductDeleteView(oscar_views.ProductDeleteView):
    def can_unpublish(self):
        dashboard = cast(CatalogueDashboardConfig, apps.get_app_config('catalogue_dashboard'))
        return check_permissions(self.request.user, dashboard.get_permissions('catalogue-product-bulk-action'))

    def get_context_data(self, **kwargs):
        return super().get_context_data(can_unpublish=self.can_unpublish(), **kwargs)

    def post(self, request, *args, **kwargs):
        action = request.POST.get('action', 'delete')  # Oscar's delete confirmation posts an empty form.
        if action == 'delete':
            return super().post(request, *args, **kwargs)
        if action != 'unpublish':
            return HttpResponseBadRequest(_('Unknown product action.'))
        if not self.can_unpublish():
            raise PermissionDenied
        self.object = self.get_object()
        self.get_queryset().filter(pk=self.object.pk).update(is_public=False)
        refresh_product_index([self.object.pk])
        messages.success(request, _("Unpublished '%s'.") % self.object.get_title())
        return redirect('dashboard:catalogue-product-list')

    def prepare_deletion(self, product):
        # Lock the family root first so new variants and other last-child deletions
        # serialize with Oscar's parent-to-standalone conversion.
        locked = self.model.objects.select_for_update(nowait=True)
        root_id = product.parent_id or product.pk
        get_object_or_404(locked, pk=root_id)
        family = dict(locked.filter(Q(pk=product.pk) | Q(parent_id=product.pk))
                      .order_by('pk').values_list('pk', 'parent_id'))
        if product.pk not in family or family[product.pk] != product.parent_id:
            raise ProductDeletionBlocked(_('The product family changed. Reload before deleting.'))
        if self.model.objects.filter(parent_id__in=family).exclude(pk__in=family).exists():
            raise ProductDeletionBlocked(_('A variant has variants of its own. Review the product family before deleting.'))

        stocks = get_model('partner', 'StockRecord').objects.filter(product_id__in=family)
        # Checkout can already hold a stock lock while committing its order links.
        allocations = dict(stocks.select_for_update(nowait=True).order_by('pk').values_list('pk', 'num_allocated'))
        if not self.request.user.is_staff and stocks.exclude(partner__users=self.request.user).exists():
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

    def delete(self, request, *args, **kwargs):
        self.object = self.get_object()  # Keep Oscar's partner-scoped lookup.
        try:
            with transaction.atomic():
                product_ids = self.prepare_deletion(self.object)
                response = super().delete(request, *args, **kwargs)
                refresh_product_index(product_ids)
        except ProductDeletionBlocked as exc:
            reason = str(exc)
        except (ProtectedError, RestrictedError):
            reason = _('Another record still depends on this product or its stock records.')
        except OperationalError as exc:
            cause = exc.__cause__
            if (getattr(cause, 'sqlstate', None) not in ('55P03', '40P01')
                    and not getattr(cause, 'sqlite_errorname', '').startswith(('SQLITE_BUSY', 'SQLITE_LOCKED'))):
                raise
            reason = _('Another transaction is updating the catalogue or stock. Please try again.')
        else:
            return response
        messages.error(request, _("Cannot delete '%(title)s'. %(reason)s") % {
            'title': self.object.get_title(), 'reason': reason,
        })
        return self.render_to_response(self.get_context_data(deletion_blocked=True))


class ProductCreateUpdateView(oscar_views.ProductCreateUpdateView):
    def forms_valid(self, form, formsets):
        response = super().forms_valid(form, formsets)
        if 'is_public' in form.changed_data:
            refresh_product_index([self.object.pk])
        return response


class ProductBulkActionConfirmView(oscar_views.ProductBulkActionConfirmView):
    def execute_action(self, request, form):
        super().execute_action(request, form)
        if self._action in ('make_products_public', 'make_products_non_public'):
            refresh_product_index(self.get_objects(form).values_list('pk', flat=True))
