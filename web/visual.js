// Live visuals shared by the pages. Nothing here records, sends or plays audio.
//
//   RVThread.mount(canvas)   the thread between the two people (elder on the left,
//                            grandchild on the right). It only reads a level: from a
//                            microphone stream it is handed, or from a function.
//                            Waves travel from whoever is speaking to the listener.
//   RVTimer(el, {limit})     elapsed time while something runs.
//   RVStages.render(el, t)   time per step of a turn as a tiny stacked bar + legend.

(function () {
  "use strict";

  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
  const TAU = Math.PI * 2;

  function cssColor(el, name, fallback) {
    return getComputedStyle(el).getPropertyValue(name).trim() || fallback;
  }

  // ---- the thread ------------------------------------------------------------
  //
  // Modes:
  //   idle      a calm, nearly flat thread that slowly breathes
  //   live      ripples with the real microphone level (setStream or setLevelSource)
  //   speaking  the other person is speaking on their device: a voice-like ripple
  //   transit   words are being translated: a marigold pulse travels along the thread
  //   hearing   translated speech is playing here: a voice-like ripple
  // flow: +1 waves travel left to right (elder -> grandchild), -1 the other way.

  const STRANDS = [
    { amp: 1, width: 3.2, alpha: 1, offset: 0 },
    { amp: 0.7, width: 2, alpha: 0.55, offset: 0.9 },
    { amp: 0.45, width: 1.4, alpha: 0.35, offset: 2.1 },
  ];

  function mount(canvas) {
    const g = canvas.getContext("2d");
    const s = {
      mode: "idle", flow: 0, level: 0, phase: 0, pulse: 0, last: 0, raf: 0,
      w: 0, h: 0, dpr: 1, colors: null,
      stream: null, audio: null, analyser: null, buf: null, levelFn: null,
    };

    function readColors() {
      s.colors = {
        a: cssColor(canvas, "--elder", "#a7461d"),
        b: cssColor(canvas, "--child", "#1d6a6d"),
        m: cssColor(canvas, "--marigold", "#d99a1e"),
      };
    }

    function resize() {
      const r = canvas.getBoundingClientRect();
      s.dpr = Math.min(2, window.devicePixelRatio || 1);
      s.w = r.width;
      s.h = r.height;
      canvas.width = Math.max(1, Math.round(r.width * s.dpr));
      canvas.height = Math.max(1, Math.round(r.height * s.dpr));
      frame(performance.now(), true);
    }

    function measured() {
      if (s.analyser) {
        s.analyser.getByteTimeDomainData(s.buf);
        let sq = 0;
        for (const x of s.buf) { const d = (x - 128) / 128; sq += d * d; }
        return Math.min(1, Math.sqrt(sq / s.buf.length) * 5);
      }
      if (s.levelFn) return Math.max(0, Math.min(1, Number(s.levelFn()) || 0));
      return 0;
    }

    // A voice-like wobble, for sound this page can't measure.
    function voiceLike(t) {
      return 0.34 + 0.2 * Math.sin(t * 7.3) * Math.sin(t * 2.1 + 1) + 0.1 * Math.sin(t * 13.1);
    }

    function targetLevel(t) {
      if (s.mode === "live") return measured();
      if (s.mode === "speaking" || s.mode === "hearing") return voiceLike(t);
      if (s.mode === "transit") return 0.08;
      return 0;
    }

    function frame(now, still) {
      const { w, h, dpr } = s;
      if (!w || !h) return;
      if (!s.colors) readColors();
      const t = now / 1000;
      const dt = still ? 0 : Math.min(0.05, (now - (s.last || now)) / 1000);
      s.last = now;

      const target = reduced.matches ? (s.mode === "idle" ? 0 : 0.25) : targetLevel(t);
      const k = target > s.level ? 0.3 : 0.07;
      s.level = still ? target : s.level + (target - s.level) * k;
      const dir = s.flow || 0;
      s.phase += dt * (1.1 + s.level * 6) * (dir || 0.6);
      s.pulse = (s.pulse + dt * 0.55) % 1;

      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, w, h);

      const pad = 26; // room for the speaker's halo, so it is never clipped
      const x0 = pad, x1 = w - pad, mid = h / 2;
      const breathe = s.mode === "idle" && !reduced.matches ? 0.6 + 0.4 * Math.sin(t * 0.9) : 1;
      const amp = h * (0.03 * breathe + s.level * 0.34);
      const grad = g.createLinearGradient(x0, 0, x1, 0);
      grad.addColorStop(0, s.colors.a);
      grad.addColorStop(0.5, s.colors.m);
      grad.addColorStop(1, s.colors.b);

      const y = (u, st) => {
        const env = Math.pow(Math.sin(Math.PI * u), 1.15);
        const travel = dir ? TAU * 1.6 * u - dir * s.phase : TAU * 1.6 * u + Math.sin(s.phase) * 0.8;
        const wave = 0.75 * Math.sin(travel + st.offset) + 0.25 * Math.sin(2.3 * travel + st.offset * 1.7);
        return mid + env * amp * st.amp * wave;
      };

      g.lineCap = "round";
      g.lineJoin = "round";
      for (let i = STRANDS.length - 1; i >= 0; i--) {
        const st = STRANDS[i];
        g.beginPath();
        for (let x = x0; x <= x1; x += 3) {
          const u = (x - x0) / (x1 - x0);
          if (x === x0) g.moveTo(x, y(u, st)); else g.lineTo(x, y(u, st));
        }
        g.strokeStyle = grad;
        g.globalAlpha = st.alpha;
        g.lineWidth = st.width * (1 + s.level * 0.5);
        g.shadowColor = i === 0 ? s.colors.m : "transparent";
        g.shadowBlur = i === 0 ? 6 + s.level * 18 : 0;
        g.stroke();
      }
      g.shadowBlur = 0;
      g.globalAlpha = 1;

      // the words in transit: a marigold bead moving toward the listener
      if (s.mode === "transit") {
        const p = reduced.matches ? 0.5 : (dir < 0 ? 1 - s.pulse : s.pulse);
        const px = x0 + p * (x1 - x0);
        const py = y(p, STRANDS[0]);
        g.fillStyle = s.colors.m;
        g.shadowColor = s.colors.m;
        g.shadowBlur = 16;
        g.beginPath(); g.arc(px, py, 5.5, 0, TAU); g.fill();
        g.shadowBlur = 0;
      }

      // the two people at the ends; the speaker's end glows with the voice
      const ends = [[x0, s.colors.a, dir > 0], [x1, s.colors.b, dir < 0]];
      for (const [x, c, active] of ends) {
        if (active) {
          g.globalAlpha = 0.18 + s.level * 0.25;
          g.fillStyle = c;
          g.beginPath(); g.arc(x, mid, 9 + s.level * 15, 0, TAU); g.fill();
          g.globalAlpha = 1;
        }
        g.fillStyle = c;
        g.beginPath(); g.arc(x, mid, 6.5, 0, TAU); g.fill();
      }
    }

    function loop(now) {
      frame(now, false);
      s.raf = requestAnimationFrame(loop);
    }

    function run() {
      cancelAnimationFrame(s.raf);
      s.raf = 0;
      if (reduced.matches || document.hidden) frame(performance.now(), true);
      else s.raf = requestAnimationFrame(loop);
    }

    new ResizeObserver(resize).observe(canvas);
    // Re-read the colours when the sun/moon toggle switches the theme.
    new MutationObserver(() => { readColors(); run(); }).observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
    reduced.addEventListener("change", run);
    document.addEventListener("visibilitychange", run);

    const api = {
      // Measure this microphone stream while it is set; null stops measuring.
      setStream(stream) {
        if (stream === s.stream) return api;
        if (s.audio) s.audio.close().catch(() => {});
        s.stream = stream || null;
        s.audio = s.analyser = null;
        if (stream) {
          try {
            const Ctx = window.AudioContext || window.webkitAudioContext;
            const audio = new Ctx();
            const analyser = audio.createAnalyser();
            analyser.fftSize = 1024;
            analyser.smoothingTimeConstant = 0.5;
            audio.createMediaStreamSource(stream).connect(analyser);
            audio.resume().catch(() => {});
            s.audio = audio;
            s.analyser = analyser;
            s.buf = new Uint8Array(analyser.fftSize);
          } catch { /* the thread is only a picture; the call works without it */ }
        }
        return api;
      },
      // Or read the level (0..1) from a function, called once per frame.
      setLevelSource(fn) { s.levelFn = fn || null; return api; },
      setState({ mode = "idle", flow = 0 } = {}) {
        if (mode !== s.mode || flow !== s.flow) {
          s.mode = mode;
          s.flow = flow;
          if (reduced.matches) frame(performance.now(), true);
        }
        return api;
      },
    };
    readColors();
    run();
    return api;
  }

  // ---- elapsed timer -----------------------------------------------------------

  function RVTimer(el, { limit = 0 } = {}) {
    let start = 0, iv = 0;
    const tick = () => {
      const sec = (Date.now() - start) / 1000;
      el.textContent = `${Math.floor(sec / 60)}:${String(Math.floor(sec % 60)).padStart(2, "0")}`;
      el.classList.toggle("near-limit", limit > 0 && sec >= limit - 5);
    };
    return {
      run(on) {
        if (on && !iv) {
          start = Date.now();
          tick();
          iv = setInterval(tick, 250);
        } else if (!on && iv) {
          clearInterval(iv);
          iv = 0;
          el.textContent = "";
          el.classList.remove("near-limit");
        }
      },
    };
  }

  // ---- time per step -------------------------------------------------------------

  const STEPS = [["stt", "Speech to text"], ["translate", "Translation"], ["tts", "Voice"]];

  function fmtMs(v) { return v >= 1000 ? `${(v / 1000).toFixed(1)} s` : `${Math.round(v)} ms`; }

  function make(tag, className, text) {
    const n = document.createElement(tag);
    if (className) n.className = className;
    if (text) n.textContent = text;
    return n;
  }

  function renderStages(meta, t) {
    const st = t.stages_ms || {};
    const sum = STEPS.reduce((a, [k]) => a + (st[k] || 0), 0);
    const bar = make("div", sum ? "stagebar" : "stagebar is-empty");
    bar.setAttribute("aria-hidden", "true");
    const legend = make("ul", "stage-legend");
    for (const [k, label] of STEPS) {
      const seg = make("span", `seg seg-${k}`);
      seg.style.flexGrow = st[k] || 0;
      bar.append(seg);
      if (!sum) continue;
      const item = make("li");
      item.append(make("span", `dot dot-${k}`), `${label} ${fmtMs(st[k] || 0)}`);
      legend.append(item);
    }
    legend.append(make("li", "total", `Total ${fmtMs(t.total_ms || 0)} · ₹${(t.inr || 0).toFixed(3)}`));
    const tag = t.mock ? "Mock reply: no real timings" : t.cached ? "Cached" : "";
    if (tag) legend.append(make("li", "", tag));
    meta.replaceChildren(bar, legend);
  }

  window.RVThread = { mount };
  window.RVTimer = RVTimer;
  window.RVStages = { render: renderStages };
})();
