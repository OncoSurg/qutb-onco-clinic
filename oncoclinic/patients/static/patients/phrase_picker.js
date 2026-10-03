/* History boxes (patients.forms.PhraseTextarea): picking a phrase from the dropdown writes it into
   the box at the cursor, separated by «، » from what is already there; the box stays free text. */
(function () {
  "use strict";
  var ENDS = /[\s،,؛;:.\-]$/;

  function insert(box, phrase) {
    var start = box.selectionStart, end = box.selectionEnd;
    if (document.activeElement !== box && start === 0 && end === 0) start = end = box.value.length;
    var before = box.value.slice(0, start), after = box.value.slice(end);
    var text = (before.trim() && !ENDS.test(before) ? "، " : "") + phrase;
    box.value = before + text + after;
    var caret = before.length + text.length;
    box.focus();
    box.setSelectionRange(caret, caret);
    box.dispatchEvent(new Event("input", { bubbles: true }));
  }

  document.addEventListener("change", function (e) {
    var pick = e.target.closest && e.target.closest("select.phrase-pick");
    if (!pick || !pick.value) return;
    var box = document.getElementById(pick.dataset.for);
    if (box) insert(box, pick.value);
    pick.value = "";
  });
})();
