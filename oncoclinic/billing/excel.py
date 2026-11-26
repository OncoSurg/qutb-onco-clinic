"""Excel export of the financial report (right-to-left sheets, one topic per sheet)."""
from io import BytesIO

from django.conf import settings
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from oncoclinic_core.i18n import english_part, is_en, tr

HEADER_FILL = PatternFill("solid", fgColor="E3F0F9")
TOTAL_FILL = PatternFill("solid", fgColor="F2F5F8")
BOLD = Font(bold=True)
THIN = Border(bottom=Side(style="thin", color="DAD8E3"))
MONEY_FORMAT = "#,##0.00"


def _append_text_safe(ws, row):
    """Append a row; text typed in the clinic that starts with «=» stays text, never a live formula
    (a name like «=HYPERLINK(...)» would otherwise run when the file is opened in Excel)."""
    ws.append(row)
    for cell in ws[ws.max_row]:
        if cell.data_type == "f":
            cell.data_type = "s"


def _t(value):
    """Fixed sheet text (headings, labels, choice names) in the user's language; data passes as is."""
    return tr(english_part(value)) if isinstance(value, str) else value


def add_sheet(wb, title, report, heading, columns, rows, money_cols=(), total_row=None):
    english = is_en()
    ws = wb.create_sheet(_t(title))
    ws.sheet_view.rightToLeft = not english
    ws.append([settings.CLINIC_NAME])
    ws.append([f"{_t(heading)} · {report['period'].label}"])
    columns = [_t(c) for c in columns]
    rows = [[_t(v) for v in row] for row in rows]
    total_row = [_t(v) for v in total_row] if total_row else total_row
    ws.append([])
    ws["A1"].font = Font(bold=True, size=13)
    ws["A2"].font = BOLD
    ws.append(columns)
    header_row = ws.max_row
    for cell in ws[header_row]:
        cell.font, cell.fill, cell.border = BOLD, HEADER_FILL, THIN
    for row in rows:
        _append_text_safe(ws, row)
    if total_row:
        _append_text_safe(ws, total_row)
        for cell in ws[ws.max_row]:
            cell.font, cell.fill = BOLD, TOTAL_FILL
    for col in money_cols:
        for r in range(header_row + 1, ws.max_row + 1):
            ws.cell(row=r, column=col).number_format = MONEY_FORMAT
    for i, name in enumerate(columns, start=1):
        width = max([len(str(name))] + [len(str(ws.cell(row=r, column=i).value or ""))
                                         for r in range(header_row + 1, ws.max_row + 1)])
        ws.column_dimensions[get_column_letter(i)].width = min(max(width + 4, 10), 60)
    for row in ws.iter_rows(min_row=header_row):
        for cell in row:
            cell.alignment = Alignment(horizontal="left" if english else "right", vertical="center", wrap_text=False)
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
    return ws


