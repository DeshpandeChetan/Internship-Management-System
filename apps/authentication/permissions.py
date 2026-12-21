from functools import wraps

from django.contrib import messages
from django.shortcuts import redirect


def has_role(user, roles):
    profile = getattr(user, 'profile', None)
    return bool(user.is_authenticated and user.is_active and profile and profile.can_login() and profile.role in roles)


def is_admin(user):
    return has_role(user, ('admin',))


def is_faculty_evaluator(user):
    return has_role(user, ('evaluator', 'admin'))


def is_student(user):
    return has_role(user, ('student',))


def role_required(allowed_roles=()):
    def decorator(view_func):
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect('login')
            if has_role(request.user, allowed_roles):
                return view_func(request, *args, **kwargs)
            messages.error(request, 'You do not have permission to access this page.')
            return redirect('dashboard')
        return wrapper
    return decorator
