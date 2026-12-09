/* History boxes (patients.forms.PhraseTextarea): above each box a search over its list (focus = the
   whole list, most used first; type two letters = matches, any word) and the top phrases as one-tap
   buttons. A phrase that isn't on the list: type it and press Enter («＋ إضافة») — it joins the list.
   A picked phrase waits as a strip: swipe it RIGHT (or ✓) to write it into the box at the cursor,
   LEFT (or ✕) to drop it; strips still waiting when the form is saved are written in too.
   The box itself stays free text.
   On the exam sheet the lists follow the diagnosis group (#exam-sheet data-category, then the
   «sheet:category» event when a diagnosis or a template is chosen): that group's phrases first,
   then related groups, then phrases for any diagnosis, then the rest. */
(function () {
  "use strict";
  var ENDS = /[\s،,؛;:.\-]$/;
  var T = window.t || function (s) { return s; };
  var SWIPE = 70;      // px of horizontal travel that decides
  var QUICK = 6;       // one-tap buttons per box
  var MAX_RESULTS = 40;
  var GROUPED = ["present_history", "findings", "requested_tests"];  // lists that follow the diagnosis group (= patients.phrases.GROUPED_FIELDS)

  // the diagnosis group the sheet follows, and which groups are related (patients.phrases)
  var sheet = document.getElementById("exam-sheet");
  var current = sheet ? sheet.dataset.category || "" : "";
  function readJSON(id) {
    var el = document.getElementById(id);
    return el ? JSON.parse(el.textContent) : {};
  }
  var related = readJSON("phrase-related"), labels = readJSON("category-labels");

  function rank(item) {
    if (!current) return 0;
    if (item.c === current) return 0;
    if ((related[current] || []).indexOf(item.c) !== -1) return 1;
    return item.c ? 3 : 2;
  }
  function ordered(phrases) {  // stable: most used first inside each rank
    return phrases.map(function (p, i) { return { p: p, r: rank(p), i: i }; })
      .sort(function (a, b) { return a.r - b.r || a.i - b.i; })
      .map(function (x) { return x.p; });
  }

  // Arabic spelling variants and diacritics should not stop a match
  function norm(s) {
    return (s || "").toLowerCase()
      .replace(/[ً-ْٰـ]/g, "")
      .replace(/[أإآٱ]/g, "ا").replace(/ة/g, "ه").replace(/ى/g, "ي")
      .replace(/ؤ/g, "و").replace(/ئ/g, "ي")
      .replace(/\s+/g, " ").trim();
  }

  // a phrase already in the box (any fragment, same split as patients.phrases.SPLIT) is never written twice
  function alreadyIn(box, phrase) {
    var key = norm(phrase);
    return box.value.split(/[\n\r،,؛;.]+/).some(function (f) { return f.trim() && norm(f) === key; });
  }

  function insert(box, phrase) {
    if (alreadyIn(box, phrase)) return;
    var start = box.selectionStart, end = box.selectionEnd;
    if (document.activeElement !== box && start === 0 && end === 0) start = end = box.value.length;
    var before = box.value.slice(0, start), after = box.value.slice(end);
    var text = (before.trim() && !ENDS.test(before) ? "، " : "") + phrase;
    box.value = before + text + after;
    var caret = before.length + text.length;
    box.setSelectionRange(caret, caret);
    box.dispatchEvent(new Event("input", { bubbles: true }));
  }

  // open the box a picker belongs to when it sits folded or inside a closed details
  function reveal(pick) {
    var fold = pick.closest(".fold.folded");
    var opener = fold && fold.querySelector(".fold-open");
    if (opener) opener.click();
    var d = pick.closest("details");
    while (d) { d.open = true; d = d.parentElement && d.parentElement.closest("details"); }
  }

  function trayFor(pick) {
    var holder = pick.closest(".phrase-box");
    var tray = holder.querySelector(".phrase-tray");
    if (!tray) {
      tray = document.createElement("div");
      tray.className = "phrase-tray";
      tray.innerHTML = '<div class="phrase-hint"></div>';
      tray.firstChild.textContent = T("اسحبها يمين → تتكتب · شمال ← تتمسح · أو سيبها وهتتكتب مع الحفظ");
      holder.insertBefore(tray, holder.querySelector("textarea"));
    }
    return tray;
  }

  function finish(chip, keep) {
    var box = document.getElementById(chip.dataset.for);
    if (keep && box) insert(box, chip.dataset.text);
    chip.classList.add(keep ? "kept" : "dropped");
    setTimeout(function () {
      var tray = chip.parentNode;
      chip.remove();
      if (tray && !tray.querySelector(".phrase-chip")) tray.remove();
    }, 180);
  }

  function addChip(pick, text) {
    var tray = trayFor(pick);
    if ([].some.call(tray.querySelectorAll(".phrase-chip"), function (c) { return c.dataset.text === text; })) return;
    var chip = document.createElement("div");
    chip.className = "phrase-chip";
    chip.dataset.text = text;
    chip.dataset.for = pick.dataset.for;
    chip.setAttribute("role", "group");
    chip.setAttribute("aria-label", text);
    var label = document.createElement("span");
    label.className = "t";
    label.textContent = text;
    var ok = document.createElement("button");
    ok.type = "button"; ok.className = "ok"; ok.textContent = "✓"; ok.title = T("اعتماد"); ok.setAttribute("aria-label", T("اعتماد") + " " + text);
    var no = document.createElement("button");
    no.type = "button"; no.className = "no"; no.textContent = "✕"; no.title = T("مسح"); no.setAttribute("aria-label", T("مسح") + " " + text);
    ok.addEventListener("click", function () { finish(chip, true); });
    no.addEventListener("click", function () { finish(chip, false); });
    chip.append(ok, label, no);
    swipeable(chip);
    tray.appendChild(chip);
  }

  function swipeable(chip) {
    var x0 = null, dx = 0;
    chip.addEventListener("pointerdown", function (e) {
      if (e.target.closest("button")) return;
      x0 = e.clientX; dx = 0;
      chip.setPointerCapture(e.pointerId);
      chip.classList.add("moving");
    });
    chip.addEventListener("pointermove", function (e) {
      if (x0 === null) return;
      dx = e.clientX - x0;
      chip.style.transform = "translateX(" + dx + "px)";
      chip.classList.toggle("to-keep", dx > SWIPE / 2);
      chip.classList.toggle("to-drop", dx < -SWIPE / 2);
    });
    function end() {
      if (x0 === null) return;
      x0 = null;
      chip.classList.remove("moving", "to-keep", "to-drop");
      if (dx > SWIPE) finish(chip, true);         // right: approve
      else if (dx < -SWIPE) finish(chip, false);  // left: drop
      else chip.style.transform = "";
    }
    chip.addEventListener("pointerup", end);
    chip.addEventListener("pointercancel", end);
  }

  function setup(pick) {
    var wrap = pick.parentNode;
    var raw = JSON.parse(wrap.querySelector("script[type='application/json']").textContent);
    pick._phrases = raw.map(function (x) { return Array.isArray(x) ? { t: x[0], c: x[1] || "" } : { t: x, c: "" }; });
    var grouped = GROUPED.indexOf(pick.dataset.field) !== -1;

    // the most used phrases as one-tap buttons
    var quick = document.createElement("div");
    quick.className = "phrase-quick";
    wrap.insertAdjacentElement("afterend", quick);
    // draws the top phrases into a row; caption = text before the buttons (null = the «suggested for» one)
    function drawRow(row, caption, onPick) {
      row.textContent = "";
      var top = ordered(pick._phrases).slice(0, QUICK);
      if (caption === null && grouped && current && labels[current] && top.length && top[0].c === current) {
        caption = T("مقترح لـ{0}:", labels[current]);
      }
      if (caption && top.length) {
        var cap = document.createElement("span");
        cap.className = "phrase-for";
        cap.textContent = caption;
        row.appendChild(cap);
      }
      top.forEach(function (item) {
        var b = document.createElement("button");
        b.type = "button";
        b.textContent = "+ " + item.t;
        b.addEventListener("click", function () { onPick(item.t); });
        row.appendChild(b);
      });
      row.hidden = !top.length;
    }
    function drawQuick() { drawRow(quick, null, function (t) { addChip(pick, t); }); }
    drawQuick();
    document.addEventListener("sheet:category", drawQuick);

    // the next-step row under the findings: the requested-tests phrases, written into «الفحوصات المطلوبة»
    var next = pick.dataset.field === "requested_tests" && document.getElementById("next-step");
    if (next) {
      var drawNext = function () {
        drawRow(next, T("الخطوة الجاية:"), function (t) { addChip(pick, t); reveal(pick); });
      };
      drawNext();
      document.addEventListener("sheet:category", drawNext);
    }

    var list = document.createElement("div");
    list.className = "dx-list";
    list.setAttribute("role", "listbox");
    list.hidden = true;
    wrap.appendChild(list);
    pick.setAttribute("role", "combobox");
    pick.setAttribute("aria-expanded", "false");
    var options = [], active = -1;

    function option(text, cls, onPick) {
      var div = document.createElement("div");
      div.className = "dx-opt" + (cls ? " " + cls : "");
      div.setAttribute("role", "option");
      div.textContent = text;
      div.addEventListener("mousedown", function (e) { e.preventDefault(); onPick(); });
      list.appendChild(div);
      options.push({ el: div, pick: onPick });
    }

    function render() {
      list.textContent = "";
      options = []; active = -1;
      var typed = pick.value.trim(), q = norm(typed), words = q ? q.split(" ") : [];
      var found = ordered(pick._phrases).map(function (item) { return item.t; }).filter(function (t) {
        var key = norm(t);
        return words.every(function (w) { return key.indexOf(w) !== -1; });
      });
      var exact = found.some(function (t) { return norm(t) === q; });
      found.slice(0, MAX_RESULTS).forEach(function (t) { option(t, "", function () { choose(t); }); });
      if (typed.length >= 2 && !exact) option(T("＋ إضافة «{0}» للقائمة", typed), "add", function () { addNew(typed); });
      if (!options.length) {
        var note = document.createElement("div");
        note.className = "dx-note";
        note.textContent = T("القائمة فاضية · اكتب العبارة ودوس Enter تتضاف");
        list.appendChild(note);
      }
      if (typed && options.length) setActive(0);
      list.hidden = false;
      pick.setAttribute("aria-expanded", "true");
    }

    function setActive(i) {
      if (active >= 0 && options[active]) options[active].el.classList.remove("on");
      active = i;
      if (active >= 0 && options[active]) {
        options[active].el.classList.add("on");
        options[active].el.scrollIntoView({ block: "nearest" });
      }
    }

    function close() { list.hidden = true; pick.setAttribute("aria-expanded", "false"); setActive(-1); }

    function choose(text) {
      addChip(pick, text);
      pick.value = "";
      close();
    }

    // a new phrase: saved to the list now (patients:phrase-add), then waits as a strip
    function addNew(text) {
      var token = pick.form && pick.form.querySelector("input[name=csrfmiddlewaretoken]");
      var body = new URLSearchParams({ field: pick.dataset.field, text: text, category: grouped ? current : "" });
      pick.value = "";
      close();
      fetch(pick.dataset.addUrl, {
        method: "POST", body: body, credentials: "same-origin",
        headers: { "X-CSRFToken": token ? token.value : "" },
      }).then(function (r) { return r.json(); }).then(function (data) {
        if (!data.text) { window.alert(data.error || T("ماتحفظتش العبارة")); return; }
        document.querySelectorAll('input.phrase-pick[data-field="' + pick.dataset.field + '"]').forEach(function (other) {
          if (other._phrases && !other._phrases.some(function (p) { return p.t === data.text; })) {
            other._phrases.push({ t: data.text, c: data.category || "" });
          }
        });
        addChip(pick, data.text);
      }).catch(function () { window.alert(T("ماتحفظتش العبارة، جرّب تاني")); });
    }

    pick.addEventListener("focus", render);
    pick.addEventListener("input", render);
    pick.addEventListener("blur", function () { setTimeout(close, 120); });
    pick.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (list.hidden) { render(); return; }
        if (options.length) setActive((active + (e.key === "ArrowDown" ? 1 : -1) + options.length) % options.length);
      } else if (e.key === "Enter") {
        e.preventDefault();  // never submits the sheet
        if (active >= 0 && options[active]) options[active].pick();
        else if (pick.value.trim().length >= 2) addNew(pick.value.trim());
      } else if (e.key === "Escape" && !list.hidden) {
        e.preventDefault();
        close();
      }
    });
  }

  // saving keeps the phrases still waiting (picking one is enough; only a left swipe / ✕ drops it)
  document.addEventListener("submit", function (e) {
    e.target.querySelectorAll(".phrase-chip").forEach(function (chip) {
      var box = document.getElementById(chip.dataset.for);
      if (box) insert(box, chip.dataset.text);
      chip.remove();
    });
  }, true);

  // a diagnosis or a template chosen on the sheet: its group leads the lists from now on
  document.addEventListener("sheet:category", function (e) {
    if (e.detail && e.detail.code) current = e.detail.code;
  }, true);

  function init() { document.querySelectorAll("input.phrase-pick").forEach(setup); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
