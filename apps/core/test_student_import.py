import csv
import io

from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from .models import Batch, Programme, Student


class StudentBulkUploadTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser('import-admin', 'admin@example.com', 'password')
        self.client.force_login(self.admin)
        self.programme = Programme.objects.create(name='Bachelor of Laws', code='LLB')
        Batch.objects.create(name='2026 Batch', programme=self.programme, start_year=2026, end_year=2031)
        self.row = dict(register_number='REG001', name='Test Student', email='student@law.christuniversity.in',
                        mobile='9876543210', programme_name='Bachelor of Laws', batch='2026 Batch',
                        degree_start_date='2026-07-01', degree_end_date='2031-06-30')

    def upload(self, rows, excel=False):
        if excel:
            import pandas as pd
            stream = io.BytesIO()
            pd.DataFrame(rows).to_excel(stream, index=False)
            file = SimpleUploadedFile('students.xlsx', stream.getvalue())
        else:
            stream = io.StringIO()
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
            file = SimpleUploadedFile('students.csv', stream.getvalue().encode())
        response = self.client.post(reverse('admin_bulk_upload_students'), {'excel_file': file})
        return ' '.join(str(message) for message in get_messages(response.wsgi_request))

    def test_csv_programme_name_is_trimmed_and_case_insensitive(self):
        result = self.upload([{**self.row, 'programme_name': ' bachelor of LAWS '}])
        self.assertIn('Successfully uploaded 1', result)
        student = Student.objects.get()
        self.assertEqual(student.programme, self.programme)
        self.assertTrue(student.user.profile.is_approved)

    def test_excel_accepts_programme_name(self):
        result = self.upload([self.row], excel=True)
        self.assertIn('Successfully uploaded 1', result)

    def test_legacy_programme_code_is_supported(self):
        row = self.row.copy()
        row['programme_code'] = 'LLB'
        del row['programme_name']
        self.assertIn('Successfully uploaded 1', self.upload([row]))

    def test_invalid_fields_are_reported_with_row_and_no_account_created(self):
        result = self.upload([{**self.row, 'email': 'invalid', 'mobile': '123abc',
                               'name': '', 'programme_name': 'Unknown', 'degree_start_date': 'bad-date'}])
        for field in ('Row 2', 'email:', 'mobile:', 'name:', 'programme_name:', 'degree_start_date:'):
            self.assertIn(field, result)
        self.assertFalse(Student.objects.exists())
        self.assertEqual(User.objects.count(), 1)

    def test_batch_and_date_order_errors(self):
        result = self.upload([{**self.row, 'batch': 'Unknown', 'degree_end_date': '2025-01-01'}])
        self.assertIn('batch:', result)
        self.assertIn('degree_end_date:', result)

    def test_missing_headers_and_duplicate_rows(self):
        result = self.upload([{'name': 'Missing fields'}])
        self.assertIn('Missing required column(s)', result)
        self.assertIn('programme_name', result)
        result = self.upload([self.row, self.row])
        self.assertIn('Row 3: register_number:', result)
        self.assertEqual(Student.objects.count(), 1)

    def test_sample_uses_programme_name(self):
        response = self.client.get(reverse('admin_bulk_upload_students_sample'))
        header = next(csv.reader(io.StringIO(response.content.decode())))
        self.assertIn('programme_name', header)
        self.assertNotIn('programme_code', header)

    def test_student_email_domains(self):
        from django.core.exceptions import ValidationError
        from apps.authentication.validators import validate_student_email
        for domain in ('christuniversity.in', 'law.christuniversity.in', 'ballb.christuniversity.in',
                       'bballb.christuniversity.in', 'LAW.CHRISTUNIVERSITY.IN'):
            self.assertEqual(validate_student_email('student@' + domain), 'student@' + domain)
        for domain in ('gmail.com', 'fakechristuniversity.in', 'christuniversity.in.evil.com',
                       'law.christuniversity.in.evil.com'):
            with self.subTest(domain=domain), self.assertRaises(ValidationError):
                validate_student_email('student@' + domain)

    def test_external_email_rejected_in_manual_form_and_bulk_upload(self):
        from .forms import StudentForm
        row = {**self.row, 'email': 'external@gmail.com'}
        form = StudentForm(row)
        self.assertFalse(form.is_valid())
        self.assertIn('christuniversity.in', str(form.errors['email']))
        self.assertIn('email:', self.upload([row]))
        self.assertFalse(Student.objects.exists())
        self.assertEqual(User.objects.count(), 1)

    def test_external_pending_account_cannot_be_approved_as_student(self):
        from apps.authentication.models import UserProfile
        user = User.objects.create_user('external', 'external@gmail.com')
        profile = UserProfile.objects.create(user=user, role='pending', is_approved=False)
        self.client.post(reverse('admin_pending_user_decision', args=[user.pk]), {'action': 'student'})
        profile.refresh_from_db()
        self.assertFalse(profile.is_approved)
        self.assertEqual(profile.role, 'pending')
        self.assertFalse(Student.objects.filter(user=user).exists())
