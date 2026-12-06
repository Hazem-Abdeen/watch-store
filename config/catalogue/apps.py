from PIL import AvifImagePlugin
from oscar.apps.catalogue.apps import CatalogueConfig as OscarCatalogueConfig


class CatalogueConfig(OscarCatalogueConfig):
    name = 'config.catalogue'

    def ready(self):
        # libavif otherwise allocates decoder threads for every CPU on the host.
        AvifImagePlugin.DEFAULT_MAX_THREADS = 2
        super().ready()
        from . import signals  # noqa: F401
