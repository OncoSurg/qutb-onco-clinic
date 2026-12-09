# Exam sheet choices Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Faster exam sheet: tap-choices for the findings and the next step, templates as answer buttons, small growing boxes, no repeated phrases.

**Architecture:** Reuse the existing phrase lists (`patients.HistoryPhrase` with diagnosis-group `category`, `PhraseTextarea`, `static/patients/phrase_picker.js`). Add a FINDINGS list and give findings / requested-test phrases groups. Templates stay text in `clinical.ExamTemplate`; a new script turns their «…» / `[a|b]` slots into buttons. Everything is still saved as plain text.

**Tech Stack:** Django 6.1, SQLite, plain JS (no build step), Arabic RTL templates.

**Spec:** `docs/superpowers/specs/2026-12-09-exam-choices-design.md`

## Global Constraints

- No new tables, no new model fields. Only a new `HistoryPhrase.Field` choice and data migrations.
- All visible UI text is wrapped with `{% tr %}` / `tr()` / `window.t()`, with keys added to `oncoclinic_core/i18n_en.py` `EN` (and `JS_KEYS` for script text). Phrase texts are data: not translated.
- Code, identifiers and comments in English.
- Run tests with `cd oncoclinic && ..\venv\Scripts\python.exe manage.py test` (all must pass at the end of each task).
- Browser checks run on a DB copy: `DJANGO_DB_PATH=<scratch copy of db.sqlite3>` + `DJANGO_DEBUG=1`, never on the real DB.
- Commit after each task and push (`git push origin <branch>`).
- After editing static files, `collectstatic` and restart the server before a browser check (WhiteNoise).

## Review Focus

1. A POSTOP exam: findings are stored as `POSTOP_PREFIX + operation` + notes — the «ما بعد …» line must not be learned as a findings phrase. (Task 2 test)
2. A phrase already in the box (any case / spacing, e.g. «Piles» vs «piles») is not written again, from a quick button, a strip, or the save-time flush. (Task 3 browser check)
3. A template applied on the revisit sheet where history is inside a folded `details.edit-block`: the answer rows must be visible (the details opens). (Task 4 browser check)
4. A template line with two slots («نقص وزن: … كجم خلال …»): answering fills slot by slot; the line is written only when all are answered. (Task 4 browser check)
5. Re-running the template data migration on a DB where the doctor edited a template: the edited one is left as it is. (Task 4 test)

---

### Task 1: Findings list and grouped requested tests

**Files:**
- Modify: `oncoclinic/patients/models.py` (`HistoryPhrase.Field`)
- Modify: `oncoclinic/patients/phrases.py` (`GROUPED_FIELDS`, `learn`)
- Modify: `oncoclinic/patients/views.py` (`phrase_add`: accept `category` for grouped fields)
- Create: `oncoclinic/patients/migrations/0024_findings_phrases.py`
- Test: `oncoclinic/patients/tests.py` (new class `ExamChoicesListTests`)

**Interfaces:**
- Produces: `HistoryPhrase.Field.FINDINGS = "findings", "الفحص السريري"`; `phrases.GROUPED_FIELDS = {"present_history", "findings", "requested_tests"}`; `learn(field, old_text, new_text, category="")` stores `category` for any field in `GROUPED_FIELDS` (was present_history only).

- [ ] **Step 1: Write the failing tests** in `ExamChoicesListTests`:
  - `test_findings_seeded_by_group`: `HistoryPhrase.objects.filter(field="findings", category="BREAST", text="no palpable masses", is_seed=True).exists()`; same for `("ANORECTAL", "4th degree piles")`, `("ENDOCRINE", "thyroid nodule")`.
  - `test_requested_tests_have_groups`: `filter(field="requested_tests", category="BREAST", text="core biopsy")` exists; `filter(field="requested_tests", text="FNAC", category="")` exists (any group).
  - `test_learn_keeps_group_for_findings`: `learn("findings", "", "wound ok", category="BREAST")` twice on new text → the phrase's `category == "BREAST"`.
  - `test_learn_no_group_for_chronic`: `learn("chronic_diseases", "", "ربو مزمن", category="BREAST")` → `category == ""`.
  - `test_phrase_add_findings_with_group`: doctor POSTs `patients:phrase-add` `field=findings, text=hard mass, category=BREAST` → 200, JSON `category == "BREAST"`.
