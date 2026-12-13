from oscar.apps.basket.apps import BasketConfig as OscarBasketConfig
from oscar.apps.customer.apps import CustomerConfig as OscarCustomerConfig


class BasketConfig(OscarBasketConfig):
    """Use Oscar's basket models, migrations, URLs and add-to-basket view."""

    def ready(self):
        super().ready()
        from .cart import BasketView, SavedView
        self.summary_view = BasketView
        self.saved_view = SavedView


class CustomerConfig(OscarCustomerConfig):
    def ready(self):
        super().ready()
        from .cart import OrderDetailView
        from .customer_views import NotificationUpdateView, OrderHistoryView

        self.notification_update_view = NotificationUpdateView
        self.order_history_view = OrderHistoryView
        self.order_detail_view = OrderDetailView
