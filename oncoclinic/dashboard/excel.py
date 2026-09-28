"""Excel export of the clinic statistics (same sheet style as the financial report)."""
from io import BytesIO

from openpyxl import Workbook

from billing.excel import add_sheet


def _rows(items):
    return [[r["label"], r["count"], f'{r["pct"]}%'] for r in items]


def stats_workbook(stats):
    wb = Workbook()
    wb.remove(wb.active)
    ctx = {"period": stats["period"]}
    s, rates = stats["summary"], stats["rates"]

    def na(value, suffix=""):
        return "—" if value is None else f"{value}{suffix}"

    add_sheet(wb, "الملخص", ctx, "ملخص الإحصائيات", ["البند", "القيمة"], [
        ["إجمالي المرضى المسجلين (كل الفترات)", s["patients_total"]],
        ["مرضى جدد في الفترة", s["patients_new"]],
        ["عمليات في الفترة", s["surgeries"]],
        ["زيارات تمت", rates["visits_held"]],
        ["أيام العمل (أيام بها زيارات تمت)", rates["working_days"]],
        ["متوسط الزيارات في يوم العمل", na(rates["visits_per_day"])],
        ["نسبة الحضور", na(rates["attendance_pct"], "%")],
        ["نسبة عدم الحضور", na(rates["no_show_pct"], "%")],
        ["نسبة المواعيد الملغاة", na(rates["cancelled_pct"], "%")],
        ["متوسط المرضى الجدد في الشهر", rates["new_per_month"]],
        ["متوسط العمليات في الشهر", rates["surgeries_per_month"]],
        ["نسبة المرضى الجدد الذين أجروا عملية", na(rates["surgery_conversion_pct"], "%")],
        ["متوسط الأيام من التسجيل حتى العملية (الوسيط)", na(rates["days_to_surgery"])],
    ])
    columns = ["البند", "العدد", "النسبة"]
    add_sheet(wb, "التشخيص", ctx, "المرضى الجدد حسب التشخيص", columns, _rows(stats["diagnosis"]))
    add_sheet(wb, "موقع الورم", ctx, "المرضى الجدد حسب موقع الورم", columns, _rows(stats["tumor_location"]))
    add_sheet(wb, "المركز والمدينة", ctx, "المرضى الجدد حسب المركز / المدينة", columns, _rows(stats["areas"]))
    add_sheet(wb, "الأطباء المحولون", ctx, "المرضى الجدد حسب الطبيب المحوِّل",
              ["الطبيب المحوِّل", "عدد المرضى", "النسبة", "أجروا عملية", "نسبة العمليات"],
              [[r["label"], r["count"], f'{r["pct"]}%', r["operated"], f'{r["operated_pct"]}%']
               for r in stats["referrals"]])
    p = stats["patients"]
    add_sheet(wb, "المرضى", ctx, "المرضى الجدد حسب الجنس والسن والحالة", columns,
              [["— الجنس —", "", ""], *_rows(p["by_gender"]), ["— السن —", "", ""], *_rows(p["by_age"]),
               ["— الحالة —", "", ""], *_rows(p["by_status"])])
    sg = stats["surgeries"]
    add_sheet(wb, "العمليات", ctx, "العمليات حسب النوع والجراح والنتيجة", columns,
              [["— نوع العملية —", "", ""], *_rows(sg["by_type"]), ["— الجراح الرئيسي —", "", ""],
               *_rows(sg["by_surgeon"]), ["— النتيجة —", "", ""], *_rows(sg["by_outcome"]),
               ["— المستشفى —", "", ""], *_rows(sg["by_hospital"]), ["— نوع الخدمة —", "", ""], *_rows(sg["by_service"])])
    add_sheet(wb, "الحركة", ctx, "المرضى الجدد والعمليات عبر الزمن", ["الفترة", "مرضى جدد", "عمليات"],
              [[a["label"], a["count"], b["count"]] for a, b in zip(p["trend"], sg["trend"])])

    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
