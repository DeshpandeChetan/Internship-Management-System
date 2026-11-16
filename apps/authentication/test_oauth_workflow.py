from allauth.account.models import EmailAddress
from allauth.core.context import request_context
from allauth.socialaccount.internal.flows.login import complete_login
from allauth.socialaccount.models import SocialAccount, SocialApp, SocialLogin
from django.contrib.auth import SESSION_KEY
from django.contrib.auth.models import AnonymousUser, User
from django.contrib.messages import get_messages
from django.contrib.messages.middleware import MessageMiddleware
from django.contrib.sessions.middleware import SessionMiddleware
from django.contrib.sites.models import Site
from django.test import RequestFactory, TestCase
from django.urls import reverse

from .account_status import DEACTIVATED_MESSAGE, PENDING_MESSAGE
from .models import BlockedLoginIdentity, UserProfile


class OAuthWorkflowTests(TestCase):
    def setUp(self):
        app = SocialApp.objects.create(provider='google', name='Google', client_id='test', secret='test')
        app.sites.add(Site.objects.get_current())

    def login(self, email, uid='google-test'):
        request = RequestFactory().get('/accounts/google/login/callback/')
        SessionMiddleware(lambda r: None).process_request(request)
        MessageMiddleware(lambda r: None).process_request(request)
        request.user = AnonymousUser()
        social = SocialLogin(user=User(email=email, first_name='Google', last_name='User'),
                             account=SocialAccount(provider='google', uid=uid, extra_data={'email': email}),
                             email_addresses=[EmailAddress(email=email, verified=True, primary=True)])
        from allauth.socialaccount.adapter import get_adapter
        social.provider = get_adapter(request).get_provider(request, 'google')
        with request_context(request):
            response = complete_login(request, social)
        return request, response, [str(message) for message in get_messages(request)]

    def test_unknown_university_user_creates_one_pending_request_not_session(self):
        email = 'new@law.christuniversity.in'
        request, response, notices = self.login(email)
        self.assertEqual(response.url, reverse('login'))
        self.assertEqual(notices, [PENDING_MESSAGE])
        self.assertNotIn(SESSION_KEY, request.session)
        self.assertEqual(UserProfile.pending_requests().count(), 1)
        request, response, notices = self.login(email)
        self.assertEqual(notices, [PENDING_MESSAGE])
        self.assertEqual(UserProfile.pending_requests().count(), 1)

    def test_external_unknown_user_is_not_registered(self):
        request, response, notices = self.login('external@gmail.com')
        self.assertEqual(notices, ['Please use a christuniversity.in email address.'])
        self.assertEqual(User.objects.count(), 0)
        self.assertNotIn(SESSION_KEY, request.session)

    def test_deactivated_and_deleted_users_do_not_create_pending_requests(self):
        for index, state in enumerate(('inactive', 'deleted')):
            email = f'{state}@christuniversity.in'
            user = User.objects.create_user(state, email)
            profile = UserProfile.objects.create(user=user, role='faculty_mentor', is_approved=True)
            if state == 'inactive':
                profile.is_active = False
                profile.save()
            else:
                profile.delete()
            request, response, notices = self.login(email, uid=str(index))
            self.assertEqual(notices, [DEACTIVATED_MESSAGE])
            self.assertNotIn(SESSION_KEY, request.session)
            self.assertEqual(UserProfile.pending_requests().count(), 0)

    def test_same_google_identity_first_time_deactivated_and_permanently_deleted(self):
        from django.db import transaction
        from apps.core.permanent_deletion import delete_preserving_history

        email = 'returning@mba.christuniversity.in'
        uid = 'same-google-account'
        admin = User.objects.create_superuser('admin', 'admin@christuniversity.in', 'password')
        self.client.force_login(admin)

        request, response, notices = self.login(email, uid)
        self.assertEqual(notices, [PENDING_MESSAGE])
        self.assertNotIn(SESSION_KEY, request.session)
        user = User.objects.get(email=email)
        original_pk = user.pk
        self.assertContains(self.client.get(reverse('admin_pending_users')), email)
        self.assertEqual(self.client.get(reverse('admin_users')).context['pending_user_count'], 1)
        self.client.post(reverse('admin_pending_user_decision', args=[user.pk]), {'action': 'faculty'})
        self.assertEqual(self.client.get(reverse('admin_users')).context['pending_user_count'], 0)

        profile = UserProfile.objects.get(user=user)
        profile.is_active = False
        profile.save()
        request, response, notices = self.login(email, uid)
        self.assertEqual(notices, [DEACTIVATED_MESSAGE])
        self.assertNotIn(SESSION_KEY, request.session)
        self.assertEqual(User.objects.filter(email=email).count(), 1)
        self.assertEqual(UserProfile.pending_requests().count(), 0)

        profile.delete()
        with transaction.atomic():
            delete_preserving_history(profile)
        self.assertFalse(User.objects.filter(pk=original_pk).exists())
        self.assertFalse(SocialAccount.objects.filter(provider='google', uid=uid).exists())
        self.assertFalse(EmailAddress.objects.filter(email__iexact=email).exists())
        # A hash written by an older deployment must not block a new signup.
        BlockedLoginIdentity.objects.create(email_hash=BlockedLoginIdentity.key(email))
        request, response, notices = self.login(email, uid)
        self.assertEqual(response.url, reverse('login'))
        self.assertEqual(notices, [PENDING_MESSAGE])
        self.assertNotIn(SESSION_KEY, request.session)
        replacement = User.objects.get(email=email)
        self.assertNotEqual(replacement.pk, original_pk)
        self.assertFalse(replacement.profile.is_approved)
        self.assertEqual(SocialAccount.objects.get(provider='google', uid=uid).user_id, replacement.pk)
        self.assertContains(self.client.get(reverse('admin_pending_users')), email)
        self.assertEqual(self.client.get(reverse('admin_users')).context['pending_user_count'], 1)
        self.login(email, uid)
        self.assertEqual(UserProfile.pending_requests().count(), 1)

    def test_institutional_domain_boundaries(self):
        from django.core.exceptions import ValidationError
        from .validators import validate_student_email
        for domain in ('christuniversity.in', 'law.christuniversity.in', 'mba.christuniversity.in',
                       'msds.christuniversity.in', 'research.law.christuniversity.in', 'LAW.CHRISTUNIVERSITY.IN'):
            with self.subTest(domain=domain):
                validate_student_email('student@' + domain)
        for domain in ('gmail.com', 'msdschristuniversity.in', 'fakechristuniversity.in',
                       'christuniversity.in.example.com'):
            with self.subTest(domain=domain), self.assertRaises(ValidationError):
                validate_student_email('student@' + domain)

    def test_approved_mentor_authenticates_and_dashboard_redirect_is_preserved(self):
        user = User.objects.create_user('mentor', 'mentor@christuniversity.in')
        UserProfile.objects.create(user=user, role='faculty_mentor', is_approved=True)
        request, response, notices = self.login(user.email)
        self.assertIn(SESSION_KEY, request.session)
        self.assertEqual(len(notices), 1)
        self.assertNotIn(PENDING_MESSAGE, notices)
        self.client.force_login(user)
        self.assertRedirects(self.client.get(reverse('dashboard')), reverse('mentor_dashboard'))

    def test_pending_list_and_badge_follow_approval_and_rejection(self):
        admin = User.objects.create_superuser('admin', 'admin@christuniversity.in', 'password')
        self.client.force_login(admin)
        for index, decision in enumerate(('student', 'faculty', 'reject')):
            user = User.objects.create_user(f'pending{index}', f'pending{index}@christuniversity.in')
            UserProfile.objects.create(user=user, role='student', is_approved=False)
            self.assertEqual(self.client.get(reverse('admin_users')).context['pending_user_count'], 1)
            response = self.client.get(reverse('admin_pending_users'))
            self.assertContains(response, user.email)
            self.client.post(reverse('admin_pending_user_decision', args=[user.pk]), {'action': decision})
            self.assertEqual(self.client.get(reverse('admin_users')).context['pending_user_count'], 0)
            self.assertEqual(UserProfile.pending_requests().count(), 0)
