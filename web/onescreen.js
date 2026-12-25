// The thread on the one-screen page. It only watches the page: the microphone
// level app.js writes to --level, and the recording / playing classes it sets.

(() => {
  const canvas = document.getElementById("o-thread");
  const people = document.querySelector(".people");
  if (!canvas || !people || !window.RVThread) return;

  const thread = window.RVThread.mount(canvas).setLevelSource(() => {
    const mic = document.querySelector(".mic.recording");
    return mic ? parseFloat(mic.style.getPropertyValue("--level")) || 0 : 0;
  });
  const FLOW = { elder: 1, child: -1 };
  const VOICE = { elder: "elder", child: "grandchild" };
  let lastSpeaker = null;

  function update() {
    const recording = document.querySelector(".mic.recording")?.closest(".person");
    const listening = document.querySelector(".person.playing");
    const mics = [...people.querySelectorAll(".mic")];
    let mode = "idle";
    let from = null;
    if (recording) {
      from = lastSpeaker = recording.dataset.side;
      mode = "live";
    } else if (listening) {
      from = listening.dataset.side === "elder" ? "child" : "elder";
      mode = "hearing";
    } else if (lastSpeaker && mics.length && mics.every((m) => m.disabled)) {
      from = lastSpeaker;
      mode = "transit";
    }
    thread.setState({ mode, flow: from ? FLOW[from] : 0 });
    if (from) {
      document.body.dataset.voice = VOICE[from];
      document.body.dataset.live = "";
    } else {
      delete document.body.dataset.voice;
      delete document.body.dataset.live;
    }
  }

  new MutationObserver(update).observe(people, {
    subtree: true, attributes: true, attributeFilter: ["class", "disabled"],
  });
  update();
})();
