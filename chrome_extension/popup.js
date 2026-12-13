document.addEventListener("DOMContentLoaded", async () => {
  const metaEl = document.getElementById("videoMeta");
  const statusEl = document.getElementById("status");
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });

  if (tab?.id) {
    chrome.tabs.sendMessage(tab.id, { type: "GET_VIDEO_INFO" }, (res) => {
      if (chrome.runtime.lastError || !res?.found) {
        metaEl.textContent = "No active YouTube video detected on this tab.";
      } else {
        metaEl.textContent = `${res.title} (${res.timestampLabel})`;
      }
    });
  }

  document.getElementById("captureBtn").addEventListener("click", () => {
    if (!tab?.id) return;
    statusEl.textContent = "Capturing & running local OCR...";
    chrome.tabs.sendMessage(tab.id, { type: "CAPTURE_AND_SAVE" }, (res) => {
      if (chrome.runtime.lastError) {
        statusEl.textContent = chrome.runtime.lastError.message;
      } else if (res?.ok) {
        statusEl.textContent = res.result.saved ? "Saved screenshot + OCR!" : `Skipped: ${res.result.reason}`;
      } else {
        statusEl.textContent = `Error: ${res?.error || "Unknown error"}`;
      }
    });
  });

  document.getElementById("openAppBtn").addEventListener("click", () => {
    chrome.tabs.create({ url: "http://127.0.0.1:8000" });
  });
});
