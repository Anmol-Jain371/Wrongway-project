/* The one core journey: speak -> review -> confirm -> saved report. */

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(window.location.search);

const state = {
  lang: params.get("lang") || savedLanguage(),
  description: "",
  category: "",
  vehiclesTouched: false,
  categoryTouched: false,
  lat: null,
  lng: null,
  accuracy: null,
  source: "gps",
  locationLabel: "",
  locationTouched: false,
  locationAuto: false,
  bearing: null,
  gpsHeading: null,
  roadMatch: null,
  vectorLayer: null,
  recording: false,
  inputChannel: "typed",
  asrConfigured: false,
  lastAudioBlob: null,
  spokenAnchor: null,
  manualTouched: false,
  map: null,
  marker: null,
};

let recorder = null;
let copilotActive = false;
let copilotBusy = false;

function speakReply(message) {
  const status = $("copilot-status");
  if (status) status.textContent = message;
  if (!copilotActive || !window.speechSynthesis || !window.SpeechSynthesisUtterance) return;
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(message);
  utterance.lang = state.lang;
  window.speechSynthesis.speak(utterance);
}

$("btn-copilot").addEventListener("click", (event) => {
  copilotActive = !copilotActive;
  event.currentTarget.classList.toggle("is-active", copilotActive);
  event.currentTarget.setAttribute("aria-pressed", String(copilotActive));
  if (!copilotActive && window.speechSynthesis) window.speechSynthesis.cancel();
  $("copilot-status").textContent = copilotActive ? "Listening for a report and a final command." : "Hands-free mode is off.";
});

async function corroborateNearbyByVoice() {
  let lat = state.lat;
  let lng = state.lng;
  if ((lat === null || lng === null) && navigator.geolocation) {
    try {
      const pos = await new Promise((resolve, reject) =>
        navigator.geolocation.getCurrentPosition(resolve, reject, {
          enableHighAccuracy: true,
          timeout: 3000,
          maximumAge: 10000,
        })
      );
      lat = pos.coords.latitude;
      lng = pos.coords.longitude;
      setCoords(lat, lng, "gps", pos.coords.accuracy);
    } catch (_) {
      /* fall through to location prompt */
    }
  }
  if (lat === null || lng === null) {
    speakReply("Pick a location or enable GPS first to confirm a nearby report.");
    return;
  }
  try {
    const nearby = await api(`/api/reports/nearby?lat=${lat}&lng=${lng}&radius_m=500`);
    const target = (nearby.nearby || []).find((item) => !item.is_sample && item.distance_m <= 150);
    if (!target) {
      speakReply("No recent report found nearby to confirm.");
      return;
    }
    const result = await api(`/api/reports/${encodeURIComponent(target.public_id)}/witness`, {
      method: "POST",
      body: JSON.stringify({ voter: voterToken() }),
    });
    speakReply(result.already_confirmed ? "You already confirmed this report." : "Your witness confirmation was recorded.");
    checkNearbyReports(lat, lng);
  } catch (error) {
    speakReply(`Could not confirm nearby report: ${error.message}`);
  }
}

async function handleCopilotTranscript(text) {
  if (!copilotActive || copilotBusy) return false;
  const witnessMatch = text
    .trim()
    .match(/(?:^|[\s,.!?])(i\s+saw\s+this\s+too|saw\s+this\s+too|confirm\s+nearby|confirm\s+report|corroborate)[\s,.!?]*$/i);
  if (witnessMatch) {
    copilotBusy = true;
    try {
      if (recorder && (recorder.active || recorder.starting)) recorder.stop();
      await corroborateNearbyByVoice();
      return true;
    } finally {
      copilotBusy = false;
    }
  }
  const match = text.trim().match(/(?:^|[\s,.!?])(?:(bhej do|kar do|submit|confirm|send)|(cancel|stop|reset|ruko))[\s,.!?]*$/i);
  if (!match) return false;
  copilotBusy = true;
  try {
    const clean = text.slice(0, match.index).trim().replace(/[,.!?]+$/, "");
    if (recorder && (recorder.active || recorder.starting)) recorder.stop();
    if (match[2]) {
      syncTranscript("");
      state.lat = state.lng = null;
      state.spokenAnchor = null;
      showStep(1);
      speakReply("Draft cleared.");
      return true;
    }
    if (clean) syncTranscript(clean);
    if (!state.description.trim()) {
      speakReply("Describe the incident first.");
      return true;
    }
    showStep(2);
    await suggestReading(false);
    if (state.lat === null || state.lng === null) {
      speakReply("Pick a location or name a road first.");
      return true;
    }
    showStep(3);
    speakReply("Submitting the report now.");
    $("btn-submit").click();
    return true;
  } finally {
    copilotBusy = false;
  }
}

/* Mirrors the recorder's real state in the header chip. Nothing here is
   timed or simulated: a state only appears when voice.js reports it. */
