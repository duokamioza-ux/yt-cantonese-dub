/* YuetVoice Studio Frontend — Real-Time YouTube & Live Audio Cantonese Dubbing Engine */

(() => {
  "use strict";

  const STORAGE_KEY = "yuetvoice_studio_settings_v1";

  const state = {
    mode: "youtube", // "youtube" | "live"
    videoId: "",
    videoTitle: "",
    cues: [], // [{ index, start, duration, end, text }]
    dubCache: new Map(), // cueIndex -> { cantonese_text, audioUrl, provider, latency_ms }
    inflight: new Set(),
    activeCueIndex: -1,
    lastSpokenIndex: -1,
    dubEnabled: true,
    subsEnabled: true,
    isDubSpeaking: false,
    duckRestoreTimer: null,
    ytPlayer: null,
    ytApiReady: false,
    pendingVideoId: null,
    syncTimer: null,
    // Standalone timeline playback (works even if YouTube iframe is muted/unstarted)
    timelinePlaying: false,
    timelineClock: 0,
    timelineRaf: null,
    timelineLastTick: 0,
    // Live audio mode
    ws: null,
    liveMode: null, // "speech" | "tab" | null
    speechRec: null,
    tabStream: null,
    mediaRecorder: null,
    audioCtx: null,
    analyser: null,
    waveRaf: null,
    liveQueue: [],
    liveSpeaking: false,
    liveCount: 0,
    // Studio settings
    settings: {
      sourceLang: "en",
      style: "colloquial_yue",
      provider: "free",
      apiKey: "",
      voice: "zh-HK-HiuGaaiNeural",
      duckVolume: 15,
      baseVolume: 85,
      dubVolume: 100,
      speed: "auto",
      cookiesBrowser: "none",
    },
  };

  // DOM helpers
  const $ = (id) => document.getElementById(id);

  const els = {
    tabYoutube: $("tab-youtube"),
    tabLive: $("tab-live"),
    viewYoutube: $("view-youtube"),
    viewLive: $("view-live"),
    engineSummaryLabel: $("engine-summary-label"),
    ytLoadForm: $("yt-load-form"),
    ytUrlInput: $("yt-url-input"),
    btnLoadYt: $("btn-load-yt"),
    btnLoadDemo: $("btn-load-demo"),
    btnEmptyDemo: $("btn-empty-demo"),
    btnEmptyLive: $("btn-empty-live"),
    btnOpenPaste: $("btn-open-paste"),
    ytNotice: $("yt-notice"),
    ytNoticeTitle: $("yt-notice-title"),
    ytNoticeText: $("yt-notice-text"),
    ytNoticeActions: $("yt-notice-actions"),
    stageEmpty: $("stage-empty"),
    subtitleOverlay: $("subtitle-overlay"),
    onAirBadge: $("on-air-badge"),
    subCantonese: $("sub-cantonese"),
    subSource: $("sub-source"),
    btnToggleDub: $("btn-toggle-dub"),
    dubMasterLabel: $("dub-master-label"),
    btnTimelinePlay: $("btn-timeline-play"),
    labelPlayTimeline: $("label-play-timeline"),
    selectVoice: $("select-voice"),
    btnPreviewVoice: $("btn-preview-voice"),
    sliderDuck: $("slider-duck"),
    duckValLabel: $("duck-val-label"),
    selectSpeed: $("select-speed"),
    btnToggleSubs: $("btn-toggle-subs"),
    bufferTelemetry: $("buffer-telemetry"),
    instantDubForm: $("instant-dub-form"),
    instantInput: $("instant-input"),
    btnInstantDub: $("btn-instant-dub"),
    instantResult: $("instant-result"),
    instantCantonese: $("instant-cantonese"),
    instantMeta: $("instant-meta"),
    railVideoTitle: $("rail-video-title"),
    railMeta: $("rail-meta"),
    btnExportSrt: $("btn-export-srt"),
    transcriptList: $("transcript-list"),
    dubAudio: $("dub-audio-player"),
    // Settings drawer
    btnOpenSettings: $("btn-open-settings"),
    btnCloseSettings: $("btn-close-settings"),
    btnSaveSettings: $("btn-save-settings"),
    settingsBackdrop: $("settings-backdrop"),
    settingsDrawer: $("settings-drawer"),
    cfgSourceLang: $("cfg-source-lang"),
    cfgStyle: $("cfg-style"),
    cfgProvider: $("cfg-provider"),
    cfgCookiesBrowser: $("cfg-cookies-browser"),
    cfgApiKey: $("cfg-api-key"),
    cfgBaseVol: $("cfg-base-vol"),
    baseVolVal: $("base-vol-val"),
    cfgDubVol: $("cfg-dub-vol"),
    dubVolVal: $("dub-vol-val"),
    // Paste modal
    pasteBackdrop: $("paste-backdrop"),
    pasteModal: $("paste-modal"),
    btnClosePaste: $("btn-close-paste"),
    btnCancelPaste: $("btn-cancel-paste"),
    btnSubmitPaste: $("btn-submit-paste"),
    pasteYtUrl: $("paste-yt-url"),
    pasteTranscriptText: $("paste-transcript-text"),
    fileSrtInput: $("file-srt-input"),
    // Live Audio mode
    wsStatusPill: $("ws-status-pill"),
    waveformCanvas: $("waveform-canvas"),
    liveCurrentYue: $("live-current-yue"),
    liveCurrentSrc: $("live-current-src"),
    btnLiveSpeech: $("btn-live-speech"),
    btnLiveTab: $("btn-live-tab"),
    liveActiveBar: $("live-active-bar"),
    liveActiveLabel: $("live-active-label"),
    btnStopLive: $("btn-stop-live"),
    liveManualForm: $("live-manual-form"),
    liveManualInput: $("live-manual-input"),
    liveFeedList: $("live-feed-list"),
    liveFeedCount: $("live-feed-count"),
    btnClearLive: $("btn-clear-live"),
  };

  /* --------------------------------------------------------------------------
     Settings Persistence & UI Sync
  -------------------------------------------------------------------------- */
  function loadSettings() {
    try {
      const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
      if (saved && typeof saved === "object") {
        Object.assign(state.settings, saved);
      }
    } catch {
      // ignore storage errors
    }
    syncSettingsToControls();
  }

  function saveSettings() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(state.settings));
    } catch {
      // ignore
    }
    syncSettingsToControls();
  }

  function voiceShortLabel(voiceId) {
    if (voiceId === "zh-HK-WanLungNeural") return "雲龍";
    if (voiceId === "zh-HK-HiuMaanNeural") return "曉曼";
    if (voiceId === "browser-zh-HK") return "Browser 粵語";
    return "曉佳";
  }

  function syncSettingsToControls() {
    const s = state.settings;
    els.selectVoice.value = s.voice;
    els.sliderDuck.value = String(s.duckVolume);
    els.duckValLabel.textContent = `${s.duckVolume}%`;
    els.selectSpeed.value = s.speed;

    els.cfgSourceLang.value = s.sourceLang;
    els.cfgStyle.value = s.style;
    els.cfgProvider.value = s.provider;
    if (els.cfgCookiesBrowser) els.cfgCookiesBrowser.value = s.cookiesBrowser || "none";
    els.cfgApiKey.value = s.apiKey;
    els.cfgBaseVol.value = String(s.baseVolume);
    els.baseVolVal.textContent = `${s.baseVolume}%`;
    els.cfgDubVol.value = String(s.dubVolume);
    els.dubVolVal.textContent = `${s.dubVolume}%`;
    els.dubAudio.volume = Math.max(0, Math.min(1, s.dubVolume / 100));

    const provName =
      s.provider === "gemini"
        ? "Gemini"
        : s.provider === "openai"
        ? "OpenAI"
        : "Free Native 粵語";
    els.engineSummaryLabel.textContent = `${provName} · ${voiceShortLabel(s.voice)}`;
  }

  function clearDubCache() {
    for (const entry of state.dubCache.values()) {
      if (entry.audioUrl) URL.revokeObjectURL(entry.audioUrl);
    }
    state.dubCache.clear();
    state.inflight.clear();
    state.lastSpokenIndex = -1;
    if (state.cues.length) {
      renderTranscriptList();
      prefetchFrom(Math.max(0, state.activeCueIndex));
    }
  }

  /* --------------------------------------------------------------------------
     Utilities
  -------------------------------------------------------------------------- */
  function formatTime(sec) {
    const total = Math.max(0, Math.floor(sec || 0));
    const m = Math.floor(total / 60);
    const s = total % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  function formatSrtTime(sec) {
    const msTotal = Math.max(0, Math.round((sec || 0) * 1000));
    const h = Math.floor(msTotal / 3600000);
    const m = Math.floor((msTotal % 3600000) / 60000);
    const s = Math.floor((msTotal % 60000) / 1000);
    const ms = msTotal % 1000;
    return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")},${String(ms).padStart(3, "0")}`;
  }

  function base64ToBlobUrl(b64, mime = "audio/mpeg") {
    if (!b64) return "";
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return URL.createObjectURL(new Blob([bytes], { type: mime }));
  }

  async function safeJson(resp) {
    const text = await resp.text();
    try {
      return JSON.parse(text);
    } catch {
      throw new Error(`Server returned HTTP ${resp.status}: ${text.slice(0, 120) || "empty response"}`);
    }
  }

  function showNotice(title, message, actions = []) {
    els.ytNoticeTitle.textContent = title;
    els.ytNoticeText.textContent = message;
    els.ytNoticeActions.innerHTML = "";
    actions.forEach(({ label, onClick, primary }) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = primary ? "btn-primary" : "btn-subtle";
      btn.textContent = label;
      btn.addEventListener("click", onClick);
      els.ytNoticeActions.appendChild(btn);
    });
    els.ytNotice.classList.remove("is-hidden");
  }

  function hideNotice() {
    els.ytNotice.classList.add("is-hidden");
  }

  /* --------------------------------------------------------------------------
     YouTube IFrame Player & Auto-Ducking
  -------------------------------------------------------------------------- */
  window.onYouTubeIframeAPIReady = () => {
    state.ytApiReady = true;
    if (state.pendingVideoId) {
      mountYouTubePlayer(state.pendingVideoId);
      state.pendingVideoId = null;
    }
  };

  function mountYouTubePlayer(videoId) {
    if (!videoId) return;
    els.stageEmpty.classList.add("is-hidden");

    if (state.ytPlayer && typeof state.ytPlayer.loadVideoById === "function") {
      state.ytPlayer.loadVideoById(videoId);
      return;
    }

    if (!window.YT || !window.YT.Player) {
      state.pendingVideoId = videoId;
      return;
    }

    state.ytPlayer = new window.YT.Player("yt-player-host", {
      videoId,
      playerVars: {
        rel: 0,
        modestbranding: 1,
        playsinline: 1,
        cc_load_policy: 0,
      },
      events: {
        onReady: (e) => {
          try {
            e.target.setVolume(state.settings.baseVolume);
          } catch {
            // ignore
          }
        },
        onStateChange: onYouTubeStateChange,
      },
    });
  }

  function onYouTubeStateChange(event) {
    const YTState = window.YT ? window.YT.PlayerState : null;
    if (!YTState) return;

    if (event.data === YTState.PLAYING) {
      stopStandaloneTimeline();
      startSyncLoop();
    } else if (event.data === YTState.PAUSED || event.data === YTState.ENDED) {
      stopSyncLoop();
      stopCurrentDubAudio();
    }
  }

  function setYouTubeVolume(vol) {
    if (state.ytPlayer && typeof state.ytPlayer.setVolume === "function") {
      try {
        state.ytPlayer.setVolume(Math.max(0, Math.min(100, Math.round(vol))));
      } catch {
        // ignore
      }
    }
  }

  function duckOriginalAudio(ducking) {
    if (state.duckRestoreTimer) {
      clearTimeout(state.duckRestoreTimer);
      state.duckRestoreTimer = null;
    }
    if (ducking) {
      state.isDubSpeaking = true;
      els.onAirBadge.classList.remove("is-hidden");
      setYouTubeVolume(state.settings.duckVolume);
    } else {
      state.duckRestoreTimer = setTimeout(() => {
        state.isDubSpeaking = false;
        els.onAirBadge.classList.add("is-hidden");
        setYouTubeVolume(state.settings.baseVolume);
      }, 360);
    }
  }

  /* --------------------------------------------------------------------------
     Dubbing Lookahead Cache & Speech Playback
  -------------------------------------------------------------------------- */
  async function ensureCueDubbed(cueIndex) {
    if (cueIndex < 0 || cueIndex >= state.cues.length) return null;
    if (state.dubCache.has(cueIndex)) return state.dubCache.get(cueIndex);
    if (state.inflight.has(cueIndex)) return null;

    const cue = state.cues[cueIndex];
    state.inflight.add(cueIndex);
    updateCueRowUI(cueIndex, "loading");

    const useBrowserTts = state.settings.voice === "browser-zh-HK";
    const contextLines = state.cues
      .slice(Math.max(0, cueIndex - 2), cueIndex)
      .map((c) => c.text);

    const rateNum = state.settings.speed === "auto" ? 1.06 : parseFloat(state.settings.speed) || 1.05;

    try {
      const resp = await fetch("/api/dub/segment", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: cue.text,
          index: cue.index,
          start: cue.start,
          duration: cue.duration,
          source_lang: state.settings.sourceLang,
          style: state.settings.style,
          voice: useBrowserTts ? "zh-HK-HiuGaaiNeural" : state.settings.voice,
          rate: rateNum,
          provider: state.settings.provider,
          api_key: state.settings.apiKey || null,
          context: contextLines,
          synthesize_audio: !useBrowserTts,
        }),
      });

      if (!resp.ok) {
        const err = await resp.json().catch(() => ({ detail: `HTTP ${resp.status}` }));
        throw new Error(err.detail || `HTTP ${resp.status}`);
      }

      const data = await resp.json();
      const entry = {
        cantonese_text: data.cantonese_text,
        audioUrl: data.audio_base64 ? base64ToBlobUrl(data.audio_base64, data.audio_mime) : "",
        provider: data.provider,
        latency_ms: data.latency_ms,
      };
      state.dubCache.set(cueIndex, entry);
      updateCueRowUI(cueIndex, "ready");
      updateTelemetry(data.latency_ms);

      // If playback is currently on this cue and waiting for it, display & speak immediately
      if (state.activeCueIndex === cueIndex) {
        renderActiveSubtitle(cue, entry);
        if (state.dubEnabled && state.lastSpokenIndex !== cueIndex) {
          playDubEntry(cue, entry);
        }
      }
      return entry;
    } catch (err) {
      updateCueRowUI(cueIndex, "error");
      showNotice("Translation Notice", err.message || "Could not dub segment.");
      return null;
    } finally {
      state.inflight.delete(cueIndex);
    }
  }

  function prefetchFrom(startIdx, windowSize = 3) {
    for (let i = startIdx; i < Math.min(state.cues.length, startIdx + windowSize); i++) {
      if (!state.dubCache.has(i) && !state.inflight.has(i)) {
        ensureCueDubbed(i);
      }
    }
  }

  function updateTelemetry(lastLatencyMs) {
    const buffered = state.dubCache.size;
    const total = state.cues.length;
    const latStr = typeof lastLatencyMs === "number" ? ` · ${lastLatencyMs}ms` : "";
    els.bufferTelemetry.textContent = total ? `${buffered}/${total} buffered${latStr}` : "Idle";
  }

  function stopCurrentDubAudio() {
    els.dubAudio.pause();
    els.dubAudio.currentTime = 0;
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    duckOriginalAudio(false);
  }

  function speakBrowserCantonese(text, rate = 1.05, onDone) {
    if (!("speechSynthesis" in window) || !text) {
      if (onDone) onDone();
      return;
    }
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = "zh-HK";
    utter.rate = Math.min(1.35, Math.max(0.85, rate));
    utter.volume = state.settings.dubVolume / 100;
    const voices = window.speechSynthesis.getVoices();
    const hkVoice = voices.find((v) => /zh[-_]HK|yue/i.test(v.lang)) || voices.find((v) => /cantonese|sinji/i.test(v.name));
    if (hkVoice) utter.voice = hkVoice;
    utter.onstart = () => duckOriginalAudio(true);
    utter.onend = () => {
      duckOriginalAudio(false);
      if (onDone) onDone();
    };
    utter.onerror = () => {
      duckOriginalAudio(false);
      if (onDone) onDone();
    };
    window.speechSynthesis.speak(utter);
  }

  function playDubEntry(cue, entry) {
    if (!state.dubEnabled || !entry) return;
    state.lastSpokenIndex = cue.index;

    const useBrowserTts = state.settings.voice === "browser-zh-HK" || !entry.audioUrl;
    if (useBrowserTts) {
      const rate = state.settings.speed === "auto" ? 1.08 : parseFloat(state.settings.speed) || 1.05;
      speakBrowserCantonese(entry.cantonese_text, rate);
      return;
    }

    const audio = els.dubAudio;
    audio.pause();
    audio.src = entry.audioUrl;
    audio.volume = state.settings.dubVolume / 100;

    audio.onloadedmetadata = () => {
      if (state.settings.speed === "auto" && cue.duration > 0 && audio.duration > cue.duration * 1.04) {
        audio.playbackRate = Math.min(1.28, Math.max(1.0, audio.duration / cue.duration));
      } else {
        audio.playbackRate = state.settings.speed === "auto" ? 1.0 : parseFloat(state.settings.speed) || 1.0;
      }
    };

    audio.onplay = () => duckOriginalAudio(true);
    audio.onended = () => duckOriginalAudio(false);
    audio.onerror = () => duckOriginalAudio(false);

    audio.play().catch(() => {
      // Autoplay blocked before user gesture
      duckOriginalAudio(false);
    });
  }

  /* --------------------------------------------------------------------------
     Timeline Sync Loop (YouTube Player + Standalone Dub Mode)
  -------------------------------------------------------------------------- */
  function findCueAtTime(t) {
    for (let i = 0; i < state.cues.length; i++) {
      const c = state.cues[i];
      if (t >= c.start - 0.15 && t <= c.end + 0.25) return i;
    }
    return -1;
  }

  function handleClockTick(currentTime) {
    if (!state.cues.length) return;
    const idx = findCueAtTime(currentTime);
    if (idx === -1) return;

    if (idx !== state.activeCueIndex) {
      activateCue(idx, true);
    }
  }

  function activateCue(idx, shouldSpeak = true) {
    if (idx < 0 || idx >= state.cues.length) return;
    state.activeCueIndex = idx;
    const cue = state.cues[idx];
    const cached = state.dubCache.get(idx);

    renderActiveSubtitle(cue, cached);
    highlightActiveCueRow(idx);
    prefetchFrom(idx, 4);

    if (cached && shouldSpeak && state.dubEnabled && state.lastSpokenIndex !== idx) {
      playDubEntry(cue, cached);
    }
  }

  function renderActiveSubtitle(cue, dubEntry) {
    if (!state.subsEnabled) {
      els.subtitleOverlay.classList.add("is-hidden");
      return;
    }
    els.subtitleOverlay.classList.remove("is-hidden");
    els.subCantonese.textContent = dubEntry ? dubEntry.cantonese_text : "翻譯緊廣東話…";
    els.subSource.textContent = cue.text;
  }

  function startSyncLoop() {
    stopSyncLoop();
    state.syncTimer = setInterval(() => {
      if (!state.ytPlayer || typeof state.ytPlayer.getCurrentTime !== "function") return;
      const t = state.ytPlayer.getCurrentTime();
      handleClockTick(t);
    }, 120);
  }

  function stopSyncLoop() {
    if (state.syncTimer) {
      clearInterval(state.syncTimer);
      state.syncTimer = null;
    }
  }

  // Standalone Dub Timeline Playback (plays cues in real time even without YouTube audio)
  function startStandaloneTimeline() {
    if (!state.cues.length) return;
    state.timelinePlaying = true;
    els.labelPlayTimeline.textContent = "Pause Dub";

    // Also try starting YT player if ready
    if (state.ytPlayer && typeof state.ytPlayer.playVideo === "function") {
      try {
        state.ytPlayer.playVideo();
      } catch {
        // fallback to standalone clock below
      }
    }

    if (state.activeCueIndex >= 0 && state.activeCueIndex < state.cues.length) {
      state.timelineClock = state.cues[state.activeCueIndex].start;
    } else {
      state.timelineClock = state.cues[0].start;
    }
    state.lastSpokenIndex = -1;
    state.timelineLastTick = performance.now();

    const step = (now) => {
      if (!state.timelinePlaying) return;
      const dt = (now - state.timelineLastTick) / 1000;
      state.timelineLastTick = now;
      state.timelineClock += dt;
      handleClockTick(state.timelineClock);

      const lastEnd = state.cues[state.cues.length - 1].end + 1.5;
      if (state.timelineClock > lastEnd) {
        stopStandaloneTimeline();
        return;
      }
      state.timelineRaf = requestAnimationFrame(step);
    };
    state.timelineRaf = requestAnimationFrame(step);
  }

  function stopStandaloneTimeline() {
    state.timelinePlaying = false;
    els.labelPlayTimeline.textContent = "Play Dub";
    if (state.timelineRaf) {
      cancelAnimationFrame(state.timelineRaf);
      state.timelineRaf = null;
    }
    stopCurrentDubAudio();
  }

  /* --------------------------------------------------------------------------
     Transcript Rail Rendering & Export SRT
  -------------------------------------------------------------------------- */
  function renderTranscriptList() {
    els.transcriptList.innerHTML = "";
    if (!state.cues.length) {
      els.transcriptList.innerHTML = `<div class="rail-empty"><p>No transcript cues loaded yet.</p></div>`;
      els.btnExportSrt.disabled = true;
      return;
    }

    els.btnExportSrt.disabled = false;
    const frag = document.createDocumentFragment();
    state.cues.forEach((cue) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "cue-item";
      btn.dataset.index = String(cue.index);
      btn.setAttribute("role", "listitem");

      const cached = state.dubCache.get(cue.index);
      btn.innerHTML = `
        <div class="cue-top">
          <span class="cue-time">${formatTime(cue.start)}</span>
          <span class="cue-badge ${cached ? "is-ready" : ""}">${cached ? "粵語 Ready" : "Queued"}</span>
        </div>
        <div class="cue-yue ${cached ? "" : "is-pending"}">${cached ? escapeHtml(cached.cantonese_text) : "Waiting for lookahead…"}</div>
        <div class="cue-src">${escapeHtml(cue.text)}</div>
      `;

      btn.addEventListener("click", () => {
        state.lastSpokenIndex = -1;
        state.timelineClock = cue.start;
        if (state.ytPlayer && typeof state.ytPlayer.seekTo === "function") {
          try {
            state.ytPlayer.seekTo(cue.start, true);
            state.ytPlayer.playVideo();
          } catch {
            // ignore
          }
        }
        activateCue(cue.index, true);
      });

      frag.appendChild(btn);
    });
    els.transcriptList.appendChild(frag);
  }

  function updateCueRowUI(cueIndex, status) {
    const row = els.transcriptList.querySelector(`.cue-item[data-index="${cueIndex}"]`);
    if (!row) return;
    const badge = row.querySelector(".cue-badge");
    const yueEl = row.querySelector(".cue-yue");
    const cached = state.dubCache.get(cueIndex);

    if (status === "loading") {
      badge.className = "cue-badge is-loading";
      badge.textContent = "Translating…";
    } else if (status === "ready" && cached) {
      badge.className = "cue-badge is-ready";
      badge.textContent = `${cached.latency_ms}ms`;
      yueEl.className = "cue-yue";
      yueEl.textContent = cached.cantonese_text;
    } else if (status === "error") {
      badge.className = "cue-badge";
      badge.textContent = "Retry";
    }
  }

  function highlightActiveCueRow(idx) {
    els.transcriptList.querySelectorAll(".cue-item.is-active").forEach((el) => el.classList.remove("is-active"));
    const row = els.transcriptList.querySelector(`.cue-item[data-index="${idx}"]`);
    if (row) {
      row.classList.add("is-active");
      row.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function exportCantoneseSrt() {
    if (!state.cues.length) return;
    const blocks = state.cues.map((cue, idx) => {
      const cached = state.dubCache.get(cue.index);
      const yue = cached ? cached.cantonese_text : cue.text;
      return `${idx + 1}\n${formatSrtTime(cue.start)} --> ${formatSrtTime(cue.end)}\n${yue}\n${cue.text}`;
    });
    const blob = new Blob([blocks.join("\n\n") + "\n"], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${state.videoId || "yuetvoice"}-cantonese.srt`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  /* --------------------------------------------------------------------------
     Loading Videos, Demo & Pasted Transcripts
  -------------------------------------------------------------------------- */
  function loadSessionData(data) {
    stopStandaloneTimeline();
    stopSyncLoop();
    clearDubCache();

    state.videoId = data.video_id || "";
    state.videoTitle = data.title || "YouTube Session";
    state.cues = data.cues || [];
    state.activeCueIndex = -1;
    state.lastSpokenIndex = -1;

    els.railVideoTitle.textContent = state.videoTitle;
    els.railMeta.textContent = `${state.cues.length} timed segments · ${data.language || "en"} → 廣東話`;

    if (state.videoId) {
      mountYouTubePlayer(state.videoId);
    }

    renderTranscriptList();
    updateTelemetry();

    if (state.cues.length) {
      activateCue(0, false);
      prefetchFrom(0, 4);
    }
  }

  async function loadYouTubeUrl(url, cookiesOverride = null) {
    hideNotice();
    els.btnLoadYt.disabled = true;
    els.btnLoadYt.textContent = "Loading…";
    const browserCookies = cookiesOverride || state.settings.cookiesBrowser || "none";
    try {
      const resp = await fetch("/api/youtube/transcript", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url,
          source_lang: state.settings.sourceLang,
          merge: true,
          cookies_browser: browserCookies === "none" ? null : browserCookies,
        }),
      });
      const data = await safeJson(resp);
      if (!resp.ok) {
        throw new Error(data.detail || "Invalid YouTube URL");
      }

      if (data.ok) {
        loadSessionData(data);
      } else {
        // Still load the YouTube player cleanly & offer seamless fallback actions!
        if (data.video_id) {
          state.videoId = data.video_id;
          els.railVideoTitle.textContent = data.title || `YouTube (${data.video_id})`;
          els.railMeta.textContent = "Video loaded · Awaiting captions or Live Audio";
          mountYouTubePlayer(data.video_id);
        }
        const retryWith = (browser) => {
          state.settings.cookiesBrowser = browser;
          saveSettings();
          loadYouTubeUrl(url, browser);
        };
        const actions = [
          { label: "Retry with Chrome Cookies", primary: true, onClick: () => retryWith("chrome") },
          { label: "Edge Cookies", onClick: () => retryWith("edge") },
          { label: "Safari Cookies", onClick: () => retryWith("safari") },
          { label: "Paste Transcript / SRT", onClick: () => openPasteModal(url) },
          { label: "Live Audio Mode", onClick: () => switchMode("live") },
        ];
        const msg = data.detail ? `${data.message} [Detail: ${data.detail}]` : data.message;
        showNotice("Captions Unavailable Automatically", msg, actions);
      }
    } catch (err) {
      showNotice("Could Not Load Video", err.message || "Please check the YouTube URL.");
    } finally {
      els.btnLoadYt.disabled = false;
      els.btnLoadYt.textContent = "Load & Dub";
    }
  }

  async function loadDemo() {
    hideNotice();
    els.btnLoadDemo.disabled = true;
    try {
      const resp = await fetch("/api/youtube/demo?preset=ai-agents");
      const data = await safeJson(resp);
      if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
      els.ytUrlInput.value = `https://www.youtube.com/watch?v=${data.video_id}`;
      loadSessionData(data);
    } catch (err) {
      showNotice("Demo Error", err.message || "Could not load demo.");
    } finally {
      els.btnLoadDemo.disabled = false;
    }
  }

  async function handleInstantDub(text) {
    const cleaned = (text || "").trim();
    if (!cleaned) return;
    els.btnInstantDub.disabled = true;
    els.btnInstantDub.textContent = "Dubbing…";

    const useBrowserTts = state.settings.voice === "browser-zh-HK";
    try {
      const resp = await fetch("/api/dub/segment", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: cleaned,
          source_lang: state.settings.sourceLang,
          style: state.settings.style,
          voice: useBrowserTts ? "zh-HK-HiuGaaiNeural" : state.settings.voice,
          rate: state.settings.speed === "auto" ? 1.05 : parseFloat(state.settings.speed) || 1.05,
          provider: state.settings.provider,
          api_key: state.settings.apiKey || null,
          synthesize_audio: !useBrowserTts,
        }),
      });
      const data = await safeJson(resp);
      if (!resp.ok) throw new Error(data.detail || "Translation failed");

      els.instantResult.classList.remove("is-hidden");
      els.instantCantonese.textContent = data.cantonese_text;
      els.instantMeta.textContent = `${data.provider} · ${data.latency_ms}ms`;

      if (useBrowserTts || !data.audio_base64) {
        speakBrowserCantonese(data.cantonese_text);
      } else {
        const url = base64ToBlobUrl(data.audio_base64, data.audio_mime);
        els.dubAudio.pause();
        els.dubAudio.src = url;
        els.dubAudio.volume = state.settings.dubVolume / 100;
        els.dubAudio.onended = () => URL.revokeObjectURL(url);
        els.dubAudio.play().catch(() => {});
      }
    } catch (err) {
      showNotice("Instant Dub Failed", err.message);
    } finally {
      els.btnInstantDub.disabled = false;
      els.btnInstantDub.textContent = "Translate & Speak";
    }
  }

  /* --------------------------------------------------------------------------
     MODE 2: Live Audio WebSocket, Speech Recognition & Tab Capture + VAD
  -------------------------------------------------------------------------- */
  function ensureLiveWebSocket() {
    return new Promise((resolve, reject) => {
      if (state.ws && state.ws.readyState === WebSocket.OPEN) {
        sendLiveConfig();
        resolve(state.ws);
        return;
      }

      const proto = location.protocol === "https:" ? "wss:" : "ws:";
      const ws = new WebSocket(`${proto}//${location.host}/ws/live-audio`);
      state.ws = ws;
      els.wsStatusPill.textContent = "Connecting…";

      ws.onopen = () => {
        els.wsStatusPill.textContent = "WS Connected";
        els.wsStatusPill.classList.add("is-connected");
        sendLiveConfig();
        resolve(ws);
      };

      ws.onmessage = (evt) => {
        try {
          const msg = JSON.parse(evt.data);
          if (msg.type === "dub") {
            handleLiveDubResult(msg);
          } else if (msg.type === "error") {
            els.liveCurrentSrc.textContent = `Error: ${msg.detail}`;
          }
        } catch {
          // ignore
        }
      };

      ws.onclose = () => {
        els.wsStatusPill.textContent = "Disconnected";
        els.wsStatusPill.classList.remove("is-connected");
      };

      ws.onerror = () => {
        els.wsStatusPill.textContent = "WS Error";
        reject(new Error("WebSocket connection failed."));
      };
    });
  }

  function sendLiveConfig() {
    if (!state.ws || state.ws.readyState !== WebSocket.OPEN) return;
    const useBrowserTts = state.settings.voice === "browser-zh-HK";
    state.ws.send(
      JSON.stringify({
        type: "config",
        source_lang: state.settings.sourceLang,
        style: state.settings.style,
        voice: useBrowserTts ? "zh-HK-HiuGaaiNeural" : state.settings.voice,
        rate: state.settings.speed === "auto" ? 1.08 : parseFloat(state.settings.speed) || 1.08,
        provider: state.settings.provider,
        api_key: state.settings.apiKey || null,
        synthesize_audio: !useBrowserTts,
      })
    );
  }

  function handleLiveDubResult(msg) {
    if (!msg.cantonese_text) return;
    els.liveCurrentYue.textContent = msg.cantonese_text;
    els.liveCurrentSrc.textContent = msg.source_text || "";

    const audioUrl = msg.audio_base64 ? base64ToBlobUrl(msg.audio_base64, msg.audio_mime) : "";
    appendLiveFeedItem(msg.source_text, msg.cantonese_text, audioUrl, msg.latency_ms);

    state.liveQueue.push({ text: msg.cantonese_text, audioUrl });
    drainLiveAudioQueue();
  }

  function drainLiveAudioQueue() {
    if (state.liveSpeaking || !state.liveQueue.length) return;
    const item = state.liveQueue.shift();
    state.liveSpeaking = true;

    const next = () => {
      state.liveSpeaking = false;
      drainLiveAudioQueue();
    };

    if (!item.audioUrl || state.settings.voice === "browser-zh-HK") {
      speakBrowserCantonese(item.text, 1.08, next);
    } else {
      const audio = els.dubAudio;
      audio.src = item.audioUrl;
      audio.volume = state.settings.dubVolume / 100;
      audio.onended = next;
      audio.onerror = next;
      audio.play().catch(next);
    }
  }

  function appendLiveFeedItem(srcText, yueText, audioUrl, latencyMs) {
    if (state.liveCount === 0) {
      els.liveFeedList.innerHTML = "";
    }
    state.liveCount += 1;
    els.liveFeedCount.textContent = `${state.liveCount} utterance${state.liveCount === 1 ? "" : "s"}`;

    const now = new Date();
    const ts = now.toTimeString().slice(0, 8);
    const item = document.createElement("button");
    item.type = "button";
    item.className = "cue-item is-active";
    item.innerHTML = `
      <div class="cue-top">
        <span class="cue-time">${ts}</span>
        <span class="cue-badge is-ready">${latencyMs || 0}ms · Replay</span>
      </div>
      <div class="cue-yue">${escapeHtml(yueText)}</div>
      <div class="cue-src">${escapeHtml(srcText)}</div>
    `;
    item.addEventListener("click", () => {
      if (audioUrl) {
        els.dubAudio.src = audioUrl;
        els.dubAudio.play().catch(() => {});
      } else {
        speakBrowserCantonese(yueText);
      }
    });

    els.liveFeedList.querySelectorAll(".cue-item.is-active").forEach((el) => el.classList.remove("is-active"));
    els.liveFeedList.prepend(item);
  }

  function drawIdleWaveform() {
    const canvas = els.waveformCanvas;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);
    ctx.strokeStyle = "rgba(244, 241, 234, 0.16)";
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(0, h / 2);
    ctx.lineTo(w, h / 2);
    ctx.stroke();
  }

  function startWaveformVisualizer(stream) {
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      state.audioCtx = new AudioCtx();
      const source = state.audioCtx.createMediaStreamSource(stream);
      state.analyser = state.audioCtx.createAnalyser();
      state.analyser.fftSize = 128;
      source.connect(state.analyser);

      const dataArray = new Uint8Array(state.analyser.frequencyBinCount);
      const canvas = els.waveformCanvas;
      const ctx = canvas.getContext("2d");

      const draw = () => {
        if (!state.analyser) return;
        state.waveRaf = requestAnimationFrame(draw);
        state.analyser.getByteFrequencyData(dataArray);
        const w = canvas.width;
        const h = canvas.height;
        ctx.clearRect(0, 0, w, h);

        const barCount = 48;
        const gap = 4;
        const barW = (w - gap * (barCount + 1)) / barCount;

        for (let i = 0; i < barCount; i++) {
          const val = dataArray[i] / 255;
          const barH = Math.max(4, val * (h - 28));
          const x = gap + i * (barW + gap);
          const y = (h - barH) / 2;
          ctx.fillStyle = val > 0.55 ? "#d94436" : "#df9b43";
          ctx.fillRect(x, y, barW, barH);
        }
      };
      draw();
    } catch {
      drawIdleWaveform();
    }
  }

  async function startLiveSpeechRecognition() {
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      els.liveCurrentSrc.textContent = "Browser SpeechRecognition is supported in Chrome & Edge. Use WebSocket Test input or Tab Capture instead.";
      return;
    }

    stopLiveCapture();
    await ensureLiveWebSocket();

    state.liveMode = "speech";
    els.btnLiveSpeech.classList.add("is-active");
    els.liveActiveBar.classList.remove("is-hidden");
    els.liveActiveLabel.textContent = "Listening to live speech (Free Chrome/Edge STT)…";

    try {
      const micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
      state.tabStream = micStream;
      startWaveformVisualizer(micStream);
    } catch {
      // SpeechRecognition can still operate even without visualizer stream
    }

    const rec = new SpeechRec();
    rec.continuous = true;
    rec.interimResults = true;
    rec.lang = state.settings.sourceLang === "ja" ? "ja-JP" : state.settings.sourceLang === "ko" ? "ko-KR" : "en-US";
    state.speechRec = rec;

    rec.onresult = (event) => {
      let interim = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const transcript = event.results[i][0].transcript.trim();
        if (event.results[i].isFinal && transcript) {
          els.liveCurrentSrc.textContent = transcript;
          if (state.ws && state.ws.readyState === WebSocket.OPEN) {
            state.ws.send(JSON.stringify({ type: "text", text: transcript }));
          }
        } else {
          interim += transcript + " ";
        }
      }
      if (interim.trim()) {
        els.liveCurrentSrc.textContent = `${interim.trim()}…`;
      }
    };

    rec.onend = () => {
      if (state.liveMode === "speech") {
        try {
          rec.start();
        } catch {
          // ignore
        }
      }
    };

    rec.start();
  }

  async function startTabAudioCapture() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia) {
      els.liveCurrentSrc.textContent = "Tab audio capture is not supported in this browser. Try Chrome or Edge on desktop.";
      return;
    }

    if (state.settings.provider === "free" && !state.settings.apiKey) {
      openSettingsDrawer();
      els.liveCurrentSrc.textContent = "Tip: Select Gemini or OpenAI + add an API key in Studio Settings for direct YouTube tab audio transcription, or use Free Live Speech Recognition.";
      return;
    }

    stopLiveCapture();
    await ensureLiveWebSocket();

    try {
      const stream = await navigator.mediaDevices.getDisplayMedia({
        video: true,
        audio: {
          echoCancellation: false,
          noiseSuppression: false,
          autoGainControl: false,
        },
      });

      const audioTracks = stream.getAudioTracks();
      if (!audioTracks.length) {
        stream.getTracks().forEach((t) => t.stop());
        els.liveCurrentSrc.textContent = "No audio track was shared. Please check 'Also share tab audio' in Chrome's picker.";
        return;
      }

      const audioOnlyStream = new MediaStream(audioTracks);
      state.tabStream = stream;
      state.liveMode = "tab";
      els.btnLiveTab.classList.add("is-active");
      els.liveActiveBar.classList.remove("is-hidden");
      els.liveActiveLabel.textContent = "Capturing YouTube tab audio (4.5s rolling chunks)…";
      startWaveformVisualizer(audioOnlyStream);

      stream.getTracks()[0].onended = () => stopLiveCapture();

      // Chunked MediaRecorder loop (creates clean standalone WebM blobs every 4.5s)
      const mimeType = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
        ? "audio/webm;codecs=opus"
        : "audio/webm";

      const recordCycle = () => {
        if (state.liveMode !== "tab") return;
        const rec = new MediaRecorder(audioOnlyStream, { mimeType });
        state.mediaRecorder = rec;
        const chunks = [];
        rec.ondataavailable = (e) => {
          if (e.data && e.data.size > 0) chunks.push(e.data);
        };
        rec.onstop = async () => {
          const blob = new Blob(chunks, { type: mimeType });
          if (blob.size > 1200 && state.ws && state.ws.readyState === WebSocket.OPEN) {
            const buf = await blob.arrayBuffer();
            state.ws.send(buf);
          }
          if (state.liveMode === "tab") recordCycle();
        };
        rec.start();
        setTimeout(() => {
          if (rec.state === "recording") rec.stop();
        }, 4500);
      };

      recordCycle();
    } catch (err) {
      els.liveCurrentSrc.textContent = err.message || "Tab capture cancelled.";
    }
  }

  function stopLiveCapture() {
    state.liveMode = null;
    els.btnLiveSpeech.classList.remove("is-active");
    els.btnLiveTab.classList.remove("is-active");
    els.liveActiveBar.classList.add("is-hidden");

    if (state.speechRec) {
      try {
        state.speechRec.onend = null;
        state.speechRec.stop();
      } catch {
        // ignore
      }
      state.speechRec = null;
    }
    if (state.mediaRecorder && state.mediaRecorder.state === "recording") {
      try {
        state.mediaRecorder.stop();
      } catch {
        // ignore
      }
    }
    state.mediaRecorder = null;

    if (state.tabStream) {
      state.tabStream.getTracks().forEach((t) => t.stop());
      state.tabStream = null;
    }
    if (state.waveRaf) {
      cancelAnimationFrame(state.waveRaf);
      state.waveRaf = null;
    }
    if (state.audioCtx) {
      state.audioCtx.close().catch(() => {});
      state.audioCtx = null;
      state.analyser = null;
    }
    drawIdleWaveform();
  }

  /* --------------------------------------------------------------------------
     Navigation, Drawers & Modals
  -------------------------------------------------------------------------- */
  function switchMode(mode) {
    state.mode = mode;
    const isYt = mode === "youtube";
    els.tabYoutube.classList.toggle("is-active", isYt);
    els.tabYoutube.setAttribute("aria-selected", String(isYt));
    els.tabLive.classList.toggle("is-active", !isYt);
    els.tabLive.setAttribute("aria-selected", String(!isYt));
    els.viewYoutube.classList.toggle("is-hidden", !isYt);
    els.viewLive.classList.toggle("is-hidden", isYt);

    if (!isYt) {
      drawIdleWaveform();
      ensureLiveWebSocket().catch(() => {});
    } else {
      stopLiveCapture();
    }
  }

  function openSettingsDrawer() {
    syncSettingsToControls();
    els.settingsBackdrop.classList.remove("is-hidden");
    els.settingsDrawer.classList.remove("is-hidden");
  }

  function closeSettingsDrawer() {
    els.settingsBackdrop.classList.add("is-hidden");
    els.settingsDrawer.classList.add("is-hidden");
  }

  function openPasteModal(prefillUrl = "") {
    els.pasteYtUrl.value = prefillUrl || els.ytUrlInput.value || "";
    els.pasteBackdrop.classList.remove("is-hidden");
    els.pasteModal.classList.remove("is-hidden");
    els.pasteTranscriptText.focus();
  }

  function closePasteModal() {
    els.pasteBackdrop.classList.add("is-hidden");
    els.pasteModal.classList.add("is-hidden");
  }

  /* --------------------------------------------------------------------------
     Event Listeners
  -------------------------------------------------------------------------- */
  function bindEvents() {
    els.tabYoutube.addEventListener("click", () => switchMode("youtube"));
    els.tabLive.addEventListener("click", () => switchMode("live"));
    els.btnEmptyLive.addEventListener("click", () => switchMode("live"));

    els.ytLoadForm.addEventListener("submit", (e) => {
      e.preventDefault();
      const url = els.ytUrlInput.value.trim();
      if (url) loadYouTubeUrl(url);
    });

    els.btnLoadDemo.addEventListener("click", loadDemo);
    els.btnEmptyDemo.addEventListener("click", loadDemo);

    els.btnToggleDub.addEventListener("click", () => {
      state.dubEnabled = !state.dubEnabled;
      els.btnToggleDub.classList.toggle("is-on", state.dubEnabled);
      els.btnToggleDub.setAttribute("aria-pressed", String(state.dubEnabled));
      els.dubMasterLabel.textContent = state.dubEnabled ? "Cantonese Dub ON" : "Cantonese Dub OFF";
      if (!state.dubEnabled) stopCurrentDubAudio();
    });

    els.btnTimelinePlay.addEventListener("click", () => {
      if (state.timelinePlaying) {
        stopStandaloneTimeline();
      } else {
        startStandaloneTimeline();
      }
    });

    els.selectVoice.addEventListener("change", () => {
      state.settings.voice = els.selectVoice.value;
      saveSettings();
      clearDubCache();
      sendLiveConfig();
    });

    els.btnPreviewVoice.addEventListener("click", () => {
      const sample = "大家好呀，我係粵聲實時配音員，而家為你用廣東話配音！";
      if (state.settings.voice === "browser-zh-HK") {
        speakBrowserCantonese(sample);
        return;
      }
      const url = `/api/tts?text=${encodeURIComponent(sample)}&voice=${encodeURIComponent(state.settings.voice)}&rate=1.05`;
      els.dubAudio.pause();
      els.dubAudio.src = url;
      els.dubAudio.volume = state.settings.dubVolume / 100;
      els.dubAudio.play().catch(() => {});
    });

    els.sliderDuck.addEventListener("input", () => {
      state.settings.duckVolume = Number(els.sliderDuck.value);
      els.duckValLabel.textContent = `${state.settings.duckVolume}%`;
      if (state.isDubSpeaking) setYouTubeVolume(state.settings.duckVolume);
    });
    els.sliderDuck.addEventListener("change", saveSettings);

    els.selectSpeed.addEventListener("change", () => {
      state.settings.speed = els.selectSpeed.value;
      saveSettings();
    });

    els.btnToggleSubs.addEventListener("click", () => {
      state.subsEnabled = !state.subsEnabled;
      els.btnToggleSubs.classList.toggle("is-active", state.subsEnabled);
      els.btnToggleSubs.setAttribute("aria-pressed", String(state.subsEnabled));
      if (!state.subsEnabled) {
        els.subtitleOverlay.classList.add("is-hidden");
      } else if (state.activeCueIndex >= 0) {
        const cue = state.cues[state.activeCueIndex];
        renderActiveSubtitle(cue, state.dubCache.get(state.activeCueIndex));
      }
    });

    els.instantDubForm.addEventListener("submit", (e) => {
      e.preventDefault();
      handleInstantDub(els.instantInput.value);
    });

    els.btnExportSrt.addEventListener("click", exportCantoneseSrt);

    // Settings drawer
    els.btnOpenSettings.addEventListener("click", openSettingsDrawer);
    els.btnCloseSettings.addEventListener("click", closeSettingsDrawer);
    els.settingsBackdrop.addEventListener("click", closeSettingsDrawer);

    els.cfgBaseVol.addEventListener("input", () => {
      els.baseVolVal.textContent = `${els.cfgBaseVol.value}%`;
    });
    els.cfgDubVol.addEventListener("input", () => {
      els.dubVolVal.textContent = `${els.cfgDubVol.value}%`;
    });

    els.btnSaveSettings.addEventListener("click", () => {
      const styleChanged = state.settings.style !== els.cfgStyle.value;
      const provChanged = state.settings.provider !== els.cfgProvider.value || state.settings.apiKey !== els.cfgApiKey.value.trim();
      state.settings.sourceLang = els.cfgSourceLang.value;
      state.settings.style = els.cfgStyle.value;
      state.settings.provider = els.cfgProvider.value;
      if (els.cfgCookiesBrowser) state.settings.cookiesBrowser = els.cfgCookiesBrowser.value;
      state.settings.apiKey = els.cfgApiKey.value.trim();
      state.settings.baseVolume = Number(els.cfgBaseVol.value);
      state.settings.dubVolume = Number(els.cfgDubVol.value);
      saveSettings();
      if (!state.isDubSpeaking) setYouTubeVolume(state.settings.baseVolume);
      if (styleChanged || provChanged) clearDubCache();
      sendLiveConfig();
      closeSettingsDrawer();
    });

    // Paste transcript modal
    els.btnOpenPaste.addEventListener("click", () => openPasteModal());
    els.btnClosePaste.addEventListener("click", closePasteModal);
    els.btnCancelPaste.addEventListener("click", closePasteModal);
    els.pasteBackdrop.addEventListener("click", closePasteModal);

    els.fileSrtInput.addEventListener("change", async (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      els.pasteTranscriptText.value = await file.text();
    });

    els.btnSubmitPaste.addEventListener("click", async () => {
      const raw = els.pasteTranscriptText.value.trim();
      if (!raw) return;
      els.btnSubmitPaste.disabled = true;
      try {
        const resp = await fetch("/api/youtube/parse-transcript", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            url: els.pasteYtUrl.value.trim(),
            raw_transcript: raw,
            source_lang: state.settings.sourceLang,
            merge: true,
          }),
        });
        const data = await safeJson(resp);
        if (!resp.ok) throw new Error(data.detail || "Could not parse transcript");
        hideNotice();
        closePasteModal();
        loadSessionData(data);
      } catch (err) {
        showNotice("Transcript Parse Error", err.message);
      } finally {
        els.btnSubmitPaste.disabled = false;
      }
    });

    // Live Audio Mode controls
    els.btnLiveSpeech.addEventListener("click", startLiveSpeechRecognition);
    els.btnLiveTab.addEventListener("click", startTabAudioCapture);
    els.btnStopLive.addEventListener("click", stopLiveCapture);

    els.liveManualForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const text = els.liveManualInput.value.trim();
      if (!text) return;
      els.liveManualInput.value = "";
      els.liveCurrentSrc.textContent = text;
      try {
        await ensureLiveWebSocket();
        state.ws.send(JSON.stringify({ type: "text", text }));
      } catch {
        // Graceful HTTP fallback when WebSocket upgrade isn't available
        try {
          const useBrowserTts = state.settings.voice === "browser-zh-HK";
          const resp = await fetch("/api/dub/segment", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              text,
              source_lang: state.settings.sourceLang,
              style: state.settings.style,
              voice: useBrowserTts ? "zh-HK-HiuGaaiNeural" : state.settings.voice,
              rate: state.settings.speed === "auto" ? 1.08 : parseFloat(state.settings.speed) || 1.08,
              provider: state.settings.provider,
              api_key: state.settings.apiKey || null,
              synthesize_audio: !useBrowserTts,
            }),
          });
          const data = await safeJson(resp);
          if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`);
          handleLiveDubResult(data);
        } catch (err) {
          els.liveCurrentSrc.textContent = err.message || "Live translation failed.";
        }
      }
    });

    els.btnClearLive.addEventListener("click", () => {
      state.liveCount = 0;
      els.liveFeedCount.textContent = "0 utterances";
      els.liveFeedList.innerHTML = `<div class="rail-empty"><p>Live translated Cantonese lines will stream here in real time with replay controls.</p></div>`;
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        closeSettingsDrawer();
        closePasteModal();
      }
    });
  }

  // Init
  loadSettings();
  bindEvents();
  drawIdleWaveform();
})();
