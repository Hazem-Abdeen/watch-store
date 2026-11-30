"""Read-only URL identity resolution for the WooCommerce migration."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import cache
import json
from pathlib import Path

from django.db.models import Q
from django.utils.text import slugify
from oscar.core.loading import get_model

from .catalogue import BRANDS, SOURCE
from .models import CatalogueSource, ExcelCatalogueEntry
from .visibility import with_storefront_image


@cache
def inventory():
    return json.loads((Path(__file__).parent / 'data' / 'woocommerce_urls.json').read_text())


@cache
def product_indexes():
    records = inventory()['products']
    by_id = {str(row['id']): row for row in records}
    by_slug = {}
    aliases = defaultdict(set)
    for row in records:
        slug = row['slug']
        by_slug[slug] = None if slug in by_slug else row
        for alias in row.get('aliases', ()):
            aliases[alias].add(str(row['id']))
    for alias, ids in aliases.items():
        by_slug.setdefault(alias, by_id[next(iter(ids))] if len(ids) == 1 else None)
    sku_counts = Counter(row['sku'].casefold() for row in records if row['sku'])
    return by_id, by_slug, sku_counts


def public_detail_products():
    Product = get_model('catalogue', 'Product')
    return with_storefront_image(Product.objects.public().filter(
        Q(parent__isnull=True) | Q(parent__is_public=True),
    ))


@dataclass(frozen=True)
class Match:
    url: str
    reason: str


def resolve_products(records):
    """The same batch lookup serves one redirect or a complete release audit."""
    Product = get_model('catalogue', 'Product')
    Stock = get_model('partner', 'StockRecord')
    source_rows = {
        key: (product, stock_product, sku)
        for key, product, stock_product, sku in CatalogueSource.objects.filter(
            source=SOURCE, source_id__in=[r['id'] for r in records],
        ).values_list('source_id', 'product_id', 'stockrecord__product_id', 'stockrecord__partner_sku')
    }
    counts = product_indexes()[2]
    keys = {key for row in records for key in (row['sku'], row.get('replacement_sku')) if key}
    candidates = defaultdict(set)
    for sku, product in Product.objects.filter(upc__in=keys).values_list('upc', 'pk'):
        candidates[sku].add(product)
    for sku, product in Stock.objects.filter(partner_sku__in=keys).values_list('partner_sku', 'product_id'):
        candidates[sku].add(product)
    for sku, product, stock_product in ExcelCatalogueEntry.objects.filter(sku__in=keys).values_list(
        'sku', 'product_id', 'stockrecord__product_id',
    ):
        candidates[sku].update((product, stock_product))

    identities, results = {}, {}
    for row in records:
        key, sku = row['id'], row['sku']
        direct = source_rows.get(key)
        if direct:
            product, stock_product, current_sku = direct
            if product != stock_product or (sku and current_sku != sku):
                results[key] = Match('', 'conflicting source mapping')
            else:
                identities[key] = (product, 'WooCommerce source ID')
            continue
        ids = set(candidates[sku]) if sku and counts[sku.casefold()] == 1 else set()
        replacement_ids = candidates.get(row.get('replacement_sku'), set())
        ids.update(replacement_ids)
        if len(ids) == 1:
            identities[key] = (ids.pop(), 'verified replacement SKU' if replacement_ids else 'unique original SKU')
        else:
            results[key] = Match('', 'ambiguous identity' if ids else 'no confirmed replacement')
    visible = public_detail_products().in_bulk({product for product, _ in identities.values()})
    for key, (product, method) in identities.items():
        results[key] = (Match(visible[product].get_absolute_url(), method) if product in visible
                        else Match('', 'matched product is not storefront-visible'))
    return results


# Values are full Oscar category slugs, never deployment-specific primary keys.
COLLECTIONS = {
    **{slugify(name): 'brands/' + slugify(name) for name in BRANDS.values()},
    'for-men': 'men', 'for-women': 'women',
    'g-shock': 'brands/casio/g-shock', 'edifice-casio': 'brands/casio/edifice',
    'casio-analog': 'brands/casio/casio-analog', 'casio-digiltal': 'brands/casio/casio-digital',
    'jewellery-accessory': 'brands/guy-laroche/jewellery-accessories',
    'lotus-watches': 'brands/lotus', 'swiss-military-hanowa': 'brands/swiss-military',
    'polo-watches': 'brands/santa-barbara-polo', 'hanowa-swiss-watch': 'brands/hanowa',
    'valentino-orlandi-watches': 'brands/valentino-orlandi',
}


@cache
def archive_terms(taxonomy):
    paths = inventory()['archives'][taxonomy]
    terms = {path: path.rsplit('/', 1)[-1] for path in paths}
    counts = Counter(terms.values())
    for leaf, count in counts.items():
        if count == 1:
            terms.setdefault(leaf, leaf)
    return terms


def archive_category(archive, path):
    """None is the whole catalogue. Unknown or ambiguous archives raise KeyError."""
    if not path:
        return None
    taxonomy = {'product-category': 'product_cat', 'product-tag': 'product_tag'}[archive]
    term = archive_terms(taxonomy)[path]
    if term in ('all-watches', 'watches'):
        return None
    full_slug = COLLECTIONS[term]
    Category = get_model('catalogue', 'Category')
    matches = [category for category in Category.objects.browsable().filter(
        slug=full_slug.rsplit('/', 1)[-1], depth=full_slug.count('/') + 1,
    ) if category.full_slug == full_slug]
    if len(matches) != 1:
        raise KeyError(path)
    return matches[0]
