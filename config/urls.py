"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.apps import apps
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.sitemaps.views import sitemap
from django.urls import include, path
from .homepage import HomepageView
from .cart import CartDrawerView
from .search.suggestions import product_suggestions
from . import legacy_urls
from .seo import StorefrontSitemap, ard_manifest, llms_txt, robots_txt

urlpatterns = [
    path('.well-known/ard.json', ard_manifest, name='ard-manifest'),
    path('llms.txt', llms_txt, name='llms-txt'),
    path('robots.txt', robots_txt, name='robots'),
    path('sitemap.xml', sitemap, {'sitemaps': {'storefront': StorefrontSitemap}}, name='storefront-sitemap'),
    path('admin/', admin.site.urls),
    path('', HomepageView.as_view(), name='home'),
    path('basket/drawer/', CartDrawerView.as_view(), name='cart-drawer'),
    path('search/suggestions/', product_suggestions, name='product-suggestions'),
    path('', include(apps.get_app_config('oscar').urls[0])),
    *legacy_urls.urlpatterns,
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