const REC_CHIP = {
  starting: "Opening microphone",
  listening: "Recording · live",
  "audio-only": "Recording · audio draft",
  stopped: "Recording stopped",
  blocked: "Recorder unavailable",
  "meter-only": "Microphone only · no speech engine",
};

function setRecChip(status) {
  const chip = $("rec-chip");
  if (!chip) return;
  chip.dataset.state = status;
  chip.textContent = REC_CHIP[status] || "Ready to record";
}

/* ---------- steps ---------- */

function showStep(step) {
  [1, 2, 3, 4].forEach((n) => {
    const panel = $(`panel-${n}`);
    if (panel) panel.classList.toggle("active", n === step);
    const pill = $(`pill-${n}`);
    if (pill) {
      pill.classList.toggle("active", n === step);
      pill.classList.toggle("done", n < step);
    }
  });
  window.scrollTo({ top: 0, behavior: "smooth" });
  if (step === 2) {
    ensureMap();
    if (state.lat === null) locate();
  }
  if (step === 3) renderConfirm();
}

/* ---------- step 1: recording ---------- */

const langSelect = $("lang-select");
if (!LANGUAGE_LABELS[state.lang]) state.lang = "en-IN";
langSelect.value = state.lang;
state.lang = langSelect.value || "en-IN";

function syncTranscript(value) {
  state.description = value;
  $("transcript").value = value;
  $("review-text").value = value;
  $("btn-continue-1").disabled = value.trim().length === 0;
}

syncTranscript("");

$("transcript").addEventListener("input", (event) => {
  if (!state.recording) state.inputChannel = "typed";
  syncTranscript(event.target.value);
});

langSelect.addEventListener("change", () => {
  state.lang = langSelect.value;
  rememberLanguage(state.lang);
  if (recorder) recorder.setLanguage(state.lang);
  $("lang-note").textContent = `Recording language: ${LANGUAGE_LABELS[state.lang]}. Recognition quality depends on the browser's speech service.`;
});

function setMicStatus(text, listening) {
  const node = $("mic-status");
  node.textContent = text;
  node.classList.toggle("listening", Boolean(listening));
}

const waveEl = $("wave");
let lastVoiceError = "";

if (!speechSupported()) {
  $("browser-note").textContent =
    "This browser lacks Web Speech API. Speak and press stop — your audio draft can transcribe via server ASR if configured, or play back cleanly as you type.";
  $("browser-note").className = "callout warn";
  $("browser-note").hidden = false;
}

fetch("/api/health")
  .then((r) => (r.ok ? r.json() : null))
  .then((h) => {
    if (h && h.asr_configured) {
      state.asrConfigured = true;
      if (recorder) recorder.setServerAsr(true);
      if (state.lang === "en-IN") {
        $("lang-note").textContent = "English audio is transcribed after you stop recording. Check the wording before continuing.";
      }
      const btn = $("btn-server-transcribe");
      if (btn && state.lastAudioBlob) btn.hidden = false;
    }
  })
  .catch(() => {});

async function tryServerTranscribe(blob, forceReplace = false) {
  if (!blob || (!forceReplace && state.description.trim())) return;
  if (typeof navigator !== "undefined" && navigator.onLine === false) return;
  try {
    setMicStatus("Checking server audio transcription…", false);
    const form = new FormData();
    const mime = (blob.type || "").toLowerCase();
    const ext = mime.includes("mp4") || mime.includes("m4a")
      ? "m4a"
      : mime.includes("ogg")
      ? "ogg"
      : mime.includes("wav")
      ? "wav"
      : "webm";
    form.append("file", blob, `voice.${ext}`);
    form.append("language", state.lang || "en-IN");
    const res = await fetch("/api/transcribe", { method: "POST", body: form });
    if (!res.ok) return;
    const data = await res.json();
    if (data.supported && data.text) {
      state.inputChannel = "server_asr";
      if (!(copilotActive && await handleCopilotTranscript(data.text))) syncTranscript(data.text);
      setMicStatus("Transcribed via server ASR. Review and edit below.", false);
    } else if (data.supported && !state.description.trim()) {
      setMicStatus(
        lastVoiceError || "No clear speech detected in the clip. Speak closer or type below.",
        false
      );
    } else if (!state.description.trim()) {
      setMicStatus(
        lastVoiceError ||
          "Audio draft captured below. Play it back and type or verify the text (no server ASR key is set).",
        false
      );
    }
  } catch (_) {
    /* keep existing mic status and local audio player */
  }
}

const serverTranscribeBtn = $("btn-server-transcribe");
if (serverTranscribeBtn) {
  serverTranscribeBtn.addEventListener("click", () => {
    if (state.lastAudioBlob) tryServerTranscribe(state.lastAudioBlob, true);
  });
}

