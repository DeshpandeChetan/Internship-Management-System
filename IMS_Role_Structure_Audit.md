# IMS Three-Role Change Audit

## Roles and Migration

| Previous role | New role |
| --- | --- |
| Student | Student |
| Faculty Evaluator | Faculty Evaluator (`evaluator`) |
| Faculty Mentor | Faculty Evaluator |
| HoD / Department Admin / Coordinator | Admin |
| Awaiting role assignment / unsupported legacy role | No assigned role; pending Admin review |

There are exactly three assignable roles. A null role is a pending account state, not a fourth role. Existing pending, deactivated, deleted, and historical profiles are included in the migration. Previously approved accounts without an assigned role return to pending review rather than receiving privileges automatically. Other approval and activation flags remain unchanged.

## Removed

- Separate Faculty Mentor and HoD permission checks, dashboards, navigation branches, view modules, and role options.
- Old `/dashboard/mentor/` and `/dashboard/hod/` routes and obsolete templates. Existing saved verification notification links are migrated to their replacement destinations.
- Awaiting Role Assignment as an assignable role.

## Added / Consolidated

- Faculty Evaluator: assigned students, verification/correction/rejection, document access, marks entry/submission, own marks history, assignment reports, and scoped consolidation reports.
- Admin: all management, internship completion approval/rejection, marks approval/locking, configuration and reporting. Multiple ordinary accounts can hold Admin; Django superuser status is not required for IMS Admin pages.
- Student: existing internship, document, break, profile, assignment-history and marks workflows remain available.
- Database constraint permits only the three canonical roles or a pending null state.
- Marks approval preserves the original evaluator identity. Evaluators cannot self-approve or lock marks.
- Empty scoped consolidation exports no longer fall back to all students.

## Preserved Data and Compatibility

Student records, internships, uploaded documents, assignment history, assessment marks, edit history, audit logs and relationships are preserved. `MentorAssignment`, its `faculty_mentor` foreign key, and existing assignment-management route identifiers remain as internal database/API compatibility names; they no longer represent a Faculty Mentor role. Their UI labels and new assignment choices use Faculty Evaluator. Historical assignments to users migrated to Admin are retained.

Google OAuth uses the existing pending/approved/deactivated account checks and the three updated role redirects. Institutional email validation is unchanged. Existing migrations are retained; `authentication/0011_three_role_structure.py` performs the data conversion before enforcing the role constraint.

## Verification

Focused tests cover data migration, preserved assignment IDs/deleted flags, multiple Admins, retired route removal, student/staff separation, evaluator verification, Admin completion approval, Admin-only marks approval/locking, original marks authorship, navigation resolution and scoped report isolation. Existing OAuth, document, approval, validation and history tests are updated to use the current roles.

A database/media backup was created before applying the migration under `backups/data/20261219T064524798176Z/` (excluded from Git).

Results: 109 Django tests passed. Representative Admin, Student and Faculty Evaluator tables passed browser tests at 320, 390, 768 and 1440 pixels. `python manage.py check` reports no errors and three existing allauth deprecation warnings; `makemigrations --check --dry-run` reports no missing migrations. Migration 0011 is applied. Live student, internship, assignment and marks counts were unchanged after conversion.
