// The braid: every voice message drawn as two strands that cross, the sender's
// real voice (strand a) and the translation (strand b). Each message gets its
// own shape from its id, with bursts like syllables, so no two look the same.
// It only draws; playing audio is up to the page, which calls play() to light
// a strand for as long as that voice lasts.
//
//   RVBraid.render(el, { seed: "msg-42", a: 4.2, b: 5.1 })   // seconds
//   RVBraid.play(el, "a")  // or "b", or null to stop

(() => {
  const W = 300, H = 48, N = 34;

  function random(seed) {
    let h = 2166136261;
    for (const ch of String(seed)) { h ^= ch.charCodeAt(0); h = Math.imul(h, 16777619); }
    return () => {
      h ^= h << 13; h ^= h >>> 17; h ^= h << 5;
      return ((h >>> 0) % 10000) / 10000;
    };
  }

  // Loudness over time: short bursts, with the odd breath between them.
  function envelope(r) {
    const out = [];
    while (out.length < N) {
      const len = 2 + Math.floor(r() * 4);
      const amp = 0.35 + r() * 0.65;
      for (let k = 0; k < len && out.length < N; k++) out.push(amp * Math.sin(Math.PI * (k + 0.5) / len));
      if (r() < 0.3 && out.length < N) out.push(0.06);
    }
    // Fade in and out, so both strands start and end on the centre line.
    return out.map((v, i) => v * Math.min(1, i / 3, (N - 1 - i) / 3));
  }

  // A smooth line through the points (Catmull-Rom as cubic Béziers).
  function smooth(pts) {
    let d = `M${pts[0][0].toFixed(1)} ${pts[0][1].toFixed(1)}`;
    for (let i = 0; i < pts.length - 1; i++) {
      const p0 = pts[i - 1] || pts[i], p1 = pts[i], p2 = pts[i + 1], p3 = pts[i + 2] || p2;
      const c1 = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
      const c2 = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
      d += ` C${c1[0].toFixed(1)} ${c1[1].toFixed(1)} ${c2[0].toFixed(1)} ${c2[1].toFixed(1)} ${p2[0].toFixed(1)} ${p2[1].toFixed(1)}`;
    }
    return d;
  }

  function strands(seed) {
    const r = random(seed);
    const ea = envelope(r), eb = envelope(r);
    const turns = 2.5 + r() * 1.5;
    const mid = H / 2, reach = H / 2 - 4;
    const a = [], b = [];
    for (let i = 0; i < N; i++) {
      const x = 2 + (i / (N - 1)) * (W - 4);
      const s = Math.sin((i / (N - 1)) * Math.PI * 2 * turns);
      a.push([x, mid + s * reach * ea[i]]);
      b.push([x, mid - s * reach * eb[i]]);
    }
    return [smooth(a), smooth(b)];
  }

  const svg = (cls, paths) =>
    `<svg class="${cls}" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true" focusable="false">${paths}</svg>`;

  function render(el, { seed = "", a = 0, b = 0 } = {}) {
    const [pa, pb] = strands(seed || el.dataset.seed || Math.random());
    const line = (d, s) => `<path class="s-${s}" d="${d}" vector-effect="non-scaling-stroke"/>`;
    el.innerHTML =
      svg("braid-base", line(pa, "a") + line(pb, "b")) +
      svg("braid-lit lit-a", line(pa, "a")) +
      svg("braid-lit lit-b", line(pb, "b"));
    el.style.setProperty("--dur-a", `${Number(a || el.dataset.a) || 3}s`);
    el.style.setProperty("--dur-b", `${Number(b || el.dataset.b) || 3}s`);
    return el;
  }

  function play(el, which) {
    el.classList.remove("play-a", "play-b");
    if (!which) return;
    void el.offsetWidth; // restart the sweep from the start
    el.classList.add(`play-${which}`);
  }

  // Draw any braid already in the page.
  function auto() { document.querySelectorAll(".braid[data-seed]").forEach((el) => { if (!el.firstChild) render(el); }); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", auto); else auto();

  window.RVBraid = { render, play };
})();