recorder = new VoiceRecorder({
  lang: state.lang,
  onLevel: (level) => {
    if (waveEl) waveEl.style.setProperty("--level", level.toFixed(3));
  },
  onAudio: (objectUrl, blob, hadSignal = true) => {
    const wrap = $("audio-draft-wrap");
    const audio = $("audio-draft");
    if (!wrap || !audio || !objectUrl) return;
    if (audio.src && audio.src.startsWith("blob:")) URL.revokeObjectURL(audio.src);
    audio.src = objectUrl;
    state.lastAudioBlob = blob || null;
    wrap.hidden = false;
    if (serverTranscribeBtn) {
      serverTranscribeBtn.hidden = !(state.asrConfigured && state.lastAudioBlob);
    }
    if (blob && hadSignal && state.asrConfigured) {
      // Browser Web Speech often returns plausible but incorrect text. When
      // server ASR is available, let Whisper replace that draft from the
      // recorded audio instead of using it only when the browser returns empty.
      const replaceBrowserDraft = state.inputChannel === "web_speech";
      tryServerTranscribe(blob, replaceBrowserDraft);
    } else if (!state.description.trim() && blob && hadSignal) {
      tryServerTranscribe(blob, false);
    }
  },
  onTranscript: (text, interim) => {
    if (text.trim()) state.inputChannel = "web_speech";
    if (copilotActive && interim) {
      // Keep the reviewed draft while a separate spoken command is still partial.
    } else if (
      copilotActive &&
      /(?:i\s+saw\s+this\s+too|saw\s+this\s+too|confirm\s+nearby|confirm\s+report|corroborate|submit|confirm|send|bhej do|kar do|cancel|stop|reset|ruko)[\s,.!?]*$/i.test(text)
    ) {
      handleCopilotTranscript(text);
    } else {
      syncTranscript(text);
    }
    if (text.trim()) setMicStatus("Transcribing — speak naturally, then press stop.", true);
  },
  onState: (status) => {
    const engaged = status === "starting" || status === "listening" || status === "audio-only";
    state.recording = status === "listening" || status === "audio-only";
    $("mic-btn").classList.toggle("recording", engaged);
    $("mic-btn").setAttribute("aria-pressed", String(engaged));
    document.body.classList.toggle("recording", engaged);
    setRecChip(status === "audio-only" ? "listening" : status);
    if (status === "starting") setMicStatus("Opening the microphone… allow the permission prompt.", true);
    if (status === "listening") setMicStatus("Listening — speak, then press stop.", true);
    if (status === "audio-only") {
      setMicStatus(
        state.asrConfigured
          ? "Recording your voice — press stop for English transcription."
          : "Recording audio draft — speak, then press stop to transcribe.",
        true
      );
    }
    if (status === "meter-only") {
      setMicStatus("Microphone live. This browser cannot transcribe — type the report.", false);
    }
    if (status === "stopped") {
      setMicStatus(
        state.description.trim()
          ? "Recording stopped. Check the transcript below."
          : "Nothing recorded. Press the microphone again, or type the report.",
        false
      );
    }
    if (status === "blocked") {
      // Never replace the specific reason with a generic one.
      setMicStatus(lastVoiceError || "Microphone stopped. You can retry, or type the report below.", false);
    }
  },
  onError: (message) => {
    lastVoiceError = message;
    state.recording = false;
    $("mic-btn").classList.remove("recording");
    $("mic-btn").setAttribute("aria-pressed", "false");
    document.body.classList.remove("recording");
    setMicStatus(message, false);
  },
});

$("mic-btn").addEventListener("click", () => {
  if (recorder.active || recorder.starting) {
    recorder.stop();
    return;
  }
  lastVoiceError = "";
  state.lastAudioBlob = null;
  if (serverTranscribeBtn) serverTranscribeBtn.hidden = true;
  if (state.description.trim() && !copilotActive) syncTranscript("");
  const wrap = $("audio-draft-wrap");
  if (wrap) wrap.hidden = true;
  $("error-1").textContent = "";
  recorder.start();
});

$("btn-type-instead").addEventListener("click", () => {
  if (recorder.active || recorder.starting) recorder.stop();
  $("transcript").focus();
  $("transcript").scrollIntoView({ block: "center", behavior: "smooth" });
});

document.querySelectorAll(".preset-chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    if (recorder.active || recorder.starting) recorder.stop();
    const lang = chip.getAttribute("data-lang");
    const text = chip.getAttribute("data-text") || "";
    if (lang && LANGUAGE_LABELS[lang]) {
      state.lang = lang;
      langSelect.value = lang;
      rememberLanguage(lang);
      if (recorder) recorder.setLanguage(lang);
    }
    state.inputChannel = "preset";
    syncTranscript(text);
    $("error-1").textContent = "";
    setMicStatus("Preset phrase loaded. Review or edit before continuing.", false);
  });
});

$("btn-continue-1").addEventListener("click", () => {
  if (!state.description.trim()) {
    $("error-1").textContent = "Speak or type the incident before continuing.";
    return;
  }
  if (state.recording) recorder.stop();
  $("error-1").textContent = "";
  syncTranscript(state.description.trim());
  showStep(2);
  suggestReading(false);
});

/* ---------- step 2: review ---------- */

