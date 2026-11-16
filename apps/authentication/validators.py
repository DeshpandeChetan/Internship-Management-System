import re

from django.core.exceptions import ValidationError
from django.core.validators import validate_email


def validate_student_email(value):
    """Accept the university domain and genuine subdomains, never lookalike suffixes."""
    validate_email(value)
    domain = value.rsplit('@', 1)[1].lower()
    if domain != 'christuniversity.in' and not domain.endswith('.christuniversity.in'):
        raise ValidationError(
            'Please use a christuniversity.in email address.',
            code='invalid_student_email_domain',
        )
    return value


def validate_mobile_number(value):
    """Allow optional blanks; supplied numbers must contain ten ASCII digits."""
    if value is None or value == '':
        return ''
    value = str(value)
    if not re.fullmatch(r'[0-9]{10}', value):
        raise ValidationError('Enter exactly 10 digits (0-9) for the mobile number.', code='invalid_mobile')
    return value
