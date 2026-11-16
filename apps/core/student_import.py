"""Validation of individual student spreadsheet rows before any account is created."""
from datetime import datetime

from django.core.exceptions import ValidationError
from apps.authentication.validators import validate_student_email

from .models import Batch, Programme, Student


PROGRAMME_NAME_COLUMNS = ('programme_name', 'program_name', 'programme', 'program')
REQUIRED_COLUMNS = ('register_number', 'name', 'email', 'batch', 'degree_start_date', 'degree_end_date')


def student_from_upload_row(row, created_by):
    values = {key: str(value).strip() for key, value in row.items()}
    errors = {}
    if values.get('email'):
        try:
            validate_student_email(values['email'])
        except ValidationError as exc:
            errors['email'] = ' '.join(exc.messages)
    for field in REQUIRED_COLUMNS:
        if not values.get(field):
            errors[field] = 'This field is required.'

    name_column = next((key for key in PROGRAMME_NAME_COLUMNS if key in values), None)
    programme_field = name_column or 'programme_code'
    programme_value = values.get(programme_field, '')
    programme = None
    if not programme_value:
        errors[programme_field] = 'Enter the programme name.' if name_column else 'Enter the programme code.'
    else:
        matches = Programme.objects.filter(**{('name__iexact' if name_column else 'code__iexact'): programme_value})
        if matches.count() > 1:
            errors[programme_field] = 'The programme name is ambiguous. Contact an administrator.'
        else:
            programme = matches.first()
            if programme is None:
                errors[programme_field] = f"Programme {'name' if name_column else 'code'} '{programme_value}' was not found. Use an existing programme."

    batch = None
    if programme and values.get('batch'):
        batch = Batch.objects.filter(name__iexact=values['batch'], programme=programme).first()
        if batch is None:
            errors['batch'] = f"Batch '{values['batch']}' was not found for programme '{programme.name}'."

    dates = {}
    for field in ('degree_start_date', 'degree_end_date'):
        if values.get(field):
            try:
                dates[field] = datetime.fromisoformat(values[field]).date()
            except ValueError:
                errors[field] = 'Enter a valid date in YYYY-MM-DD format.'
    if len(dates) == 2 and dates['degree_end_date'] <= dates['degree_start_date']:
        errors['degree_end_date'] = 'Degree end date must be after degree start date.'

    student = Student(
        register_number=values.get('register_number', ''), name=values.get('name', ''),
        email=values.get('email', '').lower(), mobile=values.get('mobile', ''),
        programme=programme, batch=batch, created_by=created_by, **dates,
    )
    try:
        student.full_clean()
    except ValidationError as exc:
        for field, field_errors in exc.message_dict.items():
            errors.setdefault(field, ' '.join(field_errors))
    if errors:
        raise ValidationError(errors)
    return student
