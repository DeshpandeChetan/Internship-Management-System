# IMS: SRS vs Implementation Audit

**System:** Internship Management and Assessment System (Django)
**Reference:** *Software Requirement Specification (SRS): Internship Management and Assessment System*
**Code audited:** branch `main`, commit `4cee771`
**Audit date:** 16 Nov 2026
**Scope:** active application code only: `apps/core`, `apps/authentication`, `ims/`, `templates/`. Legacy folders (`backups/`, `migration_backups/`) and compiled `__pycache__` files were not used as evidence.
**Constraint observed:** no application code, migrations, database or existing data was modified. The only file this audit added to the repository is this document.

---

## 1. Executive summary

The core paths exist and run: a student submits an internship, the mentor verifies it, marks are entered, and a consolidated score is calculated. The full test suite passes (99 tests). However, **the approval and control layer that the SRS depends on is mostly missing or easy to bypass**, and **several configurable calculation policies do not change the result**.

The most important findings:

| # | Finding | Severity |
|---|---|---|
| 1 | Anyone who can enter marks (Evaluator, Faculty Mentor, HoD, Admin) can save them directly as **Approved** and then **Lock** them. No separate department-approval step exists. *(probe confirmed)* | Critical |
| 2 | Evaluators can view and enter marks for **every verified internship in the system**. No evaluator assignment exists. *(probe confirmed)* | Critical |
| 3 | HoD approval and rejection are **not limited to the HoD's department**. An HoD can approve another department's internship. *(probe confirmed)* | High |
| 4 | Students can see **unapproved (draft) marks** through the dashboard average and the internship Excel/PDF export. *(probe confirmed)* | High |
| 5 | Students can set their own internship **Completion Status** (including *Completed*) on the submission form, and can flip it with an unauthenticated-method GET toggle. This bypasses HoD completion approval. | High |
| 6 | The **Weighted Average** and **Separate Components** formulas give the same final score as **Simple Average**. *(probe confirmed)* | High |
| 7 | When intermediate marks are included, component marks are **not normalised to their maximum marks**. For example, 8/10 is treated as 8 out of 100. *(probe confirmed)* | High |
| 8 | Final calculation is **never blocked** for missing internships, and no override mechanism exists. A student with 1 of 8 marks gets a "final" score. *(probe confirmed)* | High |
| 9 | The "Department Admin" role does not exist. Its duties are partly merged into HoD; others are admin-only. | High |
| 10 | Consolidated scores are **never finalised** in the application. Viewing the report page silently writes or overwrites `ConsolidatedScore` rows. | Medium |
| 11 | Several configuration settings are ignored: `is_mandatory`, `assessment_internship_enabled` (in calculation), `regular_internship_count` (forms hard-code 8, and calculation still counts extra records), and `assessment_internship_duration_months`. | Medium |
| 12 | HoD **Approve/Reject GET** pages reference templates that do not exist (`TemplateDoesNotExist`, HTTP 500). *(probe confirmed)* | Medium |
| 13 | Batch-wise marks report (Internship 1–8 columns), Final-Year Assessment report and the full student-wise consolidated report (SRS §11) are not available in the UI. | Medium |

### Requirement status totals (90 rows assessed in §5)

| Status | Count |
|---|---|
| Implemented and working | 34 |
| Partially implemented | 31 |
| Not implemented | 15 |
| Implemented but not working | 9 |
| Cannot verify | 1 (plus 3 further items listed in §8) |

---

## 2. Method and actual test results

### 2.1 Static review
I read the following files in full: models, forms, calculations, every role view module (`student_views`, `mentor_views`, `evaluator_views`, `hod_views`, `admin_views` workflow/report sections, `views`), URLs, decorators/permissions, documents, notifications, audit, and the relevant templates.

### 2.2 Safe read-only checks that were run

| Check | Command | Result |
|---|---|---|
| Django system check | `venv/Scripts/python manage.py check` | **Pass.** 3 warnings, all allauth setting deprecations; none relate to the SRS. |
| Migration drift | `manage.py makemigrations --check --dry-run` | **No changes detected.** Models and migrations are in sync. |
| Report libraries present | `import pandas, openpyxl, reportlab` | **OK** in `venv`. These are **missing from `requirements.txt`**, so a fresh install would break exports. |
| Project test suite | `manage.py test apps --noinput` (isolated test DB) | **Ran 99 tests: OK.** |
| Behavioural probes | 18 scenario tests run on Django's throwaway in-memory test DB from outside the repo | **18 ran, all executed.** Results are quoted throughout as *(probe)*. |
| Data safety | `md5sum` of `db.sqlite3` before and after; `git status` | DB checksum **unchanged**; working tree **clean**. |

**Existing test coverage gap:** none of the 99 tests cover marks calculation, consolidated formulas, marks approval or locking, evaluator scope, or HoD approval. Every calculation and workflow-control finding below comes from the probes, not from the project's tests.

**Not run:** the Node/Playwright UI scripts in `scripts/tests/*.cjs`. They need a running server and a browser, so they are outside a read-only check.

---

## 3. Actual end-to-end workflow, as implemented

