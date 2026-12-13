const API = "";
let activeLectureId = null;
let autoSlideTimer = null;
let autoCheckInFlight = false;
let pendingCandidateBase64 = null;
let screenStream = null;
let screenVideoEl = null;

function isVideoReady(videoEl) {
  return Boolean(
    videoEl &&
      videoEl.readyState >= 2 &&
      videoEl.videoWidth > 0 &&
      videoEl.videoHeight > 0
  );
}

function hasLiveScreenStream() {
  if (!screenStream) return false;
  return screenStream.getVideoTracks().some((t) => t.readyState === "live");
}

function updateCaptureStatus() {
  const badge = document.getElementById("captureStatusText");
  const shareBtn = document.getElementById("screenShareBtn");
  const localVid = document.getElementById("localVideoPlayer");
  if (!badge || !shareBtn) return;

  if (hasLiveScreenStream() && isVideoReady(screenVideoEl)) {
    badge.textContent = "Screen/Tab Live";
    badge.className = "badge badge-ok";
    shareBtn.textContent = "Stop Screen/Tab";
    return;
  }
  shareBtn.textContent = "Capture Screen/Tab";
  if (localVid && !localVid.classList.contains("hidden") && isVideoReady(localVid)) {
    badge.textContent = "Local Video Ready";
    badge.className = "badge badge-ok";
  } else {
    badge.textContent = "No Stream";
    badge.className = "badge badge-warn";
  }
}

function waitForVideoFrame(videoEl, timeoutMs = 5000) {
  if (isVideoReady(videoEl)) return Promise.resolve();
  return new Promise((resolve, reject) => {
    let settled = false;
    const timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      cleanup();
      reject(new Error("Timed out waiting for video frames to become available."));
    }, timeoutMs);

    const onReady = () => {
      if (settled || !isVideoReady(videoEl)) return;
      settled = true;
      cleanup();
      resolve();
    };
    const onErr = () => {
      if (settled) return;
      settled = true;
      cleanup();
      reject(new Error("Video stream failed to load frames."));
    };
    const cleanup = () => {
      clearTimeout(timer);
      videoEl.removeEventListener("loadeddata", onReady);
      videoEl.removeEventListener("canplay", onReady);
      videoEl.removeEventListener("playing", onReady);
      videoEl.removeEventListener("error", onErr);
    };

    videoEl.addEventListener("loadeddata", onReady);
    videoEl.addEventListener("canplay", onReady);
    videoEl.addEventListener("playing", onReady);
    videoEl.addEventListener("error", onErr);
  });
}

function stopSlideDetection() {
  pendingCandidateBase64 = null;
  autoCheckInFlight = false;
  if (autoSlideTimer) {
    clearInterval(autoSlideTimer);
    autoSlideTimer = null;
  }
  const btn = document.getElementById("startSlideBtn");
  const toggle = document.getElementById("autoSlideToggle");
  const statusEl = document.getElementById("slideDetectStatus");
  if (btn) btn.textContent = "Start Slide";
  if (toggle) toggle.checked = false;
  if (statusEl) statusEl.classList.add("hidden");
}

async function startSlideDetection() {
  if (!getActiveCaptureVideo()) {
    await startScreenCapture();
  }
  if (autoSlideTimer) {
    clearInterval(autoSlideTimer);
  }
  pendingCandidateBase64 = null;
  autoSlideTimer = setInterval(() => captureCurrentFrame(true), 1500);

  const btn = document.getElementById("startSlideBtn");
  const toggle = document.getElementById("autoSlideToggle");
  const statusEl = document.getElementById("slideDetectStatus");
  if (btn) btn.textContent = "Stop Slide";
  if (toggle) toggle.checked = true;
  if (statusEl) {
    statusEl.textContent = "Slide Detection Active";
    statusEl.classList.remove("hidden");
  }
  // Sample immediately so the initial slide is registered without delay
  captureCurrentFrame(true);
}

function stopScreenCapture() {
  stopSlideDetection();
  if (screenStream) {
    screenStream.getTracks().forEach((t) => t.stop());
    screenStream = null;
  }
  if (screenVideoEl) {
    screenVideoEl.srcObject = null;
    screenVideoEl.classList.add("hidden");
  }
  updateCaptureStatus();
}

