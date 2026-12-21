from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import InternshipRecord


def claimed_internships(user):
    records = InternshipRecord.objects.all()
    if user.profile.role == 'admin':
        return records
    if user.profile.role != 'evaluator':
        return records.none()
    return records.filter(Q(evaluator_slot_one=user) | Q(evaluator_slot_two=user))


def claim_internship(pk, user):
    """A conditional UPDATE serializes competing claims without a read/write race."""
    if user.profile.role != 'evaluator' or not user.is_active or not user.profile.can_login():
        return False
    with transaction.atomic():
        available = InternshipRecord.objects.filter(pk=pk).exclude(
            Q(evaluator_slot_one=user) | Q(evaluator_slot_two=user),
        )
        for field, timestamp in (('evaluator_slot_one', 'slot_one_claimed_at'), ('evaluator_slot_two', 'slot_two_claimed_at')):
            if available.filter(**{field + '__isnull': True}).update(**{field: user, timestamp: timezone.now()}):
                return True
    return False


def fully_claimed_students(user):
    """Full consolidation contains other internship details: require access to all of them."""
    from .models import Student
    claimed = claimed_internships(user)
    unclaimed = InternshipRecord.objects.exclude(pk__in=claimed.values('pk')).values('student_id')
    return Student.objects.filter(internships__in=claimed).exclude(pk__in=unclaimed).distinct()
