import json
from urllib.parse import urlencode, urljoin

from django import template
from django.conf import settings
from django.urls import reverse
from django.utils.html import strip_tags
from django.utils.safestring import mark_safe
from oscar.templatetags.purchase_info_tags import purchase_info_for_product

from catalogue_import.templatetags.storefront_display_tags import feature_visible
from catalogue_import.templatetags.storefront_tags import customer_partner_sku
from catalogue_import.visibility import storefront_images
from config.partner.pricing import sale_presentation
from config.seo import PRIVATE_ROOTS, PUBLIC_ORIGIN, indexable_flatpage, tracking_parameter
from config.shipping.methods import Delivery

register = template.Library()


def valid_gtin(upc):
    if not upc or len(upc) not in (8, 12, 13, 14) or not upc.isascii() or not upc.isdigit():
        return False
    # GTIN-12 has an implicit leading zero in its GS1 prefix. GTIN-14
    # starts with a packaging indicator before the underlying prefix.
    prefix = upc.zfill(14)[1:] if len(upc) != 8 else upc
    if len(set(upc)) == 1 or prefix.startswith(('02', '04', '2', '05', '98', '99')):
        return False
    # Counting from the check digit, GS1 alternates weights of 1 and 3.
    return sum(int(digit) * (1 if i % 2 == 0 else 3) for i, digit in enumerate(reversed(upc))) % 10 == 0


def product_offer(request, product, purchase, url):
    price = purchase.price
    # Only publish a JOD offer when the storefront actually has a JOD price.
    if not price.exists or price.currency != 'JOD':
        return None
    availability = purchase.availability
    if not availability.is_available_to_buy:
        status = 'OutOfStock'
    elif availability.code == 'available_to_order':
        # Staff accepts orders subject to confirmation before dispatch.
        status = 'LimitedAvailability'
    else:
        status = 'InStock'
    offer = {
        '@type': 'Offer', 'url': url, 'availability': f'https://schema.org/{status}',
        'priceCurrency': price.currency,
        'price': str(price.incl_tax if price.is_tax_known else price.excl_tax),
        'shippingDetails': {
            '@type': 'OfferShippingDetails',
            'shippingDestination': {'@type': 'DefinedRegion', 'addressCountry': 'JO'},
            'shippingRate': {'@type': 'MonetaryAmount', 'value': str(Delivery.charge_incl_tax), 'currency': price.currency},
            'deliveryTime': {
                '@type': 'ShippingDeliveryTime',
                'description': 'Estimated delivery within 1–2 business days.',
                'handlingTime': {'@type': 'QuantitativeValue', 'minValue': 0, 'maxValue': 0, 'unitCode': 'DAY'},
                'transitTime': {'@type': 'QuantitativeValue', 'minValue': 1, 'maxValue': 2, 'unitCode': 'DAY'},
            },
        },
        'hasMerchantReturnPolicy': {
            '@type': 'MerchantReturnPolicy', 'applicableCountry': 'JO',
            'returnPolicyCategory': 'https://schema.org/MerchantReturnNotPermitted',
        },
    }
    sale = sale_presentation(request, product, purchase)
    if sale:
        offer['priceSpecification'] = {
            '@type': 'UnitPriceSpecification', 'priceType': 'https://schema.org/StrikethroughPrice',
            'price': str(sale['regular']), 'priceCurrency': sale['currency'],
        }
        # Stock-record markdowns have no validity period. Dates on Oscar
        # conditional offers govern basket discounts, not this displayed price.
    return offer


def product_schema(request, product, url, details):
    schema = {'@context': 'https://schema.org', '@type': 'Product', 'url': url, 'name': product.get_title()}
    if details.get('brand'):
        schema['brand'] = {'@type': 'Brand', 'name': details['brand']}
    image = storefront_images().filter(product=product).order_by('display_order', 'pk').first()
    if image:
        schema['image'] = urljoin(PUBLIC_ORIGIN, image.original.url)
    if not product.is_parent:
        if valid_gtin(product.upc):
            schema[f'gtin{len(product.upc)}'] = product.upc
        purchase = purchase_info_for_product(request, product)
        sku = customer_partner_sku(purchase.stockrecord)
        if sku:
            schema['sku'] = sku
        offer = product_offer(request, product, purchase, url)
        if offer:
            schema['offers'] = offer
    description = details.get('description')
    if not description:
        facts = [schema['name']]
        facts.extend(f'{label}: {value}' for label, value in details.get('specifications', ()))
        if schema.get('sku'):
            facts.append(f"SKU: {schema['sku']}")
        description = '. '.join(facts)
    schema['description'] = description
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
        noindex = request.path.strip('/').split('/')[0] in PRIVATE_ROOTS or bool(context.get('flatpage'))
        return {'noindex': noindex, 'show_ard': not noindex and name.startswith(('offer:', 'catalogue:reviews-'))}
    if keys:
        return {'noindex': True, 'show_ard': True}
    url = PUBLIC_ORIGIN + path
    return {
        'noindex': name == 'catalogue:category' and context.get('category_empty', False),
        'canonical': url + ('?' + urlencode(params) if params else ''),
        'product_json': schema,
        'enable_product_tool': settings.ABDEEN_WEBMCP_PRODUCT_DETAILS_ENABLED,
        'show_ard': True,
    }


@register.simple_tag
def listing_page_url(request, page):
    query = request.GET.copy()
    query.pop('page', None)
    if page != 1:
        query['page'] = page
    return '?' + query.urlencode() if query else request.path


@register.filter
def plain_meta(value):
    return ' '.join(strip_tags(value or '').split())
