from haystack import indexes
from oscar.apps.search import search_indexes


class ProductIndex(search_indexes.ProductIndex):
    watch_rank = indexes.IntegerField()
    is_watch = indexes.BooleanField()
    title_sort = indexes.CharField()
    has_price = indexes.BooleanField()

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
