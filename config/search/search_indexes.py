from haystack import indexes
from oscar.apps.search import search_indexes
from whoosh.analysis import NgramWordAnalyzer

from catalogue_import.templatetags.storefront_tags import customer_partner_sku, customer_reference
from catalogue_import.variants import MODEL_LABELS
from catalogue_import.visibility import with_storefront_image
from homepage.brands import brand_categories
from .query import search_tokens


class ProductIndex(search_indexes.ProductIndex):
    watch_rank = indexes.IntegerField()
    is_watch = indexes.BooleanField()
    title_sort = indexes.CharField()
    has_price = indexes.BooleanField()
    product_terms = indexes.CharField(analyzer=NgramWordAnalyzer(1, 32))

    def prepare_product_terms(self, obj):
        # A collection can be assigned below its brand in Oscar's category tree.
        paths = {c.path[:2 * c.steplen] for c in obj.get_categories() if c.depth >= 2}
        brands = brand_categories().browsable().filter(path__in=paths).values_list('name', flat=True)
        values = [obj.title, *brands]
        variants = with_storefront_image(obj.children.public()) if obj.is_parent else ()
        for product in (obj, *variants):
            identifiers = [customer_partner_sku(stock) for stock in product.stockrecords.all()]
            if customer_reference(product.upc):
                identifiers.append(product.upc)
            attributes = product.attribute_values.filter(
                attribute__code__in=MODEL_LABELS | {'brand'},
            ).select_related('attribute', 'value_option')
            for attribute in attributes:
                if attribute.attribute.code == 'brand':
                    values.append(str(attribute.value_as_text or ''))
                else:
                    identifiers.append(str(attribute.value_as_text or ''))
            # Model numbers and SKUs may also contain internal spaces.
            values.extend(''.join(search_tokens(value)) for value in identifiers)
        return ' '.join(search_tokens(' '.join(values)))

    def prepare(self, obj):
        data = super().prepare(obj)
        data['is_watch'] = data['product_class'].casefold() == 'watch'
        data['watch_rank'] = 0 if data['is_watch'] else 1
        data['title_sort'] = data['title'].strip().casefold()
        # In a descending Whoosh sort, missing prices would otherwise come first.
        data['has_price'] = data['price'] is not None
        return data

    def read_queryset(self, using=None):
        children = self.get_model().objects.public().select_related(
            'parent__product_class',
        ).prefetch_related('stockrecords')
        return (super().read_queryset(using).prefetch_browsable_categories()
                .prefetch_public_children(queryset=children))
