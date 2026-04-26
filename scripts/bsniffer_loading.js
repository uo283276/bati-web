  setTimeout(() => {
    const script = document.currentScript || document.querySelector('script[src$="bsniffer_loading.js"]');
    window.location.href = script?.dataset.redirectUrl || "/";
  }, 2000);
