/* Optional boxes (.fold inside .fold-group): an empty one shows only as a small «＋ label» button
   to keep the sheet short; clicking it opens the box. A box with text, or with an error, stays open. */
(function () {
  "use strict";
  function setup(fold) {
    // the text box itself (a history box also has a phrase dropdown above it)
    var box = fold.querySelector("textarea") || fold.querySelector("input:not([type=hidden]), select");
    var label = fold.querySelector("label");
    if (!box || box.value.trim() || fold.querySelector(".errorlist")) return;
    var open = document.createElement("button");
    open.type = "button";
    open.className = "fold-open";
    open.textContent = "＋ " + (label ? label.textContent.replace("*", "").trim() : "");
    open.addEventListener("click", function () {
      fold.classList.remove("folded");
      open.remove();
      box.focus();
    });
    fold.classList.add("folded");
    fold.prepend(open);
  }
  function init() { document.querySelectorAll(".fold-group .fold").forEach(setup); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
