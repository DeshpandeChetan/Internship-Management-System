from decimal import Decimal

from django.shortcuts import render, redirect, get_object_or_404
from .form_responses import invalid_form_response
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django import forms
from django.core.exceptions import ValidationError
from django.db import OperationalError
from django.http import JsonResponse
from django.utils import timezone
from django.db.models import Avg, Count, Q
from .models import InternshipRecord, AssessmentMarks, AssessmentComponent, AssessmentMarksHistory
from .forms import AssessmentMarksForm
from .marks_access import can_write_marks, persist_faculty_marks, LOCK_MESSAGE
from .evaluation_access import claimed_internships
from .decorators import evaluator_required
from apps.authentication.permissions import is_faculty_evaluator
from apps.core.audit import log_action
from apps.core.calculations import calculate_student_internship_progress
from apps.core.notifications import send_notification, send_bulk_notification


def _notify_on_status_change(marks, old_status, request):
    """Fire the two SRS notification triggers tied to marks status transitions."""
    new_status = marks.status
    if new_status == old_status:
        return
    if new_status == 'submitted':
        admin_users = User.objects.filter(profile__role='admin', profile__is_active=True)
        send_bulk_notification(
            admin_users,
            'Marks Ready for Approval',
            f'{marks.internship_record.student.name} ({marks.internship_record.student.register_number}) - '
            f'{marks.assessment_component.name} marks are submitted and awaiting approval.',
            'info'
        )
    elif new_status == 'approved':
        student_user = marks.internship_record.student.user
        if student_user:
            send_notification(
                student_user,
                'Final Marks Approved',
                f'Your {marks.assessment_component.name} marks for '
                f'{marks.internship_record.get_internship_type_display()} #{marks.internship_record.internship_number} '
                f'have been approved.',
                'success',
                link='/dashboard/student/marks/'
            )


def _can_access_assessment(user):
    return is_faculty_evaluator(user)


def _marks_access_response(request, message=LOCK_MESSAGE):
    if request.headers.get('x-requested-with') == 'XMLHttpRequest':
        return JsonResponse({'success': False, 'errors': {'__all__': [message]}}, status=403)
    messages.warning(request, message)
    return redirect('faculty_marks_requests')


def assessment_required(view_func):
    def wrapper(request, *args, **kwargs):
        if not _can_access_assessment(request.user):
            messages.error(request, 'Assessment access required.')
            return redirect('dashboard')
        return view_func(request, *args, **kwargs)
    return wrapper


def _assessment_internships_for(user):
    internships = claimed_internships(user).filter(
        verification_status__in=['verified', 'approved']
    ).select_related('student', 'organisation').prefetch_related('assessment_marks__assessment_component')

    role = user.profile.role
    return internships


def _marks_for(user):
    marks = AssessmentMarks.objects.select_related(
        'internship_record__student',
        'internship_record__organisation',
        'assessment_component',
        'evaluator',
        'locked_by',
    ).prefetch_related('edit_history__edited_by')

    role = user.profile.role
    if role == 'evaluator':
        marks = marks.filter(evaluator=user, internship_record__in=claimed_internships(user))
    return marks


def _snapshot(marks):
    return {
        'assessment_component': str(marks.assessment_component_id),
        'assessment_name': marks.assessment_name,
        'maximum_marks': str(marks.maximum_marks),
        'marks_awarded': str(marks.marks_awarded),
        'weightage': str(marks.weightage),
        'assessment_date': marks.assessment_date.isoformat() if marks.assessment_date else '',
        'status': marks.status,
        'remarks': marks.remarks,
        'locked_by': str(marks.locked_by_id) if marks.locked_by_id else None,
        'locked_at': marks.locked_at.isoformat() if marks.locked_at else None,
    }


def _prepare_marks_form(form, internship=None, user=None):
    form.fields['internship_record'].widget = forms.HiddenInput()
    form.fields['assessment_component'].queryset = AssessmentComponent.objects.filter(is_active=True)
    form.fields['assessment_date'].required = True
    if user and user.profile.role != 'admin':
        form.fields['status'].choices = [('draft', 'Draft'), ('submitted', 'Submitted')]
        if not form.is_bound and form.instance.status in ('approved', 'locked'):
            form.initial['status'] = 'draft'
        if internship:
            from .models import MarksReopenRequest
            form.allow_locked_edit = MarksReopenRequest.objects.filter(submission__faculty=user,
                submission__internship=internship, status='approved', used_at__isnull=True).exists()
    if internship:
        form.fields['internship_record'].initial = internship
        form.fields['internship_record'].queryset = InternshipRecord.objects.filter(pk=internship.pk)