- [ ] **Step 2: Run** `manage.py test patients.tests.ExamChoicesListTests` → FAIL (no FINDINGS choice / no seeds).
- [ ] **Step 3: Implement.** Add the choice; `GROUPED_FIELDS`; `learn` and `phrase_add` use `field in GROUPED_FIELDS` instead of `== PRESENT_HISTORY`. Migration `0024` = `AlterField` choices + `RunPython(seed, noop)`; seed with `get_or_create(field, text, defaults={"is_seed": True, "category": c})` and, for an existing phrase with `category == ""` that is in a group below, set the group. Lists (exact text):
  - findings: BREAST «no palpable masses», «breast mass Rt», «breast mass Lt», «axillary LN», «nipple discharge», «skin changes», «nipple retraction»; ENDOCRINE «thyroid nodule», «MNG», «cervical LN», «moves with swallowing»; ANORECTAL «2nd degree piles», «3rd degree piles», «4th degree piles», «anal fissure», «perianal fistula», «perianal abscess»; HERNIA «reducible», «irreducible», «cough impulse +ve», «para-umbilical hernia», «inguinal hernia Rt», «inguinal hernia Lt», «incisional hernia»; ABDOMEN «soft lax abdomen», «no tenderness», «RUQ tenderness», «Murphy +ve», «palpable mass»; GI «abdominal mass», «PR: mass», «PR: free» (texts are unique per field, so a phrase has one group); SKIN_SOFT «lipoma», «sebaceous cyst», «subcutaneous swelling», «pilonidal sinus»; VASCULAR «varicose veins», «diabetic foot ulcer», «absent distal pulsations»; GYN «pelvic mass», «ovarian cyst»; any group («»): «free», «no lymph nodes», «wound healthy», «wound seroma», «wound infection».
  - requested_tests: BREAST «US breast», «core biopsy», «Mammogram» (exists: give it BREAST); ENDOCRINE «US neck», «TSH, FT3, FT4»; GI «colonoscopy», «upper endoscopy», «CEA» (exists); ABDOMEN «US abdomen», «CT abdomen/pelvis with contrast»; ANORECTAL «colonoscopy» is GI already, so «proctoscopy»; GYN «transvaginal US», «CA 125»; any group: «FNAC», «biopsy», «CT chest/abdomen/pelvis», plus the existing ones staying «».
- [ ] **Step 4: Run** `makemigrations --check` (clean) and the new tests → PASS; then the whole suite.
- [ ] **Step 5: Commit** `Exam sheet: findings phrase list and next-step tests by diagnosis group`.

### Task 2: Sheet form uses the lists and learns them

**Files:**
- Modify: `oncoclinic/patients/forms.py` (`ExamSheetForm`: `findings`, `present_history` widgets; `save`, `_update_exam` learning)
- Test: `oncoclinic/patients/tests.py` (`ExamChoicesListTests`)

**Interfaces:**
- Consumes: Task 1 `learn`, `HistoryPhrase.Field.FINDINGS`.
- Produces: the findings box renders as `PhraseTextarea("findings", rows=2)` (a `input.phrase-pick[data-field=findings]` before `#id_findings`); `present_history` rows=2; `requested_tests` stays `PhraseTextarea("requested_tests", rows=2)`.

- [ ] **Step 1: Failing tests:**
  - `test_sheet_has_findings_picker`: GET the exam tab as the doctor → `'data-field="findings"'` in content and `#id_findings` has `rows="2"`; `id_present_history` has `rows="2"`.
  - `test_save_learns_findings_with_group`: POST a new exam with `tumor_type` = a BREAST diagnosis and `findings="hard mass, fixed"` → `HistoryPhrase(field="findings", text="hard mass")` exists with `category="BREAST"` and `uses == 1`.
  - `test_edit_counts_only_new_findings`: edit that exam with the same findings + «، skin dimpling» → only «skin dimpling» gets a use.
  - `test_postop_line_not_learned` (Review Focus 1): POSTOP exam with `postop_surgery="استئصال المرارة"`, `findings="wound healthy"` → no findings phrase starting with `POSTOP_PREFIX`.
  - `test_requested_tests_learn_group`: requested tests «Bone scan» on a BREAST patient → phrase category `BREAST`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.** Widgets as above. In `save` (new and edit paths): `learn("findings", old, new, category=self.diagnosis_category(d["tumor_type"]))` where `old` = `self.editing.findings` or `""`, and both texts have any line starting with `POSTOP_PREFIX` removed first (small helper `_without_postop(text) -> str` in forms.py). `requested_tests` learning passes the same category.
- [ ] **Step 4: Run** the tests, then the whole suite → PASS.
- [ ] **Step 5: Commit** `Exam sheet: findings box with phrase list, smaller boxes`.

### Task 3: Sheet scripts: groups, no repeats, next-step row, growing boxes

**Files:**
- Modify: `oncoclinic/patients/static/patients/phrase_picker.js`
- Create: `oncoclinic/patients/static/patients/autogrow.js`
- Modify: `oncoclinic/templates/base.html` (script tag, CSS for `.next-step`)
- Modify: `oncoclinic/patients/templates/patients/detail.html` (next-step slot after the findings field, full and revisit sheets)
- Modify: `oncoclinic/oncoclinic_core/i18n_en.py` (`EN` + `JS_KEYS`: «الخطوة الجاية:»)
- Test: `oncoclinic/patients/tests.py`

**Interfaces:**
- Consumes: Task 2 markup (`input.phrase-pick[data-field=findings|requested_tests]`).
- Produces: `<div class="phrase-quick next-step" id="next-step" data-field="requested_tests"></div>` right after the findings field (hidden on POSTOP? no: shown always).

