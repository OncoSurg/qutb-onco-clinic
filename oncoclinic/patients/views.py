from decimal import Decimal
from urllib.parse import urlencode

from django.contrib import messages
from accounts.permissions import role_required
from django.core.paginator import Paginator
from django.db.models import Min, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from billing.views import with_totals
from followups.models import FollowUp
from .forms import PatientAttachmentForm, PatientForm
from .models import Patient, file_number_search, next_file_number

UPCOMING_STATUSES = [
    FollowUp.VisitStatus.SCHEDULED,
    FollowUp.VisitStatus.CHECKED_IN,
    FollowUp.VisitStatus.IN_CONSULTATION,
]


@role_required("patients.view")
def patient_list(request):
    """Patient list with quick search (name, file number, phone, national ID, oncologist, diagnosis)."""
    medical = request.user.can("patients.medical")
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "") if medical else ""

    patients = Patient.objects.all()
    if q:
        match = (Q(full_name__icontains=q) | file_number_search(q) | Q(phone__icontains=q)
                 | Q(national_id__icontains=q))
        if medical:  # searching by diagnosis would reveal medical data to non-clinical roles
            match |= (Q(treating_oncologist__icontains=q) | Q(tumor_type__icontains=q)
                      | Q(tumor_location__icontains=q))
        patients = patients.filter(match)
    if status:
        patients = patients.filter(current_status=status)
    patients = patients.annotate(
        next_visit=Min(
            "followups__scheduled_at",
            filter=Q(followups__scheduled_at__gte=timezone.now(), followups__status__in=UPCOMING_STATUSES),
        )
    )

    page = Paginator(patients, 25).get_page(request.GET.get("page"))
    filters = urlencode({k: v for k, v in {"q": q, "status": status}.items() if v})
    return render(request, "patients/list.html", {
        "page": page,
        "q": q,
        "status": status,
        "statuses": Patient.Status.choices,
        "filters": filters,
        "total": Patient.objects.count(),
    })


@role_required("patients.edit")
def patient_create(request):
    form = PatientForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        patient = form.save(commit=False)
        patient.registered_by = request.user
        patient.save()
        messages.success(request, f"تم تسجيل المريض {patient.full_name} · رقم الملف {patient.file_number}")
        return redirect("patients:detail", pk=patient.pk)
    return render(request, "patients/form.html", {"form": form, "next_file_number": next_file_number()})


@role_required("patients.edit")
def patient_update(request, pk):
    patient = get_object_or_404(Patient, pk=pk)
    form = PatientForm(request.POST or None, instance=patient)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "تم حفظ بيانات المريض")
        return redirect("patients:detail", pk=patient.pk)
    return render(request, "patients/form.html", {"form": form, "patient": patient})


# (key, label, capability needed to see the tab)
TABS = [
    ("overview", "الملف الطبي", "patients.view"),
    ("followups", "المتابعات", "followups.view"),
    ("surgeries", "العمليات", "surgeries.view"),
    ("attachments", "المرفقات", "patients.medical"),
    ("invoices", "الفواتير", "billing.view"),
]


@role_required("patients.view")
def patient_detail(request, pk):
    patient = get_object_or_404(Patient.objects.select_related("registered_by"), pk=pk)
    allowed = [(key, label) for key, label, cap in TABS if request.user.can(cap)]
    tab = request.GET.get("tab", "overview")
    if tab not in dict(allowed):
        tab = "overview"

    followups = patient.followups.select_related("doctor", "related_surgery__surgery_type")
    surgeries = patient.surgeries.select_related("surgery_type", "lead_surgeon")
    invoices = with_totals(patient.invoices.select_related("related_surgery__surgery_type")).order_by("-created_at")
    attachments = patient.attachments.select_related("uploaded_by").order_by("-uploaded_at")
    next_visit = (
        patient.followups.filter(scheduled_at__gte=timezone.now(), status__in=UPCOMING_STATUSES)
        .order_by("scheduled_at").first()
    )

    counts = {
        "followups": followups.count(), "surgeries": surgeries.count(),
        "attachments": attachments.count(), "invoices": invoices.count(),
    }
    return render(request, "patients/detail.html", {
        "patient": patient,
        "tab": tab,
        "tabs": [
            (key, "البيانات الأساسية" if key == "overview" and not request.user.can("patients.medical") else label,
             counts.get(key))
            for key, label in allowed
        ],
        "followups": followups,
        "surgeries": surgeries,
        "invoices": invoices,
        "attachments": attachments,
        "attachment_form": PatientAttachmentForm(),
        "next_visit": next_visit,
        "outstanding": (
            sum((inv.remaining for inv in invoices), Decimal("0")) if request.user.can("billing.view") else 0
        ),
    })


@role_required("patients.medical")
@require_POST
def attachment_upload(request, pk):
    patient = get_object_or_404(Patient, pk=pk)
    form = PatientAttachmentForm(request.POST, request.FILES)
    if form.is_valid():
        attachment = form.save(commit=False)
        attachment.patient = patient
        attachment.uploaded_by = request.user
        attachment.save()
        messages.success(request, f"تم رفع المرفق: {attachment.title}")
    else:
        messages.error(request, "لم يتم رفع المرفق. أدخل العنوان واختر الملف ثم حاول مرة أخرى.")
    return redirect(reverse("patients:detail", args=[patient.pk]) + "?tab=attachments")
