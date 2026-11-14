/* Revisit sheet: buttons.insert put their data-text into the box named by data-target,
   at the caret, on its own line, then focus the box. */
(function () {
  "use strict";
  document.addEventListener("click", function (ev) {
    var btn = ev.target.closest && ev.target.closest("button.insert");
    if (!btn) return;
    var box = document.getElementById(btn.dataset.target);
    if (!box) return;
    var text = btn.dataset.text || "";
    var value = box.value;
    var start = box.selectionStart == null ? value.length : box.selectionStart;
    var end = box.selectionEnd == null ? start : box.selectionEnd;
    var before = value.slice(0, start), after = value.slice(end);
    var lead = before && !before.endsWith("\n") ? "\n" : "";
    var tail = after && !after.startsWith("\n") ? "\n" : "";
    box.value = before + lead + text + tail + after;
    var caret = (before + lead + text).length;
    box.focus();
    box.setSelectionRange(caret, caret);
    box.dispatchEvent(new Event("input", { bubbles: true }));
  });
})();
