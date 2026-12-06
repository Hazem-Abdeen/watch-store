"""Project dashboard routes and permissions."""
from functools import wraps

from django.core.exceptions import PermissionDenied
from django.urls import path
from oscar.apps.dashboard.apps import DashboardConfig as OscarDashboardConfig


# These Oscar 4.2 views use the same URL for reading and modifying records.
# The sub-app checks the read permission. An unsafe request also needs one
# of the write permissions, unless it is the order list's CSV download.
WRITE_PERMISSIONS = {
    'catalogue-category-list': ('catalogue.change_category',),
    'catalogue-category-detail-list': ('catalogue.change_category',),
    'users-index': ('auth.change_user',),
    'reviews-list': ('reviews.change_productreview',),
    'offer-detail': ('offer.change_conditionaloffer',),
    'partner-manage': ('partner.change_partner',),
    'shipping-method-detail': ('shipping.change_weightbased', 'shipping.add_weightband'),
    'order-list': ('order.change_order',),
    'order-detail': ('order.change_order',),
    'order-detail-note': ('order.change_order',),
    'order-shipping-address': ('order.change_order', 'order.change_shippingaddress'),
}


def may_submit(request, view_name, permissions):
    if request.method in ('GET', 'HEAD', 'OPTIONS', 'TRACE'):
        return True
    if view_name == 'order-list' and request.POST.get('action', '').lower() == 'download_selected_orders':
        return True
    # Non-staff partners manage orders through Oscar's partner-scoped queryset.
    if ('order.change_order' in permissions and not request.user.is_staff
            and request.user.has_perm('partner.dashboard_access')):
        return True
    return any(request.user.has_perm(permission) for permission in permissions)


class DashboardConfig(OscarDashboardConfig):
    name = 'config.dashboard'

    def configure_permissions(self):
        super().configure_permissions()
        # Oscar recursively applies these outer checks after each sub-app has
        # applied its model permissions. Require dashboard access on direct URLs.
        self.default_permissions = self.permissions_map['index']
        self.permissions_map.update(login=None, logout=None)
        # Same staff-only policy as Oscar's dashboard management areas. Partners
        # with dashboard access must not be able to change storefront campaigns.
        self.permissions_map.update({name: ['is_staff'] for name in (
            'hero-slide-list', 'hero-slide-create', 'hero-slide-update', 'hero-slide-delete',
            'hero-video-create', 'hero-video-update', 'hero-video-delete',
            'brand-logo-list', 'brand-logo-update',
        )})

    def get_url_decorator(self, pattern):
        access_required = super().get_url_decorator(pattern)
        if pattern.name not in WRITE_PERMISSIONS:
            return access_required
        write_permissions = WRITE_PERMISSIONS[pattern.name]

        def decorator(view):
            @access_required
            @wraps(view)
            def checked_view(request, *args, **kwargs):
                if not may_submit(request, pattern.name, write_permissions):
                    raise PermissionDenied
                return view(request, *args, **kwargs)

            return checked_view

        return decorator

    def get_urls(self):
        from homepage import views

        urls = [
            path('homepage/brand-logos/', views.BrandLogoListView.as_view(), name='brand-logo-list'),
            path('homepage/brand-logos/<int:pk>/edit/', views.BrandLogoUpdateView.as_view(), name='brand-logo-update'),
            path('homepage/hero-videos/add/', views.HeroVideoCreateView.as_view(), name='hero-video-create'),
            path('homepage/hero-videos/<int:pk>/edit/', views.HeroVideoUpdateView.as_view(), name='hero-video-update'),
            path('homepage/hero-videos/<int:pk>/delete/', views.HeroVideoDeleteView.as_view(), name='hero-video-delete'),
            path('homepage/hero-slides/', views.HeroSlideListView.as_view(), name='hero-slide-list'),
            path('homepage/hero-slides/add/', views.HeroSlideCreateView.as_view(), name='hero-slide-create'),
            path('homepage/hero-slides/<int:pk>/edit/', views.HeroSlideUpdateView.as_view(), name='hero-slide-update'),
            path('homepage/hero-slides/<int:pk>/delete/', views.HeroSlideDeleteView.as_view(), name='hero-slide-delete'),
        ]
        return self.post_process_urls(urls) + super().get_urls()