def _apply_component_defaults(marks):
    component = marks.assessment_component
    if not marks.assessment_name:
        marks.assessment_name = component.name
    if not marks.maximum_marks:
        marks.maximum_marks = component.default_max_marks
    if marks.weightage in [None, Decimal('0')] and component.weightage:
        marks.weightage = component.weightage


@assessment_required
def evaluator_dashboard(request):
    """Evaluator Dashboard"""
    internships = _assessment_internships_for(request.user)
    marks = _marks_for(request.user)
    status_counts = {
        row['status']: row['count']
        for row in marks.values('status').annotate(count=Count('id'))
    }
    component_rows = marks.values('assessment_component__assessment_type').annotate(count=Count('id')).order_by('assessment_component__assessment_type')
    recent_marks = marks.order_by('-assessment_date', '-created_on')[:8]
    context = {
        'pending_assessments': internships.count(),
        'total_assessments': marks.count(),
        'approved_assessments': marks.filter(status='approved').count(),
        'locked_assessments': marks.filter(status='locked').count(),
        'average_marks': marks.aggregate(avg=Avg('marks_awarded'))['avg'],
        'status_chart': {
            'labels': [label for value, label in AssessmentMarks.STATUS_CHOICES],
            'data': [status_counts.get(value, 0) for value, label in AssessmentMarks.STATUS_CHOICES],
        },
        'component_chart': {
            'labels': [dict(AssessmentComponent.ASSESSMENT_TYPES).get(row['assessment_component__assessment_type'], 'Unassigned') for row in component_rows],
            'data': [row['count'] for row in component_rows],
        },
        'recent_marks': recent_marks,
        'active_tab': 'evaluator_dashboard'
    }
    context['claimed_internships_count'] = claimed_internships(request.user).count()
    context['available_internships_count'] = InternshipRecord.objects.filter(
        Q(evaluator_slot_one__isnull=True) | Q(evaluator_slot_two__isnull=True)
    ).exclude(Q(evaluator_slot_one=request.user) | Q(evaluator_slot_two=request.user)).count()
    return render(request, 'evaluator/dashboard.html', context)


@assessment_required
def pending_assessments(request):
    """View pending assessments"""
    internships = _assessment_internships_for(request.user).order_by('-submission_date', '-created_on')
    assessment_rows = []
    for internship in internships:
        form = AssessmentMarksForm(initial={
            'internship_record': internship,
            'assessment_date': timezone.now().date()
        })
        _prepare_marks_form(form, internship, request.user)
        assessment_rows.append({
            'internship': internship,
            'form': form,
            'can_edit_marks': can_write_marks(request.user, internship),
            'internship_progress': calculate_student_internship_progress(internship.student),
        })

    return render(request, 'evaluator/pending_assessments.html', {
        'assessment_rows': assessment_rows,
        'active_tab': 'evaluator_pending_assessments'
    })


@assessment_required
def enter_marks(request, pk):
    """Enter marks for assessment"""
    internship = get_object_or_404(_assessment_internships_for(request.user), pk=pk)
    if not can_write_marks(request.user, internship):
        return _marks_access_response(request)
    if request.method == 'POST':
        form = AssessmentMarksForm(request.POST, request.FILES)
        _prepare_marks_form(form, internship, request.user)
        if form.is_valid():
            marks = form.save(commit=False)
            marks.internship_record = internship
            marks.evaluator = request.user
            _apply_component_defaults(marks)
            if marks.status == 'locked':
                marks.locked_by = request.user
                marks.locked_at = timezone.now()
            try:
                if request.user.profile.role == 'evaluator':
                    persist_faculty_marks(request.user, internship, marks)
                else:
                    marks.save()
            except (ValidationError, OperationalError) as exc:
                return _marks_access_response(request, ' '.join(exc.messages) if isinstance(exc, ValidationError) else 'Another submission is being processed. Please try again.')
            log_action(
                request, 'CREATE', 'AssessmentMarks', record_id=marks.id,
                new_value=f'{marks.assessment_component.name}: {marks.marks_awarded}/{marks.maximum_marks} ({marks.status})'
            )
            _notify_on_status_change(marks, old_status='draft', request=request)
            messages.success(request, 'Marks submitted. Further entry or editing for this internship requires Admin approval.'
                             if request.user.profile.role == 'evaluator' and marks.status == 'submitted'
                             else 'Assessment marks saved successfully!')
            return redirect('evaluator_history')
        return invalid_form_response(request, form)
        return redirect('evaluator_pending_assessments')
    form = AssessmentMarksForm(initial={'internship_record': internship, 'assessment_date': timezone.now().date()})
    _prepare_marks_form(form, internship, request.user)
    return render(request, 'evaluator/enter_marks.html', {'internship': internship, 'form': form, 'active_tab': 'evaluator_pending_assessments'})


