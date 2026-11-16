from datetime import date
from tempfile import TemporaryDirectory

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.authentication.models import UserProfile
from .models import InternshipRecord, MentorAssignment, Organisation, Student


class InternshipDocumentTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        settings = override_settings(MEDIA_ROOT=directory.name)
        settings.enable()
        self.addCleanup(settings.disable)
        self.student = Student.objects.create(name='Student', register_number='DOC1', email='student@law.christuniversity.in')
        self.user = self.student.user
        self.org = Organisation.objects.create(name='Document Organisation', organisation_type='company')
        self.internship = InternshipRecord.objects.create(
            student=self.student, created_by=self.user, organisation=self.org, internship_type='additional',
            internship_number='Extra', start_date=date(2026, 6, 1), end_date=date(2026, 6, 30),
            verification_status='verified', supporting_document=SimpleUploadedFile('original.pdf', b'original document'),
        )
        self.data = dict(organisation=str(self.org.pk), internship_type='additional', internship_number='Extra',
                         start_date='2026-06-01', end_date='2026-06-30', mode='offline', completion_status='pending')
        self.client.force_login(self.user)
        self.url = reverse('student_internship_edit', args=[self.internship.pk])

    def test_add_certificate_and_excel_report_preserves_original_document(self):
        original = self.internship.supporting_document.name
        response = self.client.post(self.url, {**self.data,
            'certificate_upload': SimpleUploadedFile('certificate.jpg', b'certificate'),
            'report_upload': SimpleUploadedFile('report.xlsx', b'workbook'),
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 302)
        self.internship.refresh_from_db()
        self.assertEqual(self.internship.supporting_document.name, original)
        self.assertTrue(self.internship.certificate_upload.name.endswith('.jpg'))
        self.assertTrue(self.internship.report_upload.name.endswith('.xlsx'))
        names = [getattr(self.internship, field).name for field in ('supporting_document', 'certificate_upload', 'report_upload')]
        self.client.post(self.url, self.data)
        self.internship.refresh_from_db()
        self.assertEqual(names, [getattr(self.internship, field).name for field in ('supporting_document', 'certificate_upload', 'report_upload')])
        self.assertEqual(self.internship.verification_status, 'submitted')

    def test_xls_and_uppercase_extensions_are_allowed(self):
        from .student_views import student_internship_form
        for extension in ('.xls', '.XLSX', '.PDF', '.png', '.docx'):
            form = student_internship_form(self.data, {'report_upload': SimpleUploadedFile('report' + extension, b'data')},
                                           student=self.student, instance=self.internship)
            self.assertTrue(form.is_valid(), form.errors)
            self.assertIn('.xlsx', form.fields['report_upload'].widget.attrs['accept'])

    def test_invalid_upload_has_field_error_and_keeps_original_files(self):
        original = self.internship.supporting_document.name
        response = self.client.post(self.url, {**self.data, 'report_upload': SimpleUploadedFile('invalid.exe', b'invalid')},
                                    HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 400)
        self.assertIn('report_upload', response.json()['errors'])
        self.internship.refresh_from_db()
        self.assertEqual(self.internship.supporting_document.name, original)
        self.assertFalse(self.internship.report_upload)

    def test_non_ajax_errors_return_same_list_and_edit_modal(self):
        response = self.client.post(self.url, {**self.data, 'end_date': '2026-05-01', 'remarks': 'Keep this value'})
        self.assertEqual(response.status_code, 400)
        self.assertTemplateUsed(response, 'student/internships.html')
        self.assertContains(response, 'Keep this value', status_code=400)
        self.assertContains(response, f'editInternshipModal{self.internship.pk}', status_code=400)

    def test_direct_edit_link_returns_to_the_existing_modal(self):
        response = self.client.get(self.url)
        self.assertEqual(response.url, reverse('my_internships') + '?edit=' + str(self.internship.pk))
        page = self.client.get(response.url)
        self.assertEqual(page.context['edit_internship_id'], self.internship.pk)

    def test_edit_preserves_each_selected_completion_status(self):
        for status, label in InternshipRecord.COMPLETION_STATUS:
            with self.subTest(status=status):
                response = self.client.post(self.url, {**self.data, 'completion_status': status})
                self.assertEqual(response.status_code, 302)
                self.internship.refresh_from_db()
                self.assertEqual(self.internship.completion_status, status)
                self.assertEqual(self.internship.verification_status, 'submitted')
                self.assertIsNone(self.internship.verified_by)
                self.assertIsNone(self.internship.verified_at)
                detail = self.client.get(reverse('student_internship_detail', args=[self.internship.pk]))
                self.assertEqual(detail.json()['completion_status'], label)

    def test_add_preserves_each_selected_completion_status(self):
        for status, label in InternshipRecord.COMPLETION_STATUS:
            with self.subTest(status=status):
                response = self.client.post(reverse('student_internship_add'), {**self.data, 'completion_status': status})
                self.assertEqual(response.status_code, 302)
                internship = InternshipRecord.objects.filter(student=self.student).latest('created_on')
                self.assertEqual(internship.completion_status, status)
                self.assertEqual(internship.verification_status, 'submitted')

    def test_non_ajax_add_errors_return_add_modal(self):
        response = self.client.post(reverse('student_internship_add'), {**self.data, 'end_date': 'invalid'})
        self.assertEqual(response.status_code, 400)
        self.assertTemplateUsed(response, 'student/internships.html')
        self.assertContains(response, "getElementById('addInternshipModal')).show()", status_code=400)

    def test_downloads_respect_role_and_assignment_permissions(self):
        mentor = User.objects.create_user('mentor', 'mentor@christuniversity.in')
        mentor_profile = UserProfile.objects.create(user=mentor, role='faculty_mentor', is_approved=True)
        MentorAssignment.objects.create(student=self.student, faculty_mentor=mentor_profile, effective_from=date(2026, 1, 1))
        evaluator = User.objects.create_user('evaluator', 'evaluator@christuniversity.in')
        UserProfile.objects.create(user=evaluator, role='evaluator', is_approved=True)
        admin = User.objects.create_superuser('docadmin', 'admin@christuniversity.in', 'password')
        url = reverse('internship_document_download', args=[self.internship.pk, 'supporting_document'])
        for user in (self.user, mentor, evaluator, admin):
            self.client.force_login(user)
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertIn('attachment;', response['Content-Disposition'])
            self.assertEqual(b''.join(response.streaming_content), b'original document')
            response.close()
        outsider = Student.objects.create(name='Other', register_number='DOC2', email='other@christuniversity.in')
        self.client.force_login(outsider.user)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(self.url, self.data).status_code, 404)
        self.client.force_login(mentor)
        MentorAssignment.objects.all().update(is_active=False)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_detail_links_and_evaluator_document_list(self):
        detail = self.client.get(reverse('student_internship_detail', args=[self.internship.pk])).json()
        self.assertEqual(detail['document'], reverse('internship_document_download', args=[self.internship.pk, 'supporting_document']))
        evaluator = User.objects.create_user('reviewer', 'reviewer@christuniversity.in')
        UserProfile.objects.create(user=evaluator, role='evaluator', is_approved=True)
        self.client.force_login(evaluator)
        response = self.client.get(reverse('evaluator_enter_marks', args=[self.internship.pk]))
        self.assertContains(response, detail['document'])
        self.assertContains(response, 'original.pdf')