async function startScreenCapture() {
  if (!window.isSecureContext || !navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia) {
    throw new Error(
      "Screen/Tab capture requires Chrome over http://127.0.0.1:8000, http://localhost:8000, or HTTPS."
    );
  }
  stopScreenCapture();

  screenStream = await navigator.mediaDevices.getDisplayMedia({
    video: { cursor: "always" },
    audio: false,
  });

  const videoTrack = screenStream.getVideoTracks()[0];
  if (!videoTrack || videoTrack.readyState !== "live") {
    stopScreenCapture();
    throw new Error("No active video track returned by browser screen/tab picker.");
  }
  videoTrack.addEventListener("ended", () => {
    stopScreenCapture();
  });

  screenVideoEl = document.getElementById("screenShareVideo");
  screenVideoEl.muted = true;
  screenVideoEl.playsInline = true;
  screenVideoEl.srcObject = screenStream;

  const localVid = document.getElementById("localVideoPlayer");
  const yt = document.getElementById("youtubePlayer");
  if (localVid.classList.contains("hidden") && yt.classList.contains("hidden")) {
    document.getElementById("videoPlaceholder").classList.add("hidden");
    screenVideoEl.classList.remove("hidden");
  }

  await screenVideoEl.play();
  await waitForVideoFrame(screenVideoEl);
  updateCaptureStatus();
  return screenVideoEl;
}

function getActiveCaptureVideo() {
  const localVid = document.getElementById("localVideoPlayer");
  if (hasLiveScreenStream() && isVideoReady(screenVideoEl)) {
    return screenVideoEl;
  }
  if (localVid && !localVid.classList.contains("hidden") && isVideoReady(localVid)) {
    return localVid;
  }
  return null;
}

function formatTime(sec) {
  const s = Math.max(0, Math.floor(sec || 0));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
}

function getCurrentTimestampSec() {
  const localVid = document.getElementById("localVideoPlayer");
  if (!localVid.classList.contains("hidden") && !Number.isNaN(localVid.currentTime)) {
    return localVid.currentTime;
  }
  return 0;
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function renderSimpleMarkdown(md) {
  let html = escapeHtml(md);
  html = html.replace(/```([\s\S]*?)```/g, "<pre><code>$1</code></pre>");
  html = html.replace(/^### (.*$)/gim, "<h4>$1</h4>");
  html = html.replace(/^## (.*$)/gim, "<h3>$1</h3>");
  html = html.replace(/^# (.*$)/gim, "<h2>$1</h2>");
  html = html.replace(/\*\*(.*?)\*\*/g, "<strong>$1</strong>");
  html = html.replace(/\*(.*?)\*/g, "<em>$1</em>");
  html = html.replace(/^- (.*$)/gim, "<li>$1</li>");
  html = html.replace(/\n/g, "<br>");
  return html;
}

async function apiFetch(path, options = {}) {
  const res = await fetch(`${API}${path}`, options);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || res.statusText);
  }
  return res.json();
}

async function refreshHealth() {
  const badge = document.getElementById("healthBadge");
  try {
    const data = await apiFetch("/health");
    const hb = data.hoverbrain || {};
    document.getElementById("settingsModelName").textContent = hb.active_model || hb.configured_model || "Unavailable";
    if (data.status === "ok" && hb.hoverbrain_available) {
      badge.textContent = `HoverBrain Online (${hb.active_model})`;
      badge.className = "badge badge-ok";
    } else if (hb.ollama_connected) {
      badge.textContent = `Ollama Online (${hb.active_model || "No Model"})`;
      badge.className = "badge badge-warn";
    } else {
      badge.textContent = "Ollama Offline";
      badge.className = "badge badge-err";
    }
  } catch {
    badge.textContent = "Backend Offline";
    badge.className = "badge badge-err";
  }
}

async function loadLectures() {
  const list = document.getElementById("lectureList");
  const lectures = await apiFetch("/lectures");
  if (lectures.length === 0) {
    const created = await apiFetch("/lectures", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: "My First Lecture", platform: "youtube" }),
    });
    lectures.push(created);
  }
  if (!activeLectureId || !lectures.some((l) => l.id === activeLectureId)) {
    activeLectureId = lectures[0].id;
  }

  list.innerHTML = lectures
    .map(
      (l) => `
      <div class="lecture-item ${l.id === activeLectureId ? "active" : ""}" data-id="${l.id}">
        <div>
          <strong>${escapeHtml(l.title)}</strong>
          <small>${l.note_count ?? 0} notes • ${l.screenshot_count ?? 0} shots</small>
        </div>
        <button class="btn-icon del-lec-btn" data-id="${l.id}" title="Delete Lecture">✕</button>
      </div>`
    )
    .join("");

  list.querySelectorAll(".lecture-item").forEach((el) => {
    el.addEventListener("click", (e) => {
      if (e.target.classList.contains("del-lec-btn")) return;
      activeLectureId = Number(el.dataset.id);
      loadLectures();
      loadActiveLectureData();
    });
  });

  list.querySelectorAll(".del-lec-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = Number(btn.dataset.id);
      if (!confirm("Delete this lecture and its notes?")) return;
      await apiFetch(`/lectures/${id}`, { method: "DELETE" });
      if (activeLectureId === id) activeLectureId = null;
      await loadLectures();
      await loadActiveLectureData();
    });
  });
}

