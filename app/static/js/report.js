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
  recording: false,
  map: null,
  marker: null,
};

let recorder = null;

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
    "This browser has no speech-to-text (Web Speech API). The microphone meter still proves your mic " +
    "is live; for voice transcripts use Chrome or Edge, or type the report below.";
  $("browser-note").className = "callout warn";
  $("browser-note").hidden = false;
}

recorder = new VoiceRecorder({
  lang: state.lang,
  onLevel: (level) => {
    if (waveEl) waveEl.style.setProperty("--level", level.toFixed(3));
  },
  onTranscript: (text) => {
    syncTranscript(text);
    if (text.trim()) setMicStatus("Transcribing — speak naturally, then press stop.", true);
  },
  onState: (status) => {
    const engaged = status === "starting" || status === "listening";
    state.recording = status === "listening";
    $("mic-btn").classList.toggle("recording", engaged);
    $("mic-icon").textContent = engaged ? "■" : "🎙";
    document.body.classList.toggle("recording", engaged);
    if (status === "starting") setMicStatus("Opening the microphone… allow the permission prompt.", true);
    if (status === "listening") setMicStatus("Listening — speak, then press stop.", true);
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
    $("mic-icon").textContent = "🎙";
    document.body.classList.remove("recording");
    setMicStatus(message, false);
  },
});

$("mic-btn").addEventListener("click", () => {
  if (recorder.active || recorder.starting) {
    recorder.stop();
    return;
  }
  if (state.description.trim()) syncTranscript("");
  $("error-1").textContent = "";
  recorder.start();
});

$("btn-type-instead").addEventListener("click", () => {
  if (recorder.active || recorder.starting) recorder.stop();
  $("transcript").focus();
  $("transcript").scrollIntoView({ block: "center", behavior: "smooth" });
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
    if (reading.location_label && (!state.locationLabel || force)) {
      state.locationLabel = reading.location_label;
      $("location-label").value = reading.location_label;
    }
    $("read-note").textContent =
      `Rule-based reading (not AI inference): ${reading.category_label}, ` +
      `${vehiclesLabel(reading.vehicles)}. Edit anything that is wrong.`;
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
}

function ensureMap() {
  if (state.map) {
    setTimeout(() => state.map.invalidateSize(), 80);
    return;
  }
  const start = [12.9716, 77.5946]; // Bengaluru, used only before GPS answers
  state.map = L.map("map", { zoomControl: true }).setView(start, 13);
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  }).addTo(state.map);
  state.marker = L.marker(start, { draggable: true }).addTo(state.map);
  state.marker.on("dragend", () => {
    const point = state.marker.getLatLng();
    setCoords(point.lat, point.lng, "manual_pin", null);
  });
  state.map.on("click", (event) => {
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
    const center = state.map.getCenter();
    setCoords(center.lat, center.lng, "manual_pin", null);
  }
}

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
      const { latitude, longitude, accuracy } = position.coords;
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
  try {
    const report = await api("/api/reports", {
      method: "POST",
      body: JSON.stringify({
        description: state.description,
        language: state.lang,
        category: state.category || null,
        vehicles: checkedVehicles(),
        lat: state.lat,
        lng: state.lng,
        accuracy_m: state.accuracy,
        location_source: state.source,
        location_label: state.locationLabel || null,
      }),
    });
    renderResult(report);
    showStep(4);
  } catch (error) {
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
    }`;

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
