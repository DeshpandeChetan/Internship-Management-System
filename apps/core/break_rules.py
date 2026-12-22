from datetime import timedelta

from django.core.exceptions import ValidationError


def anniversary(value, years):
    try:
        return value.replace(year=value.year + years)
    except ValueError:
        return value.replace(year=value.year + years, day=28)


def break_periods(student):
    start, end = student.degree_start_date, student.degree_end_date
    if not start or not end or end <= start:
        return {}
    fifth = anniversary(start, 4)
    periods = {'regular': (start, min(end, fifth - timedelta(days=1)))}
    if end >= fifth:
        periods['assessment'] = (fifth, min(end, anniversary(start, 5) - timedelta(days=1)))
    return periods


def validate_break_period(record):
    if not record.student_id:
        return
    periods = break_periods(record.student)
    if not periods:
        raise ValidationError('Configure the student\'s programme start and end dates before adding a break.')
    errors = {}
    start, end = record.student.degree_start_date, record.student.degree_end_date
    for field in ('start_date', 'end_date'):
        value = getattr(record, field)
        if value and not start <= value <= end:
            errors[field] = 'Break dates must fall within the student\'s programme start and end dates.'
    period = periods.get(record.break_type)
    if record.break_type in ('regular', 'assessment'):
        if not period:
            errors['break_type'] = 'This break type is not available during the student\'s programme.'
        else:
            for field in ('start_date', 'end_date'):
                value = getattr(record, field)
                if value and not period[0] <= value <= period[1] and field not in errors:
                    errors[field] = ('Regular Internship Break must fall within years 1-4.' if record.break_type == 'regular'
                                     else 'Assessment Break must fall within year 5.')
    if record.start_date and record.end_date and record.end_date <= record.start_date:
        errors['end_date'] = 'Break end date must be after break start date.'
    if errors:
        raise ValidationError(errors)
