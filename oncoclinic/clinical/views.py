from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.permissions import role_required
from patients.models import Patient
from .forms import PrescriptionForm, TumorBoardForm, item_formset
from .models import Drug, Prescription


def _exam_tab(patient, anchor=""):
    return reverse("patients:detail", args=[patient.pk]) + "?tab=exam" + (f"#{anchor}" if anchor else "")


@role_required("patients.clinical")
def prescription_create(request, patient_pk):
    """New prescription; ?from=<id> repeats an earlier one (same drugs, doses and notes)."""
    patient = get_object_or_404(Patient, pk=patient_pk)
    source = None
    from_id = request.GET.get("from", "")
    if from_id.isdigit():
        source = Prescription.objects.filter(pk=from_id, patient=patient).prefetch_related("items").first()

    rows = [
        {"drug_name": i.drug_name, "dose": i.dose, "duration": i.duration, "instructions": i.instructions}
        for i in source.items.all()
    ] if source else []
    FormSet = item_formset(extra=len(rows) + 3)
    form = PrescriptionForm(request.POST or None, initial={
        "diagnosis": patient.tumor_type, "notes": source.notes if source else "",
    })
    formset = FormSet(request.POST or None, instance=Prescription(), initial=rows, prefix="items")

    if request.method == "POST" and form.is_valid() and formset.is_valid():
        with transaction.atomic():
            prescription = form.save(commit=False)
            prescription.patient = patient
            prescription.doctor = request.user
            prescription.save()
            formset.instance = prescription
            formset.save()
        messages.success(request, "تم حفظ الروشتة")
        return redirect("clinical:prescription-print", pk=prescription.pk)

    drugs = Drug.objects.filter(is_active=True)
    return render(request, "clinical/prescription_form.html", {
        "patient": patient, "form": form, "formset": formset, "source": source,
        "drugs": drugs,
        "drug_defaults": {d.label: {"dose": d.default_dose, "duration": d.default_duration} for d in drugs},
    })


@role_required("patients.medical")
def prescription_print(request, pk):
    prescription = get_object_or_404(
        Prescription.objects.select_related("patient", "doctor").prefetch_related("items"), pk=pk
    )
    return render(request, "clinical/prescription_print.html", {"p": prescription})


@role_required("patients.clinical")
@require_POST
def tumor_board_add(request, patient_pk):
    patient = get_object_or_404(Patient, pk=patient_pk)
    form = TumorBoardForm(request.POST)
    if form.is_valid():
        decision = form.save(commit=False)
        decision.patient = patient
        decision.recorded_by = request.user
        decision.save()
        messages.success(request, f"تم تسجيل قرار Tumor Board: {decision.get_plan_display()}")
    else:
        messages.error(request, "لم يُحفظ القرار. " + " ".join(e for errs in form.errors.values() for e in errs))
    return redirect(_exam_tab(patient, "tumor-board"))
