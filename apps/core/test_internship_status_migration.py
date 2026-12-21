from datetime import date

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class InternshipStatusMigrationTests(TransactionTestCase):
    def test_legacy_statuses_are_mapped_without_changing_marks_or_documents(self):
        old = [('core', '0016_marks_submission_permissions')]
        new = [('core', '0017_internship_submission_workflow')]
        executor = MigrationExecutor(connection)
        executor.migrate(old)
        try:
            apps = executor.loader.project_state(old).apps
            student = apps.get_model('core', 'Student')._base_manager.create(
                name='Legacy', register_number='STATUS-LEGACY', email='legacy@christuniversity.in')
            org = apps.get_model('core', 'Organisation')._base_manager.create(name='Legacy', organisation_type='company')
            Record = apps.get_model('core', 'InternshipRecord')
            records = [Record._base_manager.create(student=student, organisation=org,
                internship_type='additional', internship_number=str(index), start_date=date(2026, 6, 1),
                end_date=date(2026, 6, 30), verification_status=status, completion_status=completion,
                report_upload='internship_reports/legacy.xlsx') for index, (status, completion) in enumerate([
                    ('draft', 'pending'), ('verified', 'completed'), ('verified', 'pending'), ('rejected', 'pending')])]
            component = apps.get_model('core', 'AssessmentComponent')._base_manager.create(name='Viva', assessment_type='viva')
            mark = apps.get_model('core', 'AssessmentMarks')._base_manager.create(
                internship_record=records[0], assessment_component=component, maximum_marks=100, marks_awarded=80, status='draft')
            executor = MigrationExecutor(connection)
            executor.migrate(new)
            current = executor.loader.project_state(new).apps
            Record = current.get_model('core', 'InternshipRecord')
            self.assertEqual([Record._base_manager.get(pk=record.pk).verification_status for record in records],
                             ['submitted', 'approved', 'verified', 'rejected'])
            self.assertEqual(Record._base_manager.get(pk=records[0].pk).report_upload.name, 'internship_reports/legacy.xlsx')
            saved_mark = current.get_model('core', 'AssessmentMarks')._base_manager.get(pk=mark.pk)
            self.assertEqual(saved_mark.status, 'draft')
            self.assertEqual(saved_mark.marks_awarded, 80)
        finally:
            MigrationExecutor(connection).migrate(new)
