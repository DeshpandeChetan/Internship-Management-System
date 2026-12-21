from pathlib import PurePosixPath

from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views.decorators.http import require_GET

from .models import InternshipRecord
from .evaluation_access import claimed_internships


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
    if role == 'evaluator':
        allowed = claimed_internships(request.user).filter(pk=pk).exists()
    if not allowed:
        raise Http404
    document = getattr(internship, field)
    if not document:
        raise Http404
    try:
        return FileResponse(document.open('rb'), as_attachment=True, filename=PurePosixPath(document.name).name)
    except FileNotFoundError:
        raise Http404('Document not found.')


@login_required
@require_GET
def protected_upload(request, directory, filename):
    """Do not allow the public media route to bypass internship claim permissions."""
    if '..' in PurePosixPath(filename).parts:
        raise Http404
    name = directory + '/' + filename
    fields = {'internship_documents': 'supporting_document', 'internship_certificates': 'certificate_upload',
              'internship_reports': 'report_upload'}
    if directory in fields:
        record = get_object_or_404(InternshipRecord, **{fields[directory]: name})
        return download_internship_document(request, record.pk, fields[directory])
    if directory == 'assessment_documents':
        from .evaluator_views import _can_access_assessment, _marks_for
        if not _can_access_assessment(request.user):
            raise Http404
        mark = get_object_or_404(_marks_for(request.user), supporting_document=name)
        try:
            return FileResponse(mark.supporting_document.open('rb'), as_attachment=True, filename=PurePosixPath(name).name)
        except FileNotFoundError:
            raise Http404
    raise Http404