```
 STUDENT                    FACULTY MENTOR             EVALUATOR / MENTOR / HoD / ADMIN        HoD                    ANY STAFF VIEWING REPORT
 ───────                    ──────────────             ─────────────────────────────          ───                    ────────────────────────
 Add internship  ─────────► Pending verification
 (status = submitted;       Verify / Needs correction
  completion status         / Reject  ───────────────► Verified internship appears in
  chosen by student)        (+ remarks)                "Pending Assessments" for ALL
      ▲                         │                      evaluators (no assignment)
      │ needs_correction        │ verified               │
      │ (notification)          └─ notifies ALL ─────────┤
      │                            evaluators            ▼
 Edit & resubmit                                    Enter marks per component
 (marks reset to draft)                             status chosen in the form:
                                                    draft / submitted / approved
                                                         │ (submitted → notifies System Admins)
                                                         │ (approved  → notifies student)
                                                         ▼
                                                    Edit marks (history kept) until locked
                                                    Lock (only if status = approved)
                                                                                         Approvals queue = verified
                                                                                         + completion "pending"
                                                                                         Approve → completion = completed
                                                                                         Reject  → verification = rejected
                                                                                                                 Consolidated report:
                                                                                                                 recalculated on every view
                                                                                                                 from approved/locked marks;
                                                                                                                 ConsolidatedScore row upserted
                                                                                                                 (never finalised)
```

### 3.1 Step by step

