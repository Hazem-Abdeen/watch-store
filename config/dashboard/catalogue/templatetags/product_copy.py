from uuid import uuid4

from django import template
from django.core import signing

from ..duplication import can_duplicate

register = template.Library()


@register.simple_tag
def duplicate_token(product, user):
    partner_ids = None
    if not user.is_staff:
        if not hasattr(user, '_copy_partner_ids'):
            user._copy_partner_ids = set(user.partners.values_list('pk', flat=True))
        partner_ids = user._copy_partner_ids
    if product and can_duplicate(product, user, partner_ids):
        return signing.TimestampSigner(salt=f'copy:{user.pk}:{product.pk}').sign(uuid4().hex)
    return ''
