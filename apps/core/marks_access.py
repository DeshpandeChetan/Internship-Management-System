from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .evaluation_access import claimed_internships
from .models import AssessmentMarksHistory, FacultyInternshipSubmission, MarksReopenRequest


LOCK_MESSAGE = 'Marks have already been submitted for this internship. Request Admin approval before adding or editing marks.'


def submission_state(user, internship):
    return FacultyInternshipSubmission.objects.filter(faculty=user, internship=internship).first()


def can_write_marks(user, internship):
    if user.profile.role == 'admin':
        return True
    state = submission_state(user, internship)
    if state:
        return not state.is_locked
    return not internship.assessment_marks.filter(evaluator=user).exclude(status='draft').exists()


def _state_for_write(user, internship):
    legacy = internship.assessment_marks.filter(evaluator=user).exclude(status='draft').order_by('created_on').first()
    return FacultyInternshipSubmission.objects.get_or_create(faculty=user, internship=internship, defaults={
        'is_locked': bool(legacy), 'first_submitted_at': legacy.created_on if legacy else None,
        'last_submitted_at': legacy.updated_on if legacy else None, 'submission_count': 1 if legacy else 0,
    })[0]


def _reserve(state, require_unlocked=False):
    rows = FacultyInternshipSubmission.objects.filter(pk=state.pk)
    if require_unlocked:
        rows = rows.filter(is_locked=False)
    if not rows.update(write_version=F('write_version') + 1):
        raise ValidationError(LOCK_MESSAGE)
    state.refresh_from_db()


def persist_faculty_marks(user, internship, marks, old_values=None, edit_reason=''):
    if user.profile.role != 'evaluator' or not user.is_active or not user.profile.can_login() or not claimed_internships(user).filter(pk=internship.pk).exists():
        raise ValidationError('Claim this internship before entering marks.')
    if marks.evaluator_id != user.pk or marks.internship_record_id != internship.pk:
        raise ValidationError('Marks access is limited to your own evaluation of this internship.')
    state = _state_for_write(user, internship)
    return _persist_reserved_marks(user, internship, marks, state, old_values, edit_reason)


@transaction.atomic
def _persist_reserved_marks(user, internship, marks, state, old_values, edit_reason):
    from .evaluator_views import _snapshot
    _reserve(state, require_unlocked=True)
    creating = marks._state.adding
    if not creating:
        marks.locked_by = None
        marks.locked_at = None
    marks.save()
    if old_values is not None and old_values != _snapshot(marks):
        AssessmentMarksHistory.objects.create(assessment_marks=marks, edited_by=user,
            old_values=old_values, new_values=_snapshot(marks), remarks=edit_reason)
    if marks.status == 'submitted':
        now = timezone.now()
        # Final submission includes this faculty member's saved draft components only.
        for draft in internship.assessment_marks.filter(evaluator=user, status='draft').exclude(pk=marks.pk):
            before = _snapshot(draft)
            draft.status = 'submitted'
            draft.save(update_fields=['status', 'updated_on'])
            AssessmentMarksHistory.objects.create(assessment_marks=draft, edited_by=user,
                old_values=before, new_values=_snapshot(draft), remarks='Final faculty internship submission.')
        state.is_locked = True
        state.first_submitted_at = state.first_submitted_at or now
        state.last_submitted_at = now
        state.submission_count += 1
        state.save(update_fields=['is_locked', 'first_submitted_at', 'last_submitted_at', 'submission_count'])
        state.reopen_requests.filter(status='approved', used_at__isnull=True).update(used_at=now)
    return marks


@transaction.atomic
def raise_reopen_request(user, internship, reason):
    if not user.is_active or not user.profile.can_login() or not claimed_internships(user).filter(pk=internship.pk).exists() or user.profile.role != 'evaluator':
        raise ValidationError('You can request access only for an internship you have claimed.')
    state = _state_for_write(user, internship)
    _reserve(state)
    if not state.is_locked:
        raise ValidationError('Marks editing is already enabled for this internship.')
    if state.reopen_requests.filter(status='pending').exists():
        raise ValidationError('An access request is already pending for this internship.')
    return MarksReopenRequest.objects.create(submission=state, reason=reason.strip())


@transaction.atomic
def decide_reopen_request(user, request_id, decision, note=''):
    if user.profile.role != 'admin' or not user.is_active or not user.profile.can_login() or decision not in ('approved', 'rejected'):
        raise ValidationError('Admin approval or rejection is required.')
    entry = MarksReopenRequest.objects.get(pk=request_id)
    _reserve(entry.submission)
    entry.refresh_from_db()
    if entry.status != 'pending':
        raise ValidationError('This request has already been reviewed.')
    if decision == 'approved':
        faculty = entry.submission.faculty
        profile = getattr(faculty, 'profile', None)
        if not faculty.is_active or not profile or profile.role != 'evaluator' or not profile.can_login() or not claimed_internships(faculty).filter(pk=entry.submission.internship_id).exists():
            raise ValidationError('This faculty member no longer has claimed access to the internship.')
        FacultyInternshipSubmission.objects.filter(pk=entry.submission_id).update(is_locked=False)
    entry.status = decision
    entry.decided_by = user
    entry.decided_at = timezone.now()
    entry.decision_note = note.strip()
    entry.save(update_fields=['status', 'decided_by', 'decided_at', 'decision_note'])
    return entry
