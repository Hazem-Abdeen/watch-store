from oscar.apps.catalogue.views import *  # noqa: F401,F403
from django.core.paginator import InvalidPage
from django.http import Http404
from django.utils.functional import cached_property
from oscar.apps.catalogue.views import CatalogueView as OscarCatalogueView
from oscar.apps.catalogue.views import ProductDetailView as OscarProductDetailView
from oscar.apps.catalogue.views import ProductCategoryView as OscarProductCategoryView
from oscar.apps.search.views.base import BaseSearchView
from catalogue_import.visibility import assigned_storefront_categories, with_storefront_image
from catalogue_import.templatetags.storefront_tags import product_details
from config.catalogue.gender import GENDER_CHOICES
from homepage.brands import BRANDS_ROOT_SLUG


class StrictListingPagination(BaseSearchView):
    """Let a missing listing page reach Django's 404 handler outside Oscar's page-one redirect."""

    def paginate_queryset(self, queryset, page_size):
        values = self.request.GET.getlist('page')
        if values and (len(values) != 1 or not values[0].isascii() or not values[0].isdecimal()
                       or len(values[0]) > 9 or int(values[0]) < 1):
            raise InvalidPage('Invalid listing page.')
        try:
            return super().paginate_queryset(queryset, page_size)
        except Http404 as exc:
            raise InvalidPage('Listing page does not exist.') from exc

    def get(self, request, *args, **kwargs):
        try:
            return super().get(request, *args, **kwargs)
        except InvalidPage as exc:
            raise Http404 from exc


class CatalogueView(StrictListingPagination, OscarCatalogueView):
    pass


class ProductCategoryView(StrictListingPagination, OscarProductCategoryView):
    @cached_property
    def is_brand(self):
        return self.category.depth == 2 and self.category.get_parent().slug == BRANDS_ROOT_SLUG

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['watch_first'] = self.is_brand
        kwargs['watch_first_all_sorts'] = kwargs['watch_first'] and self.category.slug == 'guy-laroche'
        return kwargs

    def is_viewable(self, category, request):
        return request.user.is_staff or (category.is_public and category.ancestors_are_public)

    def form_invalid(self, form):
        # Haystack's invalid-form path otherwise has no queryset for facets.
        # Invalid gender choices must never fall back to unfiltered products.
        self.queryset = self.get_queryset().none()
        return self.render_to_response(self.get_context_data(
            form=form, query='', object_list=self.queryset,
        ))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['category_empty'] = not assigned_storefront_categories().filter(
            path__startswith=self.category.path,
        ).exists()
        form = context['form']
        gender = form.cleaned_data.get('gender', '') if form.is_valid() else ''
        context['brand_gender'] = gender
        genders: dict[str, str] = {value: label for value, label in GENDER_CHOICES}
        context['brand_gender_label'] = genders.get(gender, '')
        if self.is_brand:
            brand = self.category.name
            brand_watches = brand if brand.lower().endswith('watches') else f'{brand} watches'
            context['brand_watches'] = brand_watches
            context['watch_collection'] = f"{genders[gender]}'s {brand_watches}" if gender else brand_watches
            context['collection_intro'] = (
                f"Browse {brand_watches} for {gender} at Abdeen Watches." if gender
                else f"Explore {brand_watches} from Abdeen Watches in Aqaba."
            )
        elif self.category.depth == 1 and self.category.slug in genders and not gender:
            label = genders[self.category.slug]
            context['watch_collection'] = f"{label}'s watches"
            context['collection_intro'] = f"Shop {label.lower()}'s watches by brand at Abdeen Watches."
        return context


class ProductDetailView(OscarProductDetailView):
    def get_queryset(self):
        # Applies before redirects, including customer-site staff previews.
        return with_storefront_image(super().get_queryset())

    def redirect_if_necessary(self, current_path, product):
        # Oscar resolves canonical URLs before checking visibility. Do not disclose
        # a draft's slug, but retain Oscar's redirects for all other products.
        redirect = super().redirect_if_necessary(current_path, product)
        if redirect and not product.is_public and not self.request.user.is_staff:
            receipt = getattr(product, 'productcopy', None)
            if receipt and receipt.pending:
                raise Http404
        return redirect

    def get_context_data(self, **kwargs):
        self.object._prefetched_public_children = list(with_storefront_image(self.object.children.public()))
        return super().get_context_data(details=product_details(self.object), **kwargs)
