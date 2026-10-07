/* History boxes (patients.forms.PhraseTextarea): a phrase picked from the dropdown waits as a strip
   under it: swipe it RIGHT (or ✓) to write it into the box at the cursor, LEFT (or ✕) to drop it;
   strips still waiting when the form is saved are written in too.
   The box itself stays free text. */
(function () {
  "use strict";
  var ENDS = /[\s،,؛;:.\-]$/;
  var SWIPE = 70;  // px of horizontal travel that decides

  function insert(box, phrase) {
    var start = box.selectionStart, end = box.selectionEnd;
    if (document.activeElement !== box && start === 0 && end === 0) start = end = box.value.length;
    var before = box.value.slice(0, start), after = box.value.slice(end);
    var text = (before.trim() && !ENDS.test(before) ? "، " : "") + phrase;
    box.value = before + text + after;
    var caret = before.length + text.length;
    box.setSelectionRange(caret, caret);
    box.dispatchEvent(new Event("input", { bubbles: true }));
  }

  function trayFor(pick) {
    var tray = pick.parentNode.querySelector(".phrase-tray");
    if (!tray) {
      tray = document.createElement("div");
      tray.className = "phrase-tray";
      tray.innerHTML = '<div class="phrase-hint">العبارة بتتحفظ مع الحفظ · اسحبها يمين → تتكتب دلوقتي · شمال ← تتمسح</div>';
      pick.insertAdjacentElement("afterend", tray);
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
    ok.type = "button"; ok.className = "ok"; ok.textContent = "✓"; ok.title = "اعتماد"; ok.setAttribute("aria-label", "اعتماد " + text);
    var no = document.createElement("button");
    no.type = "button"; no.className = "no"; no.textContent = "✕"; no.title = "مسح"; no.setAttribute("aria-label", "مسح " + text);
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

  // «＋ عبارة جديدة للقائمة…»: saved to the list now (patients:phrase-add), then waits as a strip
  function addNew(pick) {
    pick.value = "";
    var text = (window.prompt("اكتب العبارة الجديدة: هتتضاف للقائمة وتقدر تختارها بعد كده") || "").trim();
    if (!text) return;
    var token = pick.form && pick.form.querySelector("input[name=csrfmiddlewaretoken]");
    var body = new URLSearchParams({ field: pick.dataset.field, text: text });
    fetch(pick.dataset.addUrl, {
      method: "POST", body: body, credentials: "same-origin",
      headers: { "X-CSRFToken": token ? token.value : "" },
    }).then(function (r) { return r.json(); }).then(function (data) {
      if (!data.text) { window.alert(data.error || "ماتحفظتش العبارة"); return; }
      document.querySelectorAll('select.phrase-pick[data-field="' + pick.dataset.field + '"]').forEach(function (s) {
        if (![].some.call(s.options, function (o) { return o.value === data.text; })) {
          var opt = new Option(data.text, data.text);
          s.insertBefore(opt, s.querySelector('option[value="__new__"]'));
        }
      });
      addChip(pick, data.text);
    }).catch(function () { window.alert("ماتحفظتش العبارة، جرّب تاني"); });
  }

  document.addEventListener("change", function (e) {
    var pick = e.target.closest && e.target.closest("select.phrase-pick");
    if (!pick || !pick.value) return;
    if (pick.value === "__new__") { addNew(pick); return; }
    addChip(pick, pick.value);
    pick.value = "";
  });

  // saving keeps the phrases still waiting (picking one is enough; only a left swipe / ✕ drops it)
  document.addEventListener("submit", function (e) {
    e.target.querySelectorAll(".phrase-chip").forEach(function (chip) {
      var box = document.getElementById(chip.dataset.for);
      if (box) insert(box, chip.dataset.text);
      chip.remove();
    });
  }, true);
})();
