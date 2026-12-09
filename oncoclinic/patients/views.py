from datetime import date, datetime, time, timedelta
from decimal import Decimal
from urllib.parse import quote
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.db import transaction
from accounts.permissions import role_required
from django.core.paginator import Paginator
from django.db.models import Min, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from billing.models import Invoice
from billing.views import with_totals
from billing.visits import charge_visit
from followups.models import FollowUp, default_doctor
from followups.reminders import whatsapp_number
from clinical.models import ExamTemplate
from oncoclinic_core.i18n import tr
from .forms import ARRIVED_WITHIN, AttachmentUploadForm, ExamSheetForm, PatientForm, VisitForm, result_lines, save_uploads
from surgeries.models import SurgeryType, link_pathology_result
from .models import (AREA_TO_CATEGORY, ClinicalExam, Diagnosis, Patient, PatientAttachment, file_number_search,
                     next_file_number)
from .phrases import RELATED_CATEGORIES

UPCOMING_STATUSES = [
    FollowUp.VisitStatus.SCHEDULED,
    FollowUp.VisitStatus.CHECKED_IN,
    FollowUp.VisitStatus.IN_CONSULTATION,
]


SHOW = [("today", "مرضى اليوم"), ("date", "يوم معين…"), ("month", "شهر معين…"), ("all", "كل المرضى")]


def parse_month(value, default):
    """'2026-11' -> date(2026, 11, 1); anything else -> default."""
    try:
        year, month = (int(x) for x in (value or "").split("-"))
        return date(year, month, 1)
    except (TypeError, ValueError):
        return default


@role_required("patients.view")
def patient_list(request):
    """Today's patients by default (a visit that day, or the file opened that day); the dropdown
    shows a chosen day, a chosen month or everyone. A search always looks through all patients."""
    from followups.views import safe_date
    medical = request.user.can("patients.medical")
    q = request.GET.get("q", "").strip()
    show = request.GET.get("show", "today")
    show = show if show in dict(SHOW) else "today"
    today = timezone.localdate()
    day = (safe_date(request.GET.get("date")) if show == "date" else None) or today
    month = parse_month(request.GET.get("month"), today.replace(day=1)) if show == "month" else today.replace(day=1)

    patients = Patient.objects.all()
    if show != "all" and not q:
        if show == "month":  # a visit in that month, or the file opened in it
            visits = Q(scheduled_at__year=month.year, scheduled_at__month=month.month)
            opened = Q(registered_on__year=month.year, registered_on__month=month.month)
        else:
            visits, opened = Q(scheduled_at__date=day), Q(registered_on=day)
        seen = (FollowUp.objects.filter(visits)
                .exclude(status=FollowUp.VisitStatus.CANCELLED).values("patient_id"))
        patients = patients.filter(Q(pk__in=seen) | opened)
    if q:
        match = (Q(full_name__icontains=q) | file_number_search(q) | Q(phone__icontains=q)
                 | Q(national_id__icontains=q))
        if medical:  # searching by diagnosis would reveal medical data to non-clinical roles
            match |= (Q(treating_oncologist__icontains=q) | Q(tumor_type__icontains=q)
                      | Q(tumor_location__icontains=q))
        patients = patients.filter(match)
    patients = patients.annotate(
        next_visit=Min(
            "followups__scheduled_at",
            filter=Q(followups__scheduled_at__gte=timezone.now(), followups__status__in=UPCOMING_STATUSES),
        )
    ).order_by("-created_at", "-pk")  # the aggregate drops Meta.ordering: pages need a stable order

    page = Paginator(patients, 25).get_page(request.GET.get("page"))
    rows = list(page)
    filters = urlencode({k: v for k, v in {"q": q, "show": show,
                                           "date": day.isoformat() if show == "date" else "",
                                           "month": month.strftime("%Y-%m") if show == "month" else ""}.items() if v})
    return render(request, "patients/list.html", {
        "page": page,
        # rarely filled columns appear only when a patient on this page has something in them
        "show_onco": any(p.treating_oncologist or p.treating_center or p.chemotherapy_given
                         or p.radiotherapy_given for p in rows),
        "show_next": any(p.next_visit for p in rows),
        "q": q,
        "show": show, "shows": SHOW, "day": day, "today": today, "month": month,
        "filters": filters,
        "total": Patient.objects.count(),
    })


