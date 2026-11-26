from datetime import datetime, time
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth import get_user_model
from accounts.permissions import role_required
from oncoclinic_core.i18n import tr
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from followups.views import safe_date
from patients.models import Patient, file_number_search
from .forms import ConsentForm, PathologyResultForm, SurgeryAttachmentForm, SurgeryForm
from .models import Surgery, SurgeryType

PERIODS = [("upcoming", "القادمة"), ("past", "السابقة"), ("all", "الكل")]


def waiting_for_surgery():
    """«مستنيين عملية»: patients whose current decision (latest exam with one) is «عملية» and who
    have no surgery on or after that exam's day. Oldest decision first."""
    from patients.models import ClinicalExam
    operate = ClinicalExam.SurgicalDecision.OPERATE
    ids = ClinicalExam.objects.filter(surgical_decision=operate).values_list("patient_id", flat=True)
    types = {t.name: t.pk for t in SurgeryType.objects.filter(is_active=True)}
    rows = []
    for patient in Patient.objects.filter(pk__in=ids):
        decision = patient.current_decision
        if not decision or decision.surgical_decision != operate:
            continue
        decided = timezone.localtime(decision.examined_at).date()
        if patient.surgeries.filter(date__date__gte=decided).exists():
            continue
        params = {"patient": patient.pk}
        if decision.planned_procedure in types:
            params["type"] = types[decision.planned_procedure]
        rows.append({"patient": patient, "decision": decision, "decided": decided,
                     "days": (timezone.localdate() - decided).days,
                     "register_url": reverse("surgeries:create") + "?" + urlencode(params)})
    return sorted(rows, key=lambda r: r["decided"])


@role_required("surgeries.view")
def surgery_list(request):
    """Surgery log: upcoming / past, search by patient or surgery type, filter by lead surgeon.
    Opens on the upcoming ones, or on the past ones when nothing is booked (never on an empty list)."""
    now = timezone.now()
    period = request.GET.get("period", "")
    if period not in dict(PERIODS):
        period = "upcoming" if Surgery.objects.filter(date__gte=now).exists() else "past"
    q = request.GET.get("q", "").strip()
    surgeon = request.GET.get("surgeon", "")
    pathology = request.GET.get("pathology", "") == "pending"
    waiting = request.GET.get("waiting", "") == "1"

    surgeries = (Surgery.objects.select_related("patient", "surgery_type", "lead_surgeon")
                 .prefetch_related("pathology_files"))
    if pathology:  # active specimens, whatever the date
        surgeries = surgeries.filter(pathology_sent=True, pathology_files=None).order_by("date")
    elif period == "upcoming":
        surgeries = surgeries.filter(date__gte=now).order_by("date")
    elif period == "past":
        surgeries = surgeries.filter(date__lt=now).order_by("-date")
    else:
        surgeries = surgeries.order_by("-date")
    if q:
        surgeries = surgeries.filter(
            Q(patient__full_name__icontains=q) | file_number_search(q, prefix="patient__")
            | Q(patient__phone__icontains=q) | Q(surgery_type__name__icontains=q)
        )
    if surgeon.isdigit():
        surgeries = surgeries.filter(Q(lead_surgeon_id=surgeon) | Q(assistant_surgeons__id=surgeon)).distinct()

    User = get_user_model()
    surgeons = list(User.objects.filter(role=User.Role.DOCTOR, is_active=True).order_by("first_name"))
    page = Paginator(surgeries, 25).get_page(request.GET.get("page"))
    filters = urlencode({k: v for k, v in {"period": period, "q": q, "surgeon": surgeon,
                                           "pathology": "pending" if pathology else ""}.items() if v})
    return render(request, "surgeries/list.html", {
        "page": page,
        "period": period,
        "periods": PERIODS,
        "q": q,
        "surgeon": surgeon,
        "surgeons": surgeons if len(surgeons) > 1 else [],  # one surgeon: nothing to filter
        "filters": filters,
        "pending_outcome": Surgery.objects.filter(date__lt=now, outcome="").count(),
        "pathology": pathology,
        "waiting": waiting,
        "waiting_rows": waiting_for_surgery(),
        "pending_pathology": Surgery.objects.filter(pathology_sent=True, pathology_files=None).count(),
    })


