  const bgmixScript = document.currentScript || document.querySelector('script[src*="bgmix_view.js"]');
  // Template values are passed through data attributes so this file can stay static.
  const gtFilename = bgmixScript?.dataset.gtFilename || "";
  const initialBgmixStarted = bgmixScript?.dataset.bgmixStarted === "true";
  const initialBgmixCompleted = bgmixScript?.dataset.bgmixCompleted === "true";
  const initialBgmixStatus = bgmixScript?.dataset.bgmixStatus || "unknown";
  let currentSessionId = null;
  let pollingInterval = null;

  function setRunButton(label, disabled = false) {
    const btn = document.getElementById("run-button");
    btn.disabled = disabled;
    btn.textContent = label;
  }

  async function startBgmix() {
    setRunButton("Starting...", true);

    try {
      const response = await fetch(`/projects/${gtFilename}/bgmix/run`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
      });

      if (!response.ok) {
        throw new Error(`Failed to start BGmix: ${response.statusText}`);
      }

      const data = await response.json();
      currentSessionId = data.session_id;

      // Update status
      updateStatus("running", "BGmix is executing...");
      displayLiveOutput(data.initial_transcript);

      // Show output modal
      document.getElementById("output-modal").classList.remove("hidden");

      // Start polling for output
      startPolling();

    } catch (error) {
      console.error("Error starting BGmix:", error);
      updateStatus("error", `Error: ${error.message}`);
      setRunButton("Run BGmix");
    }
  }

  function startPolling() {
    pollingInterval = setInterval(pollOutput, 1000);
  }

  function stopPolling() {
    if (pollingInterval) {
      clearInterval(pollingInterval);
      pollingInterval = null;
    }
  }

  async function pollOutput() {
    if (!currentSessionId) return;

    try {
      const response = await fetch(
        `/projects/${gtFilename}/bgmix/output/${currentSessionId}?timeout_s=0.5`,
        { method: "GET" }
      );

      if (!response.ok) {
        console.error("Failed to poll output");
        return;
      }

      const data = await response.json();
      displayLiveOutput(data.transcript);

      if (data.complete) {
        stopPolling();
        
        if (data.status === "completed") {
          updateStatus("completed", "BGmix completed successfully!");
          setRunButton("Run BGmix again");
          
          // Load and display result
          await loadAndDisplayResult();
        } else {
          updateStatus("error", `BGmix failed with status: ${data.status}`);
          setRunButton("Run BGmix");
        }
      }
    } catch (error) {
      console.error("Error polling output:", error);
    }
  }

  function displayLiveOutput(transcript) {
    const container = document.getElementById("live-output");
    container.textContent = transcript;
    // Auto-scroll to bottom
    container.scrollTop = container.scrollHeight;
  }

  async function loadAndDisplayResult() {
    try {
      const response = await fetch(`/projects/${gtFilename}/bgmix/result`);
      
      if (!response.ok) {
        return;
      }

      const data = await response.json();
      
      if (data.status === "success" && data.html) {
        // Create an iframe to safely display the HTML
        const viewer = document.getElementById("html-viewer");
        const iframe = document.createElement("iframe");
        iframe.style.width = "100%";
        iframe.style.height = "600px";
        iframe.style.border = "none";
        viewer.innerHTML = "";
        viewer.appendChild(iframe);

        // Write the HTML content to the iframe
        const doc = iframe.contentDocument || iframe.contentWindow.document;
        doc.open();
        doc.write(data.html);
        doc.close();

        // Show result section
        document.getElementById("result-section").classList.remove("hidden");

        // Setup download link
        const downloadBtn = document.getElementById("download-button");
        downloadBtn.href = `/projects/${gtFilename}/bgmix/download`;
      }
    } catch (error) {
      console.error("Error loading result:", error);
    }
  }

  function updateStatus(status, message) {
    const statusIcon = document.getElementById("status-icon");
    const statusText = document.getElementById("status-text");
    const statusOutput = document.getElementById("output-status-text");

    statusText.textContent = message;
    statusOutput.textContent = message;

    // Update icon based on status
    if (status === "running") {
      statusIcon.className = "w-8 h-8 rounded-full bg-blue-200 flex items-center justify-center animate-spin";
      statusIcon.innerHTML = '<svg class="w-5 h-5 text-blue-600" fill="none" viewBox="0 0 24 24" stroke="currentColor"><circle cx="12" cy="12" r="1" fill="currentColor"/></svg>';
    } else if (status === "completed") {
      statusIcon.className = "w-8 h-8 rounded-full bg-emerald-200 flex items-center justify-center";
      statusIcon.innerHTML = '<svg class="w-5 h-5 text-emerald-600" fill="currentColor" viewBox="0 0 20 20"><path fill-rule="evenodd" d="M16.707 5.293a1 1 0 010 1.414l-8 8a1 1 0 01-1.414 0l-4-4a1 1 0 011.414-1.414L8 12.586l7.293-7.293a1 1 0 011.414 0z" clip-rule="evenodd"/></svg>';
    } else if (status === "error") {
      statusIcon.className = "w-8 h-8 rounded-full bg-red-200 flex items-center justify-center";
      statusIcon.innerHTML = '<svg class="w-5 h-5 text-red-600" fill="currentColor" viewBox="0 0 20 20"><path fill-rule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zM8.707 7.293a1 1 0 00-1.414 1.414L8.586 10l-1.293 1.293a1 1 0 101.414 1.414L10 11.414l1.293 1.293a1 1 0 001.414-1.414L11.414 10l1.293-1.293a1 1 0 00-1.414-1.414L10 8.586 8.707 7.293z" clip-rule="evenodd"/></svg>';
    }
  }

  function closeOutputModal() {
    document.getElementById("output-modal").classList.add("hidden");
  }

  // Allow keyboard escape to close modal
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeOutputModal();
  });

  if (initialBgmixCompleted) {
    updateStatus("completed", "BGmix completed successfully!");
    setRunButton("Run BGmix again");
    loadAndDisplayResult();
  } else if (initialBgmixStarted && initialBgmixStatus === "error") {
    updateStatus("error", "BGmix failed in the previous run.");
    setRunButton("Run BGmix");
  }
