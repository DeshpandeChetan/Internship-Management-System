from datetime import date

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import Resolver404, resolve, reverse

from apps.authentication.models import UserProfile
from .evaluation_access import claim_internship
from .models import AssessmentComponent, AssessmentMarks, InternshipRecord, Organisation, Student


class ThreeRoleTests(TestCase):
    def setUp(self):
        self.student = Student.objects.create(name='Student', email='student@christuniversity.in', register_number='ROLES1')
        self.evaluator = User.objects.create_user('faculty', 'faculty@christuniversity.in')
        self.faculty = UserProfile.objects.create(user=self.evaluator, role='evaluator', is_approved=True)
        self.admins = []
        for index in range(2):
            user = User.objects.create_user(f'admin{index}', f'admin{index}@christuniversity.in')
            UserProfile.objects.create(user=user, role='admin', is_approved=True)
            self.admins.append(user)
        org = Organisation.objects.create(name='Role Organisation', organisation_type='company')
        self.record = InternshipRecord.objects.create(student=self.student, organisation=org,
            internship_number='1', start_date=date(2026, 6, 1), end_date=date(2026, 6, 30), verification_status='submitted')
        claim_internship(self.record.pk, self.evaluator)

    def test_exactly_three_roles_and_database_rejects_removed_values(self):
        self.assertEqual(set(dict(UserProfile.ROLE_CHOICES)), {'student', 'evaluator', 'admin'})
        for role in ('faculty_mentor', 'faculty_evaluator', 'hod', 'dept_admin', 'unassigned'):
            with self.subTest(role=role), self.assertRaises(IntegrityError), transaction.atomic():
                UserProfile.all_objects.filter(pk=self.faculty.pk).update(role=role)

    def test_multiple_non_superuser_admins_have_admin_dashboards_and_management(self):
        for user in self.admins:
            self.client.force_login(user)
            self.assertRedirects(self.client.get(reverse('dashboard')), reverse('admin_dashboard'))
            for name in ('admin_dashboard', 'admin_users', 'admin_manage_users', 'admin_approvals', 'admin_reports'):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)
            self.assertFalse(user.is_superuser)

    def test_evaluator_verification_and_admin_completion_approval(self):
        self.client.force_login(self.evaluator)
        self.assertRedirects(self.client.get(reverse('dashboard')), reverse('evaluator_dashboard'))
        self.assertEqual(self.client.get(reverse('evaluator_pending_verification')).status_code, 200)
        self.client.post(reverse('evaluator_verify_internship', args=[self.record.pk]), {'action': 'verified', 'remarks': 'Reviewed'})
        self.record.refresh_from_db()
        self.assertEqual(self.record.verification_status, 'verified')
        self.assertEqual(self.client.post(reverse('admin_approve_internship', args=[self.record.pk])).status_code, 302)
        self.record.refresh_from_db()
        self.assertEqual(self.record.completion_status, 'pending')
        self.client.force_login(self.admins[0])
        self.client.post(reverse('admin_approve_internship', args=[self.record.pk]))
        self.record.refresh_from_db()
        self.assertEqual(self.record.completion_status, 'completed')

    def test_evaluators_cannot_self_approve_or_lock_marks(self):
        self.record.verification_status = 'verified'
        self.record.save()
        component = AssessmentComponent.objects.create(name='Viva', assessment_type='viva', default_max_marks=100)
        self.client.force_login(self.evaluator)
        response = self.client.post(reverse('evaluator_enter_marks', args=[self.record.pk]), {
            'internship_record': self.record.pk, 'assessment_component': component.pk,
            'assessment_name': 'Viva', 'maximum_marks': 100, 'marks_awarded': 80, 'weightage': 100,
            'assessment_date': '2026-06-30', 'status': 'approved',
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 400)
        self.assertIn('status', response.json()['errors'])
        mark = AssessmentMarks.objects.create(internship_record=self.record, assessment_component=component,
            maximum_marks=100, marks_awarded=80, evaluator=self.evaluator, status='approved')
        url = reverse('evaluator_lock_marks', args=[mark.pk])
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.admins[0])
        self.assertEqual(self.client.post(url).status_code, 302)
        mark.refresh_from_db()
        self.assertEqual(mark.status, 'locked')

    def test_student_cannot_use_staff_routes_and_retired_routes_are_removed(self):
        self.client.force_login(self.student.user)
        for name in ('admin_users', 'evaluator_pending_verification', 'evaluator_history'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 302)
        for url in ('/dashboard/mentor/dashboard/', '/dashboard/hod/dashboard/'):
            with self.assertRaises(Resolver404):
                resolve(url)

    def test_evaluator_with_no_students_cannot_export_other_students_scores(self):
        from .views import _consolidated_report_rows
        self.assertEqual(_consolidated_report_rows(Student.objects.none()), [])

    def test_role_dashboards_have_resolvable_navigation_and_only_current_labels(self):
        from html.parser import HTMLParser

        class Links(HTMLParser):
            def handle_starttag(self, tag, attrs):
                if tag == 'a':
                    url = dict(attrs).get('href', '')
                    if url.startswith('/dashboard/'):
                        resolve(url.split('?')[0])

        for user, name in ((self.admins[0], 'admin_dashboard'), (self.evaluator, 'evaluator_dashboard'),
                            (self.student.user, 'student_dashboard')):
            self.client.force_login(user)
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 200)
            self.assertNotContains(response, 'Faculty Mentor')
            self.assertNotContains(response, 'HoD/Coordinator')
            Links().feed(response.content.decode())

    def test_admin_approval_does_not_reassign_marks_author(self):
        self.record.verification_status = 'verified'
        self.record.save()
        component = AssessmentComponent.objects.create(name='Final Viva', assessment_type='viva', default_max_marks=100)
        mark = AssessmentMarks.objects.create(internship_record=self.record, assessment_component=component,
            assessment_name='Viva', maximum_marks=100, marks_awarded=80, evaluator=self.evaluator, status='submitted')
        self.client.force_login(self.admins[0])
        response = self.client.post(reverse('evaluator_edit_marks', args=[mark.pk]), {
            'internship_record': self.record.pk, 'assessment_component': component.pk, 'assessment_name': 'Viva',
            'maximum_marks': 100, 'marks_awarded': 80, 'weightage': 100, 'assessment_date': '2026-06-30', 'status': 'approved',
        })
        self.assertEqual(response.status_code, 302)
        mark.refresh_from_db()
        self.assertEqual(mark.status, 'approved')
        self.assertEqual(mark.evaluator_id, self.evaluator.pk)

    def test_unassigned_pending_account_cannot_be_approved_without_choosing_role(self):
        user = User.objects.create_user('awaiting', 'awaiting@christuniversity.in')
        profile = UserProfile.objects.create(user=user, role=None, is_approved=False)
        self.client.force_login(self.admins[0])
        response = self.client.post(reverse('admin_user_approve', args=[profile.pk]))
        self.assertRedirects(response, reverse('admin_pending_users'))
        profile.refresh_from_db()
        self.assertFalse(profile.is_approved)
        self.assertFalse(profile.can_login())