@role_required("surgeries.edit")
def surgery_create(request):
    initial = {}
    patient_id = request.GET.get("patient", "")
    if patient_id.isdigit() and Patient.objects.filter(pk=patient_id).exists():
        initial["patient"] = patient_id
    type_id = request.GET.get("type", "")  # from the exam sheet's surgical decision
    if type_id.isdigit() and SurgeryType.objects.filter(pk=type_id, is_active=True).exists():
        initial["surgery_type"] = type_id
    day = safe_date(request.GET.get("date"))
    if day:
        initial["date"] = timezone.make_aware(datetime.combine(day, time(9, 0)))
    if request.user.is_doctor():
        initial["lead_surgeon"] = request.user.pk

    form = SurgeryForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        surgery = form.save()
        messages.success(request, tr("تم تسجيل عملية {0} للمريض {1}").format(surgery.surgery_type.name, surgery.patient.full_name))
        return redirect("surgeries:detail", pk=surgery.pk)
    return render(request, "surgeries/form.html", {"form": form})


@role_required("surgeries.edit")
def surgery_update(request, pk):
    surgery = get_object_or_404(Surgery.objects.select_related("patient"), pk=pk)
    form = SurgeryForm(request.POST or None, instance=surgery)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "تم حفظ بيانات العملية")
        return redirect("surgeries:detail", pk=surgery.pk)
    return render(request, "surgeries/form.html", {"form": form, "surgery": surgery})


@role_required("surgeries.view")
def surgery_detail(request, pk):
    surgery = get_object_or_404(
        Surgery.objects.select_related("patient", "surgery_type", "lead_surgeon"), pk=pk
    )
    return render(request, "surgeries/detail.html", {
        "surgery": surgery,
        "assistants": surgery.assistant_surgeons.all(),
        "attachments": surgery.attachments.order_by("-uploaded_at"),
        "followups": surgery.followups.select_related("doctor").order_by("scheduled_at"),
        "invoices": surgery.invoice_set.prefetch_related("items"),
        "attachment_form": SurgeryAttachmentForm(),
        "pathology_files": surgery.pathology_files.order_by("uploaded_at"),
        "pathology_form": PathologyResultForm(surgery=surgery) if request.user.can("patients.edit") else None,
    })


@role_required("surgeries.edit")
@require_POST
def attachment_upload(request, pk):
    surgery = get_object_or_404(Surgery, pk=pk)
    form = SurgeryAttachmentForm(request.POST, request.FILES)
    if form.is_valid():
        attachment = form.save(commit=False)
        attachment.surgery = surgery
        attachment.save()
        messages.success(request, tr("تم رفع المرفق: {0}").format(attachment.title))
    else:
        messages.error(request, "لم يتم رفع المرفق. أدخل العنوان واختر الملف ثم حاول مرة أخرى.")
    return redirect(reverse("surgeries:detail", args=[surgery.pk]) + "#attachments")


@role_required("patients.edit")  # reception uploads the report too, not only the surgeon
@require_POST
def pathology_upload(request, pk):
    surgery = get_object_or_404(Surgery.objects.select_related("patient", "surgery_type"), pk=pk)
    form = PathologyResultForm(request.POST, request.FILES, surgery=surgery)
    if form.is_valid():
        files = form.save(request.user)
        messages.success(request, tr("تم حفظ نتيجة الباثولوجي ({0} ملف) للمريض {1}").format(len(files), surgery.patient.full_name))
    else:
        messages.error(request, tr("لم يتم الحفظ.") + " " + " ".join(tr(e) for errs in form.errors.values() for e in errs))
    return redirect(reverse("surgeries:detail", args=[surgery.pk]) + "#pathology")


@role_required("surgeries.view")
def consent(request, pk):
    """Printable informed-consent form; the risks explained and the signature are recorded here."""
    surgery = get_object_or_404(
        Surgery.objects.select_related("patient", "surgery_type", "lead_surgeon", "consent_recorded_by"), pk=pk
    )
    form = ConsentForm(request.POST or None, instance=surgery)
    if request.method == "POST" and form.is_valid():
        surgery = form.save(commit=False)
        if form.cleaned_data["signed"] and not surgery.consent_signed_at:
            surgery.consent_signed_at = timezone.now()
            surgery.consent_recorded_by = request.user
        elif not form.cleaned_data["signed"]:
            surgery.consent_signed_at = None
            surgery.consent_recorded_by = None
        surgery.save(update_fields=["consent_risks", "consent_witness", "consent_signed_at", "consent_recorded_by"])
        messages.success(request, tr("تم تسجيل توقيع الإقرار") if surgery.consent_signed_at else tr("تم حفظ نص الإقرار"))
        return redirect("surgeries:consent", pk=surgery.pk)
    return render(request, "surgeries/consent.html", {
        "surgery": surgery, "form": form, "assistants": surgery.assistant_surgeons.all(),
    })


