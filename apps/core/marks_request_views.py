from django import forms
from django.contrib import messages
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import OperationalError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .audit import log_action
from .decorators import admin_required, evaluator_required
from .evaluation_access import claimed_internships
from .form_responses import invalid_form_response
from .marks_access import decide_reopen_request, raise_reopen_request
from .models import FacultyInternshipSubmission, MarksReopenRequest
from .notifications import send_bulk_notification, send_notification


class ReopenForm(forms.Form):
    reason = forms.CharField(required=False, widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}))


class DecisionForm(forms.Form):
    decision = forms.ChoiceField(choices=(('approved', 'Approve'), ('rejected', 'Reject')))
    note = forms.CharField(required=False, widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}))


@evaluator_required
def faculty_requests(request):
    if request.user.profile.role == 'admin':
        return redirect('admin_marks_requests')
    states = FacultyInternshipSubmission.objects.filter(faculty=request.user, internship__in=claimed_internships(request.user)).select_related('internship__student', 'internship__organisation')
    rows = []
    for state in states:
        latest = state.reopen_requests.first()
        rows.append({'state': state, 'latest': latest, 'can_request': state.is_locked and (latest is None or latest.status != 'pending')})
    history = MarksReopenRequest.objects.filter(submission__in=states).select_related('submission__internship__student')
    return render(request, 'evaluator/marks_requests.html', {'rows': rows, 'history': history, 'active_tab': 'faculty_marks_requests'})


@evaluator_required
@require_POST
def request_reopen(request, pk):
    internship = get_object_or_404(claimed_internships(request.user), pk=pk)
    form = ReopenForm(request.POST)
    if form.is_valid():
        try:
            entry = raise_reopen_request(request.user, internship, form.cleaned_data['reason'])
        except ValidationError as exc:
            form.add_error(None, exc)
        except OperationalError:
            form.add_error(None, 'Another request is being processed. Please try again.')
        else:
            log_action(request, 'CREATE', 'MarksReopenRequest', record_id=entry.pk, new_value='Pending Admin review')
            admins = User.objects.filter(profile__role='admin', profile__is_active=True, profile__is_approved=True)
            send_bulk_notification(admins, 'Marks Access Request', f'{request.user.get_full_name() or request.user.email} requested marks access for internship #{internship.internship_number}.',
                                   'info', link='/dashboard/admin/marks-requests/')
            messages.success(request, 'Your request has been sent to Admin. Marks remain locked until it is approved.')
            return redirect('faculty_marks_requests')
    return invalid_form_response(request, form)


@admin_required
def admin_requests(request):
    requests = MarksReopenRequest.objects.select_related('submission__faculty', 'submission__internship__student', 'decided_by')
    return render(request, 'admin/marks_requests.html', {'requests': requests, 'active_tab': 'admin_marks_requests', 'pending_count': requests.filter(status='pending').count()})


@admin_required
@require_POST
def review_request(request, pk):
    get_object_or_404(MarksReopenRequest, pk=pk)
    form = DecisionForm(request.POST)
    if form.is_valid():
        try:
            entry = decide_reopen_request(request.user, pk, form.cleaned_data['decision'], form.cleaned_data['note'])
        except ValidationError as exc:
            form.add_error(None, exc)
        except OperationalError:
            form.add_error(None, 'Another decision is being processed. Please try again.')
        else:
            log_action(request, 'UPDATE', 'MarksReopenRequest', record_id=entry.pk, new_value={'status': entry.status, 'note': entry.decision_note})
            send_notification(entry.submission.faculty, 'Marks Access Request ' + entry.get_status_display(),
                f'Your marks access request for internship #{entry.submission.internship.internship_number} was {entry.status}.',
                'success' if entry.status == 'approved' else 'warning', link='/dashboard/evaluator/marks-requests/')
            messages.success(request, 'Marks access request ' + entry.status + '.')
            return redirect('admin_marks_requests')
    return invalid_form_response(request, form)
