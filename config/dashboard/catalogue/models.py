from django.db import models


class ProductCopy(models.Model):
    """Retain the submission receipt even after the first publication."""

    product = models.OneToOneField('catalogue.Product', primary_key=True, on_delete=models.CASCADE)
    request_id = models.UUIDField(unique=True)
    pending = models.BooleanField(default=True)
