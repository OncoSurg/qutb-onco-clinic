# Shorter Revisit Exam Sheet Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On a revisit the exam sheet opens short: a read-only patient summary, today's findings first with one-tap trend and result lines, new symptoms appended with a date, the rest folded behind «✎ تعديل».

**Architecture:** Same page, same `ExamSheetForm`, same save. The view sets a `revisit` flag; `patients/templates/patients/detail.html` renders the existing fields in a different order and folds blocks into `<details>`. One new form field (`new_symptoms`), one new phrase list (`requested_tests`), one small static script for the insert buttons. No new tables.

**Tech Stack:** Django 6.1, plain JS (no framework), SQLite. Run from `F:\oncoclinic_project\oncoclinic` with `../venv/Scripts/python.exe manage.py …`.

**Spec:** `docs/superpowers/specs/2026-11-14-revisit-sheet-design.md`

## Global Constraints

- UI text Arabic, RTL; code, identifiers and comments English (CLAUDE.md).
- Revisit = the patient has at least one exam other than the one being edited, and the URL has no `full=1`. The first exam and `?full=1` show today's full sheet unchanged.
- Nothing is lost: every field that exists today is still in the form and still posted (folded, never removed). `present_history` is only ever appended to by `new_symptoms`.
- New-symptom line format, exactly: `\n<YYYY-MM-DD>: <text>` appended to `present_history` (date = the sheet's `examined_on`).
- Trend buttons insert exactly: «تحسّن» · «زي ما هو» · «أسوأ».
- Result lines: one line per previously requested test, `<test>: ` (colon + space), split on new line / «،» / «,» / «؛» / «;» (not on «.»).
- Requested-tests starting list, exactly: CBC، CEA، CA 15-3، CA 19-9، وظايف كبد، وظايف كلى، US، CT، MRI، Mammogram، PET-CT.
- Any form error opens every folded block (`exam_form.errors`).
- Don't touch: `_close_visit`, `_book_next_visit`, `_update_exam`, `_exam_to_edit`, tumor board, labs, prescription.

## Review Focus

1. Saving a revisit with only the trend word → one exam, visit closed, history unchanged. (Task 2 test)
2. Editing an older exam (`?edit=`) while other exams exist → revisit layout, `edit` hidden field kept, saves in place. (Task 1 test)
3. A revisit sheet with an error (e.g. next visit on a Friday) → re-rendered with history/diagnosis blocks open and typed text kept. (Task 1 test)
4. General-surgery patient on a revisit → summary has no TNM / receptors / oncology lines. (Task 1 test)
5. Previous requested tests empty → no «نتايج الفحوصات» button at all. (Task 3 test)

---

### Task 1: Revisit flag, summary card, folded edit blocks

**Files:**
- Modify: `oncoclinic/patients/views.py` (`_render_detail`, exam-tab context ~line 301-316)
- Create: `oncoclinic/patients/templates/patients/_revisit_summary.html`
- Modify: `oncoclinic/patients/templates/patients/detail.html:40-160`
- Modify: `oncoclinic/templates/base.html` (CSS next to `details.history`, ~line 214)
- Test: `oncoclinic/patients/tests.py` (new class `RevisitSheetTests` at the end)

**Interfaces:**
- Produces: context `revisit: bool`; template block ids `#revisit-summary`, `details.edit-block` (history, diagnosis/oncology), `details.when-line` (date + type). Later tasks put their parts inside this layout.

- [ ] **Step 1: Write the failing tests** in `RevisitSheetTests` (`setUp` logs in the doctor; setUpTestData: a doctor `self.doc`, patient `self.p`, a patient with `tumor_type="سرطان الثدي"`, `present_history="كتلة بالثدي"`, `tnm_t="2"`, one `ClinicalExam` dated yesterday with `requested_tests="CBC، CEA"`; `self.url = reverse("patients:detail", args=[p.pk]) + "?tab=exam"`)

```python
def test_first_exam_keeps_the_full_sheet(self):
    ClinicalExam.objects.all().delete()
    r = self.client.get(self.url)
    self.assertFalse(r.context["revisit"])
    self.assertNotContains(r, 'id="revisit-summary"')

def test_revisit_opens_short_with_a_summary(self):
    r = self.client.get(self.url)
    self.assertTrue(r.context["revisit"])
    self.assertContains(r, 'id="revisit-summary"')
    self.assertContains(r, "سرطان الثدي")
    self.assertContains(r, "كتلة بالثدي")
    self.assertContains(r, '<details class="edit-block"', count=2)   # closed: no "open"
    self.assertContains(r, 'name="present_history"')                  # still posted

def test_full_link_shows_todays_sheet(self):
    r = self.client.get(self.url + "&full=1")
    self.assertFalse(r.context["revisit"])

def test_editing_an_old_exam_is_a_revisit_and_stays_an_edit(self):
    newer = ClinicalExam.objects.create(patient=self.p, doctor=self.doc, findings="x")
    r = self.client.get(self.url + f"&edit={newer.pk}")
    self.assertTrue(r.context["revisit"])
    self.assertContains(r, f'name="edit" value="{newer.pk}"')

def test_error_opens_the_folded_blocks(self):
    friday = next(timezone.localdate() + timedelta(days=i) for i in range(1, 8)
                  if (timezone.localdate() + timedelta(days=i)).weekday() == 4)
    r = self.client.post(reverse("patients:exam-save", args=[self.p.pk]),
                         {"findings": "تحسّن", "next_visit_on": friday.isoformat(), "present_history": "كتلة بالثدي"})
    self.assertEqual(r.status_code, 400)
    self.assertContains(r, '<details class="edit-block" open', count=2)

def test_general_surgery_summary_has_no_oncology_lines(self):
    Patient.objects.filter(pk=self.p.pk).update(is_general_surgery=True)
    r = self.client.get(self.url)
    self.assertNotContains(r, "TNM")
```

- [ ] **Step 2: Run** `../venv/Scripts/python.exe manage.py test patients.tests.RevisitSheetTests` — Expected: FAIL (`KeyError: 'revisit'` / missing summary).

- [ ] **Step 3: Implement.**
  - In `_render_detail`, exam tab: `revisit = not request.GET.get("full") and patient.exams.exclude(pk=getattr(exam_form.editing, "pk", None)).exists()`; add to context. On POST re-render (`exam_save` error path) `request.GET` has no `full`, so the same rule applies.
  - `_revisit_summary.html` (`<section id="revisit-summary" class="card summary">`): diagnosis (`patient.tumor_type`), stage + `patient.tnm` + `patient.receptors` (inside `{% if not patient.is_general_surgery %}`, labelled «TNM»), current decision via `patients/_decision_chip.html`, `present_history` (`linebreaksbr`), chronic diseases / allergies (as `.chip bad`) / current medications when not empty, and the last exam's date + findings. Empty values are skipped, never print «None».
  - `detail.html`, when `revisit`: include the summary right after the edit/new banner; wrap step 1 (`#step-history`) and the diagnosis + oncology part of step 2 (from `tumor_type` to the end of the oncology-treatment `<details>`) each in `<details class="edit-block"{% if exam_form.errors %} open{% endif %}><summary>✎ تعديل …</summary>…</details>`; wrap the `examined_on` / `visit_type` grid in `<details class="when-line">` whose summary is «{{ visit type label }} · {{ date }} ✎» (open on errors). Add a «الورقة الكاملة» link (`?tab=exam&full=1`, keeping `edit` when set) in the banner. Non-revisit output stays byte-for-byte the same markup order as today.
  - CSS: `.summary` compact two-column facts, `details.edit-block` / `details.when-line` styled like `details.history`.

- [ ] **Step 4: Run** the class again — Expected: PASS. Then `../venv/Scripts/python.exe manage.py test patients` — Expected: all pass.

- [ ] **Step 5: Commit** `git add -A oncoclinic/patients oncoclinic/templates && git commit -m "Exam sheet: short revisit layout with patient summary"`

### Task 2: «＋ أعراض جديدة» appended to the history with a date

**Files:**
- Modify: `oncoclinic/patients/forms.py` (`ExamSheetForm` fields + `clean`; new helper `append_dated`)
- Modify: `oncoclinic/patients/templates/patients/detail.html` (revisit block)
- Test: `oncoclinic/patients/tests.py` (`RevisitSheetTests`)

**Interfaces:**
- Produces: `append_dated(history: str, text: str, day: date) -> str` in `patients/forms.py`; form field `new_symptoms` (CharField, `required=False`, `_text(2)`, label «أعراض جديدة»).

- [ ] **Step 1: Write the failing tests**

```python
def test_append_dated(self):
    from .forms import append_dated
    self.assertEqual(append_dated("كتلة بالثدي", " ألم بالعظام ", date(2026, 11, 14)),
                     "كتلة بالثدي\n2026-11-14: ألم بالعظام")
    self.assertEqual(append_dated("", "ألم", date(2026, 11, 14)), "2026-11-14: ألم")
    self.assertEqual(append_dated("كتلة", "  ", date(2026, 11, 14)), "كتلة")

def test_new_symptoms_join_the_history_and_trend_only_saves_one_exam(self):
    save = reverse("patients:exam-save", args=[self.p.pk])
    self.client.post(save, {"findings": "تحسّن", "present_history": "كتلة بالثدي", "new_symptoms": "ألم بالعظام"})
    self.p.refresh_from_db()
    self.assertEqual(self.p.present_history, f"كتلة بالثدي\n{timezone.localdate():%Y-%m-%d}: ألم بالعظام")
    self.assertEqual(self.p.exams.filter(findings="تحسّن").count(), 1)

def test_no_new_symptoms_leaves_the_history(self):
    self.client.post(reverse("patients:exam-save", args=[self.p.pk]),
                     {"findings": "زي ما هو", "present_history": "كتلة بالثدي"})
    self.p.refresh_from_db()
    self.assertEqual(self.p.present_history, "كتلة بالثدي")
```

- [ ] **Step 2: Run** the three tests — Expected: FAIL (`ImportError: append_dated`).
- [ ] **Step 3: Implement** `append_dated` (strip text; empty → history unchanged; else history stripped of trailing whitespace + `"\n"` (only when history not empty) + `f"{day:%Y-%m-%d}: {text}"`). In `ExamSheetForm.clean`, after the existing checks: `cleaned["present_history"] = append_dated(cleaned.get("present_history") or "", cleaned.get("new_symptoms") or "", cleaned.get("examined_on") or timezone.localdate())`. `save()` needs no change (it learns and stores `d["present_history"]`). Template: in revisit mode render `new_symptoms` in a `.fold-group > .fold` right under findings; in the full sheet don't render it (empty → no-op).
- [ ] **Step 4: Run** `manage.py test patients` — Expected: all pass.
- [ ] **Step 5: Commit** `git commit -am "Exam sheet: new symptoms are added to the history with today's date"`

### Task 3: Findings first, trend buttons, result lines

**Files:**
- Create: `oncoclinic/patients/static/patients/revisit.js`
- Modify: `oncoclinic/patients/forms.py` (helper `result_lines`)
- Modify: `oncoclinic/patients/views.py` (context `result_lines`)
- Modify: `oncoclinic/patients/templates/patients/detail.html`, `oncoclinic/templates/base.html` (script tag next to `fold.js`)
- Test: `oncoclinic/patients/tests.py` (`RevisitSheetTests`)

**Interfaces:**
- Consumes: `revisit`, `last_requested` (already in context).
- Produces: `result_lines(requested_tests: str) -> str` in `patients/forms.py`; buttons `button.insert[data-target="id_findings"][data-text]`, handled by `revisit.js` (inserts at the cursor, own line, then focuses the box).

- [ ] **Step 1: Write the failing tests**

```python
def test_result_lines(self):
    from .forms import result_lines
    self.assertEqual(result_lines("CBC، CEA\nCT chest; Vit. D"), "CBC: \nCEA: \nCT chest: \nVit. D: ")
    self.assertEqual(result_lines(" ،\n"), "")

def test_revisit_has_trend_and_result_buttons_above_the_diagnosis(self):
    html = self.client.get(self.url).content.decode()
    for word in ("تحسّن", "زي ما هو", "أسوأ"):
        self.assertIn(f'data-text="{word}"', html)
    self.assertIn('data-text="CBC: \nCEA: "', html)
    self.assertLess(html.index('name="findings"'), html.index('name="tumor_type"'))

def test_no_result_button_without_requested_tests(self):
    ClinicalExam.objects.update(requested_tests="")
    self.assertNotContains(self.client.get(self.url), "نتايج الفحوصات")
```

- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** `result_lines` (split with `re.split(r"[\n\r،,؛;]+", …)`, strip, drop empty, join `"{t}: "` with `"\n"`). View: `"result_lines": result_lines(last_requested.requested_tests) if last_requested else ""`. Template, revisit mode: findings field directly after the summary (before the edit blocks), with a toolbar: three trend `button.insert` and, when `result_lines`, «نتايج الفحوصات اللي اتطلبت في <date>» `button.insert` carrying `result_lines` (`|escape` in the attribute). `revisit.js`: delegated click on `button.insert` → insert `data-text` into `#<data-target>` at the caret, on a new line when the box isn't empty, dispatch `input`, focus. Load with `defer` in `base.html`.
- [ ] **Step 4: Run** `manage.py test patients` — PASS. Check in the browser (Task 6).
- [ ] **Step 5: Commit** `git commit -am "Exam sheet: findings first on a revisit, trend and result-line buttons"`

### Task 4: Previous exams: latest open, older folded, side column

**Files:**
- Modify: `oncoclinic/patients/templates/patients/detail.html:102-114`, `oncoclinic/templates/base.html` (CSS)
- Test: `oncoclinic/patients/tests.py` (`RevisitSheetTests`)

- [ ] **Step 1: Write the failing test**

```python
def test_only_the_latest_previous_exam_is_open(self):
    for i in range(3):
        ClinicalExam.objects.create(patient=self.p, doctor=self.doc, findings=f"old {i}",
                                    examined_at=timezone.now() - timedelta(days=10 + i))
    html = self.client.get(self.url).content.decode()
    self.assertIn('<details class="older-exams">', html)          # closed
    before, older = html.split('<details class="older-exams">', 1)
    newest = self.p.exams.order_by("-examined_at").first()
    self.assertIn(f"edit={newest.pk}", before)                    # newest stays open
    for e in self.p.exams.exclude(pk=newest.pk):
        self.assertIn(f"edit={e.pk}", older)
```

- [ ] **Step 2: Run** — FAIL.
- [ ] **Step 3: Implement.** In revisit mode, the previous-exams `details.history` shows `exams.0` expanded and `exams|slice:"1:"` inside `<details class="older-exams"><summary>كشوفات أقدم (n)</summary>`. The first-exam chip and «✎ تعديل» links stay. On screens ≥1100px wrap the form + previous exams in `.revisit-grid` (`grid-template-columns: minmax(0,1fr) 340px`, previous exams in the side column, `position: sticky; top` under the step bar); below that width they stay where they are. Full sheet unchanged.
- [ ] **Step 4: Run** `manage.py test patients` — PASS.
- [ ] **Step 5: Commit** `git commit -am "Exam sheet: older exams folded, side column on wide screens"`

### Task 5: Requested tests as a phrase list with quick buttons

**Files:**
- Modify: `oncoclinic/patients/models.py` (`HistoryPhrase.Field`)
- Create: `oncoclinic/patients/migrations/0018_requested_tests_phrases.py` (`makemigrations` for the choice + `RunPython` seed)
- Modify: `oncoclinic/patients/forms.py` (`requested_tests` widget, learn on save)
- Modify: `oncoclinic/patients/templates/patients/detail.html:189-193`
- Test: `oncoclinic/patients/tests.py` (`RevisitSheetTests`)

**Interfaces:**
- Produces: `HistoryPhrase.Field.REQUESTED_TESTS = "requested_tests", "الفحوصات المطلوبة"`.

- [ ] **Step 1: Write the failing tests**

```python
def test_requested_tests_list_is_seeded_and_shown(self):
    from .models import HistoryPhrase
    seeded = set(HistoryPhrase.objects.filter(field="requested_tests").values_list("text", flat=True))
    self.assertTrue({"CBC", "CEA", "CA 15-3", "CA 19-9", "وظايف كبد", "وظايف كلى", "US", "CT", "MRI",
                     "Mammogram", "PET-CT"} <= seeded)
    self.assertContains(self.client.get(self.url), 'data-field="requested_tests"')

def test_requested_tests_are_learned(self):
    from .models import HistoryPhrase
    save = reverse("patients:exam-save", args=[self.p.pk])
    self.client.post(save, {"findings": "تحسّن", "present_history": "كتلة بالثدي", "requested_tests": "CBC، Bone scan"})
    self.assertEqual(HistoryPhrase.objects.get(field="requested_tests", text="CBC").uses, 1)
```

- [ ] **Step 2: Run** — FAIL.
- [ ] **Step 3: Implement.** Add the choice; `makemigrations patients -n requested_tests_phrases`, then add a `RunPython` that `get_or_create`s the 11 seed phrases (`is_seed=True`, reverse = no-op). In `ExamSheetForm.__init__`: `self.fields["requested_tests"].widget = PhraseTextarea("requested_tests", rows=2)`. In `save()`: `learn("requested_tests", self.editing.requested_tests if self.editing else "", decision["requested_tests"])` (no category). Template: on a revisit render `requested_tests` outside the `.fold-group` (always open); the full sheet keeps the fold. `phrase_add` and «قوائمي» take the new field from `HistoryPhrase.Field` already — confirm «قوائمي» lists it.
- [ ] **Step 4: Run** `../venv/Scripts/python.exe manage.py makemigrations --check` (no changes) and `manage.py test` (whole project) — PASS.
- [ ] **Step 5: Commit** `git add -A oncoclinic/patients && git commit -m "Exam sheet: requested tests from a searchable list with quick buttons"`

### Task 6: Check in the browser, notes, push

**Files:**
- Modify: `CLAUDE.md` (one bullet under «Current state»: revisit layout, `revisit` rule, `?full=1`, `new_symptoms`, `result_lines`, `requested_tests` list, migration 0018)

- [ ] **Step 1:** Check on a **copy** of the database, never the real one: copy `db.sqlite3` to the scratchpad, then `DJANGO_DEBUG=1 DJANGO_DB_PATH=<copy> manage.py migrate` and `runserver` with the same env, open a patient with ≥2 exams on the exam tab: summary shows, blocks folded, trend + result buttons insert text, «＋ أعراض جديدة» saves with the date, older exams folded / side column at desktop width and normal at 375px, «الورقة الكاملة» shows the old sheet, a first-exam patient shows the old sheet. No console errors.
- [ ] **Step 2:** Update `CLAUDE.md`, run `manage.py test` once more — all pass.
- [ ] **Step 3: Commit and push** `git commit -am "Notes: shorter revisit exam sheet" && git push origin main`
