"""SMTP configuration/probes and regressions for Oscar's native account mail."""
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
from io import StringIO
import os
import runpy
from smtplib import SMTPAuthenticationError
from unittest.mock import patch

from django.contrib.sites.models import Site
from django.core import mail
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command, CommandError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from oscar.core.loading import get_model

from config import test_checkout
from config.test_settings_production import profile
from config.image_test_fixtures import ImageFixtureMedia


class MailSettingsTests(SimpleTestCase):
    def test_production_defaults_and_environment_overrides(self):
        configured = profile(EMAIL_FROM_NAME='Abdeen Test',
                             ABDEEN_ORDER_NOTIFICATION_EMAILS=' ops@example.test, owner@example.test,ops@example.test ')
        self.assertEqual(configured['EMAIL_BACKEND'], 'django.core.mail.backends.smtp.EmailBackend')
        self.assertEqual(configured['EMAIL_HOST'], 'smtp-relay.brevo.com')
        self.assertEqual(configured['EMAIL_PORT'], 587)
        self.assertTrue(configured['EMAIL_USE_TLS'])
        self.assertFalse(configured['EMAIL_USE_SSL'])
        self.assertEqual(configured['EMAIL_TIMEOUT'], 10)
        self.assertEqual(configured['DEFAULT_FROM_EMAIL'], 'Abdeen Test <sender@example.test>')
        self.assertEqual(configured['OSCAR_FROM_EMAIL'], configured['DEFAULT_FROM_EMAIL'])
        self.assertEqual(configured['ABDEEN_ORDER_NOTIFICATION_EMAILS'], ['ops@example.test', 'owner@example.test'])
        self.assertEqual(configured['OSCAR_URL_SCHEMA'], 'https')
        self.assertFalse(configured['OSCAR_SAVE_SENT_EMAILS_TO_DB'])
        configured = profile(EMAIL_HOST='smtp.example.test', EMAIL_PORT='465', EMAIL_USE_TLS='0',
                             EMAIL_USE_SSL='1', EMAIL_TIMEOUT='20', DEFAULT_FROM_EMAIL='Legacy Name <sender@example.test>')
        self.assertEqual(configured['EMAIL_HOST'], 'smtp.example.test')
        self.assertEqual(configured['EMAIL_PORT'], 465)
        self.assertEqual(configured['EMAIL_TIMEOUT'], 20)
        self.assertEqual(configured['DEFAULT_FROM_EMAIL'], 'Legacy Name <sender@example.test>')

    def test_invalid_or_missing_production_mail_settings_fail_without_echoing_values(self):
        cases = [
            {'EMAIL_HOST_USER': ''}, {'EMAIL_HOST_PASSWORD': None},
            {'DEFAULT_FROM_EMAIL': ''}, {'DEFAULT_FROM_EMAIL': 'invalid-sensitive-value'},
            {'EMAIL_FROM_NAME': 'invalid-sensitive-value\r\nBcc: hidden@example.test'},
            {'ABDEEN_ORDER_NOTIFICATION_EMAILS': ''},
            {'ABDEEN_ORDER_NOTIFICATION_EMAILS': 'invalid-sensitive-value'},
            {'EMAIL_PORT': '0'}, {'EMAIL_PORT': '65536'}, {'EMAIL_PORT': 'invalid-sensitive-value'},
            {'EMAIL_TIMEOUT': '0'}, {'EMAIL_TIMEOUT': '61'},
            {'EMAIL_HOST': ''}, {'EMAIL_HOST': 'https://invalid-sensitive-value'},
            {'EMAIL_USE_TLS': 'invalid-sensitive-value'}, {'EMAIL_USE_SSL': 'true'},
            {'EMAIL_USE_TLS': 'false'}, {'EMAIL_BACKEND': 'django.core.mail.backends.console.EmailBackend'},
        ]
        for changes in cases:
            with self.subTest(fields=list(changes)):
                with self.assertRaises(ImproperlyConfigured) as error:
                    profile(**changes)
                self.assertNotIn('invalid-sensitive-value', str(error.exception))

    def test_development_cannot_accidentally_use_production_credentials(self):
        with patch.dict(os.environ, {'EMAIL_BACKEND': 'django.core.mail.backends.smtp.EmailBackend',
                                     'EMAIL_HOST_PASSWORD': 'secret',
                                     'ABDEEN_ORDER_NOTIFICATION_EMAILS': 'ops@example.test'}):
            configured = runpy.run_path('config/settings.py')
        self.assertEqual(configured['EMAIL_BACKEND'], 'django.core.mail.backends.console.EmailBackend')
        self.assertEqual(configured['ABDEEN_ORDER_NOTIFICATION_EMAILS'], [])
        self.assertNotIn('EMAIL_HOST_PASSWORD', configured)


