from collections import Counter

from django.core.management.base import BaseCommand, CommandError
from oscar.core.loading import get_model

from catalogue_import.visibility import PLACEHOLDER
from config.catalogue.product_images import optimize


def savings(original: int, optimized: int) -> float:
    return 100 * (original - optimized) / original if original else 0


class Command(BaseCommand):
    help = 'Audit or build versioned WebP previews for referenced Oscar catalogue images.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Measure actual encodings without writing files.')
        parser.add_argument('--product-id', type=int, action='append', help='Limit to this product. Repeatable.')
        parser.add_argument('--after-id', type=int, default=0, help='Exclusive ProductImage primary key cursor.')
        parser.add_argument('--batch-size', type=int, help='Maximum image records this invocation.')

    def handle(self, *args, **options):
        limit = options['batch_size']
        if limit is not None and limit < 1:
            raise CommandError('--batch-size must be positive.')
        images = get_model('catalogue', 'ProductImage').objects.filter(pk__gt=options['after_id']).order_by('pk')
        if options['product_id']:
            images = images.filter(product_id__in=options['product_id'])
        counts = Counter()
        seen = set()
        original_bytes = largest_bytes = derivative_bytes = 0
        last_id = options['after_id']
        for image in images.only('original', 'product_id')[:limit].iterator(chunk_size=100):
            last_id = image.pk
            original = image.original
            label = f'image={image.pk} product={image.product_id} file={original.name!r}'
            if not original or PLACEHOLDER.search(original.name) or original.name in seen:
                counts['skipped'] += 1
                self.stdout.write(f'{label} skipped (empty, placeholder or shared reference)')
                continue
            seen.add(original.name)
            try:
                result = optimize(original, dry_run=options['dry_run'])
            except Exception as exc:
                # Continue past a bad file and return nonzero after the complete report.
                counts['failed'] += 1
                self.stderr.write(f'{label} failed: {exc}')
                continue
            counts['skipped' if result.status == 'cached' else 'processed'] += 1
            original_bytes += result.original_bytes
            largest_bytes += result.largest_bytes
            derivative_bytes += result.total_bytes
            self.stdout.write(f'{label} {result.status} original={result.original_bytes} '
                              f'optimized={result.largest_bytes} saved={savings(result.original_bytes, result.largest_bytes):.1f}% '
                              f'all_variants={result.total_bytes}')
        self.stdout.write(f"processed={counts['processed']} skipped={counts['skipped']} failed={counts['failed']} "
                          f'original={original_bytes} optimized={largest_bytes} '
                          f'saved={savings(original_bytes, largest_bytes):.1f}% all_variants={derivative_bytes} '
                          f'last_image_id={last_id}')
        if counts['failed']:
            raise CommandError('One or more originals could not be optimized. See individual errors above.')
