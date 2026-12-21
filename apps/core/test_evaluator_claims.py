from concurrent.futures import ThreadPoolExecutor
from datetime import date
from tempfile import TemporaryDirectory
from threading import Barrier

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, OperationalError, connections, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from apps.authentication.models import UserProfile
from .evaluation_access import claim_internship
from .models import AssessmentComponent, AssessmentMarks, InternshipRecord, MentorAssignment, Organisation, Student


def make_faculty(index):
    user = User.objects.create_user('faculty' + str(index), f'faculty{index}@christuniversity.in', first_name='PrivateEvaluator' + str(index))
    UserProfile.objects.create(user=user, role='evaluator', is_approved=True)
    return user


class EvaluatorClaimTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        settings = override_settings(MEDIA_ROOT=directory.name)
        settings.enable()
        self.addCleanup(settings.disable)
        self.student = Student.objects.create(register_number='CLAIM1', name='All Batch Student', email='student@christuniversity.in')
        self.faculty = [make_faculty(index) for index in range(3)]
        self.org = Organisation.objects.create(name='Confidential Organisation', organisation_type='company')
        self.record = InternshipRecord.objects.create(student=self.student, organisation=self.org, internship_number='1',
            start_date=date(2026, 6, 1), end_date=date(2026, 6, 30), verification_status='submitted',
            created_by=self.student.user, nature_of_work='Confidential work description',
            supporting_document=SimpleUploadedFile('private.pdf', b'private internship document'))
        self.admin = User.objects.create_superuser('claimadmin', 'admin@christuniversity.in', 'password')

    def test_two_distinct_claims_duplicate_and_third_are_blocked(self):
        self.assertEqual(len(self.record.evaluator_slots), 2)
        self.assertTrue(claim_internship(self.record.pk, self.faculty[0]))
        self.assertFalse(claim_internship(self.record.pk, self.faculty[0]))
        self.assertTrue(claim_internship(self.record.pk, self.faculty[1]))
        self.assertFalse(claim_internship(self.record.pk, self.faculty[2]))
        self.record.refresh_from_db()
        self.assertEqual(self.record.occupied_evaluator_slots, 2)
        self.assertNotEqual(self.record.evaluator_slot_one_id, self.record.evaluator_slot_two_id)
        self.assertIsNotNone(self.record.slot_one_claimed_at)
        self.assertIsNotNone(self.record.slot_two_claimed_at)
        with self.assertRaises(IntegrityError), transaction.atomic():
            InternshipRecord.objects.filter(pk=self.record.pk).update(evaluator_slot_two=self.faculty[0])

    def test_new_internship_and_bulk_created_records_have_two_fresh_slots(self):
        claim_internship(self.record.pk, self.faculty[0])
        other = InternshipRecord.objects.create(student=self.student, organisation=self.org, internship_number='2',
            start_date=date(2026, 7, 1), end_date=date(2026, 7, 30), verification_status='submitted')
        self.assertEqual(len(other.evaluator_slots), 2)
        self.assertEqual(other.occupied_evaluator_slots, 0)
        self.assertTrue(claim_internship(other.pk, self.faculty[2]))
        self.record.refresh_from_db()
        self.assertEqual(self.record.occupied_evaluator_slots, 1)
        bulk = InternshipRecord(student=self.student, organisation=self.org, internship_number='3',
            start_date=date(2026, 8, 1), end_date=date(2026, 8, 30), verification_status='submitted')
        InternshipRecord.objects.bulk_create([bulk])
        bulk.refresh_from_db()
        self.assertEqual(len(bulk.evaluator_slots), 2)
        self.assertEqual(bulk.occupied_evaluator_slots, 0)

    def test_stale_edit_does_not_undo_claim(self):
        stale = InternshipRecord.objects.get(pk=self.record.pk)
        claim_internship(self.record.pk, self.faculty[0])
        stale.remarks = 'Updated by student'
        stale.save()
        self.record.refresh_from_db()
        self.assertEqual(self.record.evaluator_slot_one_id, self.faculty[0].pk)
        self.assertEqual(self.record.remarks, 'Updated by student')

    def test_all_students_visible_but_pool_and_student_json_do_not_leak_details(self):
        other = Student.objects.create(register_number='CLAIM2', name='Another Batch Student', email='other@christuniversity.in')
        self.client.force_login(self.faculty[0])
        response = self.client.get(reverse('evaluator_students'))
        self.assertContains(response, self.student.name)
        self.assertContains(response, other.name)
        pool = self.client.get(reverse('evaluator_all_internships'))
        self.assertContains(pool, 'Claim Slot')
        self.assertNotContains(pool, self.org.name)
        self.assertNotContains(pool, self.record.nature_of_work)
        self.assertNotContains(pool, 'private.pdf')
        detail = self.client.get(reverse('evaluator_student_detail', args=[self.student.pk]))
        self.assertNotContains(detail, self.org.name)
        self.assertNotIn('internships', detail.json())

    def test_unclaimed_access_denied_even_with_legacy_student_assignment(self):
        faculty = self.faculty[0]
        MentorAssignment.objects.create(student=self.student, faculty_mentor=faculty.profile, effective_from=date(2026, 1, 1))
        self.client.force_login(faculty)
        for name in ('evaluator_internship_detail', 'evaluator_verify_internship', 'evaluator_enter_marks'):
            url = reverse(name, args=[self.record.pk])
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.client.post(url, {'action': 'verified'}).status_code, 404)
        url = reverse('internship_document_download', args=[self.record.pk, 'supporting_document'])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(self.record.supporting_document.url).status_code, 404)
        component = AssessmentComponent.objects.create(name='Viva', assessment_type='viva', default_max_marks=100)
        mark = AssessmentMarks.objects.create(internship_record=self.record, assessment_component=component,
            maximum_marks=100, marks_awarded=80, evaluator=faculty)
        self.assertEqual(self.client.get(reverse('evaluator_edit_marks', args=[mark.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('evaluator_mark_history', args=[mark.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse('evaluator_history')), self.org.name)

    def test_claimed_details_documents_and_evaluation_are_accessible(self):
        self.client.force_login(self.faculty[0])
        url = reverse('evaluator_claim_internship', args=[self.record.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url).status_code, 302)
        detail = self.client.get(reverse('evaluator_internship_detail', args=[self.record.pk]))
        self.assertContains(detail, self.org.name)
        document = self.client.get(self.record.supporting_document.url)
        self.assertEqual(document.status_code, 200)
        self.assertEqual(b''.join(document.streaming_content), b'private internship document')
        document.close()
        self.record.verification_status = 'verified'
        self.record.save(update_fields=['verification_status'])
        self.assertEqual(self.client.get(reverse('evaluator_enter_marks', args=[self.record.pk])).status_code, 200)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('admin_internship_detail', args=[self.record.pk])).status_code, 200)

    def test_students_cannot_see_evaluator_identities_and_staff_see_both_slots(self):
        for user in self.faculty[:2]:
            claim_internship(self.record.pk, user)
        self.record.verified_by = self.faculty[0]
        self.record.save(update_fields=['verified_by'])
        self.client.force_login(self.student.user)
        for name in ('student_dashboard', 'my_internships', 'my_marks', 'profile'):
            response = self.client.get(reverse(name))
            for user in self.faculty:
                self.assertNotContains(response, user.first_name)
                self.assertNotContains(response, user.email)
        detail = self.client.get(reverse('student_internship_detail', args=[self.record.pk])).json()
        self.assertNotIn('verified_by', detail)
        self.assertNotIn('evaluator_slots', detail)
        self.assertEqual(self.client.post(reverse('evaluator_claim_internship', args=[self.record.pk])).status_code, 302)
        for user in (self.admin, self.faculty[2]):
            self.client.force_login(user)
            response = self.client.get(reverse('evaluator_all_internships'))
            self.assertContains(response, self.faculty[0].first_name)
            self.assertContains(response, self.faculty[1].first_name)
            self.assertNotContains(response, 'Claim Slot')

    def test_admin_cannot_claim_and_consolidation_cannot_leak_unclaimed_internships(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(reverse('evaluator_claim_internship', args=[self.record.pk])).status_code, 403)
        claim_internship(self.record.pk, self.faculty[0])
        InternshipRecord.objects.create(student=self.student, organisation=self.org, internship_number='2',
            start_date=date(2026, 7, 1), end_date=date(2026, 7, 30), verification_status='submitted')
        self.client.force_login(self.faculty[0])
        self.assertNotContains(self.client.get(reverse('shared_consolidated_report')), self.org.name)


class ConcurrentEvaluatorClaimTests(TransactionTestCase):
    def test_simultaneous_final_slot_claims_have_only_one_winner(self):
        faculty = [make_faculty(index) for index in range(3)]
        student = Student.objects.create(name='Student', register_number='RACE', email='race@christuniversity.in')
        org = Organisation.objects.create(name='Organisation', organisation_type='company')
        record = InternshipRecord.objects.create(student=student, organisation=org, internship_number='1',
            start_date=date(2026, 6, 1), end_date=date(2026, 6, 30), verification_status='submitted')
        self.assertTrue(claim_internship(record.pk, faculty[0]))
        barrier = Barrier(2)

        def compete(user_id):
            user = User.objects.get(pk=user_id)
            user.profile
            barrier.wait(timeout=10)
            try:
                return claim_internship(record.pk, user)
            except OperationalError:
                return False
            finally:
                connections['default'].close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(compete, [faculty[1].pk, faculty[2].pk]))
        self.assertEqual(sum(results), 1)
        record.refresh_from_db()
        self.assertEqual(record.occupied_evaluator_slots, 2)
        self.assertNotEqual(record.evaluator_slot_one_id, record.evaluator_slot_two_id)


class EvaluatorSlotMigrationTests(TransactionTestCase):
    def test_existing_marks_documents_and_edit_history_survive_with_empty_slots(self):
        connection = connections['default']
        old = [('authentication', '0011_three_role_structure'), ('core', '0014_assessmentcomponent_is_history_reference_and_more')]
        new = [('authentication', '0011_three_role_structure'), ('core', '0017_internship_submission_workflow')]
        executor = MigrationExecutor(connection)
        executor.migrate(old)
        try:
            apps = executor.loader.project_state(old).apps
            user = apps.get_model('auth', 'User').objects.create(username='historical-evaluator')
            student = apps.get_model('core', 'Student')._base_manager.create(name='Legacy', register_number='LEGACY-SLOTS', email='legacy@christuniversity.in')
            org = apps.get_model('core', 'Organisation')._base_manager.create(name='Legacy Organisation', organisation_type='company')
            record = apps.get_model('core', 'InternshipRecord')._base_manager.create(student=student, organisation=org,
                internship_number='1', start_date=date(2026, 6, 1), end_date=date(2026, 6, 30),
                supporting_document='internship_documents/legacy.pdf')
            component = apps.get_model('core', 'AssessmentComponent')._base_manager.create(name='Viva', assessment_type='viva')
            mark = apps.get_model('core', 'AssessmentMarks')._base_manager.create(internship_record=record,
                assessment_component=component, maximum_marks=100, marks_awarded=82, status='approved', evaluator=user)
            history = apps.get_model('core', 'AssessmentMarksHistory').objects.create(assessment_marks=mark,
                old_values={'status': 'submitted'}, new_values={'status': 'approved'}, remarks='Historical review')
            executor = MigrationExecutor(connection)
            executor.migrate(new)
            current = executor.loader.project_state(new).apps
            migrated = current.get_model('core', 'InternshipRecord')._base_manager.get(pk=record.pk)
            self.assertIsNone(migrated.evaluator_slot_one_id)
            self.assertIsNone(migrated.evaluator_slot_two_id)
            self.assertEqual(migrated.supporting_document.name, 'internship_documents/legacy.pdf')
            saved_mark = current.get_model('core', 'AssessmentMarks')._base_manager.get(pk=mark.pk)
            self.assertEqual(saved_mark.evaluator_id, user.pk)
            self.assertEqual(saved_mark.marks_awarded, 82)
            self.assertEqual(saved_mark.status, 'approved')
            self.assertEqual(current.get_model('core', 'AssessmentMarksHistory').objects.get(pk=history.pk).remarks, 'Historical review')
        finally:
            MigrationExecutor(connection).migrate(new)
