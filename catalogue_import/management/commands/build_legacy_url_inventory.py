"""Extract public WordPress URL identities without executing or publishing the dump."""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import unquote

from django.core.management.base import BaseCommand, CommandError

from catalogue_import.sql_dump import sql_rows


def hierarchy(key, nodes):
    parts = []
    visited = set()
    while key != '0':
        if key in visited or key not in nodes:
            raise CommandError('Invalid WordPress URL hierarchy.')
        visited.add(key)
        slug, key = nodes[key]
        parts.append(slug)
    return '/'.join(reversed(parts))


def extract(sql, review):
    digest = sha256(sql.read_bytes()).hexdigest()
    if review['sql_sha256'] != digest:
        raise CommandError('The replacement review does not match this SQL export.')
    replacements = {}
    for row in review['records']:
        if row['status'] == 'verified':
            source_id = str(row['source_id'])
            if source_id in replacements:
                raise CommandError('Conflicting verified replacements for a WooCommerce product.')
            replacements[source_id] = row['sku']

    products, pages, posts, terms = {}, {}, {}, {}
    taxonomies = defaultdict(dict)
    skus, aliases = {}, defaultdict(set)
    for table, row in sql_rows(sql):
        if table == 'wp_posts' and row['post_status'] == 'publish' and not row['post_password']:
            slug = unquote(row['post_name'])
            if row['post_type'] == 'product':
                products[row['ID']] = slug
            elif row['post_type'] == 'page':
                pages[row['ID']] = (slug, row['post_parent'])
            elif row['post_type'] in ('post', 'featured_item'):
                posts[row['ID']] = {'slug': slug, 'type': row['post_type']}
        elif table == 'wp_postmeta':
            if row['meta_key'] == '_sku':
                key, sku = row['post_id'], (row['meta_value'] or '').strip()
                if key in skus and skus[key] != sku:
                    raise CommandError(f'Conflicting SKU for source {key}.')
                skus[key] = sku
            elif row['meta_key'] == '_wp_old_slug' and row['meta_value']:
                aliases[row['post_id']].add(unquote(row['meta_value']))
        elif table == 'wp_terms':
            terms[row['term_id']] = unquote(row['slug'])
        elif table == 'wp_term_taxonomy' and row['taxonomy'] in ('product_cat', 'product_tag'):
            taxonomies[row['taxonomy']][row['term_id']] = row['parent']

    records = []
    for key in sorted(products, key=int):
        record = {'id': int(key), 'slug': products[key], 'sku': skus.get(key, '')}
        if key in replacements:
            record['replacement_sku'] = replacements[key]
        if aliases[key]:
            record['aliases'] = sorted(aliases[key])
        records.append(record)
    archives = {}
    for taxonomy, parents in taxonomies.items():
        nodes = {key: (terms[key], parent) for key, parent in parents.items()}
        archives[taxonomy] = sorted(hierarchy(key, nodes) for key in nodes)
    return {
        'sql_sha256': digest, 'products': records, 'archives': archives,
        'pages': {key: hierarchy(key, pages) for key in sorted(pages, key=int)},
        'posts': posts,
    }


class Command(BaseCommand):
    help = 'Build the portable, public WooCommerce URL inventory from the original export and verified replacement review.'

    def add_arguments(self, parser):
        for name in ('sql', 'review', 'output'):
            parser.add_argument('--' + name, type=Path, required=True)

    def handle(self, *args, **options):
        data = extract(options['sql'], json.loads(options['review'].read_text()))
        options['output'].write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
        self.stdout.write(f"Exported {len(data['products'])} published products.")
