from django.urls import path
from oscar.apps.dashboard.catalogue.apps import CatalogueDashboardConfig as OscarCatalogueDashboardConfig


class CatalogueDashboardConfig(OscarCatalogueDashboardConfig):
    name = 'config.dashboard.catalogue'

    def configure_permissions(self):
        super().configure_permissions()
        self.permissions_map['catalogue-product-duplicate'] = self.permissions_map['catalogue-product']
        self.permissions_map['catalogue-product-bulk-delete'] = self.permissions_map['catalogue-product-delete']

    def get_urls(self):
        from .views import ProductBulkDeleteView, duplicate

        urls = [
            path('products/bulk-delete/', ProductBulkDeleteView.as_view(), name='catalogue-product-bulk-delete'),
            path('products/<int:pk>/duplicate/', duplicate, name='catalogue-product-duplicate'),
        ]
        return self.post_process_urls(urls) + super().get_urls()