@override_settings(EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend',
                   DEFAULT_FROM_EMAIL='Abdeen Test <sender@example.test>')
class SMTPProbeTests(SimpleTestCase):
    # SimpleTestCase forbids database access: probes must never query orders/sites.
    def test_connection_only_opens_and_closes_without_sending(self):
        with patch('django.core.mail.backends.smtp.EmailBackend.open') as opened, \
                patch('django.core.mail.backends.smtp.EmailBackend.close') as closed, \
                patch('django.core.mail.backends.smtp.EmailBackend.send_messages') as sent:
            output = StringIO()
            call_command('test_smtp', stdout=output)
        opened.assert_called_once()
        closed.assert_called_once()
        sent.assert_not_called()
        self.assertIn('No email sent', output.getvalue())

    def test_send_only_to_explicit_mailbox(self):
        with patch('django.core.mail.backends.smtp.EmailBackend.open'), \
                patch('django.core.mail.backends.smtp.EmailBackend.close'), \
                patch('django.core.mail.backends.smtp.EmailBackend.send_messages', return_value=1) as sent:
            call_command('test_smtp', to='controlled@example.test', stdout=StringIO())
        message = sent.call_args.args[0][0]
        self.assertEqual(message.to, ['controlled@example.test'])
        self.assertEqual(message.from_email, 'Abdeen Test <sender@example.test>')
        self.assertIn('No order was placed', message.body)
        self.assertEqual(message.alternatives[0].mimetype, 'text/html')

    def test_failure_is_redacted_and_connection_closed(self):
        with patch('django.core.mail.backends.smtp.EmailBackend.open',
                   side_effect=SMTPAuthenticationError(535, b'PRIVATE_CREDENTIAL')), \
                patch('django.core.mail.backends.smtp.EmailBackend.close') as closed:
            with self.assertRaises(CommandError) as error:
                call_command('test_smtp', stdout=StringIO())
        self.assertIn('SMTPAuthenticationError', str(error.exception))
        self.assertNotIn('PRIVATE_CREDENTIAL', str(error.exception))
        closed.assert_called_once()

    def test_rejects_invalid_recipient_before_connecting(self):
        with patch('django.core.mail.backends.smtp.EmailBackend.open') as opened:
            with self.assertRaises(CommandError):
                call_command('test_smtp', to='one@example.test,two@example.test')
        opened.assert_not_called()

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.console.EmailBackend')
    def test_console_cannot_claim_smtp_success(self):
        with self.assertRaisesMessage(CommandError, 'SMTP is not enabled'):
            call_command('test_smtp')

    def test_zero_send_result_fails(self):
        with patch('django.core.mail.backends.smtp.EmailBackend.open'), \
                patch('django.core.mail.backends.smtp.EmailBackend.close'), \
                patch('django.core.mail.backends.smtp.EmailBackend.send_messages', return_value=0):
            with self.assertRaisesMessage(CommandError, 'did not accept'):
                call_command('test_smtp', to='controlled@example.test')


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend', OSCAR_URL_SCHEMA='https',
                   OSCAR_FROM_EMAIL='Abdeen Test <sender@example.test>', OSCAR_SAVE_SENT_EMAILS_TO_DB=False)