@assessment_required
def edit_marks(request, pk):
    """Edit existing marks"""
    marks = get_object_or_404(_marks_for(request.user), pk=pk)
    if request.user.profile.role == 'evaluator' and not can_write_marks(request.user, marks.internship_record):
        return _marks_access_response(request)
    if marks.status == 'locked' and request.user.profile.role == 'admin':
        messages.error(request, 'Locked marks cannot be edited.')
        return redirect('evaluator_history')

    if request.method == 'POST':
        old_values = _snapshot(marks)
        form = AssessmentMarksForm(request.POST, request.FILES, instance=marks)
        _prepare_marks_form(form, marks.internship_record, request.user)
        if form.is_valid():
            updated = form.save(commit=False)
            if not updated.evaluator_id:
                updated.evaluator = request.user
            _apply_component_defaults(updated)
            if updated.status == 'locked':
                updated.locked_by = request.user
                updated.locked_at = timezone.now()
            try:
                if request.user.profile.role == 'evaluator':
                    persist_faculty_marks(request.user, marks.internship_record, updated, old_values,
                                          request.POST.get('edit_reason', '').strip())
                else:
                    updated.save()
            except (ValidationError, OperationalError) as exc:
                return _marks_access_response(request, ' '.join(exc.messages) if isinstance(exc, ValidationError) else 'Another submission is being processed. Please try again.')
            new_values = _snapshot(updated)
            if old_values != new_values:
                if request.user.profile.role == 'admin':
                    AssessmentMarksHistory.objects.create(
                        assessment_marks=updated,
                        edited_by=request.user,
                        old_values=old_values,
                        new_values=new_values,
                        remarks=request.POST.get('edit_reason', '').strip()
                    )
                log_action(
                    request, 'UPDATE', 'AssessmentMarks', record_id=updated.id,
                    old_value=old_values, new_value=new_values
                )
                _notify_on_status_change(updated, old_values.get('status'), request)
            messages.success(request, 'Marks submitted. Further entry or editing for this internship requires Admin approval.'
                             if request.user.profile.role == 'evaluator' and updated.status == 'submitted'
                             else 'Marks updated successfully!')
            return redirect('evaluator_history')
        return invalid_form_response(request, form)
    form = AssessmentMarksForm(instance=marks)
    _prepare_marks_form(form, marks.internship_record, request.user)
    return render(request, 'evaluator/enter_marks.html', {'marks': marks, 'internship': marks.internship_record, 'form': form, 'active_tab': 'evaluator_history'})


@assessment_required
def lock_marks(request, pk):
    """Only Admin can lock approved marks."""
    if request.user.profile.role != 'admin':
        from django.http import HttpResponseForbidden
        return HttpResponseForbidden('Only Admin can lock approved marks.')
    marks = get_object_or_404(_marks_for(request.user), pk=pk)
    if request.method != 'POST':
        return redirect('evaluator_history')
    if marks.status != 'approved':
        messages.error(request, 'Only approved marks can be locked.')
        return redirect('evaluator_history')
    old_values = _snapshot(marks)
    marks.status = 'locked'
    marks.locked_by = request.user
    marks.locked_at = timezone.now()
    marks.save(update_fields=['status', 'locked_by', 'locked_at', 'updated_on'])
    new_values = _snapshot(marks)
    AssessmentMarksHistory.objects.create(
        assessment_marks=marks,
        edited_by=request.user,
        old_values=old_values,
        new_values=new_values,
        remarks='Marks locked after approval.'
    )
    log_action(
        request, 'LOCK', 'AssessmentMarks', record_id=marks.id,
        old_value=old_values, new_value=new_values
    )
    messages.success(request, 'Marks locked successfully.')
    return redirect('evaluator_history')


@assessment_required
def mark_history(request, pk):
    marks = get_object_or_404(_marks_for(request.user), pk=pk)
    history = [
        {
            'edited_by': item.edited_by.get_full_name() or item.edited_by.email if item.edited_by else '-',
            'edited_on': item.edited_on.strftime('%d %b %Y %I:%M %p'),
            'old_values': item.old_values,
            'new_values': item.new_values,
            'remarks': item.remarks or '-',
        }
        for item in marks.edit_history.all()
    ]
    return JsonResponse({'history': history})


@assessment_required
def assessment_history(request):
    """View assessment history"""
    marks = _marks_for(request.user).order_by('-assessment_date', '-created_on')
    for mark in marks:
        mark.can_edit_current_user = (mark.status != 'locked') if request.user.profile.role == 'admin' else can_write_marks(request.user, mark.internship_record)
    return render(request, 'evaluator/history.html', {
        'marks': marks,
        'active_tab': 'evaluator_history'
    })
