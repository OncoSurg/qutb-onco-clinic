/* Exam sheet textareas grow with their text (the CSS caps them at about 10 lines, then they scroll). */
(function () {
  "use strict";
  function fit(box) {
    box.style.height = "auto";
    if (box.scrollHeight) box.style.height = box.scrollHeight + 2 + "px";
  }
  function init() {
    var sheet = document.getElementById("exam-sheet");
    if (!sheet) return;
    sheet.querySelectorAll("textarea").forEach(fit);
    sheet.addEventListener("input", function (e) {
      if (e.target.tagName === "TEXTAREA") fit(e.target);
    });
    // boxes inside folded / closed blocks have no height until they open
    sheet.addEventListener("click", function () {
      setTimeout(function () { sheet.querySelectorAll("textarea").forEach(fit); }, 0);
    });
    sheet.addEventListener("toggle", function () {
      sheet.querySelectorAll("textarea").forEach(fit);
    }, true);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
