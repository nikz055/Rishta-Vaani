// Landing page motion: headline lines rise in, the language in the lede cycles,
// sections reveal as you scroll, the five steps light up in turn, numbers count up.
// Nothing here is needed to read the page; with reduced motion it all stays still.

(() => {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  document.documentElement.classList.add("motion");

  // 1. Headline: each line rises out of its own mask, one after another.
  const h1 = document.querySelector(".hero h1");
  if (h1) {
    const lines = h1.innerHTML.split(/<br\s*\/?>/i);
    h1.innerHTML = lines
      .map((html, i) => `<span class="ln" style="--i:${i}"><span>${html}</span></span>`)
      .join("");
  }

  // 2. The language in the lede cycles through the family's languages.
  const cycle = document.querySelector(".cycle");
  if (cycle) {
    const words = ["Hindi", "Tamil", "Malayalam", "Bengali", "Telugu", "Kannada", "Marathi", "Gujarati", "Punjabi", "Odia"];
    let at = 0;
    cycle.textContent = words[0];
    setInterval(() => {
      cycle.classList.add("out");
      setTimeout(() => {
        at = (at + 1) % words.length;
        cycle.textContent = words[at];
        cycle.classList.remove("out");
      }, 260);
    }, 2200);
  }

  // 3. Threads in the example keep flowing once drawn.
  const svg = document.querySelector(".threads");
  if (svg) {
    for (const p of [...svg.querySelectorAll("path")]) {
      const flow = p.cloneNode();
      flow.classList.add("flow");
      svg.append(flow);
    }
  }

  // 4. Reveal on scroll, staggered within each group.
  const groups = [
    ".home section > .eyebrow, .home section > h2, .home section > p",
    ".keep", ".flow li", ".stat", ".feat", ".steps li", ".nani li, .ticks li",
  ];
  for (const sel of groups) {
    const els = [...document.querySelectorAll(sel)].filter((e) => !e.closest(".hero"));
    const byParent = new Map();
    for (const e of els) {
      const k = e.parentElement;
      byParent.set(k, (byParent.get(k) || 0) + 1);
      e.style.setProperty("--i", byParent.get(k) - 1);
      e.classList.add("rv");
    }
  }

  const countUp = (el) => {
    const node = [...el.childNodes].find((n) => n.nodeType === 3 && /\d/.test(n.textContent));
    if (!node) return;
    const m = node.textContent.match(/\d+/);
    const end = +m[0], pre = node.textContent.slice(0, m.index), post = node.textContent.slice(m.index + m[0].length);
    const t0 = performance.now(), dur = 1100;
    const step = (t) => {
      const k = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - k, 3);
      node.textContent = pre + Math.round(end * e) + post;
      if (k < 1) requestAnimationFrame(step);
    };
    node.textContent = pre + "0" + post;
    requestAnimationFrame(step);
  };

  const io = new IntersectionObserver((entries) => {
    for (const en of entries) {
      if (!en.isIntersecting) continue;
      const el = en.target;
      el.classList.add("in");
      if (el.matches(".stat")) countUp(el.querySelector("b, .stat-num") || el);
      if (el.matches(".flow")) el.classList.add("run");
      if (el.matches(".rv-panel")) el.querySelectorAll(".gens").forEach((g) => g.classList.add("run"));
      io.unobserve(el);
    }
  }, { threshold: 0.18, rootMargin: "0px 0px -6% 0px" });

  document.querySelectorAll("main > section.why-sec, main > section.keeps, main > section.pipe, main > section.proof, main > section.more, main > section.nani, main > section.how")
    .forEach((el) => el.classList.add("rv-panel"));
  document.querySelectorAll(".rv, .flow, .rv-panel").forEach((el) => io.observe(el));
})();

