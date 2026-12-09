/* Exam sheet textareas grow with their text (the CSS caps them at about 10 lines, then they scroll). */
(function () {
  "use strict";
  function fit(box) {
    box.style.height = "auto";
    if (box.scrollHeight) box.style.height = box.scrollHeight + 2 + "px";
  }
  // «auto» shrinks the boxes for a moment: keep the page where it was
  function fitAll(sheet) {
    var y = window.scrollY;
    sheet.querySelectorAll("textarea").forEach(fit);
    if (window.scrollY !== y) window.scrollTo(window.scrollX, y);
  }
  function init() {
    var sheet = document.getElementById("exam-sheet");
    if (!sheet) return;
    fitAll(sheet);
    sheet.addEventListener("input", function (e) {
      if (e.target.tagName !== "TEXTAREA") return;
      var y = window.scrollY;
      fit(e.target);
      if (window.scrollY !== y) window.scrollTo(window.scrollX, y);
    });
    // boxes inside folded / closed blocks have no height until they open
    sheet.addEventListener("click", function () {
      setTimeout(function () { fitAll(sheet); }, 0);
    });
    sheet.addEventListener("toggle", function () { fitAll(sheet); }, true);
    // a narrower window wraps the text onto more lines
    var pending = null;
    window.addEventListener("resize", function () {
      clearTimeout(pending);
      pending = setTimeout(function () { fitAll(sheet); }, 100);
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