class NativeOscarEmailTests(ImageFixtureMedia, TestCase):
    @classmethod
    def setUpTestData(cls):
        test_checkout.CODCheckoutTests.setUpTestData.__func__(cls)
        site = Site.objects.get_current()
        site.domain = 'preview.example.test'
        site.save()

    def test_password_reset_uses_https_site_and_shared_sender_without_archiving_token(self):
        response = self.client.post(reverse('password-reset'), {'email': self.user.email})
        self.assertRedirects(response, reverse('password-reset-done'))
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, [self.user.email])
        self.assertEqual(message.from_email, 'Abdeen Test <sender@example.test>')
        self.assertIn('https://preview.example.test/password-reset/confirm/', message.body)
        self.assertFalse(get_model('communication', 'Email').objects.exists())

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend',
        EMAIL_HOST='smtp-relay.brevo.com', EMAIL_PORT=587, EMAIL_USE_TLS=True,
        EMAIL_HOST_USER='test-login', EMAIL_HOST_PASSWORD='test-key',
        ABDEEN_PASSWORD_RESET_HOST='shop.example.test', OSCAR_SAVE_SENT_EMAILS_TO_DB=True,
        ALLOWED_HOSTS=['alias.example.test'],
    )
    def test_reset_sends_branded_multipart_over_smtp_even_with_empty_oscar_templates(self):
        get_model('communication', 'CommunicationEventType').objects.create(
            code='PASSWORD_RESET', name='Password reset',
            email_subject_template='', email_body_template='', email_body_html_template='',
        )
        with patch('smtplib.SMTP') as smtp:
            response = self.client.post(
                reverse('password-reset'), {'email': self.user.email}, HTTP_HOST='alias.example.test',
            )
        self.assertRedirects(response, reverse('password-reset-done'), fetch_redirect_response=False)
        self.assertEqual(smtp.call_args.args, ('smtp-relay.brevo.com', 587))
        connection = smtp.return_value
        connection.starttls.assert_called_once()
        connection.login.assert_called_once_with('test-login', 'test-key')
        connection.sendmail.assert_called_once()
        sender, recipients, content = connection.sendmail.call_args.args
        self.assertEqual(parseaddr(sender), ('Abdeen Test', 'sender@example.test'))
        self.assertEqual(recipients, [self.user.email])
        message = BytesParser(policy=policy.default).parsebytes(content)
        self.assertEqual(message['Subject'], 'Reset your Abdeen Watches password')
        self.assertEqual(message['From'], 'Abdeen Test <sender@example.test>')
        plain = message.get_body(preferencelist=('plain',)).get_content()
        html = message.get_body(preferencelist=('html',)).get_content()
        link = next(line for line in plain.splitlines() if line.startswith('https://'))
        self.assertTrue(link.startswith('https://shop.example.test/password-reset/confirm/'))
        self.assertIn(f'href="{link}"', html)
        self.assertIn('Choose a new password</a>', html)
        self.assertFalse(get_model('communication', 'Email').objects.exists())

    def test_reset_delivery_failure_logs_no_private_details_and_keeps_neutral_confirmation(self):
        cases = [
            ({'side_effect': SMTPAuthenticationError(535, b'PRIVATE_REPLY')}, 'SMTPAuthenticationError'),
            ({'return_value': 0}, 'accepted no message'),
        ]
        for send, diagnostic in cases:
            with self.subTest(diagnostic=diagnostic), \
                    patch('django.core.mail.EmailMultiAlternatives.send', **send), \
                    self.assertLogs('config.password_reset', 'ERROR') as logs:
                response = self.client.post(reverse('password-reset'), {'email': self.user.email}, follow=True)
                self.assertContains(response, 'If an eligible account matches that email')
            log = '\n'.join(logs.output)
            self.assertIn(diagnostic, log)
            self.assertNotIn(self.user.email, log)
            self.assertNotIn('PRIVATE_REPLY', log)

    @override_settings(DEBUG=True, ALLOWED_HOSTS=['localhost'])
    def test_development_reset_links_back_to_local_server(self):
        self.client.post(reverse('password-reset'), {'email': self.user.email}, HTTP_HOST='localhost:8000')
        self.assertIn('http://localhost:8000/password-reset/confirm/', mail.outbox[0].body)

    def test_stock_save_sends_active_alert_once_when_product_becomes_available(self):
        self.stock.num_in_stock = 0
        self.stock.save()
        Alert = get_model('customer', 'ProductAlert')
        alert = Alert.objects.create(product=self.product, user=self.user, status=Alert.ACTIVE)
        self.stock.save()
        self.assertEqual(mail.outbox, [])
        self.stock.num_in_stock = 5
        self.stock.save()
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, [self.user.email])
        self.assertEqual(message.from_email, 'Abdeen Test <sender@example.test>')
        self.assertIn(self.product.title, message.body)
        self.assertIn('https://preview.example.test', message.body)
        alert.refresh_from_db()
        self.assertEqual(alert.status, Alert.CLOSED)
        self.stock.save()
        self.assertEqual(len(mail.outbox), 1)
