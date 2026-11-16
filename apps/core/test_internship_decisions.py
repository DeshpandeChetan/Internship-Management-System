from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from apps.authentication.models import UserProfile
from .models import InternshipRecord, MentorAssignment, Organisation, Student


class InternshipDecisionTests(TestCase):
    def setUp(self):
        self.student = Student.objects.create(name='Student', register_number='VERIFY1', email='student@christuniversity.in')
        self.admin = User.objects.create_superuser('verifyadmin', 'admin@christuniversity.in', 'password')
        self.mentor = User.objects.create_user('verifymentor', 'mentor@christuniversity.in')
        profile = UserProfile.objects.create(user=self.mentor, role='faculty_mentor', is_approved=True)
        MentorAssignment.objects.create(student=self.student, faculty_mentor=profile, effective_from=date(2026, 1, 1))
        organisation = Organisation.objects.create(name='Organisation', organisation_type='company')
        self.record = InternshipRecord.objects.create(student=self.student, organisation=organisation,
            internship_number='1', start_date=date(2026, 6, 1), end_date=date(2026, 6, 30), verification_status='submitted')

    def test_rejection_requires_note_for_admin_and_mentor(self):
        for user, name in ((self.admin, 'admin_internship_verify'), (self.mentor, 'mentor_verify_internship')):
            self.client.force_login(user)
            for note in ('', '   '):
                response = self.client.post(reverse(name, args=[self.record.pk]),
                    {'action': 'rejected', 'remarks': note}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
                self.assertEqual(response.status_code, 400)
                self.assertIn('remarks', response.json()['errors'])
                self.record.refresh_from_db()
                self.assertEqual(self.record.verification_status, 'submitted')
                self.assertIsNone(self.record.verified_by)

    def test_verification_optional_note_and_rejection_saves_note(self):
        for user, name in ((self.admin, 'admin_internship_verify'), (self.mentor, 'mentor_verify_internship')):
            self.client.force_login(user)
            for action, note in (('verified', ''), ('verified', 'Reviewed documents'), ('rejected', 'Incorrect dates')):
                response = self.client.post(reverse(name, args=[self.record.pk]), {'action': action, 'remarks': note})
                self.assertEqual(response.status_code, 302)
                self.record.refresh_from_db()
                self.assertEqual(self.record.verification_status, action)
                self.assertEqual(self.record.verified_by, user)
                if note:
                    self.assertEqual(self.record.remarks, note)

    def test_confirmation_modal_is_present_on_all_verification_pages(self):
        for user, names in ((self.admin, ('admin_internships',)),
                            (self.mentor, ('mentor_all_internships', 'mentor_pending_verification'))):
            self.client.force_login(user)
            for name in names:
                response = self.client.get(reverse(name))
                self.assertContains(response, 'id="internshipDecisionModal"')
                self.assertContains(response, 'data-internship-decision="rejected"')