@role_required("patients.edit")
def patient_create(request):
    with_fee = request.user.can("billing.create")
    form = PatientForm(request.POST or None, request.FILES or None, with_uploads=True, with_fee=with_fee)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            patient = form.save(commit=False)
            patient.registered_by = request.user
            patient.save()
            files = save_uploads(patient, form.cleaned_data["upload_files"], request.user,
                                 form.cleaned_data["upload_type"], form.cleaned_data["upload_source"])
            visit, invoice = _record_visit_with_fee(patient, form.cleaned_data, request.user, with_fee)
        extra = tr(" · رُفع {0} ملف").format(len(files)) if files else ""
        messages.success(request, tr("تم تسجيل المريض {0} · رقم الملف {1}").format(patient.full_name, patient.file_number)
                         + extra + _visit_summary(visit, invoice))
        return _after_visit(request, patient, visit)
    return render(request, "patients/form.html", {"form": form, "next_file_number": next_file_number()})


@role_required("patients.edit")
def patient_visit(request, pk):
    """An old patient comes again: a new visit (كشف جديد / إعادة) in the same file, keeping its
    number and first-visit date, with the fee and the new labs / imaging."""
    patient = get_object_or_404(Patient, pk=pk)
    with_fee = request.user.can("billing.create")
    form = VisitForm(request.POST or None, request.FILES or None, with_fee=with_fee)
    today = _active_visit_on(patient, timezone.localdate())
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        day = timezone.localtime(d["visit_at"]).date()
        existing = today if day == timezone.localdate() else _active_visit_on(patient, day)
        if existing and existing != today:
            # one visit per patient per day: another booking that day is refused, not added
            local = timezone.localtime(existing.scheduled_at)
            form.add_error("visit_at", tr("المريض عنده موعد يوم {0} الساعة {1} بالفعل · عدّل الموعد ده من قايمة المواعيد أو اختار يوم تاني.")
                           .format(f"{local:%Y-%m-%d}", f"{local:%H:%M}"))
        else:
            with transaction.atomic():
                files = save_uploads(patient, d["upload_files"], request.user, d["upload_type"], d["upload_source"])
                if existing:  # today's booking / today's visit: record on it, never a second one
                    visit, invoice = _arrive_on_visit(existing, d, request.user, with_fee)
                else:
                    visit, invoice = _record_visit_with_fee(patient, d, request.user, with_fee)
            extra = tr(" · رُفع {0} ملف").format(len(files)) if files else ""
            what = tr("اتسجّلت على زيارة النهارده") if existing else tr("اتسجّلت زيارة جديدة")
            messages.success(request, tr("{0} لـ {1} (ملف {2})").format(what, patient.full_name, patient.file_number)
                             + _visit_summary(visit, invoice) + extra)
            return _after_visit(request, patient, visit)
    return render(request, "patients/visit_form.html", {
        "form": form, "patient": patient, "today_visit": today,
        "visits_count": FollowUp.objects.filter(patient=patient, status=FollowUp.VisitStatus.COMPLETED).count(),
    })


def _active_visit_on(patient, day):
    """The patient's visit that day that still counts (cancelled / no-show ones don't)."""
    return (FollowUp.objects.filter(patient=patient, scheduled_at__date=day)
            .exclude(status__in=[FollowUp.VisitStatus.CANCELLED, FollowUp.VisitStatus.NO_SHOW])
            .order_by("scheduled_at").first())


def _arrive_on_visit(visit, data, user, with_fee):
    """The new-visit page used for a patient who already has a visit today: a booking becomes
    «حضر» (checked in now) with the chosen visit type; the fee goes on that visit (once)."""
    Status = FollowUp.VisitStatus
    fields = []
    if visit.status == Status.SCHEDULED and data["visit_at"] <= timezone.now() + ARRIVED_WITHIN:
        visit.status, visit.checked_in_at = Status.CHECKED_IN, timezone.now()
        fields += ["status", "checked_in_at"]
    if data.get("first_visit") and visit.status != Status.COMPLETED and data["first_visit"] != visit.visit_type:
        visit.visit_type = data["first_visit"]
        fields.append("visit_type")
    if fields:
        visit.save(update_fields=fields)
    invoice = None
    if with_fee and visit.status != Status.SCHEDULED:  # the patient is here
        invoice = charge_visit(visit, data.get("visit_fee"), user, collected=data.get("fee_collected"),
                               method=data.get("fee_method") or Invoice.PaymentMethod.CASH)
    return visit, invoice


