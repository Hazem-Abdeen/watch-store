"""Compare the shipped public WooCommerce inventory to this database without writing to it."""
from collections import Counter
import csv
from pathlib import Path
from urllib.parse import quote

from django.core.management.base import BaseCommand
from django.http import Http404
from django.urls import reverse

from catalogue_import.legacy import archive_category, archive_terms, inventory, product_indexes, resolve_products
from config.legacy_urls import page_destination


def audit_rows():
    data = inventory()
    matched = resolve_products(data['products'])
    by_slug = product_indexes()[1]
    seen_aliases = set()
    for row in data['products']:
        for slug in (row['slug'], *row.get('aliases', ())):
            kind = 'product' if slug == row['slug'] else 'product alias'
            owner = by_slug.get(slug)
            if kind == 'product alias':
                # A reused historical slug has just one public URL.
                if slug in seen_aliases or (owner and owner != row):
                    continue
                seen_aliases.add(slug)
            match = matched[row['id']]
            url, reason = (match.url, match.reason) if owner else ('', 'ambiguous public slug')
            yield kind, '/product/' + quote(slug) + '/', row['id'] if owner else '', row['sku'] if owner else '', url, reason

    for archive in ('shop', 'product', 'product-category', 'product-tag'):
        yield 'archive root', f'/{archive}/', '', '', reverse('catalogue:index'), 'catalogue index'
    for prefix, taxonomy in [('product-category', 'product_cat'), ('product-tag', 'product_tag')]:
        for path in archive_terms(taxonomy):
            try:
                category = archive_category(prefix, path)
                target = category.get_absolute_url() if category else reverse('catalogue:index')
                reason = 'corresponding public collection'
            except KeyError:
                target, reason = '', 'no corresponding public collection'
            kind = taxonomy if path in data['archives'][taxonomy] else 'category path alias'
            yield kind, f'/{prefix}/{quote(path)}/', '', '', target, reason

    for page_id, page in data['pages'].items():
        source = f'/{quote(page)}/'
        try:
            target = page_destination(page)
            reason = 'existing native page' if source == target else 'corresponding storefront page'
        except Http404:
            target, reason = '', 'no corresponding public page'
        yield 'page', source, page_id, '', target, reason
    for post_id, post in data['posts'].items():
        query = '' if post['type'] == 'post' else f"post_type={post['type']}&"
        yield post['type'], f'/?{query}p={post_id}', post_id, '', '', f"No equivalent for {post['slug']}"


def write_report(path, rows):
    with path.open('w', encoding='utf-8', newline='') as handle:
        writer = csv.writer(handle, lineterminator='\n')
        writer.writerow(('kind', 'woo_url', 'woo_id', 'original_sku', 'oscar_destination', 'reason'))
        writer.writerows(rows)


class Command(BaseCommand):
    help = 'Report confirmed public destinations and unmatched WooCommerce URLs in this database.'

    def add_arguments(self, parser):
        parser.add_argument('--output', type=Path, help='Write the whole URL audit as CSV.')
        parser.add_argument('--unmatched', type=Path, help='Write only unmatched URLs as CSV.')

    def handle(self, *args, **options):
        rows = list(audit_rows())
        unmatched = [row for row in rows if not row[4]]
        for name, contents in [('output', rows), ('unmatched', unmatched)]:
            if options[name]:
                write_report(options[name], contents)
        totals = Counter(row[0] for row in rows)
        missing = Counter(row[0] for row in unmatched)
        for kind, count in totals.items():
            self.stdout.write(f'{kind}: {count - missing[kind]} of {count} matched')
        for reason, count in Counter(row[5] for row in rows if row[0] == 'product').items():
            self.stdout.write(f'{reason}: {count}')
