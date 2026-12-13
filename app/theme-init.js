// The theme the operator picked, before the first paint, so a light
// choice never flashes dark. No choice means the system's.
(function () {
  try {
    var t = window.localStorage.getItem("overseer.theme");
    if (t === "light" || t === "dark") document.documentElement.setAttribute("data-theme", t);
  } catch (e) { /* storage off: the system decides */ }
})();
