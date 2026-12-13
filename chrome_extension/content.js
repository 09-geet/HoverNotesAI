(() => {
  const BACKEND = "http://127.0.0.1:8000";

  function formatTime(sec) {
    const s = Math.max(0, Math.floor(sec || 0));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
  }

  function getYouTubeVideoInfo() {
    const video = document.querySelector("video.html5-main-video") || document.querySelector("video");
    const titleEl = document.querySelector("h1.ytd-watch-metadata yt-formatted-string") || document.querySelector("title");
    return {
      found: Boolean(video),
      title: titleEl ? titleEl.textContent.trim() : document.title,
      url: window.location.href,
      currentTime: video ? video.currentTime : 0,
      timestampLabel: formatTime(video ? video.currentTime : 0),
      videoElement: video,
    };
  }

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg.type === "GET_VIDEO_INFO") {
      const info = getYouTubeVideoInfo();
      sendResponse({
        found: info.found,
        title: info.title,
        url: info.url,
        currentTime: info.currentTime,
        timestampLabel: info.timestampLabel,
      });
      return true;
    }

    if (msg.type === "CAPTURE_AND_SAVE") {
      const info = getYouTubeVideoInfo();
      if (!info.videoElement) {
        sendResponse({ ok: false, error: "No HTML5 video element found on this page." });
        return true;
      }
      try {
        const canvas = document.createElement("canvas");
        canvas.width = info.videoElement.videoWidth || 1280;
        canvas.height = info.videoElement.videoHeight || 720;
        canvas.getContext("2d").drawImage(info.videoElement, 0, 0, canvas.width, canvas.height);
        const imageBase64 = canvas.toDataURL("image/png");

        fetch(`${BACKEND}/lectures`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ title: info.title, video_url: info.url, platform: "youtube" }),
        })
          .then((r) => r.json())
          .then((lec) =>
            fetch(`${BACKEND}/screenshots/base64`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                lecture_id: lec.id,
                image_base64: imageBase64,
                timestamp_sec: info.currentTime,
                timestamp_label: info.timestampLabel,
                skip_duplicates: true,
                run_ocr: true,
              }),
            })
          )
          .then((r) => r.json())
          .then((result) => sendResponse({ ok: true, result }))
          .catch((err) => sendResponse({ ok: false, error: err.message }));
      } catch (err) {
        sendResponse({ ok: false, error: `Canvas capture blocked (DRM/CORS): ${err.message}` });
      }
      return true;
    }
  });
})();
