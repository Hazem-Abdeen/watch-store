from django.core.paginator import Paginator
from oscar.apps.dashboard.catalogue.tables import ProductTable as OscarProductTable


class ProductTable(OscarProductTable):
    page_sizes = (20, 50, 100)

    class Meta(OscarProductTable.Meta):
        template_name = 'oscar/dashboard/catalogue/product_table.html'

    def paginate(self, paginator_class=Paginator, per_page=None, page=1, *args, **kwargs):
        if per_page not in self.page_sizes:
            per_page = self.page_sizes[0]
        return super().paginate(paginator_class, per_page, page, *args, **kwargs)
