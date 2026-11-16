from pathlib import PurePosixPath

from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views.decorators.http import require_GET

from .models import InternshipRecord, MentorAssignment


DOCUMENT_FIELDS = {'supporting_document': 'Supporting document', 'certificate_upload': 'Certificate', 'report_upload': 'Report'}


def internship_document_url(internship, field):
    return reverse('internship_document_download', args=[internship.pk, field]) if getattr(internship, field) else ''


def internship_documents(internship):
    return [{'label': label, 'name': PurePosixPath(getattr(internship, field).name).name,
             'url': internship_document_url(internship, field)}
            for field, label in DOCUMENT_FIELDS.items() if getattr(internship, field)]


@login_required
@require_GET
def download_internship_document(request, pk, field):
    if field not in DOCUMENT_FIELDS:
        raise Http404
    internship = get_object_or_404(InternshipRecord.objects.select_related('student'), pk=pk)
    profile = getattr(request.user, 'profile', None)
    if not profile or not profile.can_login():
        raise Http404
    role = profile.role
    allowed = role == 'admin' or (role == 'student' and internship.student.user_id == request.user.pk)
    if role == 'faculty_mentor':
        allowed = MentorAssignment.objects.filter(student=internship.student, faculty_mentor=profile, is_active=True).exists()
    elif role in ('evaluator', 'faculty_evaluator', 'hod'):
        from .evaluator_views import _assessment_internships_for, _marks_for
        allowed = _assessment_internships_for(request.user).filter(pk=pk).exists() or _marks_for(request.user).filter(internship_record=internship).exists()
    if not allowed:
        raise Http404
    document = getattr(internship, field)
    if not document:
        raise Http404
    try:
        return FileResponse(document.open('rb'), as_attachment=True, filename=PurePosixPath(document.name).name)
    except FileNotFoundError:
        raise Http404('Document not found.')
