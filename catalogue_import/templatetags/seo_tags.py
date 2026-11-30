import json
from urllib.parse import urlencode, urljoin

from django import template
from django.urls import reverse
from django.utils.html import strip_tags
from django.utils.safestring import mark_safe
from oscar.templatetags.purchase_info_tags import purchase_info_for_product

from catalogue_import.templatetags.storefront_display_tags import feature_visible
from catalogue_import.templatetags.storefront_tags import customer_partner_sku
from catalogue_import.visibility import storefront_images
from config.seo import PRIVATE_ROOTS, PUBLIC_ORIGIN, indexable_flatpage, tracking_parameter

register = template.Library()


def product_schema(request, product, url, details):
    schema = {'@context': 'https://schema.org', '@type': 'Product', 'url': url, 'name': product.get_title()}
    if details.get('brand'):
        schema['brand'] = {'@type': 'Brand', 'name': details['brand']}
    image = storefront_images().filter(product=product).order_by('display_order', 'pk').first()
    if image:
        schema['image'] = urljoin(PUBLIC_ORIGIN, image.original.url)
    if not product.is_parent:
        purchase = purchase_info_for_product(request, product)
        sku = customer_partner_sku(purchase.stockrecord)
        if sku:
            schema['sku'] = sku
        if purchase.price.exists:
            price = purchase.price.incl_tax if purchase.price.is_tax_known else purchase.price.excl_tax
            offer = {'@type': 'Offer', 'url': url, 'priceCurrency': purchase.price.currency, 'price': str(price)}
            if not purchase.availability.is_available_to_buy:
                offer['availability'] = 'https://schema.org/OutOfStock'
            elif purchase.availability.code != 'available_to_order':
                offer['availability'] = 'https://schema.org/InStock'
            schema['offers'] = offer
    # Escaping script delimiters keeps catalogue text inside the JSON data.
    return mark_safe(json.dumps(schema).translate({60: r'\u003C', 62: r'\u003E', 38: r'\u0026'}))


@register.inclusion_tag('oscar/partials/seo_head.html', takes_context=True)
def storefront_seo(context):
    request = context.get('request')
    if request is None:
        return {}
    name = getattr(request.resolver_match, 'view_name', '')
    keys = {key for key in request.GET if not tracking_parameter(key)}
    params = {}
    schema = None
    if name == 'home':
        path = reverse('home')
    elif name == 'catalogue:detail' and context.get('product'):
        product = context['product']
        if not product.is_public or (product.is_child and not product.parent.is_public):
            return {'noindex': True}
        path = product.get_absolute_url()
        if not keys:
            schema = product_schema(request, product, PUBLIC_ORIGIN + path, context.get('details', {}))
    elif name in ('catalogue:index', 'catalogue:category', 'catalogue:range'):
        if name == 'catalogue:category':
            category = context.get('category')
            if not category or not category.is_public or not category.ancestors_are_public:
                return {'noindex': True}
            path = category.get_absolute_url()
            if context.get('brand_gender') and len(request.GET.getlist('gender')) == 1:
                params['gender'] = context['brand_gender']
                keys.discard('gender')
        elif name == 'catalogue:range':
            if not context.get('range'):
                return {'noindex': True}
            path = context['range'].get_absolute_url()
        else:
            path = reverse(name)
        if context.get('page_obj') and context['page_obj'].number > 1:
            params['page'] = context['page_obj'].number
        keys.discard('page')
    elif context.get('flatpage') and indexable_flatpage(context['flatpage']):
        path = context['flatpage'].get_absolute_url()
    elif name.startswith('catalogue:reviews-') and not feature_visible(context, 'reviews'):
        return {'noindex': True}
    else:
        return {'noindex': request.path.strip('/').split('/')[0] in PRIVATE_ROOTS or bool(context.get('flatpage'))}
    if keys:
        return {'noindex': True}
    url = PUBLIC_ORIGIN + path
    return {'canonical': url + ('?' + urlencode(params) if params else ''), 'product_json': schema}


@register.simple_tag
def listing_page_url(request, page):
    query = request.GET.copy()
    for key in list(query):
        if key == 'page' or tracking_parameter(key):
            del query[key]
    if page != 1:
        query['page'] = page
    return '?' + query.urlencode() if query else request.path


@register.filter
def plain_meta(value):
    return ' '.join(strip_tags(value or '').split())