// ---- the loom: a voice flows in as sound, passes the knot, and comes out as words ----
(() => {
  const box = document.querySelector(".loom"); if (!box) return;
  const cv = box.querySelector("canvas"), ctx = cv.getContext("2d");
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  // Real outputs from the app (the same pairs as the hero example).
  const PAIRS = [
    { a: "Ananya says", i: "Nani, did you eat? Come visit us soon.", b: "Nani hears", o: "नानी, क्या आपने खाना खाया? जल्दी ही हमारे यहाँ आइएगा।", lang: "hi" },
    { a: "Nani says", i: "बेटा, पढ़ाई कैसी चल रही है? दवाई मत भूलना।", b: "Ananya hears", o: "Annu, how are you doing in your studies? Don't forget the medicine.", lang: "en" },
    { a: "Ananya says", i: "Nani, did you eat? Come visit us soon.", b: "Karthik hears", o: "நானி, சாப்பிட்டீங்களா? சீக்கிரம் வந்து பாருங்க.", lang: "ta" },
  ];
  const seg = (t) => (window.Intl && Intl.Segmenter)
    ? [...new Intl.Segmenter(undefined, { granularity: "grapheme" }).segment(t)].map((x) => x.segment).filter((g) => g.trim())
    : [...t].filter((g) => g.trim());
  let pair = 0, glyphs = seg(PAIRS[0].o), W = 0, H = 0, dpr = 1, col = {}, visible = false, t0 = performance.now();
  const $ = (s) => box.querySelector(s);
  const show = (k) => {
    const p = PAIRS[k];
    $(".loom-who-in").textContent = p.a; $(".loom-in").textContent = p.i;
    $(".loom-who-out").textContent = p.b; $(".loom-out").textContent = p.o; $(".loom-out").lang = p.lang;
    glyphs = seg(p.o);
  };
  const colours = () => {
    const c = getComputedStyle(document.documentElement);
    col = { a: c.getPropertyValue("--elder").trim(), b: c.getPropertyValue("--child").trim(), m: c.getPropertyValue("--marigold").trim(), ink: c.getPropertyValue("--ink").trim() };
  };
  const size = () => {
    dpr = Math.min(2, devicePixelRatio || 1); W = cv.clientWidth; H = cv.clientHeight;
    cv.width = W * dpr; cv.height = H * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  };
  const GAP = 12, SPEED = 46;
  const font = getComputedStyle(document.body).fontFamily;
  const frame = (now) => {
    const t = (now - t0) / 1000, cx = W / 2, cy = H / 2, R = Math.min(52, H * 0.3);
    ctx.clearRect(0, 0, W, H);
    const shift = (t * SPEED) % GAP;
    let k = 0;
    for (let x = -GAP + shift; x < W + GAP; x += GAP, k++) {
      const idx = Math.floor((t * SPEED) / GAP) - k;          // stable id per bar as it travels
      const edge = Math.min(1, x / 60, (W - x) / 60);
      if (edge <= 0) continue;
      const d = x - cx;
      if (d < -R - 6) {                                          // sound: saffron bars
        const h = 8 + Math.abs(Math.sin(idx * 0.55) * 26 + Math.sin(idx * 1.7 + t * 2) * 12) * (0.6 + 0.4 * Math.min(1, -d / 160));
        ctx.globalAlpha = edge * 0.9; ctx.fillStyle = col.a;
        ctx.beginPath(); ctx.roundRect(x - 2, cy - h / 2, 4, h, 2); ctx.fill();
      } else if (d > R + 6 && idx % 2 === 0) {                   // words: letters in the listener's script, every other slot
        const n = -idx / 2;                                       // reads left to right at any moment
        const g = glyphs[((n % glyphs.length) + glyphs.length) % glyphs.length];
        ctx.globalAlpha = edge * Math.min(1, (d - R) / 40); ctx.fillStyle = col.b;
        ctx.font = `600 19px ${font}`;
        ctx.textAlign = "center"; ctx.textBaseline = "middle";
        ctx.fillText(g, x, cy + Math.sin(idx * 0.9 + t * 1.6) * 7);
      }
    }
    // the knot: two rings, saffron and indigo, turning through each other
    ctx.globalAlpha = 1; ctx.lineWidth = 2.4;
    const pulse = 1 + Math.sin(t * 3) * 0.04;
    ctx.strokeStyle = col.a;
    ctx.beginPath(); ctx.ellipse(cx - R * 0.28, cy, R * 0.62 * pulse, R * 0.95, Math.sin(t * 0.8) * 0.5, 0, Math.PI * 2); ctx.stroke();
    ctx.strokeStyle = col.b;
    ctx.beginPath(); ctx.ellipse(cx + R * 0.28, cy, R * 0.62 * pulse, R * 0.95, -Math.sin(t * 0.8) * 0.5, 0, Math.PI * 2); ctx.stroke();
    const glow = ctx.createRadialGradient(cx, cy, 0, cx, cy, R * 1.3);
    glow.addColorStop(0, col.m + "55"); glow.addColorStop(1, col.m + "00");
    ctx.fillStyle = glow; ctx.beginPath(); ctx.arc(cx, cy, R * 1.3, 0, Math.PI * 2); ctx.fill();
    if (visible && !still) requestAnimationFrame(frame);
  };
  colours(); size(); show(0);
  addEventListener("resize", () => { size(); if (still) frame(performance.now()); });
  new MutationObserver(colours).observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
  if (still) { frame(performance.now()); return; }
  new IntersectionObserver(([e]) => { const was = visible; visible = e.isIntersecting; if (visible && !was) requestAnimationFrame(frame); }).observe(box);
  setInterval(() => { if (!visible) return; pair = (pair + 1) % PAIRS.length; box.classList.add("swap"); setTimeout(() => { show(pair); box.classList.remove("swap"); }, 300); }, 5200);
})();