def _record_visit_with_fee(patient, data, user, with_fee):
    visit = record_visit(patient, data.get("first_visit"), user, data.get("visit_at"))
    invoice = None
    if visit and with_fee and visit.status == FollowUp.VisitStatus.CHECKED_IN:  # the patient is here
        invoice = charge_visit(visit, data.get("visit_fee"), user, collected=data.get("fee_collected"),
                               method=data.get("fee_method") or Invoice.PaymentMethod.CASH)
    return visit, invoice


def _visit_summary(visit, invoice):
    if not visit:
        return ""
    local = timezone.localtime(visit.scheduled_at)
    vtype = tr(visit.get_visit_type_display())
    text = {
        FollowUp.VisitStatus.CHECKED_IN: tr(" · {0} · المريض في الانتظار").format(vtype),
        FollowUp.VisitStatus.SCHEDULED: tr(" · موعد {0} يوم {1} الساعة {2}").format(vtype, f"{local:%Y-%m-%d}", f"{local:%H:%M}"),
    }.get(visit.status, tr(" · {0} بتاريخ {1}").format(vtype, f"{local:%Y-%m-%d}"))
    if invoice:
        text += tr(" · {0} {1} ج.م ({2})").format(tr("اتحصّل") if invoice.amount_paid else tr("فاتورة مستحقة"),
                                            f"{invoice.total_amount:,.0f}", invoice.invoice_number)
    return text


def _after_visit(request, patient, visit):
    if request.user.can("patients.clinical") and visit and visit.status == FollowUp.VisitStatus.CHECKED_IN:
        # the patient is here: the doctor goes on to the exam sheet (diagnosis, exam, decision)
        messages.info(request, tr("كمّل الكشف: التشخيص والفحص والقرار في ورقة الكشف"))
        return redirect(reverse("patients:detail", args=[patient.pk]) + "?tab=exam")
    return redirect("patients:detail", pk=patient.pk)


@role_required("patients.edit")
def patient_update(request, pk):
    patient = get_object_or_404(Patient, pk=pk)
    form = PatientForm(request.POST or None, instance=patient)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, tr("تم حفظ بيانات المريض"))
        return redirect("patients:detail", pk=patient.pk)
    return render(request, "patients/form.html", {"form": form, "patient": patient})




def record_visit(patient, visit_type, user, when=None):
    """A registration's (or an old patient's new) visit as an appointment: now (or earlier today) = checked in, the doctor
    sees the patient waiting · later = booked · an old date = a completed visit (old paper file)."""
    if not visit_type:
        return None
    now = timezone.now()
    when = when or now
    Status = FollowUp.VisitStatus
    if timezone.localtime(when).date() < timezone.localdate():
        status = Status.COMPLETED
    elif when <= now + ARRIVED_WITHIN:
        status = Status.CHECKED_IN
    else:
        status = Status.SCHEDULED
    return FollowUp.objects.create(
        patient=patient, doctor=default_doctor(user), scheduled_at=when, visit_type=visit_type, status=status,
        checked_in_at=now if status == Status.CHECKED_IN else None,
    )


# (key, label, capability needed to see the tab)
TABS = [
    ("exam", "ورقة الكشف", "patients.clinical"),
    ("overview", "الملف الطبي", "patients.view"),
    ("followups", "المتابعات", "followups.view"),
    ("surgeries", "العمليات", "surgeries.view"),
    ("attachments", "المرفقات", "patients.medical"),
    ("invoices", "الفواتير", "billing.view"),
]


@role_required("patients.view")
def patient_detail(request, pk):
    patient = get_object_or_404(Patient.objects.select_related("registered_by"), pk=pk)
    return _render_detail(request, patient, request.GET.get("tab"))


