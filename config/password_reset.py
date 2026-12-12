"""Abdeen email delivery for Oscar's native password reset routes."""
import logging

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from oscar.apps.customer.forms import PasswordResetForm as OscarPasswordResetForm
from oscar.apps.customer.utils import get_password_reset_url


logger = logging.getLogger(__name__)
TEMPLATE_PREFIX = 'oscar/communication/emails/commtype_password_reset'


class PasswordResetForm(OscarPasswordResetForm):
    def send_password_reset_email(self, site, user, request=None):
        path = get_password_reset_url(user)
        host = settings.ABDEEN_PASSWORD_RESET_HOST
        if not host and settings.DEBUG and request is not None:
            reset_url = request.build_absolute_uri(path)
        else:
            reset_url = f'{settings.OSCAR_URL_SCHEMA}://{host or site.domain}{path}'
        context = {'reset_url': reset_url}

        # Keep recovery mail independent of optional Oscar dashboard templates,
        # which can suppress sending, and never archive the one-time link.
        subject = render_to_string(f'{TEMPLATE_PREFIX}_subject.txt', context).strip()
        message = EmailMultiAlternatives(
            subject,
            render_to_string(f'{TEMPLATE_PREFIX}_body.txt', context),
            settings.OSCAR_FROM_EMAIL,
            [user.email],
        )
        message.attach_alternative(
            render_to_string(f'{TEMPLATE_PREFIX}_body.html', context), 'text/html',
        )
        try:
            accepted = message.send()
        except OSError as error:
            # Transport replies may include private message or recipient data.
            # Keep the browser response independent of account eligibility.
            logger.error('Password reset email transport failed (%s).', type(error).__name__)
        else:
            if accepted != 1:
                logger.error('Password reset email backend accepted no message.')