- [ ] **Step 1: Failing test** `test_next_step_slot_on_both_sheets`: the exam tab (first exam → full sheet; patient with an older exam → revisit) contains `id="next-step"` exactly once.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement:**
  - `grouped` = field in `["present_history", "findings", "requested_tests"]`; `addNew` sends the group for those.
  - No repeats: `insert(box, phrase)` returns without writing when `norm(phrase)` equals any `norm` fragment of the box (split like `phrases.SPLIT`: `/[\n\r،,؛;.]+/`, trimmed). Applies to strips, quick buttons and the save-time flush.
  - Next step: when setting up the `requested_tests` picker and `#next-step` exists, draw a second quick row there (same `ordered(...).slice(0, QUICK)`, caption `T("الخطوة الجاية:")`, redrawn on `sheet:category`). A click: `addChip` on the requested-tests picker, then reveal its box — click its `.fold-open` if folded, open any closed ancestor `details`.
  - `autogrow.js`: every `#exam-sheet textarea` sets `style.height` to fit `scrollHeight` on `input` and on load, capped at about 10 lines (`max-height` in CSS + `overflow-y:auto`). Load it in `base.html` with `defer` like the others.
- [ ] **Step 4: Run** the test and the suite → PASS. Browser check (DB copy, `collectstatic`, restart): BREAST patient → findings quick row «مقترح لـ…» shows breast phrases; «الخطوة الجاية» shows core biopsy / US breast; clicking one opens «الفحوصات المطلوبة» and the strip writes there on save; tapping «4th degree piles» twice / typing «Piles» then picking «piles» writes it once (Review Focus 2); a long text grows the box, then scrolls past ~10 lines; no console errors.
- [ ] **Step 5: Commit** `Exam sheet: next-step buttons, no repeated phrases, growing boxes`.

### Task 4: Templates as answer buttons

**Files:**
- Create: `oncoclinic/patients/static/patients/template_rows.js`
- Modify: `oncoclinic/patients/templates/patients/detail.html` (`#tpl-apply` handler uses it)
- Modify: `oncoclinic/templates/base.html` (script tag, CSS `.tpl-rows`)
- Create: `oncoclinic/clinical/migrations/0006_template_choices.py`
- Modify: `oncoclinic/oncoclinic_core/i18n_en.py` (`JS_KEYS`/`EN`: «لا», «نعم», «اكتب…», «قفل الأسئلة»)
- Test: `oncoclinic/clinical/tests.py`

**Interfaces:**
- Produces: `window.TemplateRows.apply(box, text)`: writes lines without slots into `box` at once (same "\n\n" join as today's `append`), and shows a `.tpl-rows` panel just above `box` with one row per line that has slots. Slot = `…` (choices «لا · نعم» + a small text input, Enter writes) or `[a|b|c]` (those choices + the input). A row's answer replaces its first open slot; when no slot is left the finished line is appended to `box` on its own line (dispatch `input`) and the row goes. A row never answered is never written. «قفل الأسئلة» drops the panel. Applying another template adds its rows to the same panel.

- [ ] **Step 1: Failing tests** (`clinical/tests.py`, `TemplateChoicesMigrationTests`): import the migration module and call its `update(apps, schema_editor)` with `django.apps.apps` on a DB with:
  - a template named «كشف الثدي» whose texts equal the old seed (from `clinical/migrations/0002`) → after: `history_text` contains `[يمين|شمال|الجهتين]` and no `…` line without choices where the spec gives them;
  - a template «كشف الغدة الدرقية» whose `history_text` was edited («نص الدكتور») → unchanged (Review Focus 5).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.**
  - Migration: `NEW = {name: (history_text, findings_text)}` for the seeded templates of `0002` and `0004`; update a template only when both current texts equal the old seed texts (import the `TEMPLATES` lists from those migration modules with `importlib`). New texts: one slot per line where possible, choices where they fit, e.g. «الجهة: [يمين|شمال|الجهتين]», «المدة: [أيام|أسابيع|شهور|سنين]», «علامة مورفي: [+ve|-ve]», «الدرجة: [1st|2nd|3rd|4th]», yes/no questions keep «…». Reverse: `noop`.
  - `template_rows.js` and the `#tpl-apply` handler: replace the two `append(...)` calls with `TemplateRows.apply(box, text)` for history and findings; keep opening the enclosing `details` (Review Focus 3).
- [ ] **Step 4: Run** tests + suite → PASS; `migrate` on the DB copy. Browser check: apply «كشف الثدي» → rows appear; «الجهة» → «يمين» writes «الشكوى: كتلة بالثدي (الجهة: يمين …» only after the last slot of that line (Review Focus 4); unanswered rows not saved (save, reopen the exam: no «…»); revisit sheet with folded history shows the rows; English user sees «No / Yes»; works at 375px width.
- [ ] **Step 5: Commit** `Exam templates: answer buttons instead of «…» blanks`.

### Task 5: Docs

**Files:**
- Modify: `CLAUDE.md` (one bullet «Exam choices (2026-12-09)» under Current state: FINDINGS list + groups, next-step row, no repeats, autogrow, template slots syntax `…` / `[a|b]`, migrations `patients/0024`, `clinical/0006`).

- [ ] **Step 1:** Write the bullet; run the full suite one last time → PASS.
- [ ] **Step 2: Commit** `Docs: exam choices` and push.
