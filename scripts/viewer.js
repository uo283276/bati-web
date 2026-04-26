  window.addEventListener("load", () => {
    const script = document.currentScript || document.querySelector('script[src$="viewer.js"]');
    const current = document.getElementById(`hit-${script?.dataset.hitIndex || "0"}`);
    if (current) {
      current.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  });
