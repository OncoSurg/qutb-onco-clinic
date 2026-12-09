/* Exam templates as answer buttons (window.TemplateRows.apply(box, text), used by «اكتب القالب").
   A template line may hold slots:
     «…»            a yes/no question: «لا» / «نعم» (always written in Arabic) or type an answer
     «[a|b|c]»      tap one of the choices or type an answer
     «[#a|b|c]»     a number + unit (durations): type the number, tap a unit → «3 شهور»
     «[_]»          a typed value only (sizes, readings, places): type it, Enter writes it
   Lines without slots are written into the box at once. Each line with slots becomes
   a row in a panel just above the box: an answer fills the row's first open slot, and once no slot
   is left the finished line is written into the box on its own line. A row never answered is never
   written (no «…» blanks get saved). «قفل الأسئلة» drops the panel; applying another template adds
   its rows to the same panel. */
(function () {
  "use strict";
  var T = window.t || function (s) { return s; };
  var SLOT = /\[(#?[^\[\]|#]+(?:\|[^\[\]|]+)+)\]|\[_\]|…/;
  var YES_NO = ["لا", "نعم"];  // the written words stay Arabic; only the buttons follow the language
  var SLOTS = new RegExp(SLOT.source, "g");

  function hasSlot(line) { return SLOT.test(line); }

  function changed(box) {
    box.dispatchEvent(new Event("input", { bubbles: true }));
  }

  function writeLine(box, line) {
    var current = box.value.replace(/\s+$/, "");
    box.value = current ? current + "\n" + line : line;
    changed(box);
  }

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function button(cls, text, onClick) {
    var b = el("button", cls, text);
    b.type = "button";
    b.addEventListener("click", onClick);
    return b;
  }

  // the panel above a box: reused while it is on the page
  function panelFor(box) {
    var panel = box._tplRows;
    if (panel && panel.isConnected) return panel;
    panel = el("div", "tpl-rows");
    var head = el("div", "tpl-rows-head");
    head.appendChild(button("tpl-close", T("قفل الأسئلة"), function () {
      panel.remove();
      box._tplRows = null;
    }));
    panel.appendChild(head);
    box.parentNode.insertBefore(panel, box);
    box._tplRows = panel;
    return panel;
  }

  function addRow(panel, box, line) {
    var row = el("div", "tpl-row");
    var text = line;

    function done() {
      row.remove();
      if (!panel.querySelector(".tpl-row")) {
        panel.remove();
        box._tplRows = null;
      }
    }

    function answer(value) {
      value = (value || "").trim();
      if (!value) return;
      // replace only the first open slot (a function keeps «$» in the answer literal)
      text = text.replace(SLOT, function () { return value; });
      if (hasSlot(text)) render();
      else { writeLine(box, text); done(); }
    }

    function render() {
      row.textContent = "";
      var match = SLOT.exec(text);
      var shown = el("div", "tpl-line");
      // the open slot is marked; later slots show as «…» until their turn
      shown.appendChild(document.createTextNode(text.slice(0, match.index)));
      shown.appendChild(el("mark", "", "…"));
      shown.appendChild(document.createTextNode(text.slice(match.index + match[0].length).replace(SLOTS, "…")));
      row.appendChild(shown);

      var answers = el("div", "tpl-answers");
      var spec = match[1] || "";
      var number = spec.charAt(0) === "#";
      var typed = el("input", "tpl-type");
      typed.type = "text";
      typed.setAttribute("enterkeyhint", "done");

      function refocus() {  // keep typing in the same row while it still has slots
        if (!row.isConnected) return;
        var next = row.querySelector(".tpl-type");
        if (next) next.focus();
      }

      if (number) {
        // number + unit: the unit alone would say nothing («المدة: شهور»)
        typed.className = "tpl-type tpl-num";
        typed.setAttribute("inputmode", "numeric");
        typed.placeholder = "#";
        answers.appendChild(typed);
        spec.slice(1).split("|").forEach(function (unit) {
          unit = unit.trim();
          if (!unit) return;
          answers.appendChild(button("tpl-choice", unit, function () {
            var n = typed.value.trim();
            if (!n) { typed.focus(); return; }
            answer(n + " " + unit);
            refocus();
          }));
        });
        typed.addEventListener("keydown", function (e) {
          if (e.key === "Enter") e.preventDefault();  // a number needs its unit
        });
      } else {
        var choices = [];
        if (spec) choices = spec.split("|").map(function (c) { return { label: c.trim(), value: c.trim() }; });
        else if (match[0] === "…") choices = YES_NO.map(function (c) { return { label: T(c), value: c }; });
        // «[_]»: no buttons, the box only
        choices.forEach(function (c) {
          if (c.value) answers.appendChild(button("tpl-choice", c.label, function () { answer(c.value); }));
        });
        typed.placeholder = T("اكتب…");
        typed.addEventListener("keydown", function (e) {
          if (e.key !== "Enter") return;
          e.preventDefault();
          answer(typed.value);
          refocus();
        });
        answers.appendChild(typed);
      }
      var drop = button("tpl-drop", "✕", done);
      drop.setAttribute("aria-label", T("شيل السؤال"));
      drop.title = T("شيل السؤال");
      answers.appendChild(drop);
      row.appendChild(answers);
    }

    render();
    panel.appendChild(row);
  }

  function apply(box, text) {
    if (!box || !text) return;
    var lines = text.split(/\r?\n/);
    var plain = lines.filter(function (l) { return l.trim() && !hasSlot(l); });
    var asked = lines.filter(function (l) { return l.trim() && hasSlot(l); });
    if (plain.length) {
      var current = box.value.trim();
      var block = plain.join("\n");
      box.value = current ? current + "\n\n" + block : block;
      changed(box);
    }
    if (!asked.length) return;
    var panel = panelFor(box);
    asked.forEach(function (line) { addRow(panel, box, line.trim()); });
  }

  window.TemplateRows = { apply: apply };
})();
