"""Disposable account/browser fixtures; never mounted in the storefront URLconf."""
import os
import re
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
from django.conf import settings

preview_directory = TemporaryDirectory(prefix='abdeen-accounts-preview-')
with sqlite3.connect(f'file:{settings.DATABASES["default"]["NAME"]}?mode=ro', uri=True) as source:
    with sqlite3.connect(Path(preview_directory.name) / 'db.sqlite3') as target:
        source.backup(target)
settings.DATABASES['default']['NAME'] = Path(preview_directory.name) / 'db.sqlite3'
settings.MEDIA_ROOT = Path(preview_directory.name) / 'media'
settings.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
settings.ROOT_URLCONF = __name__

import django
django.setup()
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.http import JsonResponse
from django.urls import path
from django.core.files import File
from django.core import mail
from oscar.core.loading import get_model
from config.urls import urlpatterns as storefront_urls

User = get_user_model()
Product = get_model('catalogue', 'Product')
product_class = get_model('catalogue', 'ProductClass').objects.create(name='Account browser fixture', track_stock=True)
product = Product.objects.create(title='Abdeen account preview watch', product_class=product_class)
with (settings.BASE_DIR / 'static/abdeen/images/home/editorial-watch.jpg').open('rb') as photo:
    get_model('catalogue', 'ProductImage').objects.create(product=product, original=File(photo, name='test-watch.jpg'))
partner = get_model('partner', 'Partner').objects.create(name='Account preview supplier')
get_model('partner', 'StockRecord').objects.create(product=product, partner=partner,
    partner_sku='ACCOUNT-PREVIEW', price_currency='JOD', price='125.50', num_in_stock=100)
country, _ = get_model('address', 'Country').objects.get_or_create(iso_3166_1_a2='JO', defaults={
    'iso_3166_1_a3': 'JOR', 'name': 'Jordan', 'printable_name': 'Jordan'})
country.is_shipping_country = True
country.save()
for width in [1440, 768, 390, 320]:
    user = User.objects.create_user(f'account-browser-{width}', email=f'account-browser-{width}@example.test', password='Browser-example-493!')
    get_model('address', 'UserAddress').objects.create(user=user, first_name='Preview', last_name='Customer',
        line1='24 Example Street', line4='Amman', postcode='11118', country=country)
    order = get_model('order', 'Order').objects.create(status='Processing', user=user, number=f'PREVIEW-{width}', currency='JOD',
        total_incl_tax='125.50', total_excl_tax='125.50', shipping_incl_tax='0', shipping_excl_tax='0')

    order.lines.create(product=product, title=product.title, partner_sku='ACCOUNT-PREVIEW', num_allocated=1,
        quantity=1, line_price_incl_tax='125.50', line_price_excl_tax='125.50',
        line_price_before_discounts_incl_tax='125.50', line_price_before_discounts_excl_tax='125.50')
    event_type, _ = get_model('order', 'ShippingEventType').objects.get_or_create(name='Dispatched')
    order.shipping_events.create(event_type=event_type, notes=f'REF-{width}')
    user.emails.create(subject='Order update', body_text='Your order update', body_html='<p>Your order update</p>')
    user.notifications.create(subject='Order message', body='Your order message')
    get_model('order', 'Order').objects.create(guest_email=user.email, number=f'GUEST-{width}', currency='JOD',
        total_incl_tax='0', total_excl_tax='0', shipping_incl_tax='0', shipping_excl_tax='0')
    get_model('customer', 'ProductAlert').objects.create(product=product, email=user.email)
    wishlist = get_model('wishlists', 'WishList').objects.create(owner=user, name='Saved watches')
    wishlist.add(product)
    get_model('wishlists', 'WishList').objects.create(owner=user, name='Second list')

def fixture(request):
    width = request.GET.get('width', '1440')
    user = User.objects.get(username=f'account-browser-{width}')
    guest = get_model('order', 'Order').objects.get(number=f'GUEST-{width}')
    wishlist = get_model('wishlists', 'WishList').objects.get(owner=user, name='Saved watches')
    other = get_model('wishlists', 'WishList').objects.get(owner=user, name='Second list')
    reset_message = next((m for m in reversed(getattr(mail, 'outbox', []))
                          if m.to == [user.email] and m.subject == 'Reset your Abdeen Watches password'), None)
    reset_url = re.search(r'https?://[^\s]+(/password-reset/confirm/[^\s]+)', reset_message.body) if reset_message else None
    alert = get_model('customer', 'ProductAlert').objects.get(product=product, email=user.email)
    return JsonResponse({'alertKey': alert.key, 'guest': f'/accounts/order-status/{guest.number}/{guest.verification_hash()}/',
        'productId': product.pk, 'wishlist': wishlist.key, 'otherList': other.key,
        'wishLine': wishlist.lines.first().pk if wishlist.lines.exists() else None, 'product': product.get_absolute_url(), 'email': user.email,
        'reset': reset_url.group(1) if reset_url else None, 'order': f'/accounts/orders/PREVIEW-{width}/'})

urlpatterns = [path('__account_fixture__/', fixture), *storefront_urls]
if __name__ == '__main__':
    try:
        call_command('runserver', '127.0.0.1:8022', use_reloader=False)
    finally:
        preview_directory.cleanup()