async function loadActiveLectureData(searchQuery = "") {
  if (!activeLectureId) return;
  const queryParam = searchQuery ? `&q=${encodeURIComponent(searchQuery)}` : "";
  const [notes, screenshots] = await Promise.all([
    apiFetch(`/notes?lecture_id=${activeLectureId}${queryParam}`),
    apiFetch(`/lectures/${activeLectureId}/screenshots`),
  ]);
  renderNotes(notes);
  renderScreenshots(screenshots);
  await loadChatHistory();
}

function renderNotes(notes) {
  const list = document.getElementById("notesList");
  if (!notes.length) {
    list.innerHTML = `<p style="color:var(--muted);font-size:0.82rem;">No notes yet. Add one above or ask HoverBrain.</p>`;
    return;
  }
  list.innerHTML = notes
    .map(
      (n) => `
      <div class="note-card">
        <div class="note-card-head">
          <div>
            <button class="ts-pill" data-ts="${n.timestamp_sec}">${escapeHtml(n.timestamp_label)}</button>
            <strong>${escapeHtml(n.title)}</strong>
            <small style="color:var(--muted)">[${escapeHtml(n.topic)}]</small>
          </div>
          <div>
            <button class="btn-icon edit-note-btn" data-id="${n.id}" title="Edit">✎</button>
            <button class="btn-icon del-note-btn" data-id="${n.id}" title="Delete">✕</button>
          </div>
        </div>
        <div>${renderSimpleMarkdown(n.content)}</div>
      </div>`
    )
    .join("");

  list.querySelectorAll(".ts-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      const localVid = document.getElementById("localVideoPlayer");
      if (!localVid.classList.contains("hidden")) {
        localVid.currentTime = Number(btn.dataset.ts || 0);
        localVid.play().catch(() => {});
      }
    });
  });

  list.querySelectorAll(".edit-note-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const note = notes.find((x) => x.id === Number(btn.dataset.id));
      if (!note) return;
      document.getElementById("editingNoteId").value = note.id;
      document.getElementById("noteTitleInput").value = note.title;
      document.getElementById("noteTopicInput").value = note.topic;
      document.getElementById("noteContentInput").value = note.content;
      document.getElementById("noteTsBtn").textContent = note.timestamp_label;
      document.getElementById("cancelEditBtn").classList.remove("hidden");
    });
  });

  list.querySelectorAll(".del-note-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await apiFetch(`/notes/${btn.dataset.id}`, { method: "DELETE" });
      await loadActiveLectureData(document.getElementById("searchInput").value);
      await loadLectures();
    });
  });
}

