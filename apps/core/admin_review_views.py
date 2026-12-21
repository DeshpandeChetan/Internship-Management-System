from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .audit import log_action
from .decorators import admin_required
from .form_responses import invalid_form_response
from .forms import InternshipDecisionForm
from .models import InternshipRecord


@admin_required
def approvals(request):
    records = InternshipRecord.objects.filter(verification_status='verified', completion_status='pending').select_related('student', 'organisation')
    return render(request, 'admin/internship_approvals.html', {'internships': records, 'active_tab': 'admin_approvals'})


@admin_required
@require_POST
def approve_record(request, pk):
    record = get_object_or_404(InternshipRecord, pk=pk, verification_status='verified', completion_status='pending')
    old = record.completion_status
    record.completion_status = 'completed'
    record.verification_status = 'approved'
    record.save(update_fields=['completion_status', 'verification_status', 'updated_on'])
    log_action(request, 'APPROVE', 'InternshipRecord', record_id=record.pk, old_value=old, new_value=record.completion_status)
    messages.success(request, 'Internship completion approved.')
    return redirect('admin_approvals')


@admin_required
@require_POST
def reject_record(request, pk):
    record = get_object_or_404(InternshipRecord, pk=pk, verification_status='verified', completion_status='pending')
    form = InternshipDecisionForm({'action': 'rejected', 'remarks': request.POST.get('remarks', '')})
    if not form.is_valid():
        return invalid_form_response(request, form)
    record.verification_status = 'rejected'
    record.remarks = form.cleaned_data['remarks']
    record.save(update_fields=['verification_status', 'remarks', 'updated_on'])
    log_action(request, 'REJECT', 'InternshipRecord', record_id=record.pk, old_value='verified', new_value='rejected')
    messages.success(request, 'Internship rejected.')
    return redirect('admin_approvals')
