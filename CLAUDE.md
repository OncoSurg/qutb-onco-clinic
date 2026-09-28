# Qutb Onco Clinic

Clinic management system for Dr. Yasser Qutb's oncology surgery clinic (surgical oncology and surgical endoscopy), Beni Suef, Egypt.

## Language & UI
- The whole UI is in Arabic and right-to-left. RTL is a core requirement, not a later add-on.
- `LANGUAGE_CODE = 'ar'`. All labels, messages and validation errors are in Arabic.
- Custom HTML templates. Every template extends `base.html` (RTL, responsive two-column grid, navbar, messages).
- Talk to the user in Egyptian Arabic. Keep code, identifiers and comments in English.

## Stack
- Django (Python): ORM, auth, admin, migrations.
- Django admin is registered for all models.
- Django was chosen over Node/Express/Prisma for faster development: built-in admin, auth, ORM and i18n/RTL. Don't propose switching stacks.

## Architecture
Six apps:
- `accounts`: custom User model with roles: admin, doctor, receptionist, accountant
- `patients`: patient file with auto ID `ONC-000001`, tumor/medical history, attachments
- `surgeries`: surgery records, lead surgeon and assistant surgeons
- `followups`: appointments and visit follow-ups
- `billing`: surgery and consultation pricing, invoices, partial payments
- `dashboard`: today's stats

