/* Motion layer: pointer spotlight, scroll progress, scroll reveals.
 * Everything here is decorative and switches off for reduced-motion users. */

(function () {
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* ---- scroll progress hairline ---- */
  const progress = document.querySelector(".scroll-line");
  if (progress) {
    const update = () => {
      const max = document.documentElement.scrollHeight - window.innerHeight;
      progress.style.width = max > 0 ? `${Math.min(100, (window.scrollY / max) * 100)}%` : "0%";
    };
    window.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", update);
    update();
  }

  /* ---- pointer spotlight (desktop pointers only) ---- */
  const spotlight = document.querySelector(".spotlight");
  if (spotlight && !reduceMotion && window.matchMedia("(pointer: fine)").matches) {
    let frame = 0;
    window.addEventListener(
      "pointermove",
      (event) => {
        if (frame) return;
        frame = requestAnimationFrame(() => {
          frame = 0;
          document.documentElement.style.setProperty("--mx", `${event.clientX}px`);
          document.documentElement.style.setProperty("--my", `${event.clientY}px`);
        });
      },
      { passive: true }
    );
  }

  /* ---- scroll reveals ---- */
  const targets = document.querySelectorAll(".reveal");
  if (targets.length) {
    if (reduceMotion || !("IntersectionObserver" in window)) {
      targets.forEach((node) => node.classList.add("is-in"));
    } else {
      const observer = new IntersectionObserver(
        (entries) => {
          entries.forEach((entry) => {
            if (!entry.isIntersecting) return;
            entry.target.classList.add("is-in");
            observer.unobserve(entry.target);
          });
        },
        { threshold: 0.12, rootMargin: "0px 0px -6% 0px" }
      );
      targets.forEach((node) => observer.observe(node));
    }
  }

  /* ---- recording state drives the waveform ---- */
  const mic = document.getElementById("mic-btn");
  if (mic && "MutationObserver" in window) {
    const sync = () => document.body.classList.toggle("recording", mic.classList.contains("recording"));
    new MutationObserver(sync).observe(mic, { attributes: true, attributeFilter: ["class"] });
    sync();
  }

  /* ---- stagger the SVG bars on each dashboard refresh ---- */
  const chart = document.getElementById("chart");
  if (chart && "MutationObserver" in window && !reduceMotion) {
    new MutationObserver(() => {
      chart.querySelectorAll(".bar").forEach((bar, index) => {
        bar.style.animationDelay = `${Math.min(index * 14, 280)}ms`;
      });
    }).observe(chart, { childList: true });
  }
})();
