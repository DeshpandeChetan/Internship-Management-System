import csv
import io

from django.contrib.auth.models import User
from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from .forms import UserForm
from .models import Programme, Student


class UserManagementRefinementTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser('useradmin', 'admin@christuniversity.in', 'password')
        self.client.force_login(self.admin)

    def test_manual_user_creation_domain_validation(self):
        for email, allowed in [('faculty@law.christuniversity.in', True),
                               ('faculty@christuniversity.in', True), ('faculty@gmail.com', False),
                               ('faculty@christuniversity.in.evil.com', False)]:
            form = UserForm(dict(first_name='Faculty', last_name='Member', email=email,
                                 role='faculty_mentor', is_active='on'))
            self.assertEqual(form.is_valid(), allowed, form.errors)
            if not allowed:
                self.assertIn('email', form.errors)
        response = self.client.post(reverse('admin_user_add'), dict(first_name='Faculty', last_name='Member',
                                   email='external@gmail.com', role='faculty_mentor'))
        self.assertFalse(User.objects.filter(email='external@gmail.com').exists())

    def test_bulk_validates_before_creating_accounts_and_reports_rows(self):
        stream = io.StringIO()
        writer = csv.writer(stream)
        writer.writerow(['FIRST_NAME', 'LAST_NAME', 'EMAIL', 'PHONE', 'ROLE'])
        writer.writerow(['Faculty', 'Member', 'valid@law.christuniversity.in', '9876543210', 'faculty_mentor'])
        writer.writerow(['External', 'Member', 'external@gmail.com', '', 'faculty_mentor'])
        writer.writerow(['Bad', 'Role', 'badrole@christuniversity.in', '', 'invalid'])
        writer.writerow(['Bad', 'Phone', 'badphone@christuniversity.in', '123', 'evaluator'])
        file = SimpleUploadedFile('users.csv', stream.getvalue().encode())
        response = self.client.post(reverse('bulk_upload_users'), {'csv_file': file})
        notices = ' '.join(str(message) for message in get_messages(response.wsgi_request))
        self.assertIn('Successfully created 1', notices)
        self.assertIn('Row 3: email:', notices)
        self.assertIn('Row 4: ROLE', notices)
        self.assertIn('Row 5: phone:', notices)
        self.assertEqual(User.objects.count(), 2)
        self.assertTrue(User.objects.get(email='valid@law.christuniversity.in').profile.is_approved)

    def test_breadcrumbs_link_to_user_management(self):
        for name in ('admin_pending_users', 'admin_manage_users'):
            response = self.client.get(reverse(name))
            self.assertContains(response, 'aria-label="breadcrumb"')
            self.assertContains(response, f'href="{reverse("admin_users")}">User Management</a>')

    def test_student_list_shows_programme_name_not_code(self):
        programme = Programme.objects.create(name='Bachelor of Laws', code='100')
        Student.objects.create(register_number='DISPLAY1', name='Student',
                               email='student@law.christuniversity.in', programme=programme)
        response = self.client.get(reverse('admin_students'))
        self.assertContains(response, '<td>Bachelor of Laws</td>', html=True)
        self.assertNotContains(response, '<td>100</td>', html=True)
