from datetime import date

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from apps.authentication.models import UserProfile
from .evaluation_access import claim_internship
from .models import InternshipRecord, Organisation, Student


class InternshipDecisionTests(TestCase):
    def setUp(self):
        self.student = Student.objects.create(name='Student', register_number='VERIFY1', email='student@christuniversity.in')
        self.admin = User.objects.create_superuser('verifyadmin', 'admin@christuniversity.in', 'password')
        self.mentor = User.objects.create_user('verifymentor', 'mentor@christuniversity.in')
        profile = UserProfile.objects.create(user=self.mentor, role='evaluator', is_approved=True)
        organisation = Organisation.objects.create(name='Organisation', organisation_type='company')
        self.record = InternshipRecord.objects.create(student=self.student, organisation=organisation,
            internship_number='1', start_date=date(2026, 6, 1), end_date=date(2026, 6, 30), verification_status='submitted')
        claim_internship(self.record.pk, self.mentor)

    def test_rejection_requires_note_for_admin_and_mentor(self):
        for user, name in ((self.admin, 'admin_internship_verify'), (self.mentor, 'evaluator_verify_internship')):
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
        for user, name in ((self.admin, 'admin_internship_verify'), (self.mentor, 'evaluator_verify_internship')):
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
                            (self.mentor, ('evaluator_pending_verification',))):
            self.client.force_login(user)
            for name in names:
                response = self.client.get(reverse(name))
                self.assertContains(response, 'id="internshipDecisionModal"')
                self.assertContains(response, 'data-internship-decision="rejected"')

    def test_resubmitted_is_pending_for_faculty_and_admin(self):
        self.record.verification_status = 'resubmitted'
        self.record.save(update_fields=['verification_status'])
        for user, page in ((self.mentor, 'evaluator_pending_verification'), (self.admin, 'admin_internships')):
            self.client.force_login(user)
            response = self.client.get(reverse(page))
            self.assertContains(response, 'Resubmitted')
            self.assertContains(response, 'data-internship-decision="verified"')
        self.client.force_login(self.mentor)
        self.client.post(reverse('evaluator_verify_internship', args=[self.record.pk]), {'action': 'verified'})
        self.record.refresh_from_db()
        self.assertEqual(self.record.verification_status, 'verified')
        self.client.force_login(self.admin)
        self.client.post(reverse('admin_approve_internship', args=[self.record.pk]))
        self.record.refresh_from_db()
        self.assertEqual(self.record.verification_status, 'approved')
        self.assertEqual(self.record.completion_status, 'completed')
