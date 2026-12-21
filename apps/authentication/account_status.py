PENDING_MESSAGE = 'Your account requires admin approval before access is granted.'
DEACTIVATED_MESSAGE = 'Your account has been deactivated. Please contact administrator.'


def account_status_message(user):
    from .models import UserProfile
    from apps.core.models import Student

    profile = UserProfile.all_objects.filter(user=user).first()
    student_deleted = Student.all_objects.filter(user=user, deleted_at__isnull=False).exists()
    if not user.is_active or student_deleted or (profile and (not profile.is_active or profile.deleted_at or profile.is_history_reference)):
        return DEACTIVATED_MESSAGE
    if profile is None:
        return 'User profile not found. Please contact admin.'
    if not profile.is_approved or profile.role not in dict(UserProfile.ROLE_CHOICES):
        return PENDING_MESSAGE
    return None