const categorySelect = $("category-select");
Object.entries(CATEGORY_LABELS).forEach(([value, label]) => {
  const option = document.createElement("option");
  option.value = value;
  option.textContent = label;
  categorySelect.appendChild(option);
});
categorySelect.addEventListener("change", () => {
  state.category = categorySelect.value;
  state.categoryTouched = true;
});

$("review-text").addEventListener("input", (event) => {
  state.description = event.target.value;
  $("transcript").value = event.target.value;
  $("btn-continue-1").disabled = !event.target.value.trim();
});

document.querySelectorAll('input[name="vehicle"]').forEach((box) => {
  box.addEventListener("change", () => {
    state.vehiclesTouched = true;
  });
});

function setVehicles(vehicles) {
  document.querySelectorAll('input[name="vehicle"]').forEach((box) => {
    box.checked = vehicles.includes(box.value);
  });
}

function checkedVehicles() {
  return Array.from(document.querySelectorAll('input[name="vehicle"]:checked')).map((box) => box.value);
}

$("location-label").addEventListener("input", (event) => {
  state.locationLabel = event.target.value;
  state.locationTouched = true;
  state.locationAuto = false;
});

async function suggestReading(force) {
  if (!state.description.trim()) return;
  $("read-note").textContent = "Reading the report…";
  try {
    const reading = await api("/api/extract", {
      method: "POST",
      body: JSON.stringify({ text: state.description, language: state.lang }),
    });
    if (force || !state.categoryTouched) {
      state.category = reading.category;
      categorySelect.value = reading.category;
    }
    if (force || !state.vehiclesTouched) setVehicles(reading.vehicles);
    if (reading.location_label && (!state.locationLabel || state.locationAuto || force)) {
      state.locationLabel = reading.location_label;
      state.locationAuto = false;
      $("location-label").value = reading.location_label;
    }
    state.spokenAnchor = reading.anchor || null;
    if (
      state.spokenAnchor &&
      !state.manualTouched &&
      (state.lat === null || state.source !== "gps") &&
      state.map
    ) {
      state.map.setView([state.spokenAnchor.lat, state.spokenAnchor.lng], 16);
      setCoords(state.spokenAnchor.lat, state.spokenAnchor.lng, "manual_pin", null);
      $("gps-status").textContent =
        `Centered on ${state.spokenAnchor.corridor} from your text — drag pin or use GPS to refine.`;
    }
    $("read-note").textContent =
      `Rule-based reading (not AI inference): ${reading.category_label}, ` +
      `${vehiclesLabel(reading.vehicles)}. Edit anything that is wrong.`;
    if (copilotActive && !copilotBusy) {
      speakReply(`Got it: ${reading.category_label}, ${vehiclesLabel(reading.vehicles)}${state.locationLabel ? `, near ${state.locationLabel}` : ""}. Say submit to log or cancel.`);
    }
  } catch (error) {
    $("read-note").textContent = `Could not read the text automatically: ${error.message}`;
  }
}

$("btn-reread").addEventListener("click", () => suggestReading(true));

function setCoords(lat, lng, source, accuracy) {
  state.lat = lat;
  state.lng = lng;
  state.source = source;
  state.accuracy = source === "gps" ? accuracy : null;
  if (state.marker) state.marker.setLatLng([lat, lng]);
  $("coords").textContent = `${lat.toFixed(5)}, ${lng.toFixed(5)}`;
  $("coords-source").textContent =
    source === "gps"
      ? `GPS${accuracy ? ` · ±${Math.round(accuracy)} m` : ""}`
      : "Manual pin · drag the marker to correct";
  $("btn-continue-2").disabled = false;
  checkRoadTopology(lat, lng, state.accuracy);
}

async function checkRoadTopology(lat, lng, accuracy) {
  const note = $("road-snap-note");
  if (!note) return;
  try {
    const query = new URLSearchParams({ lat: String(lat), lng: String(lng) });
    if (accuracy !== null && accuracy !== undefined) query.set("accuracy_m", String(accuracy));
    if (state.bearing !== null && state.bearing !== undefined) {
      query.set("bearing_deg", String(state.bearing));
    }
    const snap = await api(`/api/analytics/topology/check?${query.toString()}`);
    state.roadMatch = snap;
    const oppBtn = $("btn-opposing-flow");
    if (oppBtn) oppBtn.hidden = !(snap.matched && snap.oneway);
    if (snap.matched) {
      const flow = snap.oneway
        ? `one-way ${snap.legal_direction} (${snap.legal_bearing_deg}°)`
        : "divided two-way arterial";
      note.textContent =
        `Road match: ${snap.road_name} · ${flow} (${snap.snap_distance_m} m offset, ` +
        `${Math.round(snap.snap_confidence * 100)}% snap confidence).`;
      if (!state.locationTouched && (!state.locationLabel || state.locationAuto) && snap.corridor) {
        state.locationLabel = snap.corridor;
        state.locationAuto = true;
        $("location-label").value = snap.corridor;
      }
    } else {
      if (state.locationAuto && !state.locationTouched) {
        state.locationLabel = "";
        state.locationAuto = false;
        $("location-label").value = "";
      }
      note.textContent = snap.nearest_road
        ? `Outside mapped one-way corridors (nearest: ${snap.nearest_road}, ${snap.distance_m} m away).`
        : "";
    }
    renderVectorDiagnostic(snap);
    drawReportVector();
  } catch (_) {
    /* non-blocking hint */
  }
  checkNearbyReports(lat, lng);
}

