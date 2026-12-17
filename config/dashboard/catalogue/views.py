import logging
from typing import cast
from urllib.parse import urlencode
from uuid import UUID

from django import forms
from django.apps import apps
from django.contrib import messages
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponseBadRequest, QueryDict
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.translation import gettext as _, gettext_lazy, ngettext
from django.views.decorators.http import require_POST
from oscar.apps.dashboard.catalogue import views as oscar_views
from oscar.core.loading import get_model
from oscar.views.decorators import check_permissions
from oscar.views.generic import IntermediateBulkAction, IntermediateBulkActionView

from config.search.signals import refresh_product_index
from .apps import CatalogueDashboardConfig
from .deletion import ProductDeletionBlocked, delete_product
from .duplication import CopyError, duplicate_product, validate_publication
from .forms import ProductSearchForm
from .models import ProductCopy

logger = logging.getLogger(__name__)


@transaction.non_atomic_requests
@require_POST
def duplicate(request, pk):
    try:
        token = signing.TimestampSigner(salt=f'copy:{request.user.pk}:{pk}')
        request_id = UUID(token.unsign(request.POST.get('token', ''), max_age=3600))
    except (signing.BadSignature, ValueError):
        messages.error(request, _('Please reload the product list and try again.'))
        return redirect('dashboard:catalogue-product-list')
    try:
        product, created = duplicate_product(pk, request.user, request_id)
    except PermissionDenied:
        raise
    except Exception as exc:
        logger.exception('Failed to duplicate product %s for user %s', pk, request.user.pk)
        messages.error(request, str(exc) if isinstance(exc, CopyError) else
                       _('Could not duplicate this product. Reload and try again or contact support.'))
        return redirect('dashboard:catalogue-product-list')
    if created:
        messages.success(request, _('Product duplicated successfully. Review the product details, '
                                    'update the SKU and UPC, and publish when ready.'))
    return redirect('dashboard:catalogue-product', pk=product.pk)


class DeleteConfirmationForm(forms.Form):
    confirm = forms.BooleanField()


class DeleteProductsAction(IntermediateBulkAction):
    label = gettext_lazy('Delete selected products')
    template = 'oscar/dashboard/catalogue/bulk_delete.html'
    form_class = DeleteConfirmationForm


delete_actions = {'delete_products': DeleteProductsAction()}


def product_list_return_url(request):
    url = reverse('dashboard:catalogue-product-list')
    query = request.GET.get('return_query')
    if query is None:
        return url
    query = QueryDict(query).urlencode()
    return f'{url}{"?" + query if query else ""}#product-results'


class ProductListView(oscar_views.ProductListView):
    form_class = ProductSearchForm

    @property
    def intermediate_actions(self):
        actions = super().intermediate_actions
        dashboard = cast(CatalogueDashboardConfig, apps.get_app_config('catalogue_dashboard'))
        if check_permissions(self.request.user, dashboard.get_permissions('catalogue-product-delete')):
            return {**actions, **delete_actions}
        return actions

    def get_intermediate_url(self, request, action):
        if action in delete_actions:
            return reverse('dashboard:catalogue-product-bulk-delete')
        return super().get_intermediate_url(request, action)

    def _handle_intermediate_action(self, request, action, *args, **kwargs):
        response = super()._handle_intermediate_action(request, action, *args, **kwargs)
        location = response.get('Location', '')
        if action in delete_actions and location.startswith(self.get_intermediate_url(request, action) + '?'):
            response['Location'] = f'{location}&{urlencode({"return_query": request.GET.urlencode()})}'
        return response

    def get_table_pagination(self, table):
        return {'per_page': table.page_sizes[0]}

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

        brand = self.form.cleaned_data.get('brand')
        if brand:
            queryset = queryset.filter(
                Q(categories__path__startswith=brand.path)
                | Q(children__categories__path__startswith=brand.path)
            )

        return queryset.distinct()


