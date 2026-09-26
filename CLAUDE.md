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
- Billing: still admin-only (patient and surgery pages link to the admin invoice pages for staff users).
- Test server note: `runserver --noreload` caches templates; restart it after template edits. `run_clinic.bat` uses autoreload.
- `.gitignore` in project root (sqlite, media, .env, venv).
- **Next step:** billing screens (roadmap item 4).

## Roadmap
1. ~~Patient registration, list and detail templates.~~ Done.
2. ~~Surgeries screens: create/list/detail, linked to the patient.~~ Done.
3. ~~Follow-ups screens: appointments and visits calendar/list.~~ Done.
4. Billing screens: invoice, partial payments, outstanding balance per patient.
5. Dashboard: today's appointments, surgeries, and payments collected. Mostly done; "payments collected" still sums `Invoice.amount_paid` for invoices created today, not `Payment` rows paid today.
6. Role-based access in views and navbar (per role).

## Working rules
- After model changes, run `makemigrations` and `migrate`, then `runserver` and check the page before reporting done.
- Patient data is sensitive. Don't commit a real database, `.env`, secrets or uploaded media. Keep them in `.gitignore`.
- Commit after each working feature, with a short, clear commit message.