def _render_detail(request, patient, tab=None, exam_form=None, status=200):
    """The patient file; `exam_form` is a submitted sheet with errors, shown again as typed."""
    allowed = [(key, label) for key, label, cap in TABS if request.user.can(cap)]
    default = "exam" if request.user.can("patients.clinical") else "overview"
    tab = tab or default
    if tab == "attachments" and request.user.can("patients.clinical"):
        tab = "exam"  # same list as the exam sheet's step 4 (التحاليل والأشعات)
    if tab not in dict(allowed):
        tab = default

    followups = patient.followups.select_related("doctor", "related_surgery__surgery_type").prefetch_related("exams")
    surgeries = patient.surgeries.select_related("surgery_type", "lead_surgeon").prefetch_related("pathology_files")
    decision = patient.current_decision
    invoices = with_totals(patient.invoices.select_related("related_surgery__surgery_type")).order_by("-created_at")
    attachments = patient.attachments.select_related("uploaded_by").order_by("-uploaded_at")
    next_visit = (
        patient.followups.filter(scheduled_at__gte=timezone.now(), status__in=UPCOMING_STATUSES)
        .order_by("scheduled_at").first()
    )

    counts = {
        "followups": followups.count(), "surgeries": surgeries.count(),
        "attachments": attachments.count(), "invoices": invoices.count(),
        "exam": patient.exams.count(),
    }
    context = {
        "patient": patient,
        "tab": tab,
        "tabs": [
            (key, "البيانات الأساسية" if key == "overview" and not request.user.can("patients.medical") else label,
             counts.get(key))
            for key, label in allowed
        ],
        "followups": followups,
        "surgeries": surgeries,
        # header badges: active specimens and ready results (medical data: not for the accountant)
        "pathology_surgeries": [s for s in surgeries if s.pathology_sent or s.pathology_files.all()][:3]
        if request.user.can("patients.medical") else [],
        "invoices": invoices,
        "attachments": attachments,
        "attachment_form": AttachmentUploadForm(),
        "prescriptions": patient.prescriptions.select_related("doctor").prefetch_related("items")[:10],
        "decision": decision if request.user.can("patients.medical") else None,
        # pathology: one store (patient attachments of type PATHOLOGY), shown beside the pathology data
        "pathology_reports": patient.attachments.filter(attachment_type="PATHOLOGY").order_by("-uploaded_at"),
        "whatsapp_request_url": _whatsapp_request_url(patient),
        "next_visit": next_visit,
        # «✎ تعديل آخر كشف» in the header: corrects that exam in place (no new visit, same date)
        "latest_exam": patient.exams.order_by("-examined_at").first()
        if request.user.can("patients.clinical") else None,
        "outstanding": (
            sum((inv.remaining for inv in invoices), Decimal("0")) if request.user.can("billing.view") else 0
        ),
    }
    if tab == "exam":  # the sheet and what it shows are built only when it is the tab on screen
        exam_form = exam_form or ExamSheetForm(patient=patient, editing=_exam_to_edit(patient, request.GET))
        # a revisit (the file has an exam other than the one on the sheet) opens the short sheet, so the
        # first exam, new or reopened, is always the full sheet; «الورقة الكاملة» (?full=1) shows everything
        editing = exam_form.editing
        others = patient.exams.exclude(pk=editing.pk) if editing else patient.exams.all()
        revisit = not request.GET.get("full") and others.exists()
        # the tests the previous exam asked for: never the exam being edited, only older ones
        earlier = others.filter(examined_at__lt=editing.examined_at) if editing else others
        last_requested = earlier.exclude(requested_tests="").order_by("-examined_at").first()
        context.update({
            "exam_form": exam_form,
            "editing": exam_form.editing,
            "revisit": revisit,
            # the history lists follow this diagnosis group (then a chosen diagnosis / template)
            "sheet_category": ExamSheetForm.diagnosis_category(patient.tumor_type)
            or AREA_TO_CATEGORY.get(patient.complaint_area, ""),
            "related_categories": RELATED_CATEGORIES,
            "category_labels": {code: tr(label) for code, label in Diagnosis.Category.choices},
            "exams": patient.exams.select_related("doctor")[:20],
            # every save is a new entry: the first exam stays as written, later ones are added
            "first_exam": patient.exams.order_by("examined_at").first(),
            # what today's visit is for, what the last exam asked for, the next booked visit
            "today_visit": patient.followups.filter(scheduled_at__date=timezone.localdate())
            .exclude(status__in=["CANCELLED", "NO_SHOW"]).order_by("scheduled_at").first(),
            "last_requested": last_requested,
            "result_lines": result_lines(last_requested.requested_tests) if last_requested else "",
            "next_booked": patient.followups.filter(scheduled_at__date__gt=timezone.localdate(),
                                                    status="SCHEDULED").order_by("scheduled_at").first(),
            "decision_surgery_url": _decision_surgery_url(patient, decision),
            "exam_templates": _exam_templates(),
            "tumor_boards": patient.tumor_boards.select_related("recorded_by")[:10],
        })
    return render(request, "patients/detail.html", context, status=status)


