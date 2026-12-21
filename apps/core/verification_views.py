from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.contrib.auth.models import User
from django.http import JsonResponse
from django.utils import timezone
from django.db.models import Count
from django.db import OperationalError
from django.views.decorators.http import require_POST
from .models import Student, InternshipRecord, AssessmentMarks
from .evaluation_access import claimed_internships, claim_internship
from .decorators import evaluator_required
from .display import user_name_with_role
from .documents import internship_document_url
from .forms import InternshipDecisionForm
from apps.core.audit import log_action
from apps.core.notifications import send_notification, send_bulk_notification
from apps.core.calculations import calculate_student_internship_progress


def get_claimed_internship_or_404(request, pk):
    return get_object_or_404(claimed_internships(request.user).select_related(
        'student', 'organisation', 'created_by', 'updated_by', 'verified_by', 'verified_by__profile'), pk=pk)


@evaluator_required
def student_list(request):
    students = Student.objects.select_related('programme', 'batch').order_by('register_number')
    return render(request, 'evaluator/verification_students.html', {'students': students, 'active_tab': 'evaluator_students'})


@evaluator_required
def student_detail(request, pk):
    student = get_object_or_404(Student.objects.select_related('programme', 'batch'), pk=pk)
    return JsonResponse({
        'register_number': student.register_number, 'name': student.name, 'email': student.email,
        'programme': student.programme.name if student.programme else '-',
        'batch': student.batch.name if student.batch else '-', 'status': student.get_status_display(),
    })


@evaluator_required
def pending_verification(request):
    """View pending verifications"""
    internships = claimed_internships(request.user).filter(
        verification_status__in=['submitted', 'resubmitted']
    ).select_related('student', 'organisation')
    
    return render(request, 'evaluator/verification_pending_verification.html', {
        'internships': internships,
        'active_tab': 'evaluator_pending_verification'
    })

@evaluator_required
def verify_internship(request, pk):
    """Verify an internship"""
    internship = get_claimed_internship_or_404(request, pk)
    if request.method == 'POST':
        form = InternshipDecisionForm(request.POST)
        if not form.is_valid():
            from .form_responses import invalid_form_response
            return invalid_form_response(request, form)
        action = form.cleaned_data['action']
        remarks = form.cleaned_data['remarks']

        old_status = internship.verification_status
        internship.verification_status = action
        internship.verified_by = request.user
        internship.verified_at = timezone.now()
        if remarks:
            internship.remarks = remarks
        internship.save()

        log_action(
            request, 'VERIFY', 'InternshipRecord', record_id=internship.id,
            old_value=old_status, new_value=internship.verification_status
        )

        if action == 'needs_correction' and internship.student.user_id:
            send_notification(
                internship.student.user,
                'Internship Needs Correction',
                f'Your {internship.get_internship_type_display()} #{internship.internship_number} '
                f'({internship.organisation.name}) was sent back for correction: {remarks}',
                'warning',
                link='/dashboard/student/internships/'
            )
        elif action == 'verified':
            evaluator_users = User.objects.filter(pk__in=[internship.evaluator_slot_one_id, internship.evaluator_slot_two_id], profile__is_active=True, profile__is_approved=True)
            send_bulk_notification(
                evaluator_users,
                'Marks Pending',
                f'{internship.student.name} ({internship.student.register_number}) - '
                f'{internship.get_internship_type_display()} #{internship.internship_number} is verified and ready for marks entry.',
                'info'
            )

        messages.success(request, f'Internship marked as {internship.get_verification_status_display()}.')
        return redirect(request.META.get('HTTP_REFERER', 'evaluator_pending_verification'))
    return render(request, 'evaluator/verification_verify_internship.html', {'internship': internship})

@evaluator_required
def internship_detail(request, pk):
    """Return assigned internship details for modal."""
    internship = get_claimed_internship_or_404(request, pk)
    return JsonResponse({
        'student': f'{internship.student.name} ({internship.student.register_number})',
        'type': internship.get_internship_type_display(),
        'number': internship.internship_number,
        'academic_phase': internship.academic_phase or '-',
        'organisation': internship.organisation.name,
        'semester': internship.related_semester or '-',
        'period': f"{internship.start_date.strftime('%d %b %Y')} - {internship.end_date.strftime('%d %b %Y')}",
        'duration': f'{internship.duration} days' if internship.duration is not None else '-',
        'mode': internship.get_mode_display(),
        'completion_status': internship.get_completion_status_display(),
        'verification_status': internship.get_verification_status_display(),
        'submission_date': internship.submission_date.strftime('%d %b %Y') if internship.submission_date else '-',
        'document': internship_document_url(internship, 'supporting_document'),
        'certificate': internship_document_url(internship, 'certificate_upload'),
        'report': internship_document_url(internship, 'report_upload'),
        'date_override': 'Yes' if internship.date_override_approved else 'No',
        'date_override_reason': internship.date_override_reason or '-',
        'break_overlap': 'Yes' if internship.has_break_overlap else 'No',
        'overlapping_breaks': [
            f"{break_record.get_break_type_display()} ({break_record.start_date.strftime('%d %b %Y')} - {break_record.end_date.strftime('%d %b %Y')})"
            for break_record in internship.overlapping_breaks
        ],
        'nature_of_work': internship.nature_of_work or '-',
        'remarks': internship.remarks or '-',
        'created_by': internship.created_by.get_full_name() or internship.created_by.email if internship.created_by else '-',
        'updated_by': internship.updated_by.get_full_name() or internship.updated_by.email if internship.updated_by else '-',
        'verified_by': user_name_with_role(internship.verified_by),
        'student_progress': calculate_student_internship_progress(internship.student),
    })

@evaluator_required
def all_internships(request):
    records = InternshipRecord.objects.select_related(
        'student__batch', 'evaluator_slot_one', 'evaluator_slot_two').order_by('-created_on')
    if request.GET.get('mine') == '1':
        records = records.filter(pk__in=claimed_internships(request.user).values('pk'))
    rows = []
    for record in records:
        owned = request.user.pk in (record.evaluator_slot_one_id, record.evaluator_slot_two_id)
        rows.append({'internship': record, 'can_view': owned or request.user.profile.role == 'admin',
                     'can_claim': request.user.profile.role == 'evaluator' and not owned and record.occupied_evaluator_slots < 2})
    return render(request, 'evaluator/internship_pool.html', {
        'rows': rows, 'active_tab': 'evaluator_all_internships' if request.user.profile.role == 'evaluator' else 'admin_evaluator_slots',
    })


@evaluator_required
@require_POST
def claim(request, pk):
    if request.user.profile.role != 'evaluator':
        from django.http import HttpResponseForbidden
        return HttpResponseForbidden('Only Faculty Evaluators can claim slots.')
    get_object_or_404(InternshipRecord, pk=pk)
    try:
        claimed = claim_internship(pk, request.user)
    except OperationalError:
        messages.warning(request, 'Another claim is being processed. Please refresh and try again.')
        return redirect('evaluator_all_internships')
    if claimed:
        log_action(request, 'UPDATE', 'InternshipRecord', record_id=pk, new_value='Evaluator slot claimed')
        messages.success(request, 'Evaluator slot claimed. You can now access this internship.')
    else:
        messages.error(request, 'You already claimed this internship, both slots are occupied, or it is not available.')
    return redirect('evaluator_all_internships')

