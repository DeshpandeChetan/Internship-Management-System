# # apps/authentication/adapter.py

from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from allauth.account.adapter import DefaultAccountAdapter
from django.shortcuts import redirect
from django.contrib.auth.models import User
from django.urls import reverse
from django.contrib import messages
from django.core.exceptions import ValidationError
from allauth.core.exceptions import ImmediateHttpResponse
from .account_status import account_status_message, PENDING_MESSAGE
from .validators import validate_student_email
from apps.authentication.models import UserProfile  # Correct import

import logging
logger = logging.getLogger(__name__)

class CustomAccountAdapter(DefaultAccountAdapter):
    def pre_login(self, request, user, **kwargs):
        status = account_status_message(user)
        if status:
            messages.warning(request, status) if status == PENDING_MESSAGE else messages.error(request, status)
            return redirect('login')
        return super().pre_login(request, user, **kwargs)


class CustomSocialAccountAdapter(DefaultSocialAccountAdapter):
    """Custom adapter for Google OAuth login"""

    def pre_social_login(self, request, sociallogin):
        """
        Link Google login to an existing admin-created user by email.

        Admin-created users do not have a SocialAccount row yet, so without this
        allauth treats the Google identity as a new social signup.
        """
        if sociallogin.is_existing:
            status = account_status_message(sociallogin.user)
            if status:
                messages.error(request, status)
                raise ImmediateHttpResponse(redirect('login'))
            self._validate_domain(request, self._get_social_email(sociallogin) or sociallogin.user.email)
            return

        email = self._get_social_email(sociallogin)
        if not email:
            messages.error(request, 'Email not found from Google account.')
            raise ImmediateHttpResponse(redirect('login'))

        existing_user = User.objects.filter(email__iexact=email).first()
        if existing_user:
            status = account_status_message(existing_user)
            if status:
                messages.error(request, status)
                raise ImmediateHttpResponse(redirect('login'))
        self._validate_domain(request, email)
        if not existing_user:
            return

        sociallogin.connect(request, existing_user)
        logger.info("Linked Google account for existing user %s", existing_user.email)

    def _validate_domain(self, request, email):
        try:
            validate_student_email(email)
        except ValidationError as exc:
            messages.error(request, ' '.join(exc.messages))
            raise ImmediateHttpResponse(redirect('login'))

    def _get_social_email(self, sociallogin):
        for email_address in sociallogin.email_addresses:
            if email_address.email:
                return email_address.email.strip().lower()

        email = sociallogin.account.extra_data.get('email')
        if email:
            return email.strip().lower()

        return ''
    
    def save_user(self, request, sociallogin, form=None):
        email = (form.cleaned_data.get('email') if form else None) or self._get_social_email(sociallogin)
        self._validate_domain(request, email)
        user = super().save_user(request, sociallogin, form)
        
        if not user.username:
            user.username = user.email.split('@')[0]
            user.save()
        
        # Create UserProfile with pending approval
        profile, created = UserProfile.objects.get_or_create(
            user=user,
            defaults={
                'role': 'student',
                'is_approved': False,
                'is_active': True,
                'phone_number': ''
            }
        )
        if created:
            logger.info(f"Created pending profile for {user.email}")
        
        return user
    
    def get_login_redirect_url(self, request):
        if not request.user.is_authenticated:
            return reverse('login')
        
        if not hasattr(request.user, 'profile'):
            messages.error(request, 'Profile not found. Contact admin.')
            return reverse('login')
        
        profile = request.user.profile
        
        if not profile.is_approved:
            messages.warning(request, PENDING_MESSAGE)
            return reverse('login')
        
        # Role-based redirect
        role_redirects = {
            'admin': 'admin_dashboard',
            'faculty_mentor': 'mentor_dashboard',
            'evaluator': 'evaluator_dashboard',
            'hod': 'hod_dashboard',
            'student': 'student_dashboard',
        }
        return reverse(role_redirects.get(profile.role, 'student_dashboard'))