@role_required("patients.medical")
@require_POST
def attachment_upload(request, pk):
    patient = get_object_or_404(Patient, pk=pk)
    form = AttachmentUploadForm(request.POST, request.FILES)
    if form.is_valid():
        created = form.save(patient, request.user)
        messages.success(request, tr("تم رفع {0} ملف: {1}").format(len(created), "، ".join(a.title for a in created)))
        if form.cleaned_data["attachment_type"] == PatientAttachment.AttachmentType.PATHOLOGY:
            surgery = link_pathology_result(patient, created)
            if surgery:
                messages.success(request, tr("واتربطت كنتيجة لعينة الباثولوجي بتاعة عملية {0}").format(surgery.surgery_type.name))
    else:
        messages.error(request, tr("لم يتم رفع الملفات. ") + " ".join(tr(e) for errs in form.errors.values() for e in errs))
    back = request.POST.get("back_tab") if request.POST.get("back_tab") in ("exam", "attachments") else "attachments"
    return redirect(reverse("patients:detail", args=[patient.pk]) + f"?tab={back}#labs")


@role_required("patients.clinical")
@require_POST
def exam_save(request, pk):
    patient = get_object_or_404(Patient, pk=pk)
    wanted = request.POST.get("edit", "")
    editing = get_object_or_404(patient.exams, pk=wanted) if wanted.isdigit() else None
    form = ExamSheetForm(request.POST, patient=patient, editing=editing)
    if form.is_valid():
        exam = form.save(request.user)
        text = tr("تم حفظ ورقة الكشف")
        if editing:
            text = tr("تم تعديل كشف {0} · من غير زيارة جديدة").format(f"{timezone.localtime(exam.examined_at):%Y-%m-%d}")
        elif exam:
            text += tr(" وتسجيل الكشف · الزيارة اتسجّلت «تمت»")
        if form.tumor_board:
            text += tr(" · قرار Tumor Board: {0}").format(tr(form.tumor_board.get_plan_display()))
        if form.next_visit:
            local = timezone.localtime(form.next_visit.scheduled_at)
            text += tr(" · اتحجز موعد إعادة يوم {0} الساعة {1}").format(f"{local:%Y-%m-%d}", f"{local:%H:%M}")
        elif form.cleaned_data.get("next_visit_on"):
            text += tr(" · المريض عنده موعد محجوز في يوم المتابعة اللي اخترته")
        messages.success(request, text)
        if request.POST.get("then") == "stay":
            again = f"&edit={exam.pk}" if editing else ""
            return redirect(reverse("patients:detail", args=[patient.pk]) + f"?tab=exam{again}#labs")
        return redirect("dashboard-home")  # «حفظ وخروج»: leaves the sheet (the file would open on it again)
    # shown again with everything typed and the errors beside their fields (nothing is lost)
    messages.error(request, tr("لم يتم الحفظ: صحّح الخانات المعلَّمة واحفظ تاني. ")
                   + " ".join(tr(e) for errs in form.errors.values() for e in errs))
    return _render_detail(request, patient, "exam", exam_form=form, status=400)


def _exam_to_edit(patient, params):
    """Which exam the sheet opens on. A new exam only for a visit today that has none yet (or a file
    with no exam, or «كشف جديد» asked for); otherwise opening the file again corrects an exam in
    place (today's, or the latest), so editing never counts as a new visit or moves a date."""
    wanted = params.get("edit", "")
    if wanted.isdigit():
        return patient.exams.filter(pk=wanted).first()
    if params.get("new") == "1":
        return None
    visit = params.get("visit", "")  # «✎ تعديل الكشف» on a done visit of the day list
    if visit.isdigit():
        exam = patient.exams.filter(visit_id=visit).first()
        if exam:
            return exam
    today = patient.followups.filter(scheduled_at__date=timezone.localdate()).exclude(
        status__in=[FollowUp.VisitStatus.CANCELLED, FollowUp.VisitStatus.NO_SHOW]).order_by("scheduled_at").first()
    if today:
        return patient.exams.filter(visit=today).first()
    return patient.exams.order_by("-examined_at").first()


