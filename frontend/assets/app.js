(() => {
  const $ = (id) => document.getElementById(id);
  const state = {
    sessionId: localStorage.getItem("nelly.session") || crypto.randomUUID(),
    socket: null, ready: null, pendingEvent: null, busy: false,
    stream: null, audioContext: null, source: null, processor: null, captureContext: null,
    captured: [], recording: false, stopping: false, transcribing: false, startedAt: 0, timer: null, maxTimer: null,
    levels: [], playback: null, currentAudioRequest: null, pendingAudioRequest: null, flushResolve: null,
    replies: new Map(), audioFailures: new Set(), toastTimer: null, greetingMessage: null,
    lastSubmittedText: "", recoveryMessage: null, providerStatus: null,
  };
  localStorage.setItem("nelly.session", state.sessionId);

  function toast(message) {
    const element = $("toast");
    element.textContent = message;
    element.classList.add("show");
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => element.classList.remove("show"), 3600);
  }
  function setConnection(kind, label) {
    const element = $("connection");
    element.className = `connection-pill ${kind}`;
    element.lastElementChild.textContent = label;
  }
  function arabic(text) { return /[\u0600-\u06ff]/.test(text); }
  function addMessage(role, text, requestId = null) {
    $("welcome").classList.add("hidden");
    const article = document.createElement("article");
    article.className = `message ${role}`;
    if (requestId) article.dataset.requestId = requestId;
    const bubble = document.createElement("div");
    bubble.className = "message-bubble";
    bubble.dir = arabic(text) ? "rtl" : "auto";
    bubble.textContent = text;
    const meta = document.createElement("div");
    meta.className = "message-meta";
    meta.textContent = role === "user" ? "You" : "NELLY";
    if (role === "assistant" && requestId) {
      const status = document.createElement("span");
      status.className = "message-status";
      status.dataset.audioStatus = requestId;
      meta.append(status);
      const retry = document.createElement("button");
      retry.className = "audio-retry hidden";
      retry.textContent = "Retry voice";
      retry.addEventListener("click", () => retrySpeech(text, retry, status,
        requestId.startsWith("greeting-") ? "yasmin" : $("voiceSelect").value,
        requestId.startsWith("greeting-")));
      meta.append(retry);
    }
    article.append(bubble, meta);
    $("messages").append(article);
    $("conversation").scrollTop = $("conversation").scrollHeight;
    return article;
  }
  function showRecovery(recovery, message) {
    const saved = { ...recovery, message, taskText: state.lastSubmittedText };
    localStorage.setItem(`nelly.recovery.${state.sessionId}`, JSON.stringify(saved));
    const existing = document.querySelector(`[data-request-id="${CSS.escape(recovery.request_id || "")}"]`);
    const article = existing || addMessage("assistant", message);
    state.recoveryMessage = article;
    if (recovery.status === "provider_rate_limited" && state.ready?.planning)
      state.ready.planning.status = "rate_limited";
    if (!recovery.retryable || !recovery.task_id) return;
    const button = document.createElement("button");
    button.className = "audio-retry";
    button.textContent = "Retry task";
    button.addEventListener("click", () => retryTask(recovery.task_id, button));
    article.querySelector(".message-meta").append(button);
    const wait = Number(recovery.retry_after_seconds || 0);
    if (wait > 0) {
      button.disabled = true;
      setTimeout(() => { button.disabled = false; }, Math.min(wait, 86400) * 1000);
    }
  }
  function retryTask(taskId, button) {
    if (!state.socket || state.socket.readyState !== WebSocket.OPEN || state.busy) return;
    button.disabled = true;
    state.busy = true;
    state.socket.send(JSON.stringify({ type: "turn.retry", request_id: crypto.randomUUID(), task_id: taskId }));
  }
  function greetingKey() { return `nelly.greeting.${state.sessionId}`; }
  function renderGreeting(text = window.NELLY_GREETING?.text) {
    if (!window.NELLY_GREETING?.enabled || !text || state.greetingMessage) return;
    const key = greetingKey();
    const saved = localStorage.getItem(key);
    state.greetingMessage = addMessage("assistant", saved || text, `greeting-${state.sessionId}`);
    localStorage.setItem(key, saved || text);
  }
  async function speakGreeting(text, voiceId = "yasmin") {
    const doneKey = `${greetingKey()}.spoken`;
    if (localStorage.getItem(doneKey) === "1") return;
    const status = state.greetingMessage?.querySelector(".message-status");
    const retry = state.greetingMessage?.querySelector(".audio-retry");
    if (!status || !retry) return;
    retry.classList.remove("hidden");
    retry.disabled = true;
    status.textContent = state.ready?.tts?.ready ? "Preparing voice…" : "Voice unavailable · text is still here";
    if (!state.ready?.tts?.ready) { retry.disabled = false; return; }
    try {
      localStorage.setItem(doneKey, "1");
      const response = await fetch("/api/voice/synthesize", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, voice_id: voiceId === "yasmin" ? "yasmin" : "yasmin" }) });
      if (!response.ok) throw new Error("VoiceTut is unavailable");
      const audio = $("wavFallback");
      audio.src = URL.createObjectURL(await response.blob());
      await audio.play();
      status.textContent = "Speaking";
      audio.onended = () => { status.textContent = "Voice greeting"; URL.revokeObjectURL(audio.src); };
    } catch {
      localStorage.removeItem(doneKey);
      status.textContent = "Voice unavailable · text is still here";
      retry.disabled = false;
    }
  }
  function setAudioStatus(requestId, text, failed = false, retry = false) {
    const item = document.querySelector(`[data-audio-status="${CSS.escape(requestId)}"]`);
    if (!item) return;
    item.textContent = text;
    item.classList.toggle("message-error", failed);
    const button = item.parentElement.querySelector(".audio-retry");
    if (button) button.classList.toggle("hidden", !retry);
  }
  function connectSocket() {
    const scheme = location.protocol === "https:" ? "wss:" : "ws:";
    const socket = new WebSocket(`${scheme}//${location.host}/api/voice/ws?session_id=${encodeURIComponent(state.sessionId)}`);
    state.socket = socket;
    socket.addEventListener("open", () => {
      setConnection("ready", "Connected locally");
      renderGreeting();
      socket.send(JSON.stringify({ type: "session.hello",
        greeting_seen: localStorage.getItem(`${greetingKey()}.claimed`) === "1" }));
    });
    socket.addEventListener("close", () => {
      setConnection("error", "Reconnecting");
      if (state.socket === socket) setTimeout(connectSocket, 1200);
    });
    socket.addEventListener("error", () => setConnection("error", "Gateway unavailable"));
    socket.addEventListener("message", (message) => {
      let event;
      try { event = JSON.parse(message.data); } catch { return; }
      handleGatewayEvent(event);
    });
  }
  function handleGatewayEvent(event) {
    if (event.event === "session.state") {
      const saved = localStorage.getItem(`nelly.recovery.${state.sessionId}`);
      if (event.recovery?.status === "provider_rate_limited" && state.ready?.planning)
        state.ready.planning.status = "rate_limited";
      if (event.recovery?.status === "provider_rate_limited") state.providerStatus = "rate_limited";
      if (event.recovery && saved && !state.recoveryMessage) {
        try {
          const prior = JSON.parse(saved);
          state.lastSubmittedText = prior.taskText || "";
          showRecovery(event.recovery, prior.message);
        } catch { /* stale local recovery data is ignored */ }
      }
    } else if (event.event === "assistant.greeting") {
      localStorage.setItem(`${greetingKey()}.claimed`, "1");
      renderGreeting(event.text);
      if (event.speak) speakGreeting(event.text, event.voice_id);
    } else if (event.event === "assistant.audio.started") {
      startPlayback(event);
      setAudioStatus(event.request_id, "Preparing audio", false);
    } else if (event.event === "assistant.audio.chunk") {
      if (event.request_id === state.currentAudioRequest) queuePcm(event);
    } else if (event.event === "assistant.audio.completed") {
      if (event.request_id === state.currentAudioRequest && !state.audioFailures.has(event.request_id)) setAudioStatus(event.request_id, "Voice reply", false);
    } else if (event.event === "assistant.audio.failed") {
      stopPlayback(false);
      setAudioStatus(event.request_id, "Voice unavailable · text is still here", true, true);
    } else if (event.event === "assistant.audio.cancelled") {
      if (event.request_id === state.currentAudioRequest) stopPlayback(false);
    } else if (event.event === "assistant.turn.response") {
      if (!state.replies.has(event.request_id)) addMessage("assistant", event.text, event.request_id);
      state.replies.set(event.request_id, event.text);
    } else if (event.event === "assistant.turn.completed") {
      const requestId = event.request_id;
      if (!state.replies.has(requestId)) addMessage("assistant", event.text, requestId);
      state.replies.set(requestId, event.text);
      if (event.audio_delivery === "failed" || state.audioFailures.has(requestId)) setAudioStatus(requestId, "Voice unavailable - text is still here", true, true);
      else setAudioStatus(requestId, event.audio_delivery === "streamed" ? "Voice reply" : "Text reply", false);
      if (state.pendingAudioRequest === requestId) state.pendingAudioRequest = null;
      state.busy = false;
      $("sendButton").disabled = false;
    } else if (event.event === "assistant.turn.failed") {
      if (event.status === "provider_rate_limited") {
        if (state.ready?.planning) state.ready.planning.status = "rate_limited";
        state.providerStatus = "rate_limited";
        if ($("serviceStatus").textContent.includes("LLM configured"))
          $("serviceStatus").textContent = $("serviceStatus").textContent.replace("LLM configured", "LLM rate-limited");
        showRecovery({ task_id: event.task_id, retryable: event.retryable, status: event.status,
          request_id: event.request_id,
          retry_after_seconds: event.retry_after_seconds }, event.message || event.text || "The AI provider is rate-limited. The task is saved.");
      } else addMessage("assistant", event.message || "NELLY could not complete this turn.");
      if (state.pendingAudioRequest === event.request_id) state.pendingAudioRequest = null;
      state.busy = false;
      $("sendButton").disabled = false;
    } else if (event.event === "gateway.error") {
      toast(event.message || "The voice connection needs attention.");
    }
  }
  function sendTurn(payload, displayText) {
    if (!state.socket || state.socket.readyState !== WebSocket.OPEN) {
      toast("NELLY is reconnecting. Please try again in a moment.");
      return;
    }
    if (state.busy) { toast("NELLY is finishing the current turn."); return; }
    const requestId = crypto.randomUUID();
    state.busy = true;
    $("sendButton").disabled = true;
    addMessage("user", displayText, requestId);
    state.lastSubmittedText = displayText;
    const speak = $("speakReplies").checked;
    state.pendingAudioRequest = speak ? requestId : null;
    state.socket.send(JSON.stringify({ ...payload, request_id: requestId,
      voice_output: speak, voice_id: $("voiceSelect").value }));
  }
  function sendText(text) {
    const value = (text ?? $("messageInput").value).trim();
    if (!value) return;
    $("messageInput").value = "";
    $("messageInput").style.height = "auto";
    sendTurn({ type: "turn.text", text: value }, value);
  }
  function stopPlayback(sendCancel = true) {
    const active = state.playback;
    const oldRequest = state.currentAudioRequest;
    if (oldRequest && sendCancel) setAudioStatus(oldRequest, "Interrupted", false);
    const requestId = state.currentAudioRequest || state.pendingAudioRequest;
    if (sendCancel && state.socket?.readyState === WebSocket.OPEN && requestId) {
      state.socket.send(JSON.stringify({ type: "audio.cancel", request_id: requestId }));
    }
    if (active) {
      for (const source of active.sources) { try { source.stop(); } catch {} }
      active.sources.clear();
      active.context.close().catch(() => {});
    }
    state.playback = null;
    state.currentAudioRequest = null;
  }
  function startPlayback(event) {
    stopPlayback(false);
    const sampleRate = Number(event.sample_rate_hz);
    if (!Number.isFinite(sampleRate) || sampleRate < 8000 || sampleRate > 192000 ||
        event.channels !== 1 || event.sample_width_bytes !== 2 || event.format !== "pcm_s16le") {
      toast("NELLY returned an audio format this browser cannot play.");
      state.audioFailures.add(event.request_id);
      setAudioStatus(event.request_id, "Voice unavailable - text is still here", true, true);
      if (state.socket?.readyState === WebSocket.OPEN) state.socket.send(JSON.stringify({ type: "audio.cancel", request_id: event.request_id }));
      state.currentAudioRequest = null;
      return;
    }
    try {
      const context = new AudioContext({ sampleRate });
      state.playback = { context, sources: new Set(), nextTime: context.currentTime, sampleRate };
      state.currentAudioRequest = event.request_id;
      context.resume().catch(() => {
        toast("Tap the page once to enable audio playback.");
        state.audioFailures.add(event.request_id);
        setAudioStatus(event.request_id, "Voice unavailable - text is still here", true, true);
        if (state.socket?.readyState === WebSocket.OPEN) state.socket.send(JSON.stringify({ type: "audio.cancel", request_id: event.request_id }));
        stopPlayback(false);
      });
    } catch {
      state.audioFailures.add(event.request_id);
      setAudioStatus(event.request_id, "Voice unavailable - text is still here", true, true);
      if (state.socket?.readyState === WebSocket.OPEN) state.socket.send(JSON.stringify({ type: "audio.cancel", request_id: event.request_id }));
      state.currentAudioRequest = null;
      toast("This browser could not initialize audio playback.");
    }
  }
  function queuePcm(event) {
    if (!state.playback || !event.audio_base64) return;
    const binary = atob(event.audio_base64);
    if (!binary.length || binary.length % 2 !== 0) { toast("An audio segment was invalid."); return; }
    const samples = new Float32Array(binary.length / 2);
    const view = new DataView(Uint8Array.from(binary, (c) => c.charCodeAt(0)).buffer);
    for (let i = 0; i < samples.length; i++) samples[i] = view.getInt16(i * 2, true) / 32768;
    const { context, sources, sampleRate } = state.playback;
    const buffer = context.createBuffer(1, samples.length, sampleRate);
    buffer.copyToChannel(samples, 0);
    const source = context.createBufferSource();
    source.buffer = buffer;
    source.connect(context.destination);
    const startAt = Math.max(context.currentTime + .03, state.playback.nextTime);
    source.start(startAt);
    setAudioStatus(state.currentAudioRequest, "Speaking · live audio", false);
    state.playback.nextTime = startAt + buffer.duration;
    sources.add(source);
    source.onended = () => sources.delete(source);
  }
  async function retrySpeech(text, button, status, voiceId = $("voiceSelect").value, greeting = false) {
    button.disabled = true;
    status.textContent = "Preparing voice…";
    const doneKey = `${greetingKey()}.spoken`;
    try {
      if (greeting) localStorage.setItem(doneKey, "1");
      const response = await fetch("/api/voice/synthesize", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, voice_id: voiceId }) });
      if (!response.ok) throw new Error((await response.json()).detail || "Voice service is unavailable");
      const blob = await response.blob();
      const audio = $("wavFallback");
      audio.src = URL.createObjectURL(blob);
      audio.onended = () => URL.revokeObjectURL(audio.src);
      await audio.play();
      status.textContent = "Voice reply";
    } catch (error) {
      if (greeting) localStorage.removeItem(doneKey);
      status.textContent = "Voice unavailable · text is still here";
      toast(error.message || "Voice synthesis failed");
    } finally { button.disabled = false; }
  }

  async function refreshReadiness() {
    try {
      const response = await fetch("/api/voice/readiness", { cache: "no-store" });
      if (!response.ok) throw new Error("Backend unavailable");
      state.ready = await response.json();
      const asr = state.ready.asr;
      const tts = state.ready.tts;
      $("micButton").disabled = !asr.enabled || !asr.runner_ready || !asr.model_ready;
      const personal = tts.profiles?.my_voice;
      const option = $("voiceSelect").querySelector('option[value="my_voice"]');
      option.disabled = !personal;
      if (!personal && $("voiceSelect").value === "my_voice") $("voiceSelect").value = "yasmin";
      const safety = state.ready.safety || {};
      const planningStatus = state.providerStatus === "rate_limited" || state.ready.planning.status === "rate_limited" ? "rate-limited" :
        (state.ready.planning.ready ? "configured" : "unavailable");
      const ttsStatus = !tts.enabled ? "disabled" : tts.ready ? "ready" :
        `unavailable${tts.error ? ` (${tts.error})` : ""}`;
      const asrStatus = !asr.enabled ? "disabled" : asr.runner_ready && asr.model_ready ? "ready" : "unavailable";
      const statuses = ["Backend connected", `ASR ${asrStatus}`,
        `TTS ${ttsStatus}`,
        `LLM ${planningStatus}`, safety.live_safe ? `Safety ready (${safety.provider})` : "Safety dry-run only"];
      $("serviceStatus").textContent = statuses.join(" · ");
      if (state.greetingMessage && window.NELLY_GREETING?.speak && !localStorage.getItem(`${greetingKey()}.spoken`))
        speakGreeting(window.NELLY_GREETING.text, window.NELLY_GREETING.voice_id);
      $("profileHint").textContent = personal ? "My voice is a private local profile saved on this computer." : "Personal voice profile is not installed; Yasmin is available.";
    } catch {
      $("serviceStatus").textContent = "NELLY backend is unavailable. Check that the local server is running.";
      $("micButton").disabled = true;
    }
  }

  function buildMeter() {
    const meter = $("meter");
    meter.replaceChildren(...Array.from({ length: 48 }, () => document.createElement("i")));
  }
  function paintMeter(level) {
    state.levels.push(Math.min(1, level * 5));
    if (state.levels.length > 48) state.levels.shift();
    const bars = $("meter").children;
    for (let i = 0; i < bars.length; i++) {
      const value = state.levels[Math.max(0, state.levels.length - bars.length + i)] || 0;
      bars[i].style.height = `${Math.max(3, 4 + value * 33)}px`;
    }
  }
  async function beginRecording() {
    stopPlayback(true);
    try {
      if (!navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode) throw new Error("This browser does not support microphone recording.");
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
      state.stream = stream;
      for (const track of stream.getAudioTracks()) track.addEventListener("ended", () => {
        if (state.recording) { cleanupCapture(); toast("Microphone disconnected. The recording was stopped."); }
      }, { once: true });
      const context = new AudioContext();
      state.captureContext = context;
      await context.audioWorklet.addModule("/assets/audio-capture-processor.js");
      const source = context.createMediaStreamSource(stream);
      const capture = new AudioWorkletNode(context, "nelly-capture", { numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1] });
      const mute = context.createGain(); mute.gain.value = 0;
      capture.port.onmessage = (message) => {
        if (message.data.type === "flushed") { state.flushResolve?.(); state.flushResolve = null; return; }
        if (!state.recording || message.data.type !== "frame") return;
        state.captured.push(new Float32Array(message.data.samples));
        paintMeter(message.data.level);
      };
      source.connect(capture); capture.connect(mute); mute.connect(context.destination);
      state.source = source; state.processor = capture; state.recording = true;
      state.captured = []; state.startedAt = Date.now(); state.levels = [];
      buildMeter(); $("recordPanel").classList.remove("hidden"); $("composer").classList.add("hidden");
      $("micButton").setAttribute("aria-label", "Recording");
      state.timer = setInterval(updateTimer, 200);
      state.maxTimer = setTimeout(stopRecording, 60000);
      await context.resume();
    } catch (error) {
      cleanupCapture();
      if (error.name === "NotAllowedError" || error.name === "SecurityError") toast("Microphone permission was denied. You can upload a WAV instead.");
      else if (error.name === "NotFoundError" || error.name === "DevicesNotFoundError") toast("No microphone was found. Connect one or upload a WAV.");
      else toast(error.message || "Microphone recording could not start.");
    }
  }
  function updateTimer() {
    const seconds = Math.floor((Date.now() - state.startedAt) / 1000);
    $("recordTimer").textContent = `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
  }
  function cleanupCapture() {
    state.recording = false;
    state.stopping = false;
    clearInterval(state.timer); clearTimeout(state.maxTimer);
    state.timer = null; state.maxTimer = null;
    try { state.processor?.disconnect(); state.source?.disconnect(); } catch {}
    state.stream?.getTracks().forEach((track) => track.stop());
    state.stream = null; state.processor = null; state.source = null;
    const context = state.captureContext; state.captureContext = null;
    if (context && context.state !== "closed") context.close().catch(() => {});
    $("recordPanel").classList.add("hidden"); $("composer").classList.remove("hidden");
    $("micButton").setAttribute("aria-label", "Start microphone recording");
  }
  function cancelRecording() {
    cleanupCapture(); state.captured = []; toast("Recording discarded.");
  }
  async function stopRecording() {
    if (!state.recording || state.stopping) return;
    state.stopping = true;
    $("recordState").textContent = "Preparing audio";
    if (state.processor) {
      await new Promise((resolve) => {
        state.flushResolve = resolve;
        state.processor.port.postMessage({ type: "flush" });
        setTimeout(() => { if (state.flushResolve) { state.flushResolve = null; resolve(); } }, 250);
      });
    }
    const frames = state.captured; state.captured = [];
    const sourceRate = state.captureContext?.sampleRate || 48000;
    cleanupCapture();
    if (!frames.length) { toast("No audio was captured. Check your microphone and try again."); return; }
    const inputLength = frames.reduce((sum, frame) => sum + frame.length, 0);
    const input = new Float32Array(inputLength);
    let offset = 0; for (const frame of frames) { input.set(frame, offset); offset += frame.length; }
    const pcm = resample(input, sourceRate, 48000);
    const wav = encodeWav(pcm, 48000);
    await transcribeBlob(wav, "microphone.wav");
  }
  function resample(input, sourceRate, targetRate) {
    if (sourceRate === targetRate) return input;
    const length = Math.floor(input.length * targetRate / sourceRate);
    const output = new Float32Array(length);
    const ratio = sourceRate / targetRate;
    for (let i = 0; i < length; i++) {
      const position = i * ratio; const left = Math.floor(position); const fraction = position - left;
      const a = input[left] || 0; const b = input[Math.min(left + 1, input.length - 1)] || 0;
      output[i] = a + (b - a) * fraction;
    }
    return output;
  }
  function encodeWav(samples, rate) {
    const buffer = new ArrayBuffer(44 + samples.length * 2);
    const view = new DataView(buffer);
    const str = (offset, value) => { for (let i = 0; i < value.length; i++) view.setUint8(offset + i, value.charCodeAt(i)); };
    str(0, "RIFF"); view.setUint32(4, 36 + samples.length * 2, true); str(8, "WAVE"); str(12, "fmt ");
    view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
    view.setUint32(24, rate, true); view.setUint32(28, rate * 2, true); view.setUint16(32, 2, true); view.setUint16(34, 16, true);
    str(36, "data"); view.setUint32(40, samples.length * 2, true);
    for (let i = 0; i < samples.length; i++) {
      const value = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(44 + i * 2, value < 0 ? value * 32768 : value * 32767, true);
    }
    return new Blob([buffer], { type: "audio/wav" });
  }
  async function transcribeBlob(blob, filename) {
    if (state.transcribing) return;
    state.transcribing = true;
    $("micButton").disabled = true; $("uploadButton").disabled = true;
    $("recordPanel").classList.remove("hidden");
    $("recordState").textContent = "Uploading audio";
    $("recordTimer").textContent = "…";
    $("micHint").textContent = "Your recording has stopped. Preparing a transcript for review.";
    try {
      const language = $("languageSelect").value;
      const data = await new Promise((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open("POST", `/api/voice/transcribe?language=${encodeURIComponent(language)}`);
        xhr.setRequestHeader("Content-Type", "audio/wav");
        xhr.setRequestHeader("X-Filename", filename);
        xhr.upload.onprogress = (event) => {
          if (event.lengthComputable) $("recordState").textContent = `Uploading audio - ${Math.round(event.loaded / event.total * 100)}%`;
        };
        xhr.upload.onload = () => { $("recordState").textContent = "Transcribing with QwenCleo"; };
        xhr.onload = () => {
          let body; try { body = JSON.parse(xhr.responseText); } catch { body = {}; }
          if (xhr.status >= 200 && xhr.status < 300) resolve(body);
          else reject(new Error(body.detail || "Transcription failed"));
        };
        xhr.onerror = () => reject(new Error("NELLY could not reach the local transcription service."));
        xhr.ontimeout = () => reject(new Error("Transcription request timed out."));
        xhr.timeout = 10 * 60 * 1000;
        xhr.send(blob);
      });
      if (!data.event || typeof data.event.original_text !== "string")
        throw new Error("QwenCleo returned no transcript text. Please try again; nothing was submitted.");
      const hasNormalizedText = typeof data.event.normalized_text === "string" && data.event.normalized_text.trim().length > 0;
      state.pendingEvent = hasNormalizedText ? data.event : null;
      $("originalText").value = data.event.original_text;
      $("normalizedText").value = hasNormalizedText ? data.event.normalized_text : "";
      $("confirmedText").value = hasNormalizedText ? data.event.normalized_text : "";
      $("confirmTranscript").disabled = !hasNormalizedText;
      const changes = data.event.normalization?.changes?.length || 0;
      const candidates = data.event.normalization?.review_candidates || [];
      const normalizerFailed = data.event.normalization?.status === "failed" || data.event.normalization?.status === "error";
      $("normalizationNote").textContent = !hasNormalizedText
        ? "NELLY did not return a normalized transcript. The original remains visible, but this result cannot be sent. Please retry transcription."
        : normalizerFailed
        ? "Domain normalization could not be completed. The recognized text is preserved unchanged; review it before sending."
        : changes ? `${changes} safe domain normalization${changes === 1 ? " was" : "s were"} applied. Review the result before sending.` : "No domain changes were applied; the normalized transcript matches the original.";
      const candidatePanel = $("reviewCandidates");
      const candidateList = $("reviewCandidateList");
      candidateList.replaceChildren();
      for (const item of candidates) {
        const entry = document.createElement("li");
        const phrase = item.matched || item.candidate || item.source || item.text || "Ambiguous phrase";
        entry.textContent = item.note ? `${phrase} — ${item.note}` : phrase;
        candidateList.append(entry);
      }
      candidatePanel.classList.toggle("hidden", candidates.length === 0);
      $("transcriptCard").classList.remove("hidden");
      $("recordPanel").classList.add("hidden");
      $("transcriptCard").scrollIntoView({ behavior: "smooth", block: "center" });
    } catch (error) {
      $("recordPanel").classList.add("hidden"); $("composer").classList.remove("hidden");
      toast(error.message || "QwenCleo could not transcribe that recording.");
    } finally {
      state.transcribing = false;
      $("uploadButton").disabled = false;
      $("micButton").disabled = !(state.ready?.asr?.enabled && state.ready?.asr?.runner_ready && state.ready?.asr?.model_ready);
    }
  }
  function confirmTranscript() {
    if (!state.pendingEvent) { toast("This transcript has no valid normalized result. Please retry transcription."); return; }
    const confirmed = $("confirmedText").value;
    if (!confirmed.trim()) { toast("The confirmed transcript cannot be empty."); return; }
    const event = state.pendingEvent;
    $("transcriptCard").classList.add("hidden"); state.pendingEvent = null;
    sendTurn({ type: "turn.transcript", transcript_event: event, confirmed_text: confirmed }, confirmed);
  }
  async function uploadFile(file) {
    if (!file) return;
    if (!file.name.toLowerCase().endsWith(".wav")) { toast("Choose a WAV file. Other formats are not relabeled as WAV."); return; }
    if (!file.size || file.size > 100 * 1024 * 1024) { toast("Choose a non-empty WAV file under 100 MiB."); return; }
    await transcribeBlob(file, file.name);
    $("audioFile").value = "";
  }
  function newConversation() {
    stopPlayback(true);
    state.busy = false; state.replies.clear(); $("sendButton").disabled = false;
    state.sessionId = crypto.randomUUID(); localStorage.setItem("nelly.session", state.sessionId);
    state.lastSubmittedText = ""; state.recoveryMessage = null; state.providerStatus = null;
    state.greetingMessage = null;
    $("messages").replaceChildren(); $("welcome").classList.remove("hidden");
    renderGreeting();
    if (state.socket?.readyState === WebSocket.OPEN) state.socket.close();
    connectSocket();
  }
  function openSettings(open = true) {
    $("settingsDrawer").classList.toggle("open", open);
    $("drawerBackdrop").classList.toggle("open", open);
    $("settingsDrawer").setAttribute("aria-hidden", String(!open));
  }

  $("sendButton").addEventListener("click", () => sendText());
  $("messageInput").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); sendText(); }
  });
  $("messageInput").addEventListener("input", (event) => {
    event.target.style.height = "auto"; event.target.style.height = `${Math.min(event.target.scrollHeight, 140)}px`;
  });
  $("micButton").addEventListener("click", beginRecording);
  $("stopRecord").addEventListener("click", stopRecording);
  $("cancelRecord").addEventListener("click", cancelRecording);
  $("uploadButton").addEventListener("click", () => $("audioFile").click());
  $("audioFile").addEventListener("change", (event) => uploadFile(event.target.files[0]));
  $("confirmTranscript").addEventListener("click", confirmTranscript);
  $("discardTranscript").addEventListener("click", () => { state.pendingEvent = null; $("transcriptCard").classList.add("hidden"); });
  $("newChat").addEventListener("click", newConversation);
  $("settingsToggle").addEventListener("click", () => openSettings(true));
  $("settingsClose").addEventListener("click", () => openSettings(false));
  $("drawerBackdrop").addEventListener("click", () => openSettings(false));
  $("voiceSelect").value = localStorage.getItem("nelly.voice") || "yasmin";
  $("speakReplies").checked = localStorage.getItem("nelly.speak") === "true";
  $("voiceSelect").addEventListener("change", (event) => { localStorage.setItem("nelly.voice", event.target.value); });
  $("speakReplies").addEventListener("change", (event) => { localStorage.setItem("nelly.speak", event.target.checked); });
  document.querySelectorAll(".suggestion").forEach((button) => button.addEventListener("click", () => sendText(button.dataset.prompt)));
  window.addEventListener("beforeunload", () => {
    if (state.recording) cleanupCapture();
    stopPlayback(true);
    state.socket?.close();
  });

  renderGreeting();
  connectSocket(); refreshReadiness();
})();