function renderScreenshots(screenshots) {
  const grid = document.getElementById("screenshotGrid");
  document.getElementById("screenshotMeta").textContent = `${screenshots.length} captured`;
  if (!screenshots.length) {
    grid.innerHTML = `<p style="color:var(--muted);font-size:0.82rem;">No screenshots captured yet.</p>`;
    return;
  }
  grid.innerHTML = screenshots
    .map(
      (s) => `
      <div class="screenshot-card">
        <img src="${s.url}" alt="Screenshot ${escapeHtml(s.timestamp_label)}" />
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <span class="ts-pill">${escapeHtml(s.timestamp_label)}</span>
          <small style="color:var(--muted)">${s.is_digital_board ? "Board/Slide" : "Scene"} • ${Number(s.slide_score || 0).toFixed(2)}</small>
        </div>
        <pre>${escapeHtml(s.ocr_text || "(No OCR text detected)")}</pre>
        <button class="btn btn-secondary btn-sm ask-ocr-btn" data-ocr="${escapeHtml(s.ocr_text || "")}">Ask HoverBrain</button>
      </div>`
    )
    .join("");

  grid.querySelectorAll(".ask-ocr-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const ocr = btn.dataset.ocr;
      if (!ocr) {
        alert("No OCR text was extracted from this screenshot.");
        return;
      }
      document.getElementById("chatInput").value = `Explain and create study notes from this slide OCR text:\n\n${ocr}`;
      document.getElementById("aiModeSelect").value = "topic_notes";
    });
  });
}

function captureFrameDataUrl(sourceVideo, maxWidth = null) {
  const canvas = document.getElementById("captureCanvas");
  const w = sourceVideo.videoWidth || 1280;
  const h = sourceVideo.videoHeight || 720;
  if (maxWidth && w > maxWidth) {
    canvas.width = maxWidth;
    canvas.height = Math.round((h * maxWidth) / w);
  } else {
    canvas.width = w;
    canvas.height = h;
  }
  const ctx = canvas.getContext("2d");
  ctx.drawImage(sourceVideo, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL(maxWidth ? "image/jpeg" : "image/png", 0.85);
}

async function captureCurrentFrame(isAuto = false) {
  if (!activeLectureId) return;
  let sourceVideo = getActiveCaptureVideo();

  if (!sourceVideo) {
    if (isAuto) {
      stopSlideDetection();
      updateCaptureStatus();
      return;
    }
    try {
      sourceVideo = await startScreenCapture();
    } catch (err) {
      alert(`Cannot capture frame: ${err.message}`);
      updateCaptureStatus();
      return;
    }
  }

  const sensitivity = document.getElementById("sensitivitySelect")?.value || "medium";
  const minIntervalSec = Number(document.getElementById("minIntervalInput")?.value || 5);
  const skipDuplicates = document.getElementById("skipDuplicatesToggle").checked;
  const runOcr = document.getElementById("runOcrToggle").checked;

  if (isAuto) {
    if (autoCheckInFlight) return;
    autoCheckInFlight = true;
    try {
      const sampleDataUrl = captureFrameDataUrl(sourceVideo, 480);
      const checkRes = await apiFetch("/screenshots/check", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          lecture_id: activeLectureId,
          image_base64: sampleDataUrl,
          candidate_base64: pendingCandidateBase64,
          sensitivity,
          min_interval_sec: minIntervalSec,
          skip_duplicates: skipDuplicates,
        }),
      });

      if (
        checkRes.reason === "candidate_detected_wait_stabilize" ||
        checkRes.reason === "stabilizing_transition"
      ) {
        pendingCandidateBase64 = sampleDataUrl;
        return;
      }

      if (!checkRes.should_capture) {
        pendingCandidateBase64 = null;
        return;
      }

      // Slide stabilized! Capture full-resolution PNG and save
      pendingCandidateBase64 = null;
      const fullDataUrl = captureFrameDataUrl(sourceVideo, null);
      const tsSec = getCurrentTimestampSec();
      const saveRes = await apiFetch("/screenshots/base64", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          lecture_id: activeLectureId,
          image_base64: fullDataUrl,
          timestamp_sec: tsSec,
          timestamp_label: formatTime(tsSec),
          skip_duplicates: skipDuplicates,
          run_ocr: runOcr,
          sensitivity,
          min_interval_sec: minIntervalSec,
          auto_mode: true,
          force_capture: false,
        }),
      });
      if (saveRes.saved) {
        await loadActiveLectureData();
        await loadLectures();
      }
    } catch {
      // Ignore transient auto-poll errors
    } finally {
      autoCheckInFlight = false;
    }
    return;
  }

  // Manual screenshot button: immediate capture
  try {
    const dataUrl = captureFrameDataUrl(sourceVideo, null);
    const tsSec = getCurrentTimestampSec();
    const res = await apiFetch("/screenshots/base64", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        lecture_id: activeLectureId,
        image_base64: dataUrl,
        timestamp_sec: tsSec,
        timestamp_label: formatTime(tsSec),
        skip_duplicates: skipDuplicates,
        run_ocr: runOcr,
        sensitivity,
        min_interval_sec: minIntervalSec,
        auto_mode: false,
        force_capture: true,
      }),
    });

    if (res.saved) {
      await loadActiveLectureData();
      await loadLectures();
    }
  } catch (err) {
    alert(`Screenshot capture failed: ${err.message}`);
  }
}

