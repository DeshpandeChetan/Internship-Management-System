from datetime import date

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone


class RoleMigrationTests(TransactionTestCase):
    old = [('authentication', '0010_blocked_login_identity'), ('core', '0014_assessmentcomponent_is_history_reference_and_more')]
    new = [('authentication', '0011_three_role_structure'), ('core', '0017_internship_submission_workflow')]

    def test_migration_preserves_assignments_status_and_deleted_history(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.old)
        try:
            apps = executor.loader.project_state(self.old).apps
            User = apps.get_model('auth', 'User')
            Profile = apps.get_model('authentication', 'UserProfile')
            Student = apps.get_model('core', 'Student')
            Assignment = apps.get_model('core', 'MentorAssignment')
            Notification = apps.get_model('core', 'Notification')
            profiles = {}
            for role in ('faculty_mentor', 'hod', 'unassigned'):
                user = User.objects.create(username=role, email=role + '@christuniversity.in')
                profiles[role] = Profile._base_manager.create(user=user, role=role, is_approved=True)
            inactive = Profile._base_manager.create(user=User.objects.create(username='inactive'), role='faculty_mentor',
                is_active=False, is_approved=False, deleted_at=timezone.now())
            student = Student._base_manager.create(name='Legacy', register_number='LEGACY', email='legacy@christuniversity.in')
            assignment = Assignment._base_manager.create(student=student, faculty_mentor=profiles['faculty_mentor'], effective_from=date(2026, 1, 1))
            notification = Notification.objects.create(recipient=profiles['faculty_mentor'].user, title='Verification',
                message='Review', link='/dashboard/mentor/pending-verification/')
            executor = MigrationExecutor(connection)
            executor.migrate(self.new)
            current = executor.loader.project_state(self.new).apps
            Profile = current.get_model('authentication', 'UserProfile')
            self.assertEqual(Profile._base_manager.get(pk=profiles['hod'].pk).role, 'admin')
            self.assertEqual(Profile._base_manager.get(pk=profiles['faculty_mentor'].pk).role, 'evaluator')
            pending = Profile._base_manager.get(pk=profiles['unassigned'].pk)
            self.assertIsNone(pending.role)
            self.assertFalse(pending.is_approved)
            archived = Profile._base_manager.get(pk=inactive.pk)
            self.assertFalse(archived.is_active)
            self.assertIsNotNone(archived.deleted_at)
            self.assertEqual(archived.role, 'evaluator')
            self.assertEqual(current.get_model('core', 'MentorAssignment')._base_manager.get(pk=assignment.pk).faculty_mentor_id, profiles['faculty_mentor'].pk)
            self.assertEqual(current.get_model('core', 'Notification').objects.get(pk=notification.pk).link, '/dashboard/evaluator/pending-verification/')
        finally:
            MigrationExecutor(connection).migrate(self.new)
