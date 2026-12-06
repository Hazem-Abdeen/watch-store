from collections import Counter
from itertools import islice

from django.core.management.base import BaseCommand, CommandError

from homepage.images import (CATEGORY_IMAGES, FIELDS, STATIC_IMAGES, category_asset,
                             encode_asset, static_asset)
from homepage.models import BrandPresentation, HomeHeroSlide, HomeHeroVideo


def assets():
    for key, (name, profile) in STATIC_IMAGES.items():
        yield name, static_asset(key), profile
    for slug, name in CATEGORY_IMAGES.items():
        yield name, category_asset(slug), 'category'
    for model in (BrandPresentation, HomeHeroSlide, HomeHeroVideo):
        fields = FIELDS[model.__name__]
        for row in model.objects.only(*fields).order_by('pk').iterator(chunk_size=50):
            for name, profile in fields.items():
                field = getattr(row, name)
                if field:
                    yield field.name, field, profile


class Command(BaseCommand):
    help = 'Build responsive homepage previews without modifying originals.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true')
        parser.add_argument('--offset', type=int, default=0, help='Number of image references to skip.')
        parser.add_argument('--batch-size', type=int, help='Maximum image references in this invocation.')

    def handle(self, *args, **options):
        offset, limit = options['offset'], options['batch_size']
        if offset < 0 or (limit is not None and limit < 1):
            raise CommandError('Offset must be nonnegative and batch size must be positive.')
        counts = Counter()
        stop = offset + limit if limit is not None else None
        for name, asset, profile in islice(assets(), offset, stop):
            try:
                if asset is None:
                    raise FileNotFoundError(name)
                status = encode_asset(asset, profile, dry_run=options['dry_run'])
                self.stdout.write(f'{name}: {status}')
            except Exception as error:
                # Continue through independent sources, including decoder and filesystem failures.
                status = 'failed'
                self.stderr.write(f'{name}: {error}')
            counts[status] += 1
        self.stdout.write(', '.join(f'{key}={count}' for key, count in sorted(counts.items())))
        self.stdout.write(f'processed={counts.total()} next_offset={offset + counts.total()}')
        if counts['failed']:
            raise CommandError('Some originals need attention. Other previews were processed.')
