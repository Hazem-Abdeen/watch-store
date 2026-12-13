"""Storefront customer views using Oscar's account permissions and actions."""
from django.db.models import Prefetch, Sum
from oscar.apps.communication.notifications.views import UpdateView as OscarNotificationUpdateView
from oscar.apps.customer.views import OrderHistoryView as OscarOrderHistoryView
from oscar.core.loading import get_model


class OrderHistoryView(OscarOrderHistoryView):
    def get_queryset(self):
        lines = get_model('order', 'Line').objects.select_related('product__parent').prefetch_related(
            'product__images', 'product__parent__images',
        ).order_by('pk')[:3]
        return super().get_queryset().annotate(
            item_count=Sum('lines__quantity', default=0),
        ).order_by('-date_placed', '-pk').prefetch_related(
            Prefetch('lines', queryset=lines, to_attr='preview_lines'),
        )


class NotificationUpdateView(OscarNotificationUpdateView):
    # Oscar's bulk selection mixin requires this for both explicit IDs and select-all.
    def get_queryset(self):
        return self.model.objects.filter(recipient=self.request.user)