async function loadChatHistory() {
  const sessionId = `lecture_${activeLectureId || "default"}`;
  const data = await apiFetch(`/conversations/${sessionId}`);
  const box = document.getElementById("chatMessages");
  box.innerHTML = "";
  for (const m of data.messages) {
    appendChatBubble(m.role, m.content, m.model);
  }
}

function appendChatBubble(role, content, model = "") {
  const box = document.getElementById("chatMessages");
  const div = document.createElement("div");
  div.className = `chat-bubble ${role === "user" ? "chat-user" : "chat-assistant"}`;
  div.textContent = content;

  if (role === "assistant") {
    const meta = document.createElement("div");
    meta.className = "chat-meta";
    meta.innerHTML = `<span>${escapeHtml(model || "HoverBrain")}</span>`;
    const saveBtn = document.createElement("button");
    saveBtn.className = "ts-pill";
    saveBtn.textContent = "Save as Note";
    saveBtn.addEventListener("click", async () => {
      if (!activeLectureId) return;
      const ts = getCurrentTimestampSec();
      await apiFetch("/notes", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          lecture_id: activeLectureId,
          title: "HoverBrain AI Note",
          topic: document.getElementById("aiModeSelect").value,
          content,
          timestamp_sec: ts,
          timestamp_label: formatTime(ts),
          is_ai_generated: true,
        }),
      });
      await loadActiveLectureData();
      await loadLectures();
    });
    meta.appendChild(saveBtn);
    div.appendChild(meta);
  }
  box.appendChild(div);
  box.scrollTop = box.scrollHeight;
}

async function sendChat() {
  const input = document.getElementById("chatInput");
  const msg = input.value.trim();
  if (!msg) return;
  input.value = "";
  appendChatBubble("user", msg);

  try {
    const sessionId = `lecture_${activeLectureId || "default"}`;
    const res = await apiFetch("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: msg,
        session_id: sessionId,
        lecture_id: activeLectureId,
        mode: document.getElementById("aiModeSelect").value,
        system_prompt: document.getElementById("customSystemPrompt").value || null,
      }),
    });
    appendChatBubble("assistant", res.reply, `${res.model} • ${res.total_duration_ms}ms`);
  } catch (err) {
    appendChatBubble("assistant", `Error: ${err.message}`, "system");
  }
}

function setupFloatingDrag() {
  const panel = document.getElementById("floatingNotesPanel");
  const header = document.getElementById("floatingHeader");
  let dragging = false, offsetX = 0, offsetY = 0;

  header.addEventListener("mousedown", (e) => {
    if (e.target.tagName === "BUTTON") return;
    dragging = true;
    const rect = panel.getBoundingClientRect();
    offsetX = e.clientX - rect.left;
    offsetY = e.clientY - rect.top;
  });
  window.addEventListener("mousemove", (e) => {
    if (!dragging) return;
    panel.style.left = `${Math.max(0, e.clientX - offsetX)}px`;
    panel.style.top = `${Math.max(0, e.clientY - offsetY)}px`;
    panel.style.right = "auto";
    panel.style.bottom = "auto";
  });
  window.addEventListener("mouseup", () => { dragging = false; });
}

