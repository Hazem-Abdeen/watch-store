from oscar.apps.search.forms import *  # noqa: F401,F403
from oscar.apps.search.forms import SearchForm as OscarSearchForm
from oscar.apps.search.forms import BrowseCategoryForm as OscarBrowseCategoryForm
from oscar.apps.search.forms import CategoryForm as OscarCategoryForm
from django import forms
from django.utils.translation import gettext_lazy as _

from config.catalogue.gender import GENDER_CHOICES, gender_products


class NoHiddenSuggestions:
    def get_suggestion(self):
        # Spelling dictionaries may contain titles hidden by the live filter.
        return None


class SearchForm(NoHiddenSuggestions, OscarSearchForm):
    pass


class CatalogueOrderingForm(NoHiddenSuggestions, OscarSearchForm):
    FEATURED = 'featured'
    SORT_BY_CHOICES = (
        (FEATURED, _('Featured')),
        (OscarSearchForm.NEWEST, _('Newest arrivals')),
        (OscarSearchForm.PRICE_LOW_TO_HIGH, _('Price: Low to High')),
        (OscarSearchForm.PRICE_HIGH_TO_LOW, _('Price: High to Low')),
        (OscarSearchForm.TITLE_A_TO_Z, _('Name: A–Z')),
        (OscarSearchForm.TITLE_Z_TO_A, _('Name: Z–A')),
    )
    # Oscar accepts a single sort field. Apply the complete ordering once,
    # after its search and facet filters, since Haystack's order_by appends.
    SORT_BY_MAP = {}
    orderings = {
        OscarSearchForm.NEWEST: ('-date_created', '-django_id'),
        OscarSearchForm.PRICE_LOW_TO_HIGH: ('price', 'django_id'),
        OscarSearchForm.PRICE_HIGH_TO_LOW: ('-has_price', '-price', '-django_id'),
        OscarSearchForm.TITLE_A_TO_Z: ('title_sort', 'django_id'),
        OscarSearchForm.TITLE_Z_TO_A: ('-title_sort', '-django_id'),
    }
    sort_by = forms.ChoiceField(label=_('Sort by'), choices=SORT_BY_CHOICES,
                                initial=FEATURED, required=False)
    featured_ordering = ('date_created', 'django_id')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Previously bookmarked sort values should still open the same listing.
        if self.is_bound and self.data.get('sort_by') not in dict(self.SORT_BY_CHOICES):
            data = self.data.copy()
            data['sort_by'] = self.FEATURED
            self.data = data

    def search(self):
        results = super().search()
        if not self.is_valid():
            return results.none()
        if self.load_all:
            # Haystack normally only bulk-loads objects for a non-empty q.
            results = results.load_all()
        ordering = self.orderings.get(self.cleaned_data['sort_by'], self.featured_ordering)
        return results.order_by(*ordering)


class BrowseCategoryForm(CatalogueOrderingForm, OscarBrowseCategoryForm):
    pass


class CategoryForm(CatalogueOrderingForm, OscarCategoryForm):
    gender = forms.ChoiceField(choices=GENDER_CHOICES, required=False)

    def __init__(self, *args, watch_first=False, watch_first_all_sorts=False, **kwargs):
        super().__init__(*args, **kwargs)
        if watch_first:
            self.featured_ordering = ('watch_rank', *self.featured_ordering)
        if watch_first_all_sorts:
            # Haystack's Whoosh backend requires every key to use the same direction.
            self.orderings = {
                sort: (('-is_watch' if fields[0].startswith('-') else 'watch_rank'), *fields)
                for sort, fields in self.orderings.items()
            }

    def search(self):
        sqs = super().search()
        if not self.is_valid():
            return sqs.none()
        # Oscar already applies this restriction for an empty text query.
        if self.cleaned_data['q']:
            sqs = sqs.filter(category__in=list(self.categories.values_list('pk', flat=True)))
        if not self.cleaned_data['gender']:
            return sqs
        ids = list(gender_products(self.cleaned_data['gender']).filter(
            categories__in=self.categories,
        ).order_by().values_list('pk', flat=True).distinct())
        return sqs.filter(django_id__in=ids) if ids else sqs.none()