# --- import from a logbook file (Excel / CSV exported from a phone app) -------------------------

IMPORT_KEY = "surgery_import"  # session: file name, headers, rows, column mapping


@role_required("surgeries.edit")
def import_upload(request):
    """Step 1: choose the file. Its rows wait in the session for the review step."""
    from .importer import FileProblem, detect_date_order, guess_mapping, read_table
    error = ""
    if request.method == "POST":
        upload = request.FILES.get("file")
        if not upload:
            error = "اختار الملف الأول."
        else:
            try:
                headers, rows = read_table(upload)
            except FileProblem as problem:
                error = str(problem)
            else:
                mapping = guess_mapping(headers)
                dates = [r[mapping["date"]] for r in rows] if mapping["date"] is not None else []
                request.session[IMPORT_KEY] = {"name": upload.name, "headers": headers, "rows": rows,
                                               "mapping": mapping, "date_order": detect_date_order(dates)}
                return redirect("surgeries:import-review")
    return render(request, "surgeries/import.html", {"error": error})


@role_required("surgeries.edit")
def import_review(request):
    """Step 2: which column is which (guessed, adjustable), every row checked, then import."""
    from followups.models import default_doctor
    from .importer import DATE_ORDERS, FIELDS, REQUIRED, apply, build_preview
    data = request.session.get(IMPORT_KEY)
    if not data:
        messages.error(request, "ارفع الملف الأول.")
        return redirect("surgeries:import")
    headers, rows, mapping = data["headers"], data["rows"], data["mapping"]
    order = data.get("date_order", "dmy")

    choices = {}
    if request.method == "POST":
        # per row: the patient chosen («ملف جديد», a candidate, or a typed file number)
        from patients.models import Patient, file_number_search
        for key, value in request.POST.items():
            if key.startswith("match_") and key[6:].isdigit():
                choices[int(key[6:])] = value
            elif key.startswith("file_") and key[5:].isdigit() and value.strip():
                typed = Patient.objects.filter(file_number_search(value.strip())).first()
                if typed:
                    choices[int(key[5:])] = typed.pk
        new_mapping = {}
        for field in FIELDS:
            value = request.POST.get(f"col_{field}", "")
            new_mapping[field] = int(value) if value.isdigit() and int(value) < len(headers) else None
        mapping = data["mapping"] = new_mapping
        if request.POST.get("date_order") in dict(DATE_ORDERS):
            order = data["date_order"] = request.POST["date_order"]
        request.session.modified = True
        if request.POST.get("action") == "import":
            preview = build_preview(rows, mapping, choices, order)
            chosen = {int(x) for x in request.POST.getlist("row") if x.isdigit()}
            doctor = default_doctor(request.user)
            made, patients, types = apply(preview, chosen, request.user, doctor,
                                          mark_done=request.POST.get("mark_done") == "on")
            del request.session[IMPORT_KEY]
            text = tr("اتستوردت {0} عملية من «{1}»").format(made, data["name"])
            if patients:
                text += tr(" · اتفتح {0} ملف مريض جديد").format(patients)
            if types:
                text += tr(" · اتضاف {0} نوع عملية جديد للقائمة بسعر 0 (عدّل أسعارها من الإدارة)").format(types)
            messages.success(request, text)
            return redirect(reverse("surgeries:list") + "?period=all")

    missing = [FIELDS[f][0] for f in REQUIRED if mapping.get(f) is None]
    preview = build_preview(rows, mapping, choices, order) if not missing else []
    return render(request, "surgeries/import_review.html", {
        "name": data["name"], "headers": headers, "sample": rows[:3],
        "fields": [(f, label, mapping.get(f)) for f, (label, _) in FIELDS.items()],
        "missing": missing, "preview": preview, "date_orders": DATE_ORDERS, "date_order": order,
        "ok_count": sum(1 for r in preview if not r["problem"]),
        "skip_count": sum(1 for r in preview if r["problem"]),
        "linked_count": sum(1 for r in preview if not r["problem"] and r["patient_obj"]),
        "review_count": sum(1 for r in preview if not r["problem"] and r["review"]),
    })
