"""Record the Arabic tutorial videos (one per role) from the running system.

    venv\\Scripts\\python.exe tools\\tutorial_video.py

- Uses a brand-new demo database in tools/tutorial_work/ (fictional patients only): the clinic's
  real database, passwords and files are never touched.
- Starts the system on port 8765, drives Microsoft Edge with Playwright and records WebM videos
  with on-screen Arabic captions into docs/video/.
Requires: pip install playwright && python -m playwright install ffmpeg  (Edge is already on Windows)
"""
import base64
import os
import shutil
import struct
import subprocess
import sys
import time
import zlib
from datetime import date, timedelta
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "oncoclinic"
PYTHON = ROOT / "venv" / "Scripts" / "python.exe"
WORK = ROOT / "tools" / "tutorial_work"
OUT = ROOT / "docs" / "video"
PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"
DEMO_PASSWORD = "qutb-demo-2026"  # demo accounts from dashboard/management/commands/seed_demo.py

READ = 3.6   # seconds a caption stays before the next action
SHORT = 1.4

ENV = {
    **os.environ,
    "DJANGO_DB_PATH": str(WORK / "db.sqlite3"),
    "DJANGO_MEDIA_ROOT": str(WORK / "media"),
    "DJANGO_ALLOWED_HOSTS": "127.0.0.1,localhost",
    "PYTHONIOENCODING": "utf-8",
}


# --- demo environment ------------------------------------------------------------------------

def manage(*args, debug=False):
    env = {**ENV, "DJANGO_DEBUG": "1" if debug else "0"}
    subprocess.run([str(PYTHON), "manage.py", *args], cwd=APP, env=env, check=True,
                   stdout=subprocess.DEVNULL)


def prepare_database():
    if WORK.exists():
        shutil.rmtree(WORK)
    (WORK / "media").mkdir(parents=True)
    manage("migrate", "--noinput")
    manage("seed_demo", debug=True)
    manage("collectstatic", "--noinput")


def sample_png(path, width=480, height=320):
    """A simple 'lab report' picture for the upload demo (no image library needed)."""
    rows = []
    for y in range(height):
        row = bytearray([0])
        for x in range(width):
            line = (y % 28 == 0 and 40 < x < width - 40 and y > 40)
            header = y < 34
            r, g, b = (90, 62, 142) if header else ((170, 170, 185) if line else (250, 250, 252))
            row += bytes((r, g, b))
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 9)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", raw) + chunk(b"IEND", b"")
    path.write_bytes(png)
    return path