async function checkNearbyReports(lat, lng) {
  const box = $("nearby-alert");
  if (!box) return;
  try {
    const res = await api(
      `/api/reports/nearby?lat=${encodeURIComponent(lat)}&lng=${encodeURIComponent(lng)}&limit=1`
    );
    if (!res.nearby || !res.nearby.length) {
      box.hidden = true;
      return;
    }
    const top = res.nearby[0];
    box.hidden = false;
    box.className = "callout";
    box.innerHTML =
      `<strong>Active report nearby</strong> · <span class="mono">${escapeHtml(top.public_id)}</span> ` +
      `(${top.distance_m} m away · ${escapeHtml(timeAgo(top.created_at))})<br>` +
      `<span class="hint">${escapeHtml(top.description.slice(0, 110))}${top.description.length > 110 ? "…" : ""}</span><br>` +
      `<button class="witness-btn" type="button" id="btn-nearby-witness" data-id="${escapeHtml(top.public_id)}" style="margin-top:8px;">` +
      `Confirm I saw this too${top.witnesses ? ` · ${top.witnesses}` : ""}</button>`;
    const btn = $("btn-nearby-witness");
    if (btn) {
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        try {
          const updated = await api(`/api/reports/${encodeURIComponent(top.public_id)}/witness`, {
            method: "POST",
            body: JSON.stringify({ voter: voterToken() }),
          });
          btn.textContent = updated.already_confirmed
            ? "✓ Already confirmed"
            : `✓ Confirmed witness (${updated.witnesses})`;
          box.className = "callout ok";
        } catch (err) {
          btn.disabled = false;
          btn.textContent = `Retry (${err.message})`;
        }
      });
    }
  } catch (_) {
    box.hidden = true;
  }
}

function endpointAt(lat, lng, bearingDeg, metres) {
  const rad = (bearingDeg * Math.PI) / 180;
  const dLat = (metres * Math.cos(rad)) / 111320;
  const dLng = (metres * Math.sin(rad)) / (111320 * Math.max(0.01, Math.cos((lat * Math.PI) / 180)));
  return [lat + dLat, lng + dLng];
}

function drawReportVector() {
  if (!state.map) return;
  if (!state.vectorLayer) state.vectorLayer = L.layerGroup().addTo(state.map);
  state.vectorLayer.clearLayers();
  if (state.lat === null || state.lng === null) return;

  const snap = state.roadMatch;
  if (snap && snap.matched) {
    const start = endpointAt(snap.snap_lat, snap.snap_lng, (snap.legal_bearing_deg + 180) % 360, 45);
    const end = endpointAt(snap.snap_lat, snap.snap_lng, snap.legal_bearing_deg, 45);
    L.polyline([start, end], { color: "#0b7285", weight: 4, opacity: 0.85 }).addTo(state.vectorLayer);
    L.marker(end, {
      interactive: false,
      icon: L.divIcon({
        className: "topology-arrow",
        html: `<span style="display:inline-block;transform:rotate(${snap.legal_bearing_deg}deg);color:#0b7285;font-size:14px;font-weight:700;">▲</span>`,
        iconSize: [16, 16],
        iconAnchor: [8, 8],
      }),
    }).addTo(state.vectorLayer);
  }

  if (state.bearing !== null) {
    const opposing = Boolean(snap && snap.matched && snap.vector && snap.vector.opposing_oneway);
    const color = opposing ? "#df5a1f" : "#2f9e78";
    const end = endpointAt(state.lat, state.lng, state.bearing, 55);
    L.polyline([[state.lat, state.lng], end], {
      color,
      weight: 3.5,
      dashArray: opposing ? "6 4" : null,
      opacity: 0.95,
    }).addTo(state.vectorLayer);
    L.marker(end, {
      interactive: false,
      icon: L.divIcon({
        className: "topology-arrow",
        html: `<span style="display:inline-block;transform:rotate(${state.bearing}deg);color:${color};font-size:15px;font-weight:700;">▲</span>`,
        iconSize: [16, 16],
        iconAnchor: [8, 8],
      }),
    }).addTo(state.vectorLayer);
  }
}

