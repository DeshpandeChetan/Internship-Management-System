from datetime import date
from tempfile import TemporaryDirectory

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.authentication.models import UserProfile
from .evaluation_access import claim_internship
from .models import InternshipRecord, Organisation, Student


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
            student=self.student, created_by=self.user, organisation=self.org, internship_type='regular',
            internship_number='1', start_date=date(2026, 6, 1), end_date=date(2026, 6, 30),
            verification_status='verified', supporting_document=SimpleUploadedFile('original.pdf', b'original document'),
        )
        self.data = dict(organisation_name=self.org.name, internship_type='regular', internship_number='1',
                         start_date='2026-06-01', end_date='2026-06-30', mode='offline', completion_status='pending')
        self.client.force_login(self.user)
        self.url = reverse('student_internship_edit', args=[self.internship.pk])

    def test_add_pdf_documents_preserves_original_document(self):
        original = self.internship.supporting_document.name
        response = self.client.post(self.url, {**self.data,
            'certificate_upload': SimpleUploadedFile('certificate.pdf', b'%PDF-1.7\ncertificate'),
            'report_upload': SimpleUploadedFile('report.pdf', b'%PDF-1.7\nreport'),
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 302)
        self.internship.refresh_from_db()
        self.assertEqual(self.internship.supporting_document.name, original)
        self.assertTrue(self.internship.certificate_upload.name.endswith('.pdf'))
        self.assertTrue(self.internship.report_upload.name.endswith('.pdf'))
        names = [getattr(self.internship, field).name for field in ('supporting_document', 'certificate_upload', 'report_upload')]
        self.client.post(self.url, self.data)
        self.internship.refresh_from_db()
        self.assertEqual(names, [getattr(self.internship, field).name for field in ('supporting_document', 'certificate_upload', 'report_upload')])
        self.assertEqual(self.internship.verification_status, 'resubmitted')

    def test_only_pdf_uploads_are_allowed_for_every_document_field(self):
        from .student_views import student_internship_form
        for field in ('supporting_document', 'certificate_upload', 'report_upload'):
            for extension in ('.xls', '.XLSX', '.jpg', '.png', '.doc', '.docx', '.exe', '.pdf', '.PDF'):
                self.internship.refresh_from_db()
                form = student_internship_form(self.data, {field: SimpleUploadedFile('file' + extension, b'%PDF-1.7\ndata')},
                                               student=self.student, instance=self.internship)
                self.assertEqual(form.is_valid(), extension.lower() == '.pdf', form.errors)
                self.assertEqual(form.fields[field].widget.attrs['accept'], '.pdf')
                if extension.lower() != '.pdf':
                    self.assertIn(field, form.errors)
            self.internship.refresh_from_db()
            form = student_internship_form(self.data, {field: SimpleUploadedFile('fake.pdf', b'not a PDF')},
                                           student=self.student, instance=self.internship)
            self.assertFalse(form.is_valid())
            self.assertIn(field, form.errors)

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

    def test_edit_ignores_student_completion_status_and_resubmits(self):
        for status, label in InternshipRecord.COMPLETION_STATUS:
            with self.subTest(status=status):
                response = self.client.post(self.url, {**self.data, 'completion_status': status})
                self.assertEqual(response.status_code, 302)
                self.internship.refresh_from_db()
                self.assertEqual(self.internship.completion_status, 'pending')
                self.assertEqual(self.internship.verification_status, 'resubmitted')
                self.assertIsNone(self.internship.verified_by)
                self.assertIsNone(self.internship.verified_at)
                detail = self.client.get(reverse('student_internship_detail', args=[self.internship.pk]))
                self.assertEqual(detail.json()['completion_status'], 'Pending')

    def test_add_ignores_student_completion_status(self):
        for number, (status, label) in enumerate(InternshipRecord.COMPLETION_STATUS, start=2):
            with self.subTest(status=status):
                response = self.client.post(reverse('student_internship_add'), {**self.data, 'completion_status': status, 'internship_number': str(number)})
                self.assertEqual(response.status_code, 302)
                internship = InternshipRecord.objects.filter(student=self.student).latest('created_on')
                self.assertEqual(internship.completion_status, 'pending')
                self.assertEqual(internship.verification_status, 'submitted')

    def test_non_ajax_add_errors_return_add_modal(self):
        response = self.client.post(reverse('student_internship_add'), {**self.data, 'end_date': 'invalid'})
        self.assertEqual(response.status_code, 400)
        self.assertTemplateUsed(response, 'student/internships.html')
        self.assertContains(response, "getElementById('addInternshipModal')).show()", status_code=400)

    def test_student_forms_hide_status_inputs_and_pdf_errors_stay_in_modal(self):
        from .student_views import student_internship_form
        form = student_internship_form(student=self.student)
        self.assertNotIn('completion_status', form.fields)
        self.assertNotIn('verification_status', form.fields)
        page = self.client.get(reverse('my_internships'))
        self.assertNotContains(page, 'name="completion_status"')
        self.assertContains(page, 'accept=".pdf,application/pdf"', count=6)
        response = self.client.post(self.url, {**self.data, 'remarks': 'Retain my note',
            'report_upload': SimpleUploadedFile('report.xlsx', b'workbook')})
        self.assertEqual(response.status_code, 400)
        self.assertTemplateUsed(response, 'student/internships.html')
        self.assertContains(response, 'Only PDF files are allowed.', status_code=400)
        self.assertContains(response, 'Retain my note', status_code=400)

    def test_legacy_non_pdf_file_is_retained_when_not_replaced(self):
        self.internship.report_upload = 'internship_reports/legacy.xlsx'
        self.internship.save(update_fields=['report_upload'])
        response = self.client.post(self.url, self.data)
        self.assertEqual(response.status_code, 302)
        self.internship.refresh_from_db()
        self.assertEqual(self.internship.report_upload.name, 'internship_reports/legacy.xlsx')

    def test_manual_organisation_name_creates_and_reuses_without_renaming_existing(self):
        data = {**self.data, 'organisation_name': '  New Student Organisation  '}
        response = self.client.post(reverse('student_internship_add'), {**data, 'internship_number': '2'})
        self.assertEqual(response.status_code, 302)
        organisation = Organisation.objects.get(name='New Student Organisation')
        self.assertEqual(organisation.organisation_type, 'other')
        data['organisation_name'] = 'new student organisation'
        response = self.client.post(self.url, data)
        self.assertEqual(response.status_code, 302)
        self.internship.refresh_from_db()
        self.assertEqual(self.internship.organisation_id, organisation.pk)
        self.assertEqual(Organisation.objects.filter(name__iexact=organisation.name).count(), 1)
        self.org.refresh_from_db()
        self.assertEqual(self.org.name, 'Document Organisation')
        detail = self.client.get(reverse('student_internship_detail', args=[self.internship.pk]))
        self.assertEqual(detail.json()['organisation'], organisation.name)

    def test_invalid_organisation_keeps_modal_values_and_does_not_create_records(self):
        for name in ('', '   ', 'x' * 251):
            response = self.client.post(self.url, {**self.data, 'organisation_name': name},
                                        HTTP_X_REQUESTED_WITH='XMLHttpRequest')
            self.assertEqual(response.status_code, 400)
            self.assertIn('organisation_name', response.json()['errors'])
        response = self.client.post(self.url, {**self.data, 'organisation_name': 'Unsaved Organisation',
                                              'end_date': 'invalid'})
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, 'Unsaved Organisation', status_code=400)
        self.assertFalse(Organisation.objects.filter(name='Unsaved Organisation').exists())
        self.internship.refresh_from_db()
        self.assertEqual(self.internship.organisation_id, self.org.pk)

    def test_student_organisation_is_text_and_profile_fields_are_disabled(self):
        page = self.client.get(reverse('my_internships'))
        self.assertContains(page, 'type="text" name="organisation_name"', count=2)
        self.assertNotContains(page, '<select name="organisation"')
        profile = self.client.get(reverse('profile'))
        self.assertContains(profile, f'value="{self.user.email}" readonly disabled')
        self.assertContains(profile, 'value="Student" readonly disabled')

    def test_downloads_respect_role_and_assignment_permissions(self):
        mentor = User.objects.create_user('mentor', 'mentor@christuniversity.in')
        mentor_profile = UserProfile.objects.create(user=mentor, role='evaluator', is_approved=True)
        evaluator = User.objects.create_user('evaluator', 'evaluator@christuniversity.in')
        UserProfile.objects.create(user=evaluator, role='evaluator', is_approved=True)
        admin = User.objects.create_superuser('docadmin', 'admin@christuniversity.in', 'password')
        url = reverse('internship_document_download', args=[self.internship.pk, 'supporting_document'])
        claim_internship(self.internship.pk, mentor)
        claim_internship(self.internship.pk, evaluator)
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
        third = User.objects.create_user('third', 'third@christuniversity.in')
        UserProfile.objects.create(user=third, role='evaluator', is_approved=True)
        self.client.force_login(third)
        self.internship.verification_status = 'submitted'
        self.internship.save(update_fields=['verification_status'])
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_detail_links_and_evaluator_document_list(self):
        detail = self.client.get(reverse('student_internship_detail', args=[self.internship.pk])).json()
        self.assertEqual(detail['document'], reverse('internship_document_download', args=[self.internship.pk, 'supporting_document']))
        evaluator = User.objects.create_user('reviewer', 'reviewer@christuniversity.in')
        UserProfile.objects.create(user=evaluator, role='evaluator', is_approved=True)
        claim_internship(self.internship.pk, evaluator)
        self.client.force_login(evaluator)
        response = self.client.get(reverse('evaluator_enter_marks', args=[self.internship.pk]))
        self.assertContains(response, detail['document'])
        self.assertContains(response, 'original.pdf')
