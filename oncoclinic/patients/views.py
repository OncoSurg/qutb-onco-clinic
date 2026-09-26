from decimal import Decimal
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Min, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from billing.views import with_totals
from followups.models import FollowUp
from .forms import PatientAttachmentForm, PatientForm
from .models import Patient

UPCOMING_STATUSES = [
    FollowUp.VisitStatus.SCHEDULED,
    FollowUp.VisitStatus.CHECKED_IN,
    FollowUp.VisitStatus.IN_CONSULTATION,
]


@login_required
def patient_list(request):
    """Patient list with quick search (name, file number, phone, national ID, oncologist, diagnosis)."""
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "")

    patients = Patient.objects.all()
    if q:
        patients = patients.filter(
            Q(full_name__icontains=q) | Q(file_number__icontains=q) | Q(phone__icontains=q)
            | Q(national_id__icontains=q) | Q(treating_oncologist__icontains=q)
            | Q(tumor_type__icontains=q) | Q(tumor_location__icontains=q)
        )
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


@login_required
def patient_create(request):
    form = PatientForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        patient = form.save(commit=False)
        patient.registered_by = request.user
        patient.save()
        messages.success(request, f"تم تسجيل المريض {patient.full_name} برقم ملف {patient.file_number}")
        return redirect("patients:detail", pk=patient.pk)
    return render(request, "patients/form.html", {"form": form})


@login_required
def patient_update(request, pk):
    patient = get_object_or_404(Patient, pk=pk)
    form = PatientForm(request.POST or None, instance=patient)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "تم حفظ بيانات المريض")
        return redirect("patients:detail", pk=patient.pk)
    return render(request, "patients/form.html", {"form": form, "patient": patient})


TABS = [
    ("overview", "الملف الطبي"),
    ("followups", "المتابعات"),
    ("surgeries", "العمليات"),
    ("attachments", "المرفقات"),
    ("invoices", "الفواتير"),
]


@login_required
def patient_detail(request, pk):
    patient = get_object_or_404(Patient.objects.select_related("registered_by"), pk=pk)
    tab = request.GET.get("tab", "overview")
    if tab not in dict(TABS):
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
        "tabs": [(key, label, counts.get(key)) for key, label in TABS],
        "followups": followups,
        "surgeries": surgeries,
        "invoices": invoices,
        "attachments": attachments,
        "attachment_form": PatientAttachmentForm(),
        "next_visit": next_visit,
        "outstanding": sum((inv.remaining for inv in invoices), Decimal("0")),
    })


@login_required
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
