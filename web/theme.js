// Dark by default; a sun/moon button switches to light and the choice is remembered.
(function () {
  const KEY = "rv:theme";
  const root = document.documentElement;
  let saved = null;
  try { saved = localStorage.getItem(KEY); } catch {}
  // ?theme=dark or ?theme=light in a link sets it too (handy for sharing and screenshots).
  const asked = new URLSearchParams(location.search).get("theme");
  if (asked === "dark" || asked === "light") {
    saved = asked;
    try { localStorage.setItem(KEY, asked); } catch {}
  }
  if (saved !== "light") root.classList.add("dark");

  function label(btn) {
    const dark = root.classList.contains("dark");
    btn.textContent = btn.classList.contains("menu-item")
      ? (dark ? "☀️ Light colours" : "🌙 Dark colours")
      : (dark ? "☀" : "☾");
    btn.setAttribute("aria-label", dark ? "Switch to light colours" : "Switch to dark colours");
    btn.title = btn.getAttribute("aria-label");
  }
  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
      btn.classList.add("theme-toggle");
      btn.type = "button";
      label(btn);
      btn.addEventListener("click", () => {
        const dark = root.classList.toggle("dark");
        try { localStorage.setItem(KEY, dark ? "dark" : "light"); } catch {}
        document.querySelectorAll("[data-theme-toggle]").forEach(label);
      });
    });
  });
})();
