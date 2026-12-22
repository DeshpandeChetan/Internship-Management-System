from datetime import date

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from .break_rules import break_periods
from .forms import BreakForm
from .models import BreakRecord, InternshipRecord, Organisation, Student


class ProgrammeBreakTests(TestCase):
    def setUp(self):
        self.student = Student.objects.create(name='Break Student', register_number='BREAK-RULES',
            email='breakrules@christuniversity.in', degree_start_date=date(2022, 6, 1), degree_end_date=date(2027, 5, 31))

    def form(self, kind='regular', start='2023-06-01', end='2023-06-02', **extra):
        return BreakForm({'break_type': kind, 'start_date': start, 'end_date': end, **extra}, student=self.student)

    def test_exact_types_and_valid_year_boundaries(self):
        self.assertEqual([value for value, _ in InternshipRecord.INTERNSHIP_TYPES], ['regular', 'assessment'])
        self.assertEqual([value for value, _ in BreakRecord.BREAK_TYPES], ['regular', 'assessment'])
        for kind, start, end in [('regular', '2022-06-01', '2026-05-31'),
                                  ('assessment', '2026-06-01', '2027-05-31')]:
            form = self.form(kind, start, end)
            self.assertTrue(form.is_valid(), form.errors)

    def test_both_dates_are_checked_and_types_cannot_cross_year_boundary(self):
        cases = [('regular', '2022-05-31', '2023-06-01'), ('regular', '2021-05-01', '2021-06-01'),
                 ('assessment', '2027-06-01', '2027-06-02'), ('regular', '2026-05-31', '2026-06-01'),
                 ('assessment', '2026-05-31', '2026-06-02'), ('regular', '2026-06-01', '2026-06-02'),
                 ('assessment', '2023-06-01', '2023-06-02'), ('regular', '2023-06-01', '2023-06-01')]
        for args in cases:
            with self.subTest(args=args):
                self.assertFalse(self.form(*args).is_valid())
        for kind in ('academic', 'medical', 'internship', 'other'):
            form = self.form(kind)
            self.assertFalse(form.is_valid())
            self.assertIn('break_type', form.errors)

    def test_missing_dates_short_programmes_and_leap_day(self):
        self.student.degree_end_date = None
        self.assertFalse(self.form().is_valid())
        self.student.degree_end_date = date(2025, 5, 31)
        form = self.form('assessment', '2026-06-01', '2026-06-02')
        self.assertFalse(form.is_valid())
        self.assertNotIn('assessment', dict(form.fields['break_type'].choices))
        self.student.degree_start_date = date(2020, 2, 29)
        self.student.degree_end_date = date(2025, 2, 28)
        self.assertEqual(break_periods(self.student)['assessment'], (date(2024, 2, 29), date(2025, 2, 27)))

    def test_model_validation_and_existing_overlap_rule(self):
        record = BreakRecord(student=self.student, break_type='regular', start_date=date(2026, 6, 1), end_date=date(2026, 6, 2))
        with self.assertRaises(ValidationError):
            record.full_clean()
        org = Organisation.objects.create(name='Overlap Organisation', organisation_type='company')
        InternshipRecord.objects.create(student=self.student, organisation=org, internship_number='1',
            start_date=date(2023, 6, 1), end_date=date(2023, 6, 30))
        form = self.form()
        self.assertFalse(form.is_valid())
        self.assertIn('reason', form.errors)
        self.assertTrue(self.form(reason='Required overlap note').is_valid())

    def test_student_and_admin_posts_cannot_bypass_programme_rules(self):
        from django.contrib.auth.models import User
        self.client.force_login(self.student.user)
        payload = {'break_type': 'assessment', 'start_date': '2023-06-01', 'end_date': '2023-06-02'}
        response = self.client.post(reverse('student_add_break'), payload, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 400)
        self.assertIn('start_date', response.json()['errors'])
        admin = User.objects.create_superuser('break-admin', 'breakadmin@christuniversity.in', 'password')
        self.client.force_login(admin)
        response = self.client.post(reverse('admin_break_add'), {**payload, 'student': str(self.student.pk)},
                                    HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 400)
        self.assertFalse(BreakRecord.objects.exists())

    def test_legacy_records_remain_readable_but_are_not_options(self):
        record = BreakRecord.objects.create(student=self.student, break_type='medical',
            start_date=date(2023, 6, 1), end_date=date(2023, 6, 2), reason='Historical reason')
        self.assertEqual(record.get_break_type_display(), 'Medical Break (Historical)')
        form = BreakForm(instance=record)
        self.assertNotIn('medical', dict(form.fields['break_type'].choices))
        self.assertEqual(form.fields['start_date'].widget.attrs['min'], '2022-06-01')
        self.assertEqual(form.fields['end_date'].widget.attrs['max'], '2027-05-31')