1. **Student submission.** URL `student/internships/a
dd/` → `student_views.internship_add` ([student_views.py:179](apps/core/student_views.py#L179)), template `student/internships.html`.
   - Form: `InternshipForm` ([forms.py:342](apps/core/forms.py#L342)). The student version removes `verification_status` and the date-override fields ([student_views.py:96-101](apps/core/student_views.py#L96-L101)) but **keeps `completion_status`**, so the student chooses it.
   - The record is saved as `verification_status='submitted'`. No student-side "Draft" save exists.
   - Validation: dates inside the degree period; regular numbers 1–8 with no duplicates and at most 8 regular records; one assessment internship of 80–100 days that starts in the 5th year unless an override is approved.
   - Audit log `CREATE`. The **first** active mentor assignment is notified (`_notify_mentor_of_submission`).
2. **Mentor verification.** `mentor/pending-verification/` → `mentor_views.pending_verification`; `mentor/verify/<pk>/` → `mentor_views.verify_internship` ([mentor_views.py:188](apps/core/mentor_views.py#L188)).
   - `InternshipDecisionForm` actions: verified / rejected / needs_correction. Remarks are mandatory for the latter two.
   - Scope: the student must have an `is_active` `MentorAssignment` for this mentor.
   - No check of the current status, so already-rejected or verified records can be re-decided. No document check.
   - *Needs correction* notifies the student. *Verified* notifies **all** users with the evaluator role.
   - Admin has the same action at `admin/internships/<pk>/verify/` → `admin_views.internship_verify` ([admin_views.py:1451](apps/core/admin_views.py#L1451)).
3. **Correction loop.** Student edits via `student_views.internship_edit` ([student_views.py:251](apps/core/student_views.py#L251)). This is blocked if any approved/locked mark or a finalised score exists. Otherwise it resets verification to `submitted`, clears the verifier, and **resets every existing mark to `draft`**, writing an `AssessmentMarksHistory` row for each.
4. **Document verification.** **No separate step.** Certificate, report and supporting document are file fields on `InternshipRecord`, viewed through `internship_document_download` ([documents.py:437](apps/core/documents.py#L437)). There is no per-document verify/reject status.
5. **Marks entry.** `evaluator/marks/enter/<pk>/` → `evaluator_views.enter_marks` ([evaluator_views.py:190](apps/core/evaluator_views.py#L190)), template `evaluator/enter_marks.html` / `evaluator/pending_assessments.html`.
   - Allowed roles: admin, hod, evaluator, faculty_mentor (`_can_access_assessment`, [evaluator_views.py:48](apps/core/evaluator_views.py#L48)).
   - Only `verified` internships qualify. A submitted internship returns 404 *(probe)*.
   - `AssessmentMarksForm` ([forms.py:661](apps/core/forms.py#L661)) exposes the **status** field, so the person entering marks picks draft/submitted/approved.
   - Mentors reach this through `mentor_views.enter_marks`, which simply redirects there.
6. **Approval.** **No dedicated approval action exists.** "Approved" is a value the marks-entry or edit form accepts from any assessment role (`evaluator_views.edit_marks`, [evaluator_views.py:220](apps/core/evaluator_views.py#L220)).
7. **Locking.** `evaluator/marks/<pk>/lock/` → `evaluator_views.lock_marks` ([evaluator_views.py:262](apps/core/evaluator_views.py#L262)). It requires status `approved` and is available to the same roles, including the evaluator who entered and self-approved the mark *(probe)*. Locked marks cannot be edited in any custom view, and **no unlock function exists**; unlocking is possible only through Django `/admin/`.
8. **HoD review.**
   - `hod/approvals/` → `hod_views.approvals` lists all internships with `verified` + completion `pending`, with **no department filter**.
   - `hod/approve/<pk>/` sets `completion_status='completed'`; `hod/reject/<pk>/` sets `verification_status='rejected'`. Both are unscoped, and their GET branches render missing templates.
   - `hod/reports/consolidated/` → `hod_views.consolidated_report` (department-scoped) recalculates and upserts `ConsolidatedScore`.
9. **Consolidated marks.** `calculations.calculate_student_consolidated_marks` ([calculations.py:179](apps/core/calculations.py#L179)) is called on every report or marks view. It uses only marks with status `approved` or `locked`. It does **not** require the internship to still be `verified` (an approved mark on a later-rejected internship still counts, *probe*), nor the HoD completion approval.

---

## 4. Role responsibilities: SRS §4.1.3 vs actual

**Roles that actually exist** (`UserProfile.ROLE_CHOICES`, [authentication/models.py:10](apps/authentication/models.py#L10)): `admin` (System Admin), `faculty_mentor`, `evaluator`, `hod` (labelled "HoD/Coordinator"), `student`, `unassigned`.
- **No Department Admin role.** `is_dept_admin()` simply returns `role == 'hod'` ([permissions.py:24](apps/authentication/permissions.py#L24)).
- **No separate Coordinator role.** It is merged into HoD.

| Function | SRS permission → **Actual** |
|---|---|
| **Manage users** | Admin: Yes → **Yes** (`admin_views.user_*`). Dept Admin: Limited → **No (role absent; HoD cannot)**. Others: No → No. ✅ for existing roles |
| **Add/edit student records** | Admin Yes → **Yes**. Dept Admin Yes → **No**. Mentor Limited → **No** (view only, via modal JSON). HoD View → **View** (`hod_students`). Student Limited → **Limited** (academic fields via `profile_update`). |
| **Add organisation details** | Admin Yes → **Yes**. Dept Admin Yes → **No**. Mentor Yes → **No** (admin-only views). HoD View → **No organisation view**. Student Submit → **No** (can only pick an active organisation). |
| **Add internship records** | Admin Yes → **No create view** (verify only). Dept Admin Yes → **No**. Mentor Yes → **No**. Evaluator Limited → **No**. HoD View → **View** (dashboard/approvals). Student Submit → **Yes**. |
| **Enter intermediate marks** | Admin/Dept Admin/Mentor/Evaluator Yes → **Yes** (admin, hod, mentor, evaluator). HoD View → **HoD can enter and edit** (exceeds SRS). Student No → **No** ✅ |
| **Enter viva marks** | Same as above → same deviation: **HoD can enter marks**. |
| **Approve records** | Admin Yes, Dept Admin Yes, Mentor Optional, Evaluator **No**, HoD Yes → Marks: **any assessment role, including Evaluator,** can approve. Internship completion: HoD only (**Admin has no completion-approval screen**). |
| **View reports** | Mentor/Evaluator "assigned only" → Mentor **assigned only** ✅. Evaluator: consolidated limited to students they marked ✅, but the marks-entry list covers **all** verified internships. HoD Yes → partially department-scoped (see R-07). Student own → own ✅ (but includes draft viva marks). |
| **Export reports** | Admin Yes → Yes. HoD Yes → Yes, but **student/internship/organisation/break/pending exports are not department-scoped** *(probe: HoD of dept 1 exported dept 2 student)*. Mentor Limited → limited ✅. Evaluator **No** → **Yes** (internship marks and consolidated export via `views.export_report`). Student **No** → **Yes** (own student/internship export). |

**Other permission defects**
- `is_faculty_mentor()` and `is_faculty_evaluator()` include `hod` and `admin` ([permissions.py:33-48](apps/authentication/permissions.py#L33-L48)). Mentor screens filter by the user's own `MentorAssignment`, so Admin and HoD see an empty mentor workload rather than everything.
- Mentor scope uses `is_active` only, not the effective dates ([mentor_views.py:17](apps/core/mentor_views.py#L17)). `MentorAssignment.save()` turns `is_active` off only when the record is saved after `effective_to` has passed ([models.py:340](apps/core/models.py#L340)). An expired assignment therefore keeps access until someone re-saves it.
- An HoD with **no department** set is treated as global in every HoD filter (`if request.user.profile.department_id:`).

---

## 5. SRS requirement vs actual implementation

**Legend:** ✅ Implemented and working · 🟡 Partially implemented · ❌ Not implemented · ⛔ Implemented but not working · ❔ Cannot verify

### 5.1 Internship workflow and records (FR-IN, FR-WF, FR-DOC)

| Req | SRS requirement | Status | Evidence / notes |
|---|---|---|---|
| FR-IN-01 | Create internship records per student | 🟡 | Students only (`student_views.internship_add`). No admin/mentor create view, although the SRS gives both "Yes". |
| FR-IN-02 | Eight regular internships | ✅ | `InternshipForm.clean` limits numbers to 1–8 and blocks duplicates ([forms.py:415-437](apps/core/forms.py#L415-L437)); DB constraint `unique_internship_number_per_type_per_student`. Hard-coded to 8 and ignores the config (see FR-MS-02). |
| FR-IN-03 | One 3-month assessment internship | ✅ | One per student, 80–100 days, 5th year ([forms.py:439-456](apps/core/forms.py#L439-L456)). The duration config is not used. |
| FR-IN-04 | Additional / repeated internships | 🟡 | Can be recorded, but **repeated internships never replace the failed regular one in calculation** *(probe: repeated #3 = 85 ignored; original #3 = 20 used)*. |
| FR-IN-05 | Dates within degree period unless override approved | 🟡 | Validation works ([forms.py:409-413](apps/core/forms.py#L409-L413)), but no in-app user can approve an override. Students cannot set it and no staff internship form exists. Only Django `/admin/` can set `date_override_approved`. |
| FR-IN-06 | Indicate overlap with breaks | ✅ | `InternshipRecord.overlapping_breaks` / `has_break_overlap` ([models.py:255-266](apps/core/models.py#L255-L266)), shown in detail modals. |
| FR-IN-07 | Upload certificate and report | ✅ | `certificate_upload`, `report_upload`, `supporting_document` fields; tests in `test_internship_documents.py`. |
| FR-IN-08 | Faculty/admin verification | ✅ | `mentor_views.verify_internship`, `admin_views.internship_verify`. No status pre-check (any state can be re-decided). |
| FR-IN-09 | Show completion status | ✅ | Shown everywhere, but see FR-WF-01 on who controls it. |
| FR-IN-10 | Correction requests | ✅ | `needs_correction` with mandatory remarks and a student notification; the edit restarts verification. |
| FR-WF-01 | Move through defined workflow stages | ⛔ | Stages are not enforced. Students choose `completion_status` on the form ([forms.py:350](apps/core/forms.py#L350), kept in [student_views.py:96](apps/core/student_views.py#L96)) and can toggle it by GET at `student/internships/<pk>/toggle/` (`internship_toggle`, no POST check, no audit). Probe: a GET changed a *completed* internship to `not_completed`. Marks status is free-form for staff. |
| FR-WF-02 | Return records for correction | ✅ | As FR-IN-10. HoD reject does not notify the student. |
| FR-WF-03 | Lock marks after approval | 🟡 | `lock_marks` requires `approved`, but approval itself is uncontrolled (see FR-AS-08). |
| FR-WF-04 | Approval history | 🟡 | `AuditLog` entries (`VERIFY`, `APPROVE`, `REJECT`, `LOCK`) and `AssessmentMarksHistory`. There is no approval-history model or screen per record; the audit log screen is admin-only. |
| FR-WF-05 | Current status of each record | 🟡 | Verification and completion are shown. The SRS states *Marks Entered / Approved / Locked* are not on the internship record, only on individual marks rows. |
| SRS §4.10.2 step 7 | Department admin reviews and locks marks | ❌ | No department-admin role and no marks-approval queue. Lock is available to the evaluator who entered the mark. |
| SRS §4.10.2 step 8 | HoD reviews final consolidated report | 🟡 | `hod_views.consolidated_report` (department-scoped). It is a view only; no sign-off or finalise action. |
| FR-DOC-01 | Upload docs for internships | ✅ | See FR-IN-07. |
| FR-DOC-03 | PDF/JPG/PNG/DOC/DOCX | ✅ | Extension check `validate_document_file` / `INTERNSHIP_DOCUMENT_EXTENSIONS` (also allows XLS/XLSX). Extension only; no content check. |
| FR-DOC-04 | Max file size from admin config | ❌ | No size limit or setting found. |
| FR-DOC-05 | Verify or reject uploaded documents | ❌ | No per-document status. Only the whole internship is verified. |
| FR-DOC-06 | Upload date and uploaded-by | 🟡 | Only `updated_by`/`submission_date` on the internship; no per-document metadata. |
| VR-12 | Required documents before final approval | ❌ | Neither mentor verification nor HoD approval checks for a certificate or report. |
| NFR-SEC-07 | Documents accessible to authorised users only | 🟡 | `download_internship_document` checks role and assignment, but evaluators may download for **any** verified internship. |

### 5.2 Role management and security (FR-UM, NFR-SEC)

| Req | Requirement | Status | Evidence / notes |
|---|---|---|---|
| FR-UM-01 | Create/update/activate/deactivate users | ✅ | `admin_views.user_add/edit/toggle/approve`. |
| FR-UM-02 | Role-based access control | 🟡 | Decorators in [decorators.py](apps/core/decorators.py) and [permissions.py](apps/authentication/permissions.py) exist, but several roles are missing and scoping gaps exist (§4). |
| FR-UM-03 | Login with username/email and password | ❔ | Login is via allauth/Google (`adapter.py`); not part of this audit's focus. |
| FR-UM-05 | Activity log (mark entry, update, approval) | ✅ | `audit.log_action` is called on internship create/update/verify, marks create/update/lock, HoD approve/reject, and exports. |
| NFR-SEC-03 | Students cannot edit marks | ✅ | No student marks view; `student_required` views do not touch marks. |
| NFR-SEC-04 | Faculty see assigned students only | ⛔ | Mentors are scoped. **Evaluators see all verified internships** ([evaluator_views.py:72-82](apps/core/evaluator_views.py#L72-L82)) *(probe: 200 OK on another department's internship)*. |
| NFR-SEC-05 | Marks edit history | ✅ | `AssessmentMarksHistory` on edit, lock and student-triggered reset. |
| NFR-SEC-06 | Locked marks need authorised unlock | 🟡 | Edits of locked marks are blocked ([forms.py:689](apps/core/forms.py#L689), [evaluator_views.py:223](apps/core/evaluator_views.py#L223)). **No unlock feature** (Django admin only, unlogged). |
| SRS §2.3 | Department Admin role | ❌ | Not in `ROLE_CHOICES`; merged into HoD. HoD cannot do Department Admin tasks such as student or organisation management. |
| SRS §2.3 | HoD and Coordinator | 🟡 | A single combined `hod` role. |

### 5.3 Assessment configuration (FR-MS, FR-AS-04/05)

| Req | Requirement | Status | Evidence / notes |
|---|---|---|---|
| FR-MS-01 | Programme and batch config | ✅ | `admin_views.programme_*`, `batch_*`. |
| FR-MS-02 | Configure internship count and type | ⛔ | `AssessmentConfiguration.regular_internship_count` exists, but the form hard-codes 1–8 and at most 8 ([forms.py:421](apps/core/forms.py#L421), [:436](apps/core/forms.py#L436)). With count = 10, internship #9 is rejected *(probe)*. With count = 6, records 7 and 8 are **still averaged** *(probe: 6×80 + 2×20 → 65.0, not 80.0)*. `assessment_internship_enabled` does not affect the form or the calculation *(probe: disabled config still reports and, under `all_with_assessment`, still includes the assessment score)*. `assessment_internship_duration_months` is unused (80–100 days hard-coded). |
| FR-MS-03 | Configure assessment components | 🟡 | `AssessmentComponent` CRUD at `admin/assessment-config/` (`admin_views.assessment_config`, template `admin/assessment_config.html`). Components are **global**, not per programme. **`is_mandatory` is stored but never used** in any logic. |
| FR-MS-04 | Configure marks and weightage rules | 🟡 | `default_max_marks` and `weightage` per component; programme policy via `AssessmentConfigurationForm`. Policies can only be **created**; there is no custom edit/delete screen for a policy. **Multiple active policies per programme are allowed** *(probe: 2)*, and `_active_config` takes `.first()` with no ordering ([calculations.py:12-18](apps/core/calculations.py#L12-L18)), so the policy used is not deterministic. |
| FR-AS-04 | Configurable components and max marks | 🟡 | Component defaults apply only when blank (`_apply_component_defaults`). The evaluator can override `maximum_marks` freely *(probe: component max 10, saved with max 50)*. Viva is forced to 100 ([forms.py:698](apps/core/forms.py#L698)). |
| FR-AS-05 | Weighted marks if weightage configured | ⛔ | Weights apply only when `include_intermediate_marks=True`, and **raw marks are weighted without normalisation** (§6.3). Evaluators can also override the weight on each mark. |
| FR-MS-05 | Report visibility and export config | ❌ | Not present. |
| SRS §4.13.2 | Locking rules, file upload limits | ❌ | Not configurable. |

### 5.4 Marks entry (FR-AS)

| Req | Requirement | Status | Evidence / notes |
|---|---|---|---|
| FR-AS-01 | Intermediate marks per internship | ✅ | Component type `intermediate`. |
| FR-AS-02 | Multiple intermediate assessments | ✅ | No uniqueness restriction. Multiple are averaged in one calculation path. |
| — | Report / Presentation / Mentor evaluation types | 🟡 | Types exist in `AssessmentComponent.ASSESSMENT_TYPES`. Mentor evaluation is not restricted to the assigned mentor. These types are **ignored in calculation unless weights are set**. |
| FR-AS-03 | Final viva out of 100 | ✅ | Enforced in `AssessmentMarksForm.clean`. |
| FR-AS-06 | Marks ≤ maximum | ✅ | *(probe: 12/10 rejected)*. No DB constraint. |
| VR-08 | Marks not negative | ✅ | *(probe: −1 rejected)*. |
| FR-AS-07 | Remarks per assessment | ✅ | `remarks` field. |
| FR-AS-08 | Lock after approval | ⛔ | Lock works, but approval is self-service. *Probe: an evaluator created a mark with `status=approved` for an unrelated department's internship and then locked it.* |
| FR-AS-09 | Edit history | ✅ | `AssessmentMarksHistory` ([models.py:406](apps/core/models.py#L406)); viewable at `evaluator/marks/<pk>/history/`. Creation is in `AuditLog` only. |
| FR-AS-10 | Pending assessment entries | 🟡 | `evaluator_pending_assessments` lists **every** verified internship, including fully marked ones. The pending-marks *report* is accurate (verified with no approved viva). |
| — | Mark ownership | ⛔ | Any assessment role in scope can edit someone else's unlocked mark, and `edit_marks` **overwrites `evaluator`** with the editor *(probe: mentor edited an evaluator's approved mark 70 → 95; evaluator field became the mentor)*. History records the change, but original authorship is lost on the row. |
| — | Notifications on marks | 🟡 | `submitted` notifies **System Admins** (not HoD/Dept Admin); `approved` notifies the student (`_notify_on_status_change`). |

### 5.5 Calculation and consolidation (FR-CAL)

| Req | Requirement | Status | Evidence / notes |
|---|---|---|---|
| FR-CAL-01 | Auto regular average | ✅ | *(probe: SRS example 78, 82, 75, 88, 80, 84, 79, 86 → **81.5**, matches SRS §4.8.3)*. Average is over **available** scores only. |
| FR-CAL-02 | Final score by selected formula | ⛔ | `weighted_average` and `separate_components` return the simple average ([calculations.py:192-204](apps/core/calculations.py#L192-L204)). `best_n` and `all_with_assessment` work (§6). |
| FR-CAL-03 | Department admin configures rules | 🟡 | System Admin only (`admin_views.assessment_config`); no department-admin role. |
| FR-CAL-04 | Show whether intermediate included | ✅ | `intermediate_included` is shown in `admin/consolidated_report.html` and the export. |
| FR-CAL-05 | Show missing marks before final average | ✅ | `missing_marks` list and badge in the consolidated report. |
| FR-CAL-06 | Recalculate if marks updated before locking | 🟡 | Recalculated on every view (always live). It also recalculates after locking or config changes, so there is no stable result (see FR-CAL-08). |
| FR-CAL-07 | Block final calculation if incomplete, unless override | ❌ | `can_calculate = bool(scored_details)` is informational only. *(probe: 1 of 8 scored → final = 90.0)*. No override model or flow. Completion status is not consulted. |
| FR-CAL-08 | Calculation summary for audit | 🟡 | Detail modal in the consolidated report. `ConsolidatedScore` rows are upserted on every GET of the admin or HoD consolidated pages ([admin_views.py:1919](apps/core/admin_views.py#L1919), [hod_views.py:99](apps/core/hod_views.py#L99)), keyed by the **display** formula name. They are never finalised (`is_finalized` is never set in app code) and not audit-logged. A `?top_n=` URL parameter changes the stored final score under `best_n`. |
| VR-09 | Warn if required internships incomplete | 🟡 | Missing *marks* are listed; *completion* status is not checked. |
| §11.1 | Mentor during internship period | ❌ | Not computed anywhere. |

### 5.6 Missing / incomplete records

| Topic | Status | Notes |
|---|---|---|
| Missing internship slot | ✅ | "Internship record missing" row per empty slot (`get_regular_score_details`). |
| Missing viva | ✅ | "Final viva marks missing". |
| Mandatory components missing (`is_mandatory`) | ❌ | Never evaluated. A missing mandatory report or presentation mark is not reported. |
| Incomplete internship (completion ≠ completed) | ❌ | Not considered by the calculation. Approved marks on a pending, not-completed or **rejected** internship still count *(probe)*. |
| Calculation restriction | ❌ | None (FR-CAL-07). |
| Authorised override | ❌ | Neither calculation nor date override can be granted in the app UI. |
| Pending marks report | ✅ | `_pending_marks_report_rows` ([admin_views.py:2162](apps/core/admin_views.py#L2162)). |
| Pending documents report | ✅ | `_pending_documents_report_rows` (certificate or report missing). |

### 5.7 Reports (FR-RP, §11)

| Req | Report | Status | Evidence / notes |
|---|---|---|---|
| FR-RP-01 / §11.1 | Student-wise internship report | 🟡 | `report_export/student/` gives **one summary row per student** (counts, current mentor). `internship` export lists internships with viva marks. The §11.1 contents (intermediate marks, average, mentor during internship, breaks, final score) are not combined into one student report. `report_generator.generate_student_report` exists but is **not wired to any URL**. |
| FR-RP-02 / §11.2 | Batch-wise marks report (I1–I8, avg, assessment, final, status, pending) | ❌ | `report_generator.generate_batch_report` exists but is **unused**. The consolidated export can be batch-filtered only via URL parameters; the consolidated page has no filters and its export link carries none. It has no per-internship columns. |
| FR-RP-03 | Consolidated marks report | 🟡 | `consolidated_report` (admin), `hod_consolidated_report` (HoD, department-scoped), `shared_consolidated_report` (mentor, evaluator, student). Excel/PDF via `report_export/consolidated/`. Inherits the formula defects. |
| FR-RP-04 / §11.3 | Organisation-wise | 🟡 | Counts only; no student names, register numbers or periods in the export (FR-ORG-04 detail is in `admin_views.organisation_detail`). |
| FR-RP-05 / §11.4 | Mentor-wise | 🟡 | `_mentor_report_rows` lists assignment history only; **no "internship records handled", "pending verifications" or "pending marks"** columns. |
| FR-RP-06 | Pending marks and pending documents | ✅ | See §5.6. HoD exports are **not department-scoped**. |
| — | Final-Year Assessment report | ❌ | No report. The assessment score is only a column in consolidated. |
| — | Audit report | 🟡 | `admin/audit-logs/` screen (admin only), no export. |
| FR-RP-07 | Excel export | ✅ | `generate_excel_report` (pandas/openpyxl). Dependencies are missing from `requirements.txt`. |
| FR-RP-08 | PDF export | ✅ | `generate_pdf_report` (reportlab). The plain table may overflow on wide reports (not verified visually). |
| FR-RP-09 | Filters (batch, programme, student, mentor, org, type, status) | 🟡 | `_filter_internships_qs` / `_filter_students_qs` on admin and HoD export. The mentor filter uses current assignments only. The "Reset" link points to `admin_reports`, which redirects HoD. |
| — | Correctness: "Viva Marks" column | ⛔ | Internship exports take **any** viva row regardless of status ([admin_views.py:2062](apps/core/admin_views.py#L2062), [views.py:256](apps/core/views.py#L256)). Draft or unapproved marks appear as final, including to students *(probe)*. |
| — | Student dashboard average | ⛔ | Averages **all** marks of every status and component ([student_views.py:120-136](apps/core/student_views.py#L120-L136)) *(probe: draft 33 shown)*. |

### 5.8 Notifications (related, FR-NT)

| Req | Status | Notes |
|---|---|---|
| FR-NT-01 | ✅ | Needs-correction notification to student. |
| FR-NT-02 | ✅ | Mentor notified on submission (first active assignment only). |
| FR-NT-03 | 🟡 | **All** evaluators notified (no assignment). |
| FR-NT-04 | 🟡 | Notifies `admin` role, not Department Admin/HoD. |
| FR-NT-05 | 🟡 | Sent on each component's approval, not on final consolidated approval. |

---

## 6. Consolidated marks: actual formulas

All logic lives in [apps/core/calculations.py](apps/core/calculations.py).

### 6.1 Which marks are used
- Only `AssessmentMarks.status in ('approved', 'locked')` (`FINAL_STATUSES`).
- **Regular slots:** `1..regular_internship_count` (default 8). For each slot, the newest `internship_type='regular'` record with that number is used. **Extra regular records beyond the configured count are appended and included in the average.**
- `additional` and `repeated` internships are **never used**.
- The internship's verification or completion status is **not checked**.

### 6.2 Per-internship score: `calculate_internship_score`

```
viva = latest approved/locked viva mark          (None → internship has no score)

if no config OR include_intermediate_marks = False:
        score = viva.marks_awarded                         # out of 100

else (include_intermediate_marks = True):
        for every approved/locked mark (all types incl. viva, report, mentor…):
             w = mark.weightage or component.weightage or 0
        if Σw > 0:
             score = Σ(marks_awarded × w) / Σw             # RAW marks, not normalised
        else:
             score = (viva + AVG(intermediate marks_awarded)) / 2   # RAW, not normalised;
                                                                    # report/presentation/mentor ignored
```

### 6.3 Normalisation defect (probe results)

Viva = 80/100, Intermediate = 8/10:

| Setting | Actual score | Expected if marks were normalised |
|---|---|---|
| Intermediate excluded | **80.0** | 80.0 |
| Included, no weights | **44.0** = (80 + 8) / 2 | 80.0 |
| Included, weights 70/30 | **58.4** = (80×70 + 8×30) / 100 | 80.0 |

Any component whose maximum is not 100 distorts the score.

### 6.4 Student-level formulas: `calculate_student_consolidated_marks`

| Formula key | Actual `final_score` | Matches SRS §4.8.4? |
|---|---|---|
| `simple_average` | mean of available regular scores | ✅ (but missing internships are silently skipped) |
| `weighted_average` | **same as simple average** | ❌ No inter-category weighting (intermediate, report, viva, assessment) at student level |
| `best_n` | mean of top N scores (N = `?top_n` URL param, else `best_n_value`, else 5) | ✅ (URL override not authorised) |
| `all_with_assessment` | mean of regular scores plus the assessment viva as one more equal item | 🟡 Assessment counts as 1/9, not a configurable weight; included even when assessment is disabled |
| `separate_components` | **same as simple average**; assessment shown in its own column | 🟡 Shown separately, but `final_score` is just the regular average |

**Probe (8 regular = SRS example; assessment viva = 50; N = 3):**

| Formula | Regular avg | Assessment | Final |
|---|---|---|---|
| simple_average | 81.5 | 50.0 | 81.5 |
| weighted_average | 81.5 | 50.0 | **81.5** |
| best_n (3) | 81.5 | 50.0 | 86.0 |
| all_with_assessment | 81.5 | 50.0 | 78.0 |
| separate_components | 81.5 | 50.0 | **81.5** |

### 6.5 Assessment internship
- `get_assessment_viva_score` uses the **viva only** of the latest `assessment` internship.
- It ignores `include_intermediate_marks` and ignores `assessment_internship_enabled`.
- It is recorded separately (column `assessment_score`) and enters the final score only under `all_with_assessment`.

### 6.6 Do configured policies change results?

| Setting | Affects result? |
|---|---|
| `calculation_formula` | Only for `best_n` and `all_with_assessment` |
| `include_intermediate_marks` | Yes (with the normalisation defect) |
| `best_n_value` | Yes |
| `regular_internship_count` | Changes which slots are labelled "missing", but extra records are still averaged and forms remain fixed at 8 |
| `assessment_internship_enabled` | Display flag only; no effect on calculation |
| `assessment_internship_duration_months` | No effect |
| Component `weightage` | Only when intermediate inclusion is on; per-mark weights override it |
| Component `default_max_marks` | Default only; not enforced, not used to normalise |
| Component `is_mandatory` | No effect |

---

## 7. Missing features, broken workflows and mismatches

### 7.1 Broken workflows / security (fix first)
1. **Self-approval of marks.** The `status` field in `AssessmentMarksForm` allows `approved` on create or edit by evaluators and mentors. There is no department-level approval queue. → [forms.py:667](apps/core/forms.py#L667), [evaluator_views.py:190-258](apps/core/evaluator_views.py#L190-L258)
2. **Evaluator scope is global.** `_assessment_internships_for` does not filter for the evaluator role. Document download inherits this. → [evaluator_views.py:72](apps/core/evaluator_views.py#L72), [documents.py:450](apps/core/documents.py#L450)
3. **HoD approve/reject not department-scoped**; the approvals queue is unscoped. → [hod_views.py:116-161](apps/core/hod_views.py#L116-L161)
4. **HoD approve/reject GET → `TemplateDoesNotExist`** (`hod/approve.html`, `hod/reject.html` are absent from `templates/hod/`).
5. **Students control completion status**: on the add/edit form and via the GET toggle `student_views.internship_toggle` (no POST requirement, no audit, works on completed or approved internships). → [student_views.py:322-338](apps/core/student_views.py#L322-L338)
6. **Unapproved marks visible to students**: dashboard average and own internship export. → [student_views.py:120](apps/core/student_views.py#L120), [views.py:256](apps/core/views.py#L256)
7. **HoD exports leak other departments** (student, internship, organisation, break, pending reports). → [views.py:185-193](apps/core/views.py#L185-L193)
8. **Editing a mark overwrites `evaluator`** with whoever edits it. → [evaluator_views.py:233](apps/core/evaluator_views.py#L233)
9. **Report GET writes data**: consolidated pages upsert `ConsolidatedScore`; `?top_n` changes the stored value.
10. **Expired mentor assignments keep access** until re-saved (scope uses `is_active` only).

### 7.2 Calculation mismatches
11. `weighted_average` and `separate_components` final scores equal the simple average.
12. No normalisation by `maximum_marks` when intermediate or other components are included.
13. Report, presentation and mentor evaluation marks are ignored unless weights are set.
14. Repeated internships never replace a failed regular internship.
15. Extra regular records beyond `regular_internship_count` are averaged.
16. `assessment_internship_enabled` is ignored in calculation.
17. Multiple active policies per programme; the chosen policy is not deterministic.
18. No completeness gate (FR-CAL-07) and no override.
19. No finalisation of consolidated marks (`is_finalized` is never set in app code).
20. Approved marks on rejected or incomplete internships still count.

### 7.3 Missing features
21. Department Admin role; separate Coordinator role.
22. Admin/mentor internship creation (SRS: Yes); student organisation submission (SRS: Submit).
23. Evaluator-to-internship assignment.
24. Marks approval queue and unlock-with-permission flow.
25. Per-document verification status, upload metadata and file-size limit; VR-12 mandatory-document gate.
26. Use of `is_mandatory` components in pending and calculation checks.
27. Policy edit screen; per-programme components; locking-rule and report-visibility settings.
28. Batch-wise marks report (I1–I8), Final-Year Assessment report, full student-wise consolidated report, richer mentor-wise and organisation-wise exports, audit export.
29. "Mentor during internship period" in reports.
30. `pandas`, `openpyxl`, `reportlab` absent from `requirements.txt`.

### 7.4 Minor / code hygiene (does not change behaviour)
- The duplicated `documents` property on `InternshipRecord` ([models.py:245-253](apps/core/models.py#L245-L253)) and the duplicated URL pattern `internship_document_download` ([urls.py:12-13](apps/core/urls.py#L12-L13)) are harmless duplicates.
- Dead helpers: `calculate_weighted_average`, `calculate_best_n_average`, `get_regular_viva_scores`, `calculate_batch_averages`, `generate_batch_report`, `generate_student_report`, `mentor_views.add_remark`, `student_views.my_achievements` / `achievement_add` (no URLs or templates).
- `evaluator_views.enter_marks` has unreachable `return redirect(...)` after `invalid_form_response`.

---

## 8. Items that could not be verified

| Item | Reason |
|---|---|
| FR-UM-03 / FR-UM-04 (password login / reset) | Authentication is Google/allauth based; credential flows were not exercised. |
| Who holds Django `/admin/` staff access | This is the only route for unlocking marks, setting date overrides and finalising scores, and it depends on live user data, which was not inspected. |
| PDF layout quality for wide reports | Needs a visual check. |
| UI behaviour covered by `scripts/tests/*.cjs` | Needs a running server and a browser; not run in a read-only audit. |

---

## Appendix A: Probe scenarios (throwaway test DB)

Each probe created its own departments, programme, students, staff users and internships in Django's in-memory test database. Key observations:

| Probe | Observed |
|---|---|
| Evaluator opens marks form for another department's internship | HTTP 200 |
| Evaluator creates viva with `status=approved` | Saved as `approved` |
| Same evaluator locks it | `locked` |
| Evaluator opens marks form for a *submitted* internship | HTTP 404 (correct) |
| Mentor edits an evaluator's approved mark 70 → 95 | Saved; status `approved`; history = 1; evaluator field changed to mentor |
| Marks 12/10 · −1/10 · component max 10 saved with max 50 | rejected · rejected · **accepted** |
| HoD (dept 1) approvals queue lists dept 2 internship | True |
| HoD approve GET | `TemplateDoesNotExist` |
| HoD (dept 1) POST approve on dept 2 internship | completion → `completed` |
| HoD (dept 1) student export contains dept 2 student | True |
| Student dashboard average with one draft viva of 33 | 33 |
| Student internship export shows draft viva 33 | True |
| Student GET toggle on a completed internship | → `not_completed` |
| SRS §4.8.3 example | 81.5 |
| Formula table | see §6.4 |
| Intermediate normalisation | see §6.3 |
| 1 of 8 internships scored | final = 90.0, can_calculate = True, missing = 7 |
| Submitted (not approved) mark counted | No (correct) |
| Approved mark on a rejected internship counted | Yes |
| Repeated #3 (85) vs original #3 (20) | 20 used |
| Config count = 6 with 8 records (6×80, 2×20) | 65.0 over 8 rows |
| Two active policies for one programme | Allowed (2) |
| Admin consolidated GET (twice, second with `?top_n=2`) | 0 → 2 `ConsolidatedScore` rows written |
| Config count = 10, create regular #9 | Form invalid |

## SRS Change History

### 21 December 2026 - Internship types and programme-bound breaks

**Decision:** New and edited internships offer only Regular Internship and Assessment Internship. New and edited breaks offer only Regular Internship Break (years 1-4) and Assessment Break (year 5).

**Requirements and implementation**
- Use each student's existing Degree Start Date and Degree End Date as programme boundaries. Both break dates must lie within those dates; missing or invalid programme dates prevent submission until configured.
- Regular Internship Break must lie entirely before the fourth anniversary of programme start. Assessment Break must lie entirely in the fifth year, bounded by programme end. A break cannot straddle the two periods. Leap-day anniversaries use 28 February in non-leap years.
- Apply the same server-side validation to Student and Admin forms and model validation. Date pickers enforce programme/type-specific bounds and disable unavailable break types.
- Retired internship/break codes remain unchanged on historical records, including deleted records, to preserve dates, relationships, marks and unique internship numbers. Display them as historical; do not offer them on Add/Edit. Reclassifying an old record requires choosing a supported type and passing current validation. No automatic conversion, renumbering or deletion of historical records occurs.
- Internship verification, assessment statuses, overlap/reason rules, permissions and calculations remain unchanged.

**Affected modules:** InternshipRecord and BreakRecord choices (core migration 0018); break-period validation; internship/break forms; Student and Admin break modals/date pickers; internship progress type descriptions; regression tests. This entry records the client decision date, not the implementation date.

### 19 December 2026 - Two self-claimed evaluators per internship

**Decision:** Replace mentor/mentee and student-to-faculty allocation with independent, internship-level evaluation claims.

**Requirements**
- Student, Faculty Evaluator and Admin remain the only roles.
- Faculty Evaluators may browse the complete student list across programmes and batches.
- Every internship has exactly two evaluator slots. New submissions by the same student get fresh, empty slots; claims on another internship do not grant access.
- Availability listings expose student/academic identifiers, internship type/number, and slot statuses only. Organisation, dates, work, documents, marks and detailed evaluation views require a claimed slot.
- Two distinct Faculty Evaluator accounts may claim the slots. Duplicate claims and simultaneous final-slot claims must not allocate a third evaluator or duplicate one evaluator.
- Admin and Faculty Evaluators may see slot holders/statuses. Students must not see evaluator identities.
- Claim authorization applies to detail URLs, verification, marks entry/edit/history, document downloads/direct media URLs and reports, not just visible buttons.
- Existing student-to-faculty allocations become archival records with no authorization or workflow effect. Their rows are retained to preserve historical relationships.
- Existing internships, uploaded documents, marks, assessment edit history and calculation policies are retained. Existing internships gain two empty slots; historical marks do not automatically claim slots. An evaluator must claim before accessing a historical internship.
- Editing an existing internship retains its claims and restarts verification under the existing business rules. A stale edit must not undo a concurrent claim.
- Full student consolidation is visible to faculty only where they have claimed all of that student's internships; otherwise it would expose unclaimed internship details. Admin consolidation and student-own reporting remain unchanged.
- No new two-evaluator averaging formula, automatic reallocation or slot-release workflow is introduced by this decision.

**Affected modules:** InternshipRecord schema (core migration 0015); evaluation access/claim service; faculty student list, internship pool, dashboards and verification; assessment marks access; Admin evaluator slot visibility/reporting; student navigation/detail privacy; private upload/download routing; notifications; retired allocation forms/routes/templates/admin registration; regression and concurrent-claim tests.

**Security/deployment:** Uploaded internship and assessment document paths must be routed through Django authorization, not exposed by a public MEDIA_ROOT alias on the production web server.