def report_workbook(report):
    wb = Workbook()
    wb.remove(wb.active)
    s = report["summary"]

    add_sheet(wb, "الملخص", report, "الملخص المالي", ["البند", "القيمة"], [
        ["المحصَّل فعلاً (بتاريخ الدفع)", s["collected"]],
        ["عدد الدفعات", s["payments_count"]],
        ["قيمة الفواتير الصادرة (بتاريخ الفاتورة)", s["invoiced"]],
        ["عدد الفواتير الصادرة", s["invoices_count"]],
        ["منها مستحقات للغير (تخدير، مساعدون، أجهزة، مستلزمات)", s["owed_to_others"]],
        ["صافي العيادة من الفواتير الصادرة", s["clinic_net_invoiced"]],
        ["إجمالي المستحقات غير المحصَّلة حتى الآن (كل الفواتير)", s["outstanding_all"]],
        ["المدفوع للغير (تخدير، مساعدون، أجهزة، مستلزمات)", s["payouts"]],
        ["مصروفات العيادة", s["expenses"]],
        ["صافي الربح (المحصَّل − المدفوع للغير − المصروفات)", s["net_profit"]],
        ["مرضى جدد", s["new_patients"]],
        ["زيارات تمت", s["completed_visits"]],
        ["عمليات", s["surgeries"]],
    ])
    ws = wb[_t("الملخص")]
    for r in (5, 7, 9, 10, 11, 12, 13, 14):
        ws.cell(row=r, column=2).number_format = MONEY_FORMAT

    add_sheet(wb, "طرق الدفع", report, "التحصيل حسب طريقة الدفع", ["طريقة الدفع", "عدد الدفعات", "المبلغ"],
           [[m["label"], m["count"], m["amount"]] for m in report["by_method"]], money_cols=(3,),
           total_row=["الإجمالي", s["payments_count"], s["collected"]])

    add_sheet(wb, "حسب البند", report, "قيمة الفواتير حسب نوع البند", ["نوع البند", "عدد البنود", "المبلغ", "لصالح"],
           [[t["label"], t["count"], t["amount"], "الغير" if t["pass_through"] else "العيادة"] for t in report["by_type"]],
           money_cols=(3,), total_row=["الإجمالي", "", s["invoiced"], ""])

    add_sheet(wb, "مستحقات الغير", report, "مستحقات الغير", ["البند", "المستحق", "عدد البنود", "المبلغ"],
           [[p["type"], p["payee"], p["count"], p["amount"]] for p in report["payees"]],
           money_cols=(4,), total_row=["الإجمالي", "", "", s["owed_to_others"]])

    add_sheet(wb, "الحركة", report, "الحركة الشهرية" if report["timeline_monthly"] else "الحركة اليومية",
           ["الفترة", "فواتير صادرة", "قيمة الفواتير", "المحصَّل"],
           [[t["label"], t["invoices"], t["invoiced"], t["collected"]] for t in report["timeline"]],
           money_cols=(3, 4), total_row=["الإجمالي", s["invoices_count"], s["invoiced"], s["collected"]])

    tz = timezone.get_current_timezone()
    add_sheet(wb, "سجل الدفعات", report, "سجل الدفعات",
           ["التاريخ", "رقم الفاتورة", "اسم المريض", "رقم الملف", "التليفون", "طريقة الدفع", "المبلغ", "استلمها"],
           [[timezone.localtime(p.paid_at, tz).strftime("%Y-%m-%d %H:%M"), p.invoice.invoice_number,
             p.invoice.patient.full_name, p.invoice.patient.file_number, p.invoice.patient.phone,
             p.get_method_display(), p.amount,
             (p.received_by.get_full_name() or p.received_by.username) if p.received_by else ""]
            for p in report["payments"]],
           money_cols=(7,), total_row=["الإجمالي", "", "", "", "", "", s["collected"], ""])

    add_sheet(wb, "فواتير مفتوحة", report, "الفواتير غير المسددة حتى الآن",
           ["رقم الفاتورة", "التاريخ", "اسم المريض", "رقم الملف", "التليفون", "الإجمالي", "المدفوع", "المتبقي"],
           [[i.invoice_number, timezone.localtime(i.created_at, tz).strftime("%Y-%m-%d"),
             i.patient.full_name, i.patient.file_number, i.patient.phone, i.total, i.amount_paid, i.remaining]
            for i in report["open_invoices"]],
           money_cols=(6, 7, 8), total_row=["الإجمالي", "", "", "", "", "", "", s["outstanding_all"]])

    add_sheet(wb, "المصروفات", report, "مصروفات العيادة",
              ["التاريخ", "النوع", "البيان", "المدفوع له", "طريقة الدفع", "المبلغ"],
              [[x.date.strftime("%Y-%m-%d"), x.get_category_display(), x.description, x.paid_to,
                x.get_method_display(), x.amount] for x in report["expenses"]],
              money_cols=(6,), total_row=["الإجمالي", "", "", "", "", s["expenses"]])
    add_sheet(wb, "المدفوع للغير", report, "المدفوع للغير",
              ["التاريخ", "المستحق", "عن", "طريقة الدفع", "المبلغ", "ملاحظات"],
              [[x.date.strftime("%Y-%m-%d"), x.payee, x.get_item_type_display(), x.get_method_display(),
                x.amount, x.notes] for x in report["payouts"]],
              money_cols=(5,), total_row=["الإجمالي", "", "", "", s["payouts"], ""])

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