def start_server():
    server = subprocess.Popen(
        [str(PYTHON), "manage.py", "runserver", f"127.0.0.1:{PORT}", "--noreload"],
        cwd=APP, env={**ENV, "DJANGO_DEBUG": "0"},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    time.sleep(4)
    return server


# --- on-screen captions ------------------------------------------------------------------------

OVERLAY_JS = """
([text, title]) => {
  let box = document.getElementById('tutorial-caption');
  if (!box) {
    box = document.createElement('div');
    box.id = 'tutorial-caption';
    box.style.cssText = 'position:fixed;left:0;right:0;bottom:0;z-index:2147483647;direction:rtl;pointer-events:none;'
      + 'background:rgba(24,18,40,.92);color:#fff;font:600 25px/1.6 "IBM Plex Sans Arabic","Segoe UI",Tahoma,sans-serif;'
      + 'padding:16px 40px 20px;text-align:center;box-shadow:0 -6px 24px rgba(0,0,0,.25)';
    document.body.appendChild(box);
    document.body.style.paddingBottom = '140px';  // page content can scroll above the caption
  }
  box.innerHTML = (title ? '<div style="font-size:15px;opacity:.7;margin-bottom:2px">' + title + '</div>' : '') + text;
}
"""

CARD_JS = """
([title, subtitle]) => {
  const old = document.getElementById('tutorial-card'); if (old) old.remove();
  const card = document.createElement('div');
  card.id = 'tutorial-card';
  card.style.cssText = 'position:fixed;inset:0;z-index:2147483647;display:flex;flex-direction:column;gap:14px;'
    + 'align-items:center;justify-content:center;background:#5A3E8E;color:#fff;direction:rtl;text-align:center;'
    + 'font-family:"IBM Plex Sans Arabic","Segoe UI",Tahoma,sans-serif;padding:40px';
  card.innerHTML = '<div style="font-size:22px;opacity:.8">عيادة قطب للأورام · Qutb Onco Clinic</div>'
    + '<div style="font-size:46px;font-weight:700">' + title + '</div>'
    + '<div style="font-size:24px;opacity:.9;max-width:900px;line-height:1.7">' + subtitle + '</div>';
  document.body.appendChild(card);
}
"""

HIGHLIGHT_JS = """
(el) => {
  el.scrollIntoView({block: 'center', behavior: 'instant'});
  window.scrollBy(0, 60);  // keep it clear of the caption bar
  el.style.outline = '4px solid #F5B400';
  el.style.outlineOffset = '3px';
  el.style.transition = 'outline-color .3s';
  setTimeout(() => { el.style.outline = ''; }, 2600);
}
"""


class Tour:
    def __init__(self, page, chapter):
        self.page = page
        self.chapter = chapter

    def say(self, text, wait=READ):
        self.page.evaluate(OVERLAY_JS, [text, self.chapter])
        time.sleep(wait)

    def card(self, title, subtitle, wait=4.5):
        self.page.evaluate(CARD_JS, [title, subtitle])
        time.sleep(wait)
        self.page.evaluate("() => { const c = document.getElementById('tutorial-card'); if (c) c.remove(); }")

    def go(self, path):
        self.page.goto(BASE + path)
        self.page.wait_for_load_state("networkidle")

    def show(self, selector, text=None, wait=READ):
        el = self.page.locator(selector).first
        el.wait_for()
        el.evaluate(HIGHLIGHT_JS)
        if text:
            self.say(text, wait)
        else:
            time.sleep(SHORT)
        return el

    def type(self, selector, value):
        el = self.show(selector)
        el.fill("")
        el.type(value, delay=45)

    def pick(self, selector, **option):
        self.show(selector)
        self.page.locator(selector).first.select_option(**option)
        time.sleep(0.6)

    def submit(self, selector="form.stack button[type=submit]"):
        self.show(selector)
        with self.page.expect_navigation():
            self.page.locator(selector).first.click()
        self.page.wait_for_load_state("networkidle")

    def login(self, username, role_name):
        self.go("/login/")
        self.say(f"الدخول بحساب {role_name}: اكتب اسم المستخدم وكلمة المرور ثم «دخول»")
        self.type("input[name=username]", username)
        self.type("input[name=password]", DEMO_PASSWORD)
        self.submit()


# --- the three videos ----------------------------------------------------------------------------

def reception_video(t, state):
    t.card("شرح البرنامج: الاستقبال",
           "تسجيل المرضى · حجز المواعيد · حركة العيادة · تذكير المرضى على واتساب")
    t.login("reception", "الاستقبال")
    t.say("لوحة التحكم: مواعيد النهارده، ومين في الانتظار، ومين مع الدكتور، والمتأخرين")
    t.show(".visit select[name=status]", "لما المريض يوصل غيّر حالة موعده لـ «حضر - في الانتظار» من هنا")
    sel = t.page.locator(".visit select[name=status]").nth(4)
    with t.page.expect_navigation():
        sel.select_option("CHECKED_IN")
    t.page.wait_for_load_state("networkidle")
    t.show(".box.hot", "المريض دخل «غرفة الانتظار» والبرنامج بيحسب هو مستني بقاله كام دقيقة")

    t.go("/patients/new/")
    t.say("تسجيل مريض جديد: رقم الملف بيتعمل لوحده (السنة - الشهر - مسلسل)")
    t.type("input[name=full_name]", "هدى عبد الحميد سالم")
    t.type("input[name=national_id]", "28503151234567")
    t.show("input[name=birth_date]")
    t.page.fill("input[name=birth_date]", "1985-03-15")
    t.pick("select[name=gender]", value="F")
    t.type("input[name=phone]", "01098765432")
    t.say("المركز والطبيب المحوِّل: اختار من الاقتراحات عشان الإحصائيات تبقى مظبوطة", SHORT + 1)
    t.type("input[name=area]", "الواسطى")
    t.type("input[name=referring_doctor]", "د. كمال رزق")
    t.say("التشخيص من القايمة المنسدلة المتقسّمة حسب العضو")
    t.pick("select[name=tumor_type]", value="كتلة بالثدي تحت التقييم - Breast mass (under evaluation)")
    t.page.locator("input[name=upload_files]").set_input_files(str(state["sample"]))
    t.show("select[name=upload_type]", "ولو المريض جايب تحاليل أو أشعة ارفعها هنا مع التسجيل")
    t.submit()
    state["patient_url"] = t.page.url
    state["patient_id"] = t.page.url.rstrip("/").split("/")[-1].split("?")[0]
    t.say("ده ملف المريض: رقم الملف والتليفون فوق، والتابات تحت")

    t.go(f"/followups/new/?patient={state['patient_id']}")
    t.say("حجز موعد: المريض متحدد لوحده، اختار الدكتور والميعاد")
    t.pick("select[name=doctor]", index=1)
    tomorrow = date.today() + timedelta(days=1)
    t.show("input[name=scheduled_at]")
    t.page.fill("input[name=scheduled_at]", f"{tomorrow:%Y-%m-%d}T11:30")
    t.submit()
    t.say("الموعد اتحجز. ده جدول اليوم، وفيه كمان عرض أسبوعي")
    t.go("/followups/?view=week")
    t.say("العرض الأسبوعي: الأسبوع بيبدأ السبت، وكل موعد عليه رقم الملف والتليفون")

    t.go("/followups/reminders/")
    t.say("تذكيرات المواعيد: مواعيد بكرة ومعاها رسالة جاهزة")
    t.show("details summary", "«نص الرسالة» تشوف فيه التذكير قبل ما تبعته")
    t.page.locator("details").first.evaluate("d => d.open = true")
    time.sleep(SHORT)
    t.show("button.btn.primary", "زرار «واتساب» بيفتح محادثة المريض والرسالة مكتوبة، تدوس إرسال وخلاص")
    t.card("خلصنا جزء الاستقبال", "تذكّر: غيّر كلمة المرور من «تغيير كلمة المرور» فوق جنب اسمك")


def doctor_video(t, state):
    t.card("شرح البرنامج: الطبيب",
           "ورقة الكشف · التشخيص وبيانات الورم · الروشتة · العمليات والإقرار · خطة المتابعة · الإحصائيات")
    t.login("dr_demo", "الطبيب")
    t.go(state["patient_url"].replace(BASE, ""))
    t.say("أول ما الدكتور يفتح ملف المريض بتفتح «ورقة الكشف»")
    t.pick("#tpl-pick", label="كشف الثدي")
    t.show("#tpl-apply", "اختار قالب الكشف ودوس «اكتب القالب» عشان يكتبلك النقط")
    t.page.click("#tpl-apply")
    time.sleep(SHORT)
    t.show("textarea[name=present_history]", "1- التاريخ المرضي: القالب اتكتب، والدكتور يكمّل مكان النقط")
    t.show("textarea[name=findings]", "2- الفحص السريري: بيتحفظ ككشف جديد بتاريخ النهارده واسم الدكتور")
    t.page.locator("textarea[name=findings]").press("Control+Home")
    t.page.locator("textarea[name=findings]").type("كتلة 2.5 سم بالربع العلوي الخارجي للثدي الأيسر، متحركة، الغدد الإبطية غير مجسوسة.\n", delay=25)
    t.pick("select[name=tumor_type]", value="سرطان الثدي - Breast carcinoma")
    t.type("input[name=tumor_stage]", "IIA")
    t.show("details.onco summary", "بيانات الورم المنظّمة: TNM والباثولوجي والمستقبلات")
    t.page.locator("details.onco").evaluate("d => d.open = true")
    t.pick("select[name=tnm_basis]", value="c")
    t.pick("select[name=tnm_t]", value="T2")
    t.pick("select[name=tnm_n]", value="N0")
    t.pick("select[name=tnm_m]", value="M0")
    t.pick("select[name=er_status]", value="POS")
    t.pick("select[name=pr_status]", value="POS")
    t.pick("select[name=her2_status]", value="NEG")
    t.submit("#exam-sheet button[type=submit]")
    t.say("اتحفظت ورقة الكشف، والكشف ظهر في «الكشوفات السابقة»")

    t.show("#labs", "3- التحاليل والأشعات: اللي رفعها الاستقبال ظاهرة هنا، وتقدر ترفع غيرها أو تلصق صورة من واتساب ويب")
    t.show("#rx", "4- الروشتة")
    with t.page.expect_navigation():
        t.page.locator("a[href*='prescriptions/new']").first.click()
    t.say("اكتب اسم الدواء واختاره من القايمة: الجرعة والمدة بتتكتب لوحدها وتتعدّل")
    t.type("input[name='items-0-drug_name']", "Augmentin 1 g أقراص")
    t.page.locator("input[name='items-0-drug_name']").press("Tab")
    time.sleep(SHORT)
    t.type("input[name='items-1-drug_name']", "Cataflam 50 mg أقراص")
    t.page.locator("input[name='items-1-drug_name']").press("Tab")
    t.type("textarea[name=notes]", "المتابعة بعد أسبوع ومعاكي نتيجة العينة")
    t.submit()
    t.say("الروشتة جاهزة للطباعة على ورق A5 عليه اسم العيادة، وفيه زرار «تكرار» للمرة الجاية")

    t.go(f"/surgeries/new/?patient={state['patient_id']}")
    t.say("تسجيل عملية: النوع والميعاد والتخدير والفريق الجراحي")
    t.pick("select[name=surgery_type]", index=1)
    t.show("input[name=date]")
    t.page.fill("input[name=date]", f"{date.today() + timedelta(days=5):%Y-%m-%d}T09:00")
    t.type("input[name=duration_minutes]", "150")
    t.pick("select[name=anesthesia_type]", value="GENERAL")
    t.type("input[name=anesthesiologist]", "د. سامي نبيل")
    t.page.locator("input[name=assistant_surgeons]").nth(1).check()
    t.submit()
    state["surgery_id"] = t.page.url.rstrip("/").split("/")[-1]
    t.say("صفحة العملية: فيه تنبيه إن إقرار الموافقة لسه متوقّعش")
    with t.page.expect_navigation():
        t.page.locator("a[href$='/consent/']").first.click()
    t.say("إقرار الموافقة جاهز ببيانات المريض والعملية، يتطبع ويتوقّع")
    t.show("input[name=consent_witness]", "بعد التوقيع اكتب اسم الشاهد وعلّم «وقّع المريض»")
    t.page.fill("input[name=consent_witness]", "أحمد علي")
    t.page.check("input[name=signed]")
    t.submit("form.no-print button[type=submit]")

    t.go(f"/followups/plan/{state['surgery_id']}/")
    t.say("خطة المتابعة بعد العملية: اختار البروتوكول وشوف المواعيد قبل الحجز")
    t.show("table", "الجمعة بتتنقل للسبت، ومعاد متابعة الجرح بعد 10 أيام")
    t.submit("button[name=action][value=create]")
    t.say("المواعيد كلها اتحجزت مرة واحدة ومربوطة بالعملية")

    t.go("/statistics/?period=all")
    t.say("الإحصائيات: عدد المرضى والعمليات، والتشخيص، والمراكز، والأطباء المحوّلين، ومعدلات العيادة")
    t.show(".rates", "معدلات العيادة: الحضور وعدم الحضور ونسبة التحويل لعملية")
    t.card("خلصنا جزء الطبيب", "كل حاجة بتتسجّل باسم الدكتور وتاريخها")


def accounts_video(t, state):
    t.card("شرح البرنامج: الفواتير والحسابات",
           "فاتورة العملية · الدفعات · صافي الربح · المصروفات · مستحقات الغير")
    t.login("accountant", "المحاسب")
    t.go(f"/billing/new/?surgery={state['surgery_id']}")
    t.say("فاتورة العملية: سعر العملية وأسماء طبيب التخدير والمساعدين بيتكتبوا لوحدهم")
    t.type("input[name='items-1-unit_price']", "5000")
    t.type("input[name='items-2-unit_price']", "3000")
    t.show("#grand-total", "الإجمالي بيتحسب وإنت بتكتب، والسطور الفاضية مش بتتسجّل")
    t.submit()
    t.say("الفاتورة اتصدرت، وفيها «توزيع المبلغ»: كام لكل حد وكام صافي العيادة")
    t.show("form[action$='/payments/'] input[name=amount]", "تسجيل دفعة جزئية")
    t.page.fill("form[action$='/payments/'] input[name=amount]", "20000")
    t.submit("form[action$='/payments/'] button[type=submit]")
    t.say("الحالة بقت «مدفوع جزئيًا» والمتبقي ظاهر")

    t.go("/billing/expenses/new/")
    t.say("المصروفات: إيجار ومرتبات وكهربا وغيرها")
    t.pick("select[name=category]", value="RENT")
    t.type("input[name=description]", "إيجار العيادة")
    t.type("input[name=amount]", "6000")
    t.submit()
    t.go("/billing/payees/")
    t.say("مستحقات الغير: المستحق لكل طبيب وشركة، واللي اتدفع، والباقي")
    with t.page.expect_navigation():
        t.page.locator("a.btn.sm[href*='payee=']").first.click()
    t.say("زرار «دفع» بيجهّز الدفعة بالاسم والمبلغ الباقي")
    t.submit()
    t.go("/billing/reports/")
    t.show(".profit", "التقرير المالي: المحصَّل − المدفوع للغير − المصروفات = صافي الربح", READ + 1)
    t.show("a[href*='excel']", "وتقدر تنزّل التقرير كله Excel")
    t.card("خلصنا جزء الحسابات", "الحسابات والتقارير بتظهر للمدير والمحاسب بس")


def record(browser, name, chapter, scene, state):
    context = browser.new_context(
        viewport={"width": 1280, "height": 720}, locale="ar-EG",
        record_video_dir=str(WORK / "raw"), record_video_size={"width": 1280, "height": 720},
    )
    page = context.new_page()
    page.set_default_timeout(15000)
    try:
        page.goto(BASE + "/login/")
        scene(Tour(page, chapter), state)
    finally:
        video = page.video
        context.close()
        target = OUT / f"{name}.webm"
        video.save_as(str(target))
        print("saved", target)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    prepare_database()
    state = {"sample": sample_png(WORK / "lab-report.png")}
    server = start_server()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", headless=True)
            record(browser, "1-الاستقبال", "الاستقبال", reception_video, state)
            record(browser, "2-الطبيب", "الطبيب", doctor_video, state)
            record(browser, "3-الحسابات", "الحسابات", accounts_video, state)
            browser.close()
    finally:
        server.terminate()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
