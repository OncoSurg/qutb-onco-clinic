/* Searchable diagnosis list for oncoclinic_core.forms.DiagnosisInput.
   - Focus an empty box: the whole list, grouped by organ.
   - Type two letters or more (Arabic or English, any word, any order): matching diagnoses.
   - Arrow keys + Enter, or click, to pick. A new diagnosis: «＋ إضافة» at the end of the list (it is
     kept as written and joins the list on save). Enter never submits the form. */
(function () {
  "use strict";
  var MIN_CHARS = 2, MAX_RESULTS = 40;

  // Arabic spelling variants and diacritics should not stop a match
  function norm(s) {
    return (s || "").toLowerCase()
      .replace(/[ً-ْٰـ]/g, "")
      .replace(/[أإآٱ]/g, "ا").replace(/ة/g, "ه").replace(/ى/g, "ي")
      .replace(/ؤ/g, "و").replace(/ئ/g, "ي")
      .replace(/\s+/g, " ").trim();
  }

  // The side written into a diagnosis («Rt cancer breast», «ورم بالثدي الشمال») goes to its own field
  var SIDES = [
    ["BILATERAL", /(^|[^a-z])(bilateral|both)([^a-z]|$)|الناحيتين|الجهتين/],
    ["RIGHT", /(^|[^a-z])(rt|right)([^a-z]|$)|يمين|اليمنى|الايمن|الأيمن/],
    ["LEFT", /(^|[^a-z])(lt|left)([^a-z]|$)|شمال|اليسرى|الايسر|الأيسر|يسار/],
  ];
  function sideOf(text) {
    var t = (text || "").toLowerCase();
    for (var i = 0; i < SIDES.length; i++) if (SIDES[i][1].test(t)) return SIDES[i][0];
    return "";
  }

  // words that say nothing about which diagnosis it is, and short forms written in the clinic
  var SKIP = { rt: 1, lt: 1, right: 1, left: 1, bilateral: 1, sp: 1, of: 1, the: 1, and: 1, with: 1,
               "يمين": 1, "شمال": 1, "الشمال": 1, "اليمين": 1 };
  var EXPAND = { ca: "cancer carcinoma", cancer: "cancer carcinoma", carcinoma: "cancer carcinoma",
                 piles: "hemorrhoids", haemorrhoids: "hemorrhoids" };
  function words(text) {
    var out = [];
    norm(text).replace(/[+.,()\/\-]/g, " ").split(" ").forEach(function (w) {
      if (!w || SKIP[w] || w.length < 2) return;
      (EXPAND[w] || w).split(" ").forEach(function (x) { out.push(x); });
    });
    return out;
  }
  // a small typo (papiollary, volvolus, abcess) still counts as the word
  function near(a, b) {
    if (a === b) return true;
    if (a.length < 5 || Math.abs(a.length - b.length) > 2) return false;
    var prev = [], cur, i, j;
    for (j = 0; j <= b.length; j++) prev.push(j);
    for (i = 1; i <= a.length; i++) {
      cur = [i];
      for (j = 1; j <= b.length; j++) {
        cur.push(Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1)));
      }
      prev = cur;
    }
    return prev[b.length] <= (a.length >= 8 ? 2 : 1);
  }

  // English users see the English half of «عربي - English» names (the stored name stays whole)
  var t = window.t || function (s) { return s; };
  function shown(name) {
    if (!window.UI_EN || name.indexOf(" - ") === -1) return name;
    var tail = name.slice(name.lastIndexOf(" - ") + 3).trim();
    return /^[ -~]+$/.test(tail) && tail ? tail : name;
  }

  function setup(box) {
    var input = box.querySelector("input");
    var groups = JSON.parse(box.querySelector("script[type='application/json']").textContent);
    var prefer = input.dataset.prefer;  // reception's general diagnosis: that group first
    if (prefer) groups.sort(function (a, b) { return (b.group === prefer) - (a.group === prefer); });
    var all = [];
    groups.forEach(function (g) {
      g.items.forEach(function (name) { all.push({ name: name, group: g.group, gs: g.gs, code: g.code, key: " " + norm(name) }); });
    });

    var list = document.createElement("div");
    list.className = "dx-list";
    list.id = input.id + "-list";
    list.setAttribute("role", "listbox");
    list.hidden = true;
    box.appendChild(list);
    input.setAttribute("role", "combobox");
    input.setAttribute("aria-autocomplete", "list");
    input.setAttribute("aria-controls", list.id);
    input.setAttribute("aria-expanded", "false");

    var options = [], active = -1;
    all.forEach(function (item) { item.words = words(item.name); });

    // typed freely: the closest diagnosis in the list (half the meaningful words or more)
    function closest(text) {
      var seen = {}, best = null, bestScore = 0;
      var typed = words(text).filter(function (w) { return seen[w] ? false : (seen[w] = true); });
      if (!typed.length) return null;
      all.forEach(function (item) {
        if (item.code === "OTHER") return;  // «أخرى» holds what was typed before, misspellings too
        var hits = typed.filter(function (w) {
          return item.words.some(function (x) { return near(w, x); });
        }).length;
        var score = hits / typed.length - item.words.length / 1000;  // ties: the shorter name
        if (hits && score > bestScore) { best = item; bestScore = score; }
      });
      return bestScore >= 0.5 ? best : null;
    }

    var hint = document.createElement("div");
    hint.className = "dx-hint";
    hint.hidden = true;
    box.appendChild(hint);

    function setSide(text) {
      var side = input.form && input.form.querySelector("[name=tumor_side]");
      var found = sideOf(text);
      if (side && found && !side.value) {
        side.value = found;
        side.dispatchEvent(new Event("change", { bubbles: true }));
      }
    }

    // after typing: the side to its field, and the closest listed diagnosis offered (never forced)
    function checkTyped() {
      var typed = input.value.trim();
      hint.hidden = true;
      hint.textContent = "";
      if (!typed) return;
      setSide(typed);
      // a name from the curated groups is fine; one that only sits in «أخرى» still gets a suggestion
      if (all.some(function (item) { return item.code !== "OTHER" && norm(item.name) === norm(typed); })) return;
      var item = closest(typed);
      if (!item) return;
      hint.appendChild(document.createTextNode(t("مش في القايمة · تقصد ")));
      var use = document.createElement("button");
      use.type = "button";
      use.className = "btn sm";
      use.textContent = shown(item.name);
      use.addEventListener("click", function () { pick(item); hint.hidden = true; });
      hint.appendChild(use);
      hint.appendChild(document.createTextNode(t(" ؟ لو لأ سيبه زي ما كتبته.")));
      hint.hidden = false;
    }

    function note(text) {
      var div = document.createElement("div");
      div.className = "dx-note";
      div.textContent = text;
      list.appendChild(div);
    }

    function addOption(item, showGroup) {
      var div = document.createElement("div");
      div.className = "dx-opt";
      div.id = list.id + "-" + options.length;
      div.setAttribute("role", "option");
      div.textContent = item.label || shown(item.name);
      if (showGroup) {
        var tag = document.createElement("small");
        tag.textContent = item.group;
        div.appendChild(tag);
      }
      div.addEventListener("mousedown", function (e) { e.preventDefault(); pick(item); });
      list.appendChild(div);
      options.push({ el: div, item: item });
    }

    function render() {
      list.textContent = "";
      options = []; active = -1;
      var q = norm(input.value);
      if (q.length < MIN_CHARS) {
        note(t("اكتب أول حرفين أو ثلاثة للبحث (عربي أو English) · أو اختر من القائمة"));
        var last = null;
        all.forEach(function (item) {
          if (item.group !== last) {
            var head = document.createElement("div");
            head.className = "dx-group";
            head.textContent = item.group;
            list.appendChild(head);
            last = item.group;
          }
          addOption(item, false);
        });
      } else {
        var words = q.split(" ");
        var found = all.filter(function (o) {
          return words.every(function (w) { return o.key.indexOf(w) !== -1; });
        }).map(function (o, i) {
          // fewest typed words found only inside a word, then the name starting with the first word;
          // list order breaks ties
          var inside = words.filter(function (w) { return o.key.indexOf(" " + w) === -1; }).length;
          var score = inside * 2 + (o.key.indexOf(" " + words[0]) === 0 ? 0 : 1);
          return { o: o, score: score, i: i };
        }).sort(function (a, b) { return a.score - b.score || a.i - b.i; });
        found.slice(0, MAX_RESULTS).forEach(function (f) { addOption(f.o, true); });
        if (found.length > MAX_RESULTS) note(t("اكتب حروف أكتر لتضييق النتائج ({0})", found.length));
        var typed = input.value.trim();
        if (!found.some(function (f) { return norm(f.o.name) === q; })) {
          addOption({ name: typed, group: "", gs: null, label: t("＋ إضافة «{0}» كتشخيص جديد", typed) }, false);
          options[options.length - 1].el.classList.add("add");
        }
        // nothing pre-selected: Enter must not replace a new diagnosis the user is typing
      }
      open();
    }

    function setActive(i) {
      if (active >= 0 && options[active]) options[active].el.classList.remove("on");
      active = i;
      if (active >= 0 && options[active]) {
        options[active].el.classList.add("on");
        options[active].el.scrollIntoView({ block: "nearest" });
        input.setAttribute("aria-activedescendant", options[active].el.id);
      } else {
        input.removeAttribute("aria-activedescendant");
      }
    }

    function open() { list.hidden = false; input.setAttribute("aria-expanded", "true"); }
    function close() { list.hidden = true; input.setAttribute("aria-expanded", "false"); setActive(-1); }

    function pick(item) {
      input.value = item.name;
      close();
      input.dispatchEvent(new Event("change", { bubbles: true }));
      // the history lists and the template follow the diagnosis group (phrase_picker.js, the sheet)
      if (item.code) document.dispatchEvent(new CustomEvent("sheet:category", { detail: { code: item.code, from: "diagnosis" } }));
      // a general-surgery group ticks «حالة جراحة عامة», an oncology group unticks it
      var gs = input.form && input.form.querySelector("input[name=is_general_surgery]");
      if (gs && item.gs !== null && item.gs !== undefined && gs.checked !== item.gs) {
        gs.checked = item.gs;
        gs.dispatchEvent(new Event("change", { bubbles: true }));
      }
    }

    input.addEventListener("focus", render);
    input.addEventListener("click", function () { if (list.hidden) render(); });
    input.addEventListener("input", render);
    input.addEventListener("blur", function () { setTimeout(function () { close(); checkTyped(); }, 120); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (list.hidden) { render(); return; }
        if (!options.length) return;
        var step = e.key === "ArrowDown" ? 1 : -1;
        setActive((active + step + options.length) % options.length);
      } else if (e.key === "Enter") {
        e.preventDefault();  // pick (or keep what was typed), never submit the form
        if (!list.hidden && active >= 0) pick(options[active].item);
        else { close(); checkTyped(); }
      } else if (e.key === "Escape" && !list.hidden) {
        e.preventDefault();
        close();
      }
    });
  }

  // «حالة جراحة عامة»: hide everything marked data-onco (TNM, chemo/radiotherapy, MDT...)
  function caseType() {
    var gs = document.querySelector("input[name=is_general_surgery]");
    if (!gs) return;
    function sync() {
      document.querySelectorAll("[data-onco]").forEach(function (el) { el.hidden = gs.checked; });
    }
    gs.addEventListener("change", sync);
    sync();
  }

  function init() { document.querySelectorAll(".dx-picker").forEach(setup); caseType(); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