## Current state (verify against the code before relying on it)
Last updated 2026-09-26.
- **Dev environment:** Python 3.13 (Microsoft Store) with venv at `F:\oncoclinic_project\venv` (`venv\Scripts\python.exe`). Git at `C:\Program Files\Git\cmd\git.exe`, repo root `F:\oncoclinic_project`, branch `main`.
- **Verified 2026-09-26:** `check` and `makemigrations --check` clean, all migrations applied, `runserver` tested in the browser: login/logout, dashboard + quick status change, patient list/search, register (incl. duplicate national ID error), detail tabs, booking, week schedule, receptionist view (no revenue, no admin link). No server errors.
- **Demo data:** `python manage.py seed_demo` (DEBUG only) creates test users `admin`, `dr_demo`, `reception`, `accountant` (password in `dashboard/management/commands/seed_demo.py`) and 5 fictional patients with visits and surgeries.
- Settings: `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS` read from env vars `DJANGO_SECRET_KEY`, `DJANGO_DEBUG` (default `1`), `DJANGO_ALLOWED_HOSTS`.
- Forms use `oncoclinic_core.forms.ArabicEmptyLabelMixin` (Django 6.1's blank choice label is untranslated).
- Apps and models: all six apps exist with admin registered. Migrations beyond `0001` (applied):
  - `patients/0002_patient_oncology_treatment`: `treating_oncologist`, `treating_center`, `chemotherapy_given`, `radiotherapy_given`.
  - `followups/0002_followup_clinic_flow`: statuses `CHECKED_IN`, `IN_CONSULTATION`, plus `checked_in_at`.
- Templates: project-level `templates/base.html` (RTL, top navbar, messages, light/dark), `_field.html`, `_status_form.html`, `registration/login.html`.
- Auth: `/login/`, `/logout/` (POST) via Django auth views. `LOGIN_URL` etc. set in settings.
- Patients (`/patients/`): `PatientForm` (sections; Arabic error on duplicate national ID), `PatientAttachmentForm` (single upload on the detail page, not a formset). Views `patient_list` (search + status filter + pagination), `patient_create`, `patient_update`, `patient_detail` (tabs: overview, followups, surgeries, attachments, invoices), `attachment_upload`.
- Follow-ups (`/followups/`): `FollowUpForm`; views `schedule` (day/week, week starts Saturday), `followup_create`, `followup_update`, `set_status` (quick status change, records check-in time).
- Dashboard (`/`): today's visits with status change, waiting room with wait time, with-doctor, late arrivals, upcoming surgeries; revenue shown only to admin/accountant.
- Surgeries (`/surgeries/`): `SurgeryForm` (doctors only as surgeons, lead can't also be assistant, Arabic labels), `SurgeryAttachmentForm`. Views `surgery_list` (upcoming/past/all, search, surgeon filter, count of past surgeries with no outcome), `surgery_create` (`?patient=`, `?date=`; doctor pre-filled as lead), `surgery_update`, `surgery_detail` (team, notes, linked follow-ups, invoices, attachments), `attachment_upload`. `Surgery.outcome` is now optional (blank until done, migration `surgeries/0002`); `Surgery.is_upcoming`. Follow-up booking accepts `?surgery=` to link a post-op visit. Verified in the browser 2026-09-26.
- Billing (`/billing/`): verified in the browser 2026-09-26.
  - `InvoiceItem.ItemType` adds `ANESTHESIOLOGIST`, `ASSISTANTS`, `ANESTHESIA`, `EQUIPMENT_RENTAL`, `SUPPLIES`; `InvoiceItem.payee` = who the amount goes to. `PASS_THROUGH_TYPES` = amounts collected for others; `Invoice.payee_breakdown()` returns those plus the clinic net. `Invoice.notes`. `Surgery.anesthesiologist` (free text; external doctor).
  - `amount_paid` / `payment_status` are derived from `Payment` rows via `Invoice.refresh_payment_totals()` (called after create/edit/payment and in admin `save_related`; read-only in admin).
  - Views: `invoice_list` (open/paid/all, search; collected today/month and outstanding for admin/accountant), `invoice_create` (`?patient=` / `?surgery=` / `?followup=`, with `suggested_items`: surgery price, anesthesiologist, assistants, then optional anesthesia/equipment/supplies rows; consultation price from `ConsultationPrice`), `invoice_update`, `invoice_detail` (print layout, payout breakdown for admin/accountant), `payment_add` (no overpayment).
  - Items formset: `BaseItemFormSet.save_new_objects` also saves untouched suggested rows that carry a price (Django would skip them). `with_totals()` annotates `total` / `remaining` in SQL.
  - Money: `{% load money %}{{ x|money }}` â†’ "40,000" / "1,250.50"; `FORMAT_MODULE_PATH` sets "." as decimal separator for `ar`. Don't enable `USE_THOUSAND_SEPARATOR` (would break pks in URLs).
  - Dashboard revenue = `Payment` rows paid today.
  - Patient detail shows outstanding balance; invoices tab, surgery page and follow-up page link to billing.
- Test server note: `runserver --noreload` caches templates; restart it after template edits. `run_clinic.bat` uses autoreload.
- `.gitignore` in project root (sqlite, media, .env, venv).
- Roles (`accounts/permissions.py`): one `CAPABILITIES` table (`patients.view/edit/medical`, `followups.view/book/clinical`, `surgeries.view/edit`, `billing.view/create/edit/finance`). Views use `@role_required("cap")` (replaces `@login_required`; 403 â†’ `templates/403.html`). Templates use `can.<cap_with_underscores>` from `accounts.context_processors.capabilities`; code uses `user.can("cap")`. Accountant sees no medical data (also not via search or status filter); reception gets `FollowUpForm(clinical=False)` so visit notes are neither shown nor saved. Change who-can-do-what only in `CAPABILITIES`.
- Patient identity rule (user requirement): patient name, file number and phone appear on every invoice and every list/table that shows a patient, **file number and phone each in their own separate field**. In tables: `<th>ط§ظ„ظ…ط±ظٹط¶</th><th>ط±ظ‚ظ… ط§ظ„ظ…ظ„ظپ</th><th>ط§ظ„طھظ„ظٹظپظˆظ†</th>` + `{% include "_patient_cells.html" with p=... %}` (3 `<td>`s). Outside tables: `{% include "_patient_ref.html" with p=... %}` (name + labeled "ط±ظ‚ظ… ط§ظ„ظ…ظ„ظپ:" / "ط§ظ„طھظ„ظٹظپظˆظ†:"). Page headers use `.idline`/`.idbox`. Patient dropdowns via `ArabicEmptyLabelMixin` (`patient_label`); admin lists have separate name/file/phone columns.
- File number format (user requirement): year (last two digits) - month - serial, read left to right: `26-9-0001`; month without leading zero; serial restarts every month (`patients.models.next_file_number`, `file_number_for`, `file_number_prefix`). Generated in `Patient.save()` with retry on a unique clash. Always display it inside a `.num` element so it stays left-to-right in RTL pages. Migrations `patients/0003` (ONC-… → 26-0001) and `0004` (→ 26-9-0001) renumbered by registration date (not reversible). Search accepts it with or without dashes, 1- or 2-digit month (`file_number_search`, `prefix="patient__"` from related models). Attachment folders created before the change keep their old `ONC-…` folder names.
- `{% load people %}{{ user|person }}` for user display names (safe when the FK is null). Don't use `x.get_full_name|default:x.username` (crashes when x is None).
- Tests: `python manage.py test accounts` (role أ— page matrix, medical-data hiding, reception can't change visit notes, doctor can't post payments, patient identity on every list). All pass 2026-09-26.
- Appointment reminders (`/followups/reminders/`, capability `followups.book`): scheduled visits for a day (default tomorrow) with a ready Arabic message. Staff send it themselves: "ظˆط§طھط³ط§ط¨" POSTs to `reminder_send` (records `reminder_sent/_at/_by`, then redirects to a `wa.me` click-to-chat link in a new tab), "ظ†ط³ط® ط§ظ„ط±ط³ط§ظ„ط©" for SMS, manual "sent" and undo. Rescheduling a reminded visit clears the reminder. Logic in `followups/reminders.py` (`whatsapp_number` normalizes Egyptian mobiles 010/011/012/015 to `20â€¦`, incl. Arabic digits; `reminder_message`; `whatsapp_url`). `settings.CLINIC_NAME`, `CLINIC_PHONE` (env, optional, added to the message). Dashboard box shows tomorrow's pending reminders. No paid gateway: automatic sending would need a WhatsApp Business API / Egyptian SMS provider account and should reuse `reminder_message()`.
- Financial reports (`/billing/reports/`, `/billing/reports/excel/`, capability `billing.finance`): period = day / month (default current) / range (`parse_period`). `billing/reports.py` `build_report()` is the single source for page and Excel. Two bases, always labelled: collected = `Payment.paid_at`; invoiced = invoice `created_at`. Includes by payment method, by item type (clinic vs pass-through), dues to others per payee, daily timeline (monthly when > 62 days), surgeries count, payments log and all open invoices (with patient name/file/phone). Excel: `billing/excel.py` (openpyxl, RTL sheets). `openpyxl==3.1.5` added to requirements.
- Serving on the clinic network: `run_clinic.bat` (root) = `prepare_server` â†’ `backup_clinic --daily` â†’ `migrate` â†’ `collectstatic` â†’ `waitress-serve --listen=0.0.0.0:8000`. Other devices open `http://<laptop IP or name>:8000` (printed on start; this laptop: `yandy`, 192.168.1.15 on 2026-09-26).
  - `.env` (in `oncoclinic/`, git-ignored) written by `manage.py prepare_server`: keeps `DJANGO_SECRET_KEY`, sets `DJANGO_DEBUG=0`, refreshes `DJANGO_ALLOWED_HOSTS` (localhost + hostname + LAN IPs + `EXTRA_ALLOWED_HOSTS`). `settings._load_env_file` reads it; real env vars win. With `.env` present DEBUG is off, so `seed_demo` needs `DJANGO_DEBUG=1` set in the shell.
  - Static files via WhiteNoise (`STATIC_ROOT=staticfiles/`, git-ignored). Uploaded files only via `oncoclinic_core.media.protected_media` (login + capability per folder: `patients/` â†’ `patients.medical`, `surgeries/` â†’ `surgeries.view`; checked on the resolved path, traversal-safe). Never re-add `static(MEDIA_URL, ...)`.
  - Sessions end when the browser closes (max 12 h).
  - Backups: `manage.py backup_clinic [--daily]` â†’ zip (SQLite online backup + media) in `BACKUP_DIR` (env; default `F:\oncoclinic_project\backups`, git-ignored), keeps `BACKUP_KEEP` (30).
  - `check --deploy`: HTTPS warnings are expected on the LAN (plain HTTP). For an internet server: HTTPS reverse proxy + the SECURE_* settings noted in settings.py, PostgreSQL, off-site backups.
  - The Windows firewall prompt ("Allow access" for python/waitress on Private networks) must be accepted by the user; don't change firewall settings for them.
- Statistics (`/statistics/`, `/statistics/excel/`, capability `stats.view` = admin + doctor; aggregates only, no patient names): `dashboard/stats.py` `build_stats(period)` feeds page and Excel (`dashboard/excel.py`, reuses `billing.excel.add_sheet`). Patients counted by registration date, surgeries by surgery date, visits by appointment date. Sections: patient counts (gender, age group, status, trend), surgeries (type, lead surgeon, outcome, trend), diagnosis (`tumor_type`) and tumor location, area, referring doctors (patients + how many operated), clinic rates (visits per working day, attendance / no-show / cancelled %, new patients and surgeries per month, surgery conversion, median days registration→surgery). "Operated" = surgery date already passed. Periods add `year` and `all` (`billing.reports.parse_period`; `all` spans the oldest to latest date of patients, surgeries, visits, invoices). Charts are single-hue horizontal bars (`dashboard/_bars.html`, CSS `.bars`), values always printed beside the bar.
- New patient fields `area` (district/city) and `referring_doctor`, both free text with suggestions via `oncoclinic_core.forms.DatalistInput` + `distinct_values` (defaults: Beni Suef districts + nearby governorates in `patients.forms.BENI_SUEF_AREAS`). `tumor_type`, `treating_oncologist`, `treating_center` also get suggestions, so spellings stay consistent for grouping.
- Doctor's exam sheet (patient detail tab `exam`, default tab for `patients.clinical` = admin + doctor): 1) `Patient.present_history` (one text, edited each visit) 2) `ClinicalExam` (new dated entry per save: findings, doctor, diagnosis snapshot; previous ones listed) + diagnosis/stage 3) labs & radiology. Saved by `patients.views.exam_save` via `ExamSheetForm`. Reception never sees or writes it.
- Diagnosis dropdown: `patients.Diagnosis` list (grouped by organ `category`, managed in admin; seeded by migration `0007`). `tumor_type` stays a text field (stats group on it) but forms render it as a grouped `<select>` (`diagnosis_choices`, `DiagnosisChoiceMixin`) plus "new diagnosis" text that is saved and added to the list. Keeps an old value not in the list.
- Labs/radiology = `PatientAttachment` with `attachment_type`, `source` (CLINIC / WHATSAPP), `test_date`. Uploaded several at once (`AttachmentUploadForm`, `MultipleFileField`: images/PDF/Word, max 25 MB) from the exam sheet, the attachments tab (`patients/_labs.html`) or during registration (`PatientForm(with_uploads=True)`). WhatsApp is manual on purpose (no Business API): button opens a prefilled chat asking the patient to send results; staff paste images from WhatsApp Web (Ctrl+V) or drag them in, which marks source WHATSAPP.
- `clinical` app (roadmap items 6–10 of the software comparison, done 2026-09-28):
  - Prescriptions: `Drug` list (admin-editable, seeded in `clinical/0002`; doses are suggestions), `Prescription` + `PrescriptionItem` (free text `drug_name`, linked to `Drug` when picked from the list). Write: `patients.clinical`; view/print (A5 page, clinic header): `patients.medical`. `?from=<id>` repeats one. Shown in the exam sheet (step 4) and the overview tab.
  - Exam templates: `ExamTemplate` (seeded: breast, thyroid, colorectal, gastric, soft tissue, post-op, surveillance); picker on the exam sheet appends text to history/findings.
  - Tumor board: `TumorBoardDecision` (date, plan choice, decision, attendees), exam sheet step 5, `patients.clinical`.
- Structured oncology fields on `Patient`: `tnm_basis` (c/p/yp), `tnm_t/n/m`, `histology`, `grade`, `er/pr/her2_status`, `ki67`, `pathology_ref`; properties `tnm` ("pT2N1M0") and `receptors`. Edited in `ExamSheetForm` (`ONCOLOGY_FIELDS`). `tumor_stage` stays the stage group (free text).
- Surgical consent: `Surgery.consent_risks/_signed_at/_witness/_recorded_by`; printable A4 form at `surgeries:consent` (`surgeries.view` prints and records the signature). Surgery page warns while an upcoming surgery has no signed consent. Wording is a generic template: recommend legal review.
- Post-op follow-up plan: `followups/plans.py` (`PROTOCOLS`, month offsets from the surgery date; Fridays move to Saturday; optional wound check at +10 days), `followups:plan` (`surgeries.edit`) previews then books `FollowUp`s linked to the surgery, skipping days already booked for the patient.
- Context processor `oncoclinic_core.context_processors.clinic` gives `clinic_name` / `clinic_phone` to all templates.
- Accounts section "الحسابات" (nav link to `billing:report`, tabs in `billing/_finance_nav.html`; `billing.finance` = admin + accountant; `FINANCE_PAGES` in `oncoclinic_core/context_processors.py` highlights the nav):
  - Expenses: `billing.Expense` (date, category, description, amount, method, paid_to); list by month/category, create/edit/delete.
  - Dues to others: `billing.Payout` (payee, item_type from `InvoiceItem.PASS_THROUGH_TYPES`, amount). `billing/ledger.py` `payee_balances()` = dues from pass-through invoice items grouped by payee name minus payouts (matched by the stripped name; payout form suggests `known_payees()`). "دفع" prefills payee, remaining amount and type.
  - Financial report now shows net profit (cash basis) = collected − payouts − expenses in the period, expenses by category, payouts by payee; Excel adds sheets "المصروفات" and "المدفوع للغير".
- Passwords: users change their own at `/password/` (`accounts.views.ChangePasswordView`, header link). `User.must_change_password` + `accounts.middleware.ForcePasswordChangeMiddleware` (after MessageMiddleware) block every page except password change/logout until a new password is chosen. Set automatically for users created in the admin and when the admin sets someone else's password; migration `accounts/0002` flagged all existing users (2026-09-28). Never set or type users' real passwords for them.
- Tests: `python manage.py test` (accounts, followups, billing, dashboard, patients, clinical: 65 tests). `BackupTests` must stay a `TransactionTestCase` (SQLite backup waits forever on TestCase's open transaction).
- **Next step:** open items from the software comparison (2026-09-28): 11 waiting-room queue screen, 13 insurance companies/contracts, 14 online booking link, 15 automatic WhatsApp (paid API), 16 internet server (host in Egypt), 17 tax e-receipt (only if the accountant confirms it applies).
- **Deferred by the user until go-live (do them before real patients are entered):** data-protection items 1–5 — patient consent + Arabic privacy notice, audit log (who viewed/edited/downloaded a patient file), off-laptop backup + BitLocker (user does BitLocker), remove demo accounts/data + strong passwords, patient data export/deletion and retention settings. Law 151/2020 compliance deadline reported as 1 Nov 2026 (verify with a lawyer). Remind the user of these when go-live is discussed.

## Roadmap
1. ~~Patient registration, list and detail templates.~~ Done.
2. ~~Surgeries screens: create/list/detail, linked to the patient.~~ Done.
3. ~~Follow-ups screens: appointments and visits calendar/list.~~ Done.
4. ~~Billing screens: invoice, partial payments, outstanding balance per patient.~~ Done, plus anesthesiologist/assistant fees, anesthesia, equipment rental and supplies items.
5. ~~Dashboard: today's appointments, surgeries, and payments collected.~~ Done.
6. ~~Role-based access in views and navbar (per role).~~ Done.

## Working rules
- After model changes, run `makemigrations` and `migrate`, then `runserver` and check the page before reporting done.
- Patient data is sensitive. Don't commit a real database, `.env`, secrets or uploaded media. Keep them in `.gitignore`.
- Commit after each working feature, with a short, clear commit message.
