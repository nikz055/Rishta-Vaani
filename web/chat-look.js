// Looks only: gives each chat message its braid (braid.js) and lights a strand
// while chat.js marks that voice's play button as playing (class "on").
// It reads the page and changes nothing that chat.js relies on.

(() => {
  const thread = document.getElementById("thread");
  if (!thread || !window.RVBraid) return;

  // A rough length for the sweep, from the words; the real audio may differ.
  const seconds = (text) => Math.max(1.5, Math.min(12, (text || "").trim().split(/\s+/).length * 0.42));

  function dress(msg) {
    if (msg.querySelector(".braid")) return;
    const plays = msg.querySelector(".plays");
    if (!plays) return;
    const say = msg.querySelector(".say")?.textContent || "";
    const orig = msg.querySelector(".orig")?.textContent || say;
    const braid = document.createElement("div");
    braid.className = "braid";
    braid.setAttribute("aria-hidden", "true");
    plays.before(braid);
    window.RVBraid.render(braid, { seed: say + orig, a: seconds(orig), b: seconds(say) });
  }

  function onPlay(button) {
    const braid = button.closest(".msg")?.querySelector(".braid");
    if (!braid) return;
    if (button.classList.contains("on")) window.RVBraid.play(braid, button.classList.contains("play-real") ? "a" : "b");
    else if (!braid.closest(".msg").querySelector(".play.on")) window.RVBraid.play(braid, null);
  }

  new MutationObserver((changes) => {
    for (const c of changes) {
      if (c.type === "childList") c.addedNodes.forEach((n) => n.classList?.contains("msg") && dress(n));
      else if (c.target.classList?.contains("play")) onPlay(c.target);
    }
  }).observe(thread, { childList: true, subtree: true, attributes: true, attributeFilter: ["class"] });

  thread.querySelectorAll(".msg").forEach(dress);
})();