function renderVectorDiagnostic(snap) {
  const box = $("vector-diagnostic");
  if (!box) return;
  if (state.bearing === null || !snap || !snap.matched || !snap.vector || !snap.vector.checked) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  const v = snap.vector;
  if (v.opposing_oneway) {
    box.className = "callout warn";
    box.textContent =
      `OPPOSING ONE-WAY VECTOR: observed ${v.observed_bearing_deg}° vs legal ` +
      `${snap.legal_bearing_deg}° (${v.heading_delta_deg}° head-on delta) on ${snap.road_name}.`;
  } else if (v.vector_status === "aligned_with_flow") {
    box.className = "callout ok";
    box.textContent =
      `Aligned with legal ${snap.legal_direction} flow (${v.heading_delta_deg}° delta) on ${snap.road_name}.`;
  } else {
    box.className = "callout";
    box.textContent =
      `Heading delta ${v.heading_delta_deg}° (${v.vector_status.replace(/_/g, " ")}) on ${snap.road_name}.`;
  }
}

function setBearing(value) {
  state.bearing = value === null ? null : Math.round(((Number(value) % 360) + 360) % 360);
  const label = $("bearing-label");
  if (label) label.textContent = state.bearing === null ? "not set" : `${state.bearing}°`;
  document.querySelectorAll(".compass-btn[data-bearing]").forEach((btn) => {
    btn.classList.toggle("is-active", Number(btn.getAttribute("data-bearing")) === state.bearing);
  });
  if (state.lat !== null && state.lng !== null) {
    checkRoadTopology(state.lat, state.lng, state.accuracy);
  }
}

document.querySelectorAll(".compass-btn[data-bearing]").forEach((btn) => {
  btn.addEventListener("click", () => setBearing(Number(btn.getAttribute("data-bearing"))));
});

const opposingBtn = $("btn-opposing-flow");
if (opposingBtn) {
  opposingBtn.addEventListener("click", () => {
    if (state.roadMatch && state.roadMatch.matched) {
      setBearing((state.roadMatch.legal_bearing_deg + 180) % 360);
    }
  });
}

const clearBearingBtn = $("btn-clear-bearing");
if (clearBearingBtn) clearBearingBtn.addEventListener("click", () => setBearing(null));

const deviceCompassBtn = $("btn-device-compass");
if (deviceCompassBtn) {
  deviceCompassBtn.addEventListener("click", () => {
    if (Number.isFinite(state.gpsHeading)) {
      setBearing(state.gpsHeading);
      return;
    }
    if (typeof DeviceOrientationEvent !== "undefined" && typeof DeviceOrientationEvent.requestPermission === "function") {
      DeviceOrientationEvent.requestPermission()
        .then((perm) => {
          if (perm === "granted") listenOnceOrientation();
        })
        .catch(() => {});
      return;
    }
    listenOnceOrientation();
  });
}

function listenOnceOrientation() {
  let done = false;
  const handler = (event) => {
    if (done) return;
    const raw = typeof event.webkitCompassHeading === "number"
      ? event.webkitCompassHeading
      : typeof event.alpha === "number"
      ? (360 - event.alpha) % 360
      : null;
    if (raw !== null && Number.isFinite(raw)) {
      done = true;
      window.removeEventListener("deviceorientation", handler);
      setBearing(raw);
    }
  };
  window.addEventListener("deviceorientation", handler, { passive: true });
  setTimeout(() => {
    if (!done) {
      window.removeEventListener("deviceorientation", handler);
      const label = $("bearing-label");
      if (label && state.bearing === null) label.textContent = "compass unavailable — pick N/E/S/W";
    }
  }, 1500);
}

function ensureMap() {
  if (state.map) {
    setTimeout(() => state.map.invalidateSize(), 80);
    return;
  }
  const start = [12.9716, 77.5946]; // Bengaluru, used only before GPS answers
  state.map = L.map("map", { zoomControl: true }).setView(start, 13);
  // The same satellite engine as the dashboard: orbital imagery first, automatic
  // provider failover, night grade and the eye-altitude/cursor readout.
  state.basemap = OrbitsBasemap.install(state.map, { compact: true });
  state.marker = L.marker(start, {
    draggable: true,
    icon: L.divIcon({
      className: "report-pin",
      html: "<span></span>",
      iconSize: [14, 14],
      iconAnchor: [7, 7],
    }),
  }).addTo(state.map);
  state.marker.on("dragend", () => {
    state.manualTouched = true;
    const point = state.marker.getLatLng();
    setCoords(point.lat, point.lng, "manual_pin", null);
  });
  state.map.on("click", (event) => {
    state.manualTouched = true;
    state.marker.setLatLng(event.latlng);
    setCoords(event.latlng.lat, event.latlng.lng, "manual_pin", null);
  });
  setTimeout(() => state.map.invalidateSize(), 120);
}

/* Never leave the user stuck: if geolocation never answers (an ignored
 * permission prompt can hang indefinitely), fall back to the manual pin. */
function enableManualLocation(message) {
  $("gps-status").textContent = message;
  $("gps-error").className = "callout warn";
  $("gps-error").textContent =
    "Manual mode: drag the marker or click the map. The report will be saved with location source “manual pin”.";
  $("gps-error").hidden = false;
  if (state.lat === null && state.map) {
    if (state.spokenAnchor) {
      state.map.setView([state.spokenAnchor.lat, state.spokenAnchor.lng], 16);
      setCoords(state.spokenAnchor.lat, state.spokenAnchor.lng, "manual_pin", null);
      $("gps-status").textContent =
        `Centered on ${state.spokenAnchor.corridor} from your text — drag pin or pick GPS.`;
    } else {
      const center = state.map.getCenter();
      setCoords(center.lat, center.lng, "manual_pin", null);
    }
  }
}