function parseYouTubeEmbed(url) {
  const match = url.match(/(?:v=|youtu\.be\/)([A-Za-z0-9_-]{11})/);
  return match ? `https://www.youtube.com/embed/${match[1]}?enablejsapi=1` : null;
}

window.addEventListener("DOMContentLoaded", async () => {
  const savedTheme = localStorage.getItem("hovernotes_theme") || "dark";
  document.documentElement.setAttribute("data-theme", savedTheme);

  setupFloatingDrag();
  await refreshHealth();
  await loadLectures();
  await loadActiveLectureData();

  setInterval(() => {
    const ts = getCurrentTimestampSec();
    document.getElementById("currentTsLabel").textContent = formatTime(ts);
  }, 500);

  document.getElementById("themeToggleBtn").addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme");
    const next = cur === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("hovernotes_theme", next);
  });

  document.getElementById("toggleFloatingBtn").addEventListener("click", () => {
    document.getElementById("floatingNotesPanel").classList.toggle("hidden");
  });

  document.getElementById("dockNotesBtn").addEventListener("click", () => {
    document.getElementById("floatingNotesPanel").classList.toggle("minimized");
  });

  document.getElementById("newLectureBtn").addEventListener("click", async () => {
    const title = prompt("Enter lecture title:", "New Lecture");
    if (!title) return;
    const created = await apiFetch("/lectures", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title }),
    });
    activeLectureId = created.id;
    await loadLectures();
    await loadActiveLectureData();
  });

  document.getElementById("loadVideoUrlBtn").addEventListener("click", () => {
    const url = document.getElementById("videoUrlInput").value.trim();
    const embed = parseYouTubeEmbed(url);
    const yt = document.getElementById("youtubePlayer");
    const lv = document.getElementById("localVideoPlayer");
    const ph = document.getElementById("videoPlaceholder");
    if (embed) {
      lv.classList.add("hidden");
      ph.classList.add("hidden");
      yt.src = embed;
      yt.classList.remove("hidden");
    } else {
      alert("Enter a valid YouTube URL (or use 'Local Video' / 'Capture Screen/Tab').");
    }
  });

  document.getElementById("localVideoInput").addEventListener("change", (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const lv = document.getElementById("localVideoPlayer");
    document.getElementById("youtubePlayer").classList.add("hidden");
    document.getElementById("videoPlaceholder").classList.add("hidden");
    if (screenVideoEl) screenVideoEl.classList.add("hidden");
    lv.src = URL.createObjectURL(file);
    lv.classList.remove("hidden");
    lv.addEventListener("loadeddata", updateCaptureStatus, { once: true });
    lv.addEventListener("canplay", updateCaptureStatus, { once: true });
    lv.play().catch(() => {});
  });

  document.getElementById("screenShareBtn").addEventListener("click", async () => {
    if (hasLiveScreenStream()) {
      stopScreenCapture();
      return;
    }
    try {
      await startScreenCapture();
    } catch (err) {
      alert(`Screen capture cancelled or unavailable: ${err.message}`);
      updateCaptureStatus();
    }
  });

  document.getElementById("captureFrameBtn").addEventListener("click", () => captureCurrentFrame(false));

  document.getElementById("startSlideBtn").addEventListener("click", async () => {
    if (autoSlideTimer) {
      stopSlideDetection();
      return;
    }
    try {
      await startSlideDetection();
    } catch (err) {
      stopSlideDetection();
      alert(`Start a local video or Screen/Tab capture first: ${err.message}`);
    }
  });

  document.getElementById("autoSlideToggle").addEventListener("change", async (e) => {
    if (e.target.checked) {
      try {
        await startSlideDetection();
      } catch (err) {
        stopSlideDetection();
        alert(`Start a local video or Screen/Tab capture first: ${err.message}`);
      }
    } else {
      stopSlideDetection();
    }
  });

  document.getElementById("insertTsBtn").addEventListener("click", () => {
    const ts = formatTime(getCurrentTimestampSec());
    document.getElementById("noteTsBtn").textContent = ts;
    document.getElementById("noteContentInput").value += `\n[${ts}] `;
  });

  document.getElementById("noteTsBtn").addEventListener("click", () => {
    document.getElementById("noteTsBtn").textContent = formatTime(getCurrentTimestampSec());
  });

  document.querySelectorAll(".md-toolbar button[data-md]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const ta = document.getElementById("noteContentInput");
      ta.value += btn.dataset.md.replace(/\\n/g, "\n");
      ta.focus();
    });
  });

  document.getElementById("togglePreviewBtn").addEventListener("click", () => {
    const preview = document.getElementById("notePreviewPane");
    const ta = document.getElementById("noteContentInput");
    preview.innerHTML = renderSimpleMarkdown(ta.value);
    preview.classList.toggle("hidden");
    ta.classList.toggle("hidden");
  });

  document.getElementById("saveNoteBtn").addEventListener("click", async () => {
    const content = document.getElementById("noteContentInput").value.trim();
    if (!content || !activeLectureId) return;
    const editingId = document.getElementById("editingNoteId").value;
    const tsLabel = document.getElementById("noteTsBtn").textContent;
    const payload = {
      lecture_id: activeLectureId,
      title: document.getElementById("noteTitleInput").value.trim() || "Untitled Note",
      topic: document.getElementById("noteTopicInput").value.trim() || "General",
      content,
      timestamp_sec: getCurrentTimestampSec(),
      timestamp_label: tsLabel,
    };

    if (editingId) {
      await apiFetch(`/notes/${editingId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
    } else {
      await apiFetch("/notes", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
    }

    document.getElementById("editingNoteId").value = "";
    document.getElementById("noteTitleInput").value = "";
    document.getElementById("noteContentInput").value = "";
    document.getElementById("cancelEditBtn").classList.add("hidden");
    await loadActiveLectureData();
    await loadLectures();
  });

  document.getElementById("cancelEditBtn").addEventListener("click", () => {
    document.getElementById("editingNoteId").value = "";
    document.getElementById("noteTitleInput").value = "";
    document.getElementById("noteContentInput").value = "";
    document.getElementById("cancelEditBtn").classList.add("hidden");
  });

  document.getElementById("searchInput").addEventListener("input", (e) => {
    loadActiveLectureData(e.target.value);
  });

  document.getElementById("sendChatBtn").addEventListener("click", sendChat);
  document.getElementById("chatInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendChat();
    }
  });
  document.getElementById("clearChatBtn").addEventListener("click", async () => {
    const sessionId = `lecture_${activeLectureId || "default"}`;
    await apiFetch(`/conversations/${sessionId}`, { method: "DELETE" });
    document.getElementById("chatMessages").innerHTML = "";
  });

  document.getElementById("exportMdBtn").addEventListener("click", () => {
    if (activeLectureId) window.open(`/lectures/${activeLectureId}/export/markdown`, "_blank");
  });
  document.getElementById("exportPdfBtn").addEventListener("click", () => {
    if (activeLectureId) window.open(`/lectures/${activeLectureId}/export/pdf`, "_blank");
  });
  document.getElementById("backupBtn").addEventListener("click", async () => {
    const res = await apiFetch("/backup", { method: "POST" });
    alert(`Local backup saved:\n${res.json_backup}`);
  });

  document.getElementById("settingsBtn").addEventListener("click", async () => {
    const backups = await apiFetch("/backups");
    const box = document.getElementById("backupList");
    box.innerHTML = backups.length
      ? backups.map((b) => `<button class="btn btn-secondary btn-sm restore-btn" data-file="${escapeHtml(b)}">Restore ${escapeHtml(b)}</button>`).join(" ")
      : "<small>No backups yet.</small>";
    box.querySelectorAll(".restore-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!confirm(`Restore from ${btn.dataset.file}?`)) return;
        await apiFetch("/restore", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ backup_filename: btn.dataset.file }),
        });
        await loadLectures();
        await loadActiveLectureData();
        alert("Backup restored!");
      });
    });
    document.getElementById("settingsModal").classList.remove("hidden");
  });
  document.getElementById("closeSettingsBtn").addEventListener("click", () => {
    document.getElementById("settingsModal").classList.add("hidden");
  });
});
