from django.db import transaction
from oscar.core.loading import get_model
from oscar.core.thumbnails import SorlThumbnail


class CatalogueThumbnailer(SorlThumbnail):
    def delete_thumbnails(self, source):
        # Oscar's sorl backend deletes the original too. Excel imports can
        # share a content-addressed photo across several catalogue records.
        delete = super().delete_thumbnails

        def delete_if_unused():
            if (source and not get_model('catalogue', 'ProductImage').objects.filter(original=source.name).exists()
                    and not get_model('catalogue', 'Category').objects.filter(image=source.name).exists()):
                delete(source)

        transaction.on_commit(delete_if_unused, robust=True)