// ---- our own cursor, a scroll line, and a way back up ----
(() => {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const bar = document.createElement("div"); bar.className = "fx-line"; document.body.append(bar);
  const up = document.createElement("button"); up.className = "fx-up"; up.type = "button"; up.setAttribute("aria-label", "Back to top"); up.textContent = "↑";
  up.onclick = () => scrollTo({ top: 0, behavior: "smooth" }); document.body.append(up);
  const onScroll = () => {
    const max = document.documentElement.scrollHeight - innerHeight;
    bar.style.transform = `scaleX(${max > 0 ? scrollY / max : 0})`;
    up.classList.toggle("on", scrollY > 700);
  };
  addEventListener("scroll", onScroll, { passive: true }); onScroll();

  if (!matchMedia("(pointer: fine)").matches) return;
  document.documentElement.classList.add("own-cursor");
  const dot = document.createElement("div"), ring = document.createElement("div");
  dot.className = "fx-dot"; ring.className = "fx-ring"; document.body.append(ring, dot);
  let x = -100, y = -100, rx = x, ry = y;
  addEventListener("pointermove", (e) => {
    x = e.clientX; y = e.clientY;
    const el = e.target.closest ? e.target : null;
    const typing = el && el.closest("input, textarea, select, [contenteditable]");
    const hot = el && el.closest("a, button, label, summary, .feat, .keep, .stat, .steps li, .flow li");
    dot.classList.toggle("off", !!typing); ring.classList.toggle("off", !!typing);
    ring.classList.toggle("hot", !!hot && !typing);
  }, { passive: true });
  addEventListener("pointerdown", () => ring.classList.add("down"));
  addEventListener("pointerup", () => ring.classList.remove("down"));
  document.addEventListener("pointerleave", () => { x = y = -100; });
  const loop = () => {
    rx += (x - rx) * 0.18; ry += (y - ry) * 0.18;
    dot.style.transform = `translate3d(${x}px, ${y}px, 0)`;
    ring.style.transform = `translate3d(${rx}px, ${ry}px, 0)`;
    requestAnimationFrame(loop);
  };
  loop();
})();