class ProductDeleteView(oscar_views.ProductDeleteView):
    def can_unpublish(self):
        dashboard = cast(CatalogueDashboardConfig, apps.get_app_config('catalogue_dashboard'))
        return check_permissions(self.request.user, dashboard.get_permissions('catalogue-product-bulk-action'))

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            can_unpublish=self.can_unpublish(), return_url=product_list_return_url(self.request), **kwargs,
        )

    def get_success_url(self):
        url = super().get_success_url()
        return url if self.object.is_child else product_list_return_url(self.request)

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
        return redirect(product_list_return_url(request))

    def delete(self, request, *args, **kwargs):
        self.object = self.get_object()
        try:
            delete_product(self.object, request.user, self.get_queryset())
        except ProductDeletionBlocked as exc:
            messages.error(request, _("Cannot delete '%(title)s'. %(reason)s") % {
                'title': self.object.get_title(), 'reason': str(exc),
            })
            return self.render_to_response(self.get_context_data(deletion_blocked=True))
        return redirect(self.get_success_url())


class ProductCreateUpdateView(oscar_views.ProductCreateUpdateView):
    def get_object(self, queryset=None):
        product = super().get_object(queryset)
        self.pending_copy = bool(product and not product.is_public and
                                 ProductCopy.objects.filter(product=product, pending=True).exists())
        if self.creating and self.parent and ProductCopy.objects.filter(product=self.parent, pending=True).exists():
            raise PermissionDenied
        return product

    def get_context_data(self, **kwargs):
        return super().get_context_data(pending_copy=self.pending_copy, **kwargs)

    def clean(self, form, formsets):
        if not self.pending_copy:
            return super().clean(form, formsets)
        if not form.instance.is_standalone:
            form.add_error(None, _('Save this copy as a standalone product.'))
            return False
        if form.cleaned_data.get('is_public') and form.is_valid() and formsets['stockrecord_formset'].is_valid():
            return validate_publication(form, formsets['stockrecord_formset'],
                                        self.request.POST.get('availability_reviewed') == 'on')
        return True

    def forms_valid(self, form, formsets):
        if self.pending_copy and 'slug' not in form.changed_data and 'title' in form.changed_data:
            form.instance.slug = ''  # Oscar generates the canonical slug from the new title.
        response = super().forms_valid(form, formsets)
        if self.pending_copy and self.object.is_public:
            ProductCopy.objects.filter(product=self.object).update(pending=False)
        if 'is_public' in form.changed_data:
            refresh_product_index([self.object.pk])
        return response


class ProductBulkActionConfirmView(oscar_views.ProductBulkActionConfirmView):
    def execute_action(self, request, form):
        if self._action == 'make_products_public' and self.get_objects(form).filter(productcopy__pending=True).exists():
            messages.error(request, _('Nothing published. Open each unpublished copy and review it individually.'))
            return
        super().execute_action(request, form)
        if self._action in ('make_products_public', 'make_products_non_public'):
            refresh_product_index(self.get_objects(form).values_list('pk', flat=True))


class ProductBulkDeleteView(oscar_views.PartnerProductFilterMixin, IntermediateBulkActionView):
    intermediate_actions = delete_actions
    model = get_model('catalogue', 'Product')

    def get_cancel_url(self):
        return product_list_return_url(self.request)

    get_success_url = get_cancel_url

    def get_queryset(self):
        return self.filter_queryset(self.model.objects.browsable_dashboard())

    def get_context_data(self, form=None, **kwargs):
        products = self.get_queryset().in_bulk(self._selected_ids)
        return super().get_context_data(
            form=form, selection=[(pk, products.get(pk)) for pk in self._selected_ids], **kwargs,
        )

    def execute_action(self, request, form):
        queryset = self.get_queryset()
        products = queryset.in_bulk(self._selected_ids)
        deleted = 0
        for pk in self._selected_ids:
            product = products.get(pk)
            if product is None:
                messages.error(request, _('Cannot delete product #%(id)s. It is no longer available.') % {'id': pk})
                continue
            try:
                delete_product(product, request.user, queryset)
            except ProductDeletionBlocked as exc:
                messages.error(request, _("Cannot delete '%(title)s' (#%(id)s). %(reason)s") % {
                    'title': product.get_title(), 'id': pk, 'reason': str(exc),
                })
            else:
                deleted += 1
        if deleted:
            messages.success(request, ngettext('Deleted %d product.', 'Deleted %d products.', deleted) % deleted)