document.querySelectorAll(".city-jump").forEach((btn) => {
  btn.addEventListener("click", () => {
    const lat = Number(btn.getAttribute("data-lat"));
    const lng = Number(btn.getAttribute("data-lng"));
    const label = btn.getAttribute("data-label") || "";
    if (!Number.isFinite(lat) || !Number.isFinite(lng)) return;
    ensureMap();
    state.manualTouched = true;
    state.map.setView([lat, lng], 16);
    setCoords(lat, lng, "manual_pin", null);
    if (!state.locationTouched && label) {
      state.locationLabel = label;
      state.locationAuto = true;
      $("location-label").value = label;
    }
    $("gps-status").textContent = `Jumped to ${label} — drag pin to adjust.`;
    $("gps-error").hidden = true;
  });
});

function locate() {
  if (!navigator.geolocation) {
    enableManualLocation("This browser has no location support. Set the pin on the map.");
    return;
  }
  $("gps-status").textContent = "Requesting your location…";
  $("gps-error").textContent = "";
  $("gps-error").hidden = true;

  const watchdog = setTimeout(() => {
    if (state.lat === null) {
      enableManualLocation("Still waiting for a location. Set the pin on the map.");
    }
  }, 10000);

  navigator.geolocation.getCurrentPosition(
    (position) => {
      clearTimeout(watchdog);
      const { latitude, longitude, accuracy, heading } = position.coords;
      state.gpsHeading = Number.isFinite(heading) ? heading : null;
      setCoords(latitude, longitude, "gps", accuracy);
      if (state.map) state.map.setView([latitude, longitude], 16);
      $("gps-status").textContent = "Location captured from GPS.";
      $("gps-error").hidden = true;
    },
    (error) => {
      clearTimeout(watchdog);
      const reason =
        error.code === error.PERMISSION_DENIED
          ? "Location permission was denied."
          : error.code === error.TIMEOUT
          ? "Location timed out."
          : "Location is unavailable.";
      enableManualLocation(`${reason} Drag the pin to set the location manually.`);
    },
    { enableHighAccuracy: true, timeout: 8000, maximumAge: 0 }
  );
}

$("btn-locate").addEventListener("click", locate);

$("btn-back-1").addEventListener("click", () => showStep(1));

$("btn-continue-2").addEventListener("click", () => {
  if (state.lat === null || state.lng === null) {
    $("error-2").textContent = "Set a location on the map before continuing.";
    return;
  }
  state.description = $("review-text").value.trim();
  if (!state.description) {
    $("error-2").textContent = "The report text cannot be empty.";
    return;
  }
  $("error-2").textContent = "";
  showStep(3);
});

/* ---------- step 3: confirm ---------- */

function renderConfirm() {
  $("confirm-text").textContent = state.description;
  $("confirm-category").textContent = categoryLabel(state.category || "other");
  const vehicles = checkedVehicles();
  $("confirm-vehicles").textContent = vehicles.length ? vehiclesLabel(vehicles) : "Vehicle unclear";
  $("confirm-location").textContent = `${state.lat.toFixed(5)}, ${state.lng.toFixed(5)} · ${
    state.source === "gps" ? "GPS" : "manual pin"
  }${state.locationLabel ? ` · ${state.locationLabel}` : ""}`;
  const confirmVector = $("confirm-vector");
  if (confirmVector) {
    if (state.bearing === null) {
      confirmVector.textContent = "Not provided";
    } else if (state.roadMatch && state.roadMatch.matched && state.roadMatch.vector && state.roadMatch.vector.opposing_oneway) {
      confirmVector.textContent = `${state.bearing}° (opposing ${state.roadMatch.legal_direction} · ${state.roadMatch.vector.heading_delta_deg}° delta)`;
    } else {
      confirmVector.textContent = `${state.bearing}°`;
    }
  }
  $("confirm-language").textContent = LANGUAGE_LABELS[state.lang] || state.lang;
  $("submit-error").textContent = "";
  $("btn-submit").disabled = false;
}

$("btn-back-2").addEventListener("click", () => showStep(2));