def _decision_surgery_url(patient, decision):
    """'Register the surgery' link when the current decision is to operate (surgery type pre-selected
    when the proposed procedure matches one in the price list)."""
    if not decision or decision.surgical_decision != ClinicalExam.SurgicalDecision.OPERATE:
        return None
    params = {"patient": patient.pk}
    stype = SurgeryType.objects.filter(name=decision.planned_procedure, is_active=True).first()
    if stype:
        params["type"] = stype.pk
    return reverse("surgeries:create") + "?" + urlencode(params)


def _template_data(tpl):
    """One template for the sheet, flagged general surgery (gs) by group. The skin group is mixed:
    its general-surgery templates are the ones ordered from 100 on (clinical migration 0004)."""
    return {"id": tpl.pk, "name": tpl.name, "history": tpl.history_text, "findings": tpl.findings_text,
            "category": tpl.category,
            "gs": tpl.category in Diagnosis.GENERAL_SURGERY_CATEGORIES
            or (tpl.category == Diagnosis.Category.SKIN_SOFT and tpl.sort_order >= 100)}


def _exam_templates():
    """Active templates; the sheet shows them in two groups (general surgery / oncology)."""
    return [_template_data(tpl) for tpl in ExamTemplate.objects.filter(is_active=True)]


@role_required("patients.clinical")
@require_POST
def template_add(request):
    """«＋ أخرى: قالب جديد…» on the exam sheet: a new exam template, listed at once (JSON)."""
    from django.http import JsonResponse
    name = " ".join(request.POST.get("name", "").split())[:100]
    history = request.POST.get("history", "").strip()
    findings = request.POST.get("findings", "").strip()
    if len(name) < 2:
        return JsonResponse({"error": "اكتب اسم القالب"}, status=400)
    if not (history or findings):
        return JsonResponse({"error": "اكتب نص التاريخ المرضي أو الفحص"}, status=400)
    if ExamTemplate.objects.filter(name=name).exists():
        return JsonResponse({"error": "فيه قالب بالاسم ده، اختار اسم تاني"}, status=400)
    category = request.POST.get("category", "")
    category = category if category in Diagnosis.Category.values else Diagnosis.Category.OTHER
    tpl = ExamTemplate.objects.create(name=name, category=category, history_text=history,
                                      findings_text=findings, sort_order=200)
    return JsonResponse(_template_data(tpl))


def _whatsapp_request_url(patient):
    """Prefilled WhatsApp chat asking the patient to send lab and radiology images to the clinic."""
    number = whatsapp_number(patient.phone)
    if not number:
        return None
    text = "\n".join([
        f"السلام عليكم أ/ {patient.full_name}،",
        f"برجاء إرسال صور التحاليل والأشعة والتقارير الطبية على هذا الرقم لإضافتها إلى ملفك في {settings.CLINIC_NAME}.",
        f"رقم الملف: {patient.file_number}",
    ])
    return f"https://wa.me/{number}?text={quote(text)}"


# --- duplicate files: find them and merge -----------------------------------------------------

@role_required("patients.clinical")
def duplicates(request):
    """Files that may belong to the same person (same phone, or names that match when spelled
    differently), the older first: each pair opens the merge page."""
    from .merge import possible_duplicates
    return render(request, "patients/duplicates.html", {"pairs": possible_duplicates()})


@role_required("patients.clinical")
def merge(request, pk):
    """Merge this (duplicate) file into another one: choose it, see what moves, confirm."""
    from .matching import Matcher
    from .merge import merge_patients, related_counts
    duplicate = get_object_or_404(Patient, pk=pk)
    target = None
    wanted = request.POST.get("into") or request.GET.get("into", "")
    typed = (request.POST.get("file_number") or "").strip()
    if typed:
        target = Patient.objects.filter(file_number_search(typed)).exclude(pk=duplicate.pk).first()
        if not target:
            messages.error(request, tr("مفيش ملف برقم {0}.").format(typed))
    elif wanted.isdigit() and int(wanted) != duplicate.pk:
        target = Patient.objects.filter(pk=wanted).first()

    if request.method == "POST" and request.POST.get("action") == "merge" and target:
        moved = merge_patients(duplicate, target)
        summary = "، ".join(f"{n} {label}" for label, n in moved.items()) or "مفيش بيانات مرتبطة"
        messages.success(request, f"اتدمج الملف {duplicate.file_number} في ملف {target.full_name} "
                                  f"({target.file_number}) · اتنقل: {summary} · والملف المكرر اتمسح")
        return redirect("patients:detail", pk=target.pk)

    return render(request, "patients/merge.html", {
        "duplicate": duplicate, "target": target,
        "candidates": Matcher().find(duplicate.full_name, duplicate.phone, exclude=duplicate.pk, limit=6),
        "duplicate_counts": related_counts(duplicate),
        "target_counts": related_counts(target) if target else {},
    })


