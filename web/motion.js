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
      io.unobserve(el);
    }
  }, { threshold: 0.18, rootMargin: "0px 0px -6% 0px" });

  document.querySelectorAll(".rv, .flow").forEach((el) => io.observe(el));
})();
