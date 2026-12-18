// Tema prima del primo disegno: scelta salvata, altrimenti quello del sistema (niente lampo di colore).
(function () {
  var t = null;
  try { t = localStorage.getItem("omni-lab.theme"); } catch (e) { /* storage non disponibile */ }
  if (t !== "light" && t !== "dark") {
    t = window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  }
  document.documentElement.dataset.theme = t;
})();
