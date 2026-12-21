from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import OperationalError, connections
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from apps.authentication.models import UserProfile
from .marks_access import persist_faculty_marks
from .models import (AssessmentComponent, AssessmentMarks, AssessmentMarksHistory, FacultyInternshipSubmission,
                     InternshipRecord, MarksReopenRequest, Organisation, Student)


class MarksSubmissionAccessTests(TestCase):
    def setUp(self):
        self.student = Student.objects.create(name='Student', register_number='ONCE', email='student@christuniversity.in')
        self.faculty = []
        for index in range(2):
            user = User.objects.create_user(f'evaluator{index}', f'evaluator{index}@christuniversity.in')
            UserProfile.objects.create(user=user, role='evaluator', is_approved=True)
            self.faculty.append(user)
        self.admin = User.objects.create_superuser('marksadmin', 'admin@christuniversity.in', 'password')
        org = Organisation.objects.create(name='Organisation', organisation_type='company')
        self.records = [InternshipRecord.objects.create(student=self.student, organisation=org, internship_number=str(index),
            start_date=date(2026, 6, 1), end_date=date(2026, 6, 30), verification_status='verified',
            evaluator_slot_one=self.faculty[0], evaluator_slot_two=self.faculty[1]) for index in (1, 2)]
        self.component = AssessmentComponent.objects.create(name='Viva', assessment_type='viva', default_max_marks=100)
        self.report = AssessmentComponent.objects.create(name='Report', assessment_type='report', default_max_marks=100)
        self.client.force_login(self.faculty[0])

    def data(self, status='submitted', component=None, value=80):
        return {'internship_record': self.records[0].pk, 'assessment_component': (component or self.component).pk,
                'assessment_name': 'Assessment', 'maximum_marks': 100, 'marks_awarded': value, 'weightage': 100,
                'assessment_date': '2026-06-30', 'status': status}

    def submit(self, status='submitted', component=None):
        return self.client.post(reverse('evaluator_enter_marks', args=[self.records[0].pk]), self.data(status, component),
                                HTTP_X_REQUESTED_WITH='XMLHttpRequest')

    def request(self, reason=''):
        return self.client.post(reverse('request_marks_reopen', args=[self.records[0].pk]), {'reason': reason},
                                HTTP_X_REQUESTED_WITH='XMLHttpRequest')

    def decide(self, entry, decision):
        self.client.force_login(self.admin)
        response = self.client.post(reverse('admin_review_marks_request', args=[entry.pk]),
                                    {'decision': decision, 'note': 'Admin review'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.client.force_login(self.faculty[0])
        return response

    def test_final_submission_includes_own_drafts_and_blocks_all_further_entry_and_edits(self):
        self.assertEqual(self.submit('draft', self.report).status_code, 302)
        self.assertEqual(self.submit().status_code, 302)
        state = FacultyInternshipSubmission.objects.get(faculty=self.faculty[0], internship=self.records[0])
        self.assertTrue(state.is_locked)
        self.assertEqual(state.submission_count, 1)
        self.assertEqual(AssessmentMarks.objects.filter(status='submitted').count(), 2)
        count = AssessmentMarks.objects.count()
        self.assertEqual(self.submit().status_code, 403)
        self.assertEqual(self.submit('draft').status_code, 403)
        mark = AssessmentMarks.objects.first()
        response = self.client.post(reverse('evaluator_edit_marks', args=[mark.pk]), self.data('draft', value=99),
                                    HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 403)
        self.assertEqual(AssessmentMarks.objects.count(), count)
        self.assertTrue(AssessmentMarksHistory.objects.filter(remarks='Final faculty internship submission.').exists())

    def test_rejected_request_stays_locked_and_history_is_preserved(self):
        self.submit()
        self.assertEqual(self.request().status_code, 302)
        entry = MarksReopenRequest.objects.get()
        self.assertEqual(entry.reason, '')
        self.assertEqual(self.decide(entry, 'rejected').status_code, 302)
        entry.refresh_from_db()
        self.assertEqual(entry.status, 'rejected')
        self.assertEqual(entry.decided_by, self.admin)
        self.assertIsNotNone(entry.decided_at)
        self.assertEqual(entry.decision_note, 'Admin review')
        self.assertTrue(entry.submission.is_locked)
        self.assertEqual(self.submit().status_code, 403)
        self.assertEqual(self.request('Please reconsider').status_code, 302)
        self.assertEqual(MarksReopenRequest.objects.count(), 2)

    def test_approved_request_allows_one_editing_cycle_for_only_the_specific_pair(self):
        self.submit()
        self.request('Correct the entered score')
        entry = MarksReopenRequest.objects.get()
        self.assertEqual(self.decide(entry, 'approved').status_code, 302)
        mark = AssessmentMarks.objects.get()
        edit_url = reverse('evaluator_edit_marks', args=[mark.pk])
        response = self.client.post(edit_url, self.data('draft', value=85), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 302)
        self.assertFalse(FacultyInternshipSubmission.objects.get(pk=entry.submission_id).is_locked)
        response = self.client.post(edit_url, self.data(value=86), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 302)
        entry.refresh_from_db()
        self.assertIsNotNone(entry.used_at)
        self.assertTrue(entry.submission.is_locked)
        self.assertEqual(entry.submission.submission_count, 2)
        self.assertEqual(self.client.post(edit_url, self.data(), HTTP_X_REQUESTED_WITH='XMLHttpRequest').status_code, 403)
        self.assertEqual(AssessmentMarks.objects.get().marks_awarded, 86)
        self.assertEqual(AssessmentMarksHistory.objects.filter(assessment_marks=mark).count(), 2)

    def test_other_evaluator_and_other_internship_remain_independent(self):
        self.submit()
        self.client.force_login(self.faculty[1])
        self.assertEqual(self.submit().status_code, 302)
        self.assertEqual(self.request('Other evaluator request').status_code, 302)
        other_state = FacultyInternshipSubmission.objects.get(faculty=self.faculty[1], internship=self.records[0])
        self.client.force_login(self.faculty[0])
        other_data = {**self.data(), 'internship_record': self.records[1].pk}
        self.client.post(reverse('evaluator_enter_marks', args=[self.records[1].pk]), other_data)
        self.request()
        own_entry = MarksReopenRequest.objects.get(submission__faculty=self.faculty[0])
        self.decide(own_entry, 'approved')
        other_state.refresh_from_db()
        self.assertTrue(other_state.is_locked)
        data = {**self.data(), 'internship_record': self.records[1].pk}
        response = self.client.post(reverse('evaluator_enter_marks', args=[self.records[1].pk]), data, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 403)
        self.assertFalse(FacultyInternshipSubmission.objects.get(pk=own_entry.submission_id).is_locked)
        self.assertTrue(FacultyInternshipSubmission.objects.get(faculty=self.faculty[0], internship=self.records[1]).is_locked)

    def test_validation_failure_does_not_use_approved_permission(self):
        self.submit()
        self.request()
        entry = MarksReopenRequest.objects.get()
        self.decide(entry, 'approved')
        mark = AssessmentMarks.objects.get()
        response = self.client.post(reverse('evaluator_edit_marks', args=[mark.pk]), self.data(value=150),
                                    HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 400)
        entry.refresh_from_db()
        self.assertIsNone(entry.used_at)
        self.assertFalse(entry.submission.is_locked)
        mark.refresh_from_db()
        self.assertEqual(mark.marks_awarded, 80)

    def test_duplicate_pending_requests_and_replayed_admin_decisions_do_not_grant_extra_access(self):
        self.submit()
        self.request()
        self.assertEqual(self.request('Duplicate').status_code, 400)
        self.assertEqual(MarksReopenRequest.objects.count(), 1)
        entry = MarksReopenRequest.objects.get()
        self.decide(entry, 'approved')
        mark = AssessmentMarks.objects.get()
        self.client.post(reverse('evaluator_edit_marks', args=[mark.pk]), self.data())
        self.assertEqual(self.decide(entry, 'approved').status_code, 400)
        entry.refresh_from_db()
        self.assertTrue(entry.submission.is_locked)

    def test_approved_request_can_reopen_a_locked_mark_without_losing_its_prior_history(self):
        self.submit()
        mark = AssessmentMarks.objects.get()
        AssessmentMarks.objects.filter(pk=mark.pk).update(status='locked', locked_by=self.admin)
        self.request()
        self.decide(MarksReopenRequest.objects.get(), 'approved')
        response = self.client.post(reverse('evaluator_edit_marks', args=[mark.pk]), self.data(value=91))
        self.assertEqual(response.status_code, 302)
        mark.refresh_from_db()
        self.assertEqual(mark.status, 'submitted')
        self.assertIsNone(mark.locked_by)
        self.assertTrue(mark.edit_history.filter(old_values__status='locked').exists())

    def test_permissions_and_request_status_pages(self):
        self.submit()
        self.request('Correction needed')
        entry = MarksReopenRequest.objects.get()
        self.assertContains(self.client.get(reverse('faculty_marks_requests')), 'Pending')
        self.assertEqual(self.client.post(reverse('admin_review_marks_request', args=[entry.pk]), {'decision': 'approved'}).status_code, 302)
        self.client.force_login(self.admin)
        response = self.client.get(reverse('admin_marks_requests'))
        self.assertContains(response, 'Correction needed')
        self.assertContains(response, self.faculty[0].email)
        self.client.force_login(self.student.user)
        self.assertEqual(self.client.get(reverse('faculty_marks_requests')).status_code, 302)
        self.assertEqual(self.client.get(reverse('admin_marks_requests')).status_code, 302)

    def test_final_confirmation_is_present_in_both_marks_forms(self):
        for name, args in (('evaluator_pending_assessments', []), ('evaluator_enter_marks', [self.records[0].pk])):
            response = self.client.get(reverse(name, args=args))
            self.assertContains(response, 'data-ims-final-submit=')
            self.assertContains(response, 'without Admin approval')


class ConcurrentFinalMarksTests(TransactionTestCase):
    def test_simultaneous_final_submissions_create_only_one_mark(self):
        student = Student.objects.create(name='Student', register_number='SUBMIT-RACE', email='race@christuniversity.in')
        user = User.objects.create_user('submitrace', 'faculty@christuniversity.in')
        UserProfile.objects.create(user=user, role='evaluator', is_approved=True)
        org = Organisation.objects.create(name='Organisation', organisation_type='company')
        record = InternshipRecord.objects.create(student=student, organisation=org, internship_number='1',
            start_date=date(2026, 6, 1), end_date=date(2026, 6, 30), verification_status='verified', evaluator_slot_one=user)
        component = AssessmentComponent.objects.create(name='Viva', assessment_type='viva', default_max_marks=100)
        FacultyInternshipSubmission.objects.create(faculty=user, internship=record)
        barrier = Barrier(2)

        def submit(_):
            actor = User.objects.get(pk=user.pk)
            actor.profile
            internship = InternshipRecord.objects.get(pk=record.pk)
            mark = AssessmentMarks(internship_record=internship, evaluator=actor, assessment_component_id=component.pk,
                                   maximum_marks=100, marks_awarded=80, status='submitted')
            barrier.wait(timeout=10)
            try:
                persist_faculty_marks(actor, internship, mark)
                return True
            except (ValidationError, OperationalError):
                return False
            finally:
                connections['default'].close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(submit, range(2)))
        self.assertEqual(sum(results), 1)
        self.assertEqual(AssessmentMarks.objects.count(), 1)
        self.assertTrue(FacultyInternshipSubmission.objects.get().is_locked)


class MarksPermissionMigrationTests(TransactionTestCase):
    def test_legacy_final_marks_and_drafts_with_submission_history_stay_locked(self):
        connection = connections['default']
        old = [('authentication', '0011_three_role_structure'), ('core', '0015_internship_evaluator_slots')]
        new = [('authentication', '0011_three_role_structure'), ('core', '0017_internship_submission_workflow')]
        executor = MigrationExecutor(connection)
        executor.migrate(old)
        try:
            apps = executor.loader.project_state(old).apps
            users = [apps.get_model('auth', 'User').objects.create(username='legacy' + str(i)) for i in range(3)]
            student = apps.get_model('core', 'Student')._base_manager.create(name='Legacy', register_number='LEGACY-MARKS', email='legacy@christuniversity.in')
            org = apps.get_model('core', 'Organisation')._base_manager.create(name='Organisation', organisation_type='company')
            record = apps.get_model('core', 'InternshipRecord')._base_manager.create(student=student, organisation=org,
                internship_number='1', start_date=date(2026, 6, 1), end_date=date(2026, 6, 30))
            component = apps.get_model('core', 'AssessmentComponent')._base_manager.create(name='Viva', assessment_type='viva')
            marks = [apps.get_model('core', 'AssessmentMarks')._base_manager.create(internship_record=record,
                assessment_component=component, maximum_marks=100, marks_awarded=80, evaluator=user,
                status='approved' if index == 0 else 'draft') for index, user in enumerate(users)]
            history = apps.get_model('core', 'AssessmentMarksHistory').objects.create(assessment_marks=marks[1],
                old_values={'status': 'submitted'}, new_values={'status': 'draft'}, remarks='Student resubmission')
            executor = MigrationExecutor(connection)
            executor.migrate(new)
            current = executor.loader.project_state(new).apps
            State = current.get_model('core', 'FacultyInternshipSubmission')
            self.assertTrue(State.objects.get(faculty_id=users[0].pk, internship_id=record.pk).is_locked)
            self.assertTrue(State.objects.get(faculty_id=users[1].pk, internship_id=record.pk).is_locked)
            self.assertFalse(State.objects.filter(faculty_id=users[2].pk).exists())
            self.assertEqual(current.get_model('core', 'AssessmentMarks')._base_manager.get(pk=marks[0].pk).status, 'approved')
            self.assertEqual(current.get_model('core', 'AssessmentMarks')._base_manager.get(pk=marks[1].pk).status, 'draft')
            self.assertEqual(current.get_model('core', 'AssessmentMarksHistory').objects.get(pk=history.pk).remarks, 'Student resubmission')
        finally:
            MigrationExecutor(connection).migrate(new)