# --- the doctor's own lists: diagnoses and history phrases (no admin needed) ------------------

@role_required("patients.edit")
@require_POST
def phrase_add(request):
    """«＋ عبارة جديدة» in a history dropdown: the phrase joins that list now (JSON for the page)."""
    from django.http import JsonResponse
    from .models import HistoryPhrase
    from .phrases import GROUPED_FIELDS
    field = request.POST.get("field", "")
    text = " ".join(request.POST.get("text", "").split())[:120]
    if field not in HistoryPhrase.Field.values or len(text) < 2:
        return JsonResponse({"error": "اكتب العبارة"}, status=400)
    category = request.POST.get("category", "")  # the sheet's diagnosis group (grouped boxes only)
    if field not in GROUPED_FIELDS or category not in Diagnosis.Category.values:
        category = ""
    phrase, _ = HistoryPhrase.objects.get_or_create(field=field, text=text,
                                                    defaults={"is_seed": True, "category": category})
    if phrase.is_hidden or not phrase.is_seed:
        phrase.is_hidden, phrase.is_seed = False, True  # shown in the list from now on
        phrase.save(update_fields=["is_hidden", "is_seed"])
    return JsonResponse({"text": phrase.text, "category": phrase.category})


@role_required("patients.clinical")
def lists(request):
    """«قوائمي»: add, hide or show diagnoses (by group) and history phrases, without the admin."""
    from .models import Diagnosis, HistoryPhrase
    if request.method == "POST":
        action = request.POST.get("action", "")
        text = " ".join(request.POST.get("text", "").split())
        if action == "add_dx" and text:
            category = request.POST.get("category", "")
            category = category if category in Diagnosis.Category.values else Diagnosis.Category.OTHER
            dx, created = Diagnosis.objects.get_or_create(name=text[:200], defaults={"category": category})
            if not created:
                dx.category, dx.is_active = category, True
                dx.save(update_fields=["category", "is_active"])
            messages.success(request, tr("اتضاف التشخيص: {0}").format(dx.name))
        elif action == "add_phrase" and text:
            field = request.POST.get("field", "")
            if field in HistoryPhrase.Field.values:
                phrase, _ = HistoryPhrase.objects.get_or_create(field=field, text=text[:120], defaults={"is_seed": True})
                HistoryPhrase.objects.filter(pk=phrase.pk).update(is_hidden=False, is_seed=True)
                messages.success(request, tr("اتضافت العبارة: {0}").format(phrase.text))
        elif action == "toggle_dx" and request.POST.get("pk", "").isdigit():
            dx = get_object_or_404(Diagnosis, pk=request.POST["pk"])
            dx.is_active = not dx.is_active
            dx.save(update_fields=["is_active"])
        elif action == "toggle_phrase" and request.POST.get("pk", "").isdigit():
            phrase = get_object_or_404(HistoryPhrase, pk=request.POST["pk"])
            phrase.is_hidden = not phrase.is_hidden
            phrase.save(update_fields=["is_hidden"])
        return redirect(reverse("patients:lists") + "#" + request.POST.get("anchor", ""))

    groups = {label: [] for label in Diagnosis.Category.labels}  # the dropdown's group order
    for d in Diagnosis.objects.order_by("sort_order", "name"):
        groups[d.get_category_display()].append(d)
    groups = {label: items for label, items in groups.items() if items}
    phrases = {}
    for ph in HistoryPhrase.objects.order_by("field", "-uses", "text"):
        if ph.is_seed or ph.uses >= 2 or ph.is_hidden:
            phrases.setdefault(ph.get_field_display(), []).append(ph)
    return render(request, "patients/lists.html", {
        "dx_groups": groups, "categories": Diagnosis.Category.choices,
        "phrase_groups": phrases, "fields": HistoryPhrase.Field.choices,
    })