$("btn-submit").addEventListener("click", async () => {
  if (state.lat === null || state.lng === null) {
    $("submit-error").textContent = "A location is required.";
    return;
  }
  $("btn-submit").disabled = true;
  $("submit-error").textContent = "";
  const payload = {
    description: state.description,
    language: state.lang,
    category: state.category || null,
    vehicles: checkedVehicles(),
    lat: state.lat,
    lng: state.lng,
    accuracy_m: state.accuracy,
    location_source: state.source,
    input_channel: state.inputChannel || "typed",
  };
  if (state.locationLabel || state.locationTouched) {
    payload.location_label = state.locationLabel || null;
  }
  if (state.bearing !== null) {
    payload.observed_bearing_deg = state.bearing;
  }
  try {
    const report = await api("/api/reports", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    renderResult(report);
    showStep(4);
  } catch (error) {
    const offline = !navigator.onLine || /failed to fetch/i.test(error.message || "");
    if (offline) {
      await queueReport(payload);
      renderQueuedResult();
      showStep(4);
      return;
    }
    $("submit-error").textContent = `Could not save the report: ${error.message}`;
    $("btn-submit").disabled = false;
  }
});

function renderResult(report) {
  $("result-id").textContent = report.public_id;
  $("result-status").innerHTML = badge(report.status);
  $("result-time").textContent = formatTime(report.created_at);
  $("result-summary").textContent =
    `${categoryLabel(report.category)} · ${vehiclesLabel(report.vehicles)} · saved as ${
      report.location_source === "gps" ? "GPS" : "manual pin"
    }` +
    (report.road_match && report.road_match.matched
      ? ` · snapped to ${report.road_match.road_name} (${report.road_match.oneway ? `one-way ${report.road_match.legal_direction}` : "two-way"})`
      : "");

  const duplicateBox = $("result-duplicate");
  if (report.duplicate_detail) {
    duplicateBox.className = "callout warn";
    duplicateBox.innerHTML =
      `Possible duplicate of <strong class="mono">${escapeHtml(report.duplicate_detail.public_id)}</strong> ` +
      `(${report.duplicate_detail.distance_m} m away, ${Math.round(
        report.duplicate_detail.similarity * 100
      )}% similar text). The report was still saved for review.`;
  } else if (report.status === "corroborated") {
    duplicateBox.className = "callout ok";
    duplicateBox.textContent =
      "Another report already described this location within 150 m and 3 hours, so both are marked corroborated.";
  } else {
    duplicateBox.className = "callout";
    duplicateBox.textContent =
      "Saved as unverified. A single citizen report is never treated as a confirmed traffic problem.";
  }
}

$("btn-again").addEventListener("click", () => window.location.reload());

/* ---------- offline queue (IndexedDB) ---------- */

const QUEUE_DB = "wrongway-queue";
const QUEUE_STORE = "reports";

function openQueueDb() {
  return new Promise((resolve, reject) => {
    if (!window.indexedDB) {
      reject(new Error("IndexedDB unavailable"));
      return;
    }
    const request = indexedDB.open(QUEUE_DB, 1);
    request.onupgradeneeded = (event) => {
      const db = event.target.result;
      if (!db.objectStoreNames.contains(QUEUE_STORE)) {
        db.createObjectStore(QUEUE_STORE, { keyPath: "queued_at" });
      }
    };
    request.onsuccess = (event) => resolve(event.target.result);
    request.onerror = () => reject(request.error);
  });
}

async function queueReport(payload) {
  const db = await openQueueDb();
  const record = { queued_at: new Date().toISOString(), payload };
  return new Promise((resolve, reject) => {
    const tx = db.transaction(QUEUE_STORE, "readwrite");
    const store = tx.objectStore(QUEUE_STORE);
    const request = store.put(record);
    request.onsuccess = () => resolve(record);
    request.onerror = () => reject(request.error);
  });
}

function renderQueuedResult() {
  $("result-id").textContent = "QUEUED";
  $("result-status").innerHTML = '<span class="badge badge-unverified">Queued offline</span>';
  $("result-time").textContent = new Date().toLocaleString("en-IN", {
    day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: true,
  });
  $("result-summary").textContent =
    "Saved on this device. It will be sent to WRONGWAY when the connection returns. Do not close this tab until it syncs.";
  const duplicateBox = $("result-duplicate");
  duplicateBox.className = "callout warn";
  duplicateBox.textContent =
    "Offline: the report is stored locally and will be uploaded automatically when online.";
}

async function replayQueue() {
  if (!navigator.onLine) return;
  let db;
  try {
    db = await openQueueDb();
  } catch (_) {
    return;
  }
  const records = await new Promise((resolve, reject) => {
    const tx = db.transaction(QUEUE_STORE, "readonly");
    const store = tx.objectStore(QUEUE_STORE);
    const request = store.getAll();
    request.onsuccess = () => resolve(request.result || []);
    request.onerror = () => reject(request.error);
  });
  for (const record of records) {
    try {
      await api("/api/reports", { method: "POST", body: JSON.stringify(record.payload) });
      await new Promise((resolve, reject) => {
        const tx = db.transaction(QUEUE_STORE, "readwrite");
        const store = tx.objectStore(QUEUE_STORE);
        const request = store.delete(record.queued_at);
        request.onsuccess = () => resolve();
        request.onerror = () => reject(request.error);
      });
    } catch (_) {
      /* leave it queued; try again next time */
    }
  }
}

window.addEventListener("online", replayQueue);
setInterval(replayQueue, 30000);
replayQueue();
