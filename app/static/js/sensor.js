/* Autonomous edge-sensor fusion client.
 *
 * Streams live GPS (watchPosition) + compass orientation + optional offscreen
 * camera optical-flow motion check, or replays labelled indoor test traces.
 * Raw video frames never leave the browser; only kinematic metadata is sent.
 */

const sensorMap = L.map("sensor-map", { zoomControl: true }).setView([12.9173, 77.6230], 15);
OrbitsBasemap.install(sensorMap, { compact: true });
const traceLayer = L.layerGroup().addTo(sensorMap);

const BUNDLE_DB = "wrongway-sensor-bundle";
const BUNDLE_STORE = "events";

const state = {
  liveActive: false,
  watchId: null,
  compassDeg: null,
  cameraActive: false,
  cameraStream: null,
  cameraTimer: null,
  prevFrame: null,
  opticalOpposing: false,
  window: [],
  simTimer: null,
  lastLiveSubmitAt: 0,
  liveSubmitBusy: false,
};

function setText(id, text) {
  const el = document.getElementById(id);
  if (el) el.textContent = text;
}

function setVerdict(text, tone = "") {
  const el = document.getElementById("sensor-verdict");
  if (!el) return;
  el.className = tone ? `callout ${tone}` : "callout";
  el.textContent = text;
}

function drawTrace(samples, evaluation) {
  traceLayer.clearLayers();
  if (!samples.length) return;
  const coords = samples.map((s) => [s.lat, s.lng]);
  const color = evaluation && evaluation.triggered ? "#df5a1f" : "#0b7285";
  L.polyline(coords, { color, weight: 4, opacity: 0.9 }).addTo(traceLayer);
  const last = samples[samples.length - 1];
  L.circleMarker([last.lat, last.lng], {
    radius: 7,
    color: "#14171a",
    weight: 2,
    fillColor: color,
    fillOpacity: 0.95,
  }).addTo(traceLayer);
  sensorMap.setView([last.lat, last.lng], 16);
}

function updateGateHud(lastSample, evaluation) {
  if (lastSample) {
    setText("gate-speed", `${lastSample.speed_mps.toFixed(1)} m/s`);
    setText("gate-acc", lastSample.accuracy_m != null ? `±${Math.round(lastSample.accuracy_m)} m` : "unknown");
  }
  if (!evaluation) return;
  if (evaluation.triggered) {
    setText("gate-topo", evaluation.road_match.segment_id);
    setText("gate-run", `${evaluation.opposing_run_samples} pts · ${evaluation.sustained_seconds}s`);
  } else {
    setText("gate-topo", evaluation.reason === "outside_oneway_topology" ? "no lock" : "checked");
    setText("gate-run", evaluation.reason);
  }
}

async function openBundleDb() {
  return new Promise((resolve, reject) => {
    if (!window.indexedDB) {
      reject(new Error("IndexedDB unavailable"));
      return;
    }
    const req = indexedDB.open(BUNDLE_DB, 1);
    req.onupgradeneeded = (e) => {
      const db = e.target.result;
      if (!db.objectStoreNames.contains(BUNDLE_STORE)) {
        db.createObjectStore(BUNDLE_STORE, { keyPath: "queued_at" });
      }
    };
    req.onsuccess = (e) => resolve(e.target.result);
    req.onerror = () => reject(req.error);
  });
}

async function queueBundleEvent(eventPayload) {
  const db = await openBundleDb();
  const record = { queued_at: new Date().toISOString(), event: eventPayload };
  await new Promise((resolve, reject) => {
    const tx = db.transaction(BUNDLE_STORE, "readwrite");
    const req = tx.objectStore(BUNDLE_STORE).put(record);
    req.onsuccess = () => resolve();
    req.onerror = () => reject(req.error);
  });
  await refreshBundleCount();
}

async function refreshBundleCount() {
  try {
    const db = await openBundleDb();
    const count = await new Promise((resolve) => {
      const tx = db.transaction(BUNDLE_STORE, "readonly");
      const req = tx.objectStore(BUNDLE_STORE).count();
      req.onsuccess = () => resolve(req.result || 0);
      req.onerror = () => resolve(0);
    });
    setText("bundle-count", String(count));
  } catch (_) {
    setText("bundle-count", "0");
  }
}

async function syncBundle() {
  let db;
  try {
    db = await openBundleDb();
  } catch (_) {
    return;
  }
  const records = await new Promise((resolve) => {
    const tx = db.transaction(BUNDLE_STORE, "readonly");
    const req = tx.objectStore(BUNDLE_STORE).getAll();
    req.onsuccess = () => resolve(req.result || []);
    req.onerror = () => resolve([]);
  });
  if (!records.length) {
    setVerdict("Dead-zone bundle queue is empty.");
    return;
  }
  const bundleId = `dz-${Date.now()}`;
  const res = await api("/api/telemetry/sync-bundle", {
    method: "POST",
    body: JSON.stringify({
      bundle_id: bundleId,
      events: records.map((r) => r.event),
    }),
  });
  await new Promise((resolve) => {
    const tx = db.transaction(BUNDLE_STORE, "readwrite");
    tx.objectStore(BUNDLE_STORE).clear().onsuccess = () => resolve();
  });
  await refreshBundleCount();
  setVerdict(`Synced bundle ${res.bundle_id}: ${res.reports_saved} alert(s) saved, ${res.suppressed} suppressed.`, "ok");
}

async function submitWindow(samples, isSimulated) {
  const payload = {
    samples,
    vehicle_hint: "two_wheeler",
    language: "en-IN",
    is_simulated: isSimulated,
    auto_submit: true,
  };
  try {
    const res = await api("/api/telemetry/ingest", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    const evalData = res.evaluation;
    updateGateHud(samples[samples.length - 1], evalData);
    drawTrace(samples, evalData);

    if (res.triggered && res.report) {
      setVerdict(
        `WRONG-WAY TRIGGERED (${res.report.public_id}): ${evalData.heading_delta_deg}° opposing ` +
          `${evalData.road_match.road_name} · anomaly ${evalData.anomaly_score} · chained #${res.report.evidence.seq}.`,
        "warn"
      );
      if (state.liveActive) stopLiveSensors();
    } else {
      setVerdict(`No alert emitted (${evalData.reason}). Gates protected against false positive.`);
    }
  } catch (error) {
    const offline = !navigator.onLine || /failed to fetch/i.test(error.message || "");
    if (offline) {
      await queueBundleEvent(payload);
      setVerdict("Offline dead-zone: telemetry buffered locally for bundle sync.", "warn");
    } else {
      setVerdict(`Telemetry error: ${error.message}`);
    }
  }
}

/* ---------- live sensors ---------- */

function onOrientation(event) {
  const heading = typeof event.webkitCompassHeading === "number"
    ? event.webkitCompassHeading
    : typeof event.alpha === "number"
    ? (360 - event.alpha) % 360
    : null;
  if (heading !== null && Number.isFinite(heading)) {
    state.compassDeg = Math.round(heading);
  }
}

function startLiveSensors() {
  if (!navigator.geolocation) {
    setVerdict("This browser does not expose geolocation. Use a trajectory replay below.", "warn");
    return;
  }
  stopReplay();
  state.liveActive = true;
  state.window = [];
  setText("sensor-mode", "LIVE DEVICE SENSORS");
  document.getElementById("btn-live-sensor").textContent = "Stop live sensors";
  window.addEventListener("deviceorientation", onOrientation, { passive: true });
  setVerdict("Listening to live GPS + compass stream…");

  state.watchId = navigator.geolocation.watchPosition(
    (pos) => {
      const { latitude, longitude, speed, heading, accuracy } = pos.coords;
      const sample = {
        lat: latitude,
        lng: longitude,
        speed_mps: Number.isFinite(speed) && speed !== null ? speed : 0.0,
        heading_deg: Number.isFinite(heading) && heading !== null
          ? heading
          : state.compassDeg !== null
          ? state.compassDeg
          : 0.0,
        accuracy_m: Number.isFinite(accuracy) ? accuracy : 20.0,
        timestamp_ms: Date.now(),
        optical_flow_opposing: state.opticalOpposing,
      };
      state.window.push(sample);
      if (state.window.length > 10) state.window.shift();
      drawTrace(state.window, null);
      updateGateHud(sample, null);
      const now = Date.now();
      if (state.window.length >= 3 && !state.liveSubmitBusy && now - state.lastLiveSubmitAt >= 3000) {
        state.lastLiveSubmitAt = now;
        state.liveSubmitBusy = true;
        submitWindow([...state.window], false).finally(() => {
          state.liveSubmitBusy = false;
        });
      }
    },
    (err) => {
      setVerdict(`Live sensor error: ${err.message}. Use trajectory replay for indoor demo.`, "warn");
      stopLiveSensors();
    },
    { enableHighAccuracy: true, maximumAge: 0, timeout: 10000 }
  );
}

function stopLiveSensors() {
  state.liveActive = false;
  if (state.watchId !== null && navigator.geolocation) {
    navigator.geolocation.clearWatch(state.watchId);
    state.watchId = null;
  }
  window.removeEventListener("deviceorientation", onOrientation);
  setText("sensor-mode", "Standby");
  document.getElementById("btn-live-sensor").textContent = "Start live device sensors";
}

/* ---------- edge camera optical-flow check (offscreen only) ---------- */

async function toggleEdgeCamera() {
  const btn = document.getElementById("btn-camera-flow");
  if (state.cameraActive) {
    clearInterval(state.cameraTimer);
    if (state.cameraStream) state.cameraStream.getTracks().forEach((t) => t.stop());
    state.cameraActive = false;
    state.opticalOpposing = false;
    btn.textContent = "Enable edge camera flow (no video saved)";
    return;
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ video: { width: 160, height: 120 }, audio: false });
    state.cameraStream = stream;
    state.cameraActive = true;
    const video = document.getElementById("edge-video");
    const canvas = document.getElementById("edge-canvas");
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    video.srcObject = stream;
    await video.play();
    btn.textContent = "Edge camera active (0 frames stored)";

    state.cameraTimer = setInterval(() => {
      ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
      const frame = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
      if (state.prevFrame) {
        let diffSum = 0;
        for (let i = 0; i < frame.length; i += 16) {
          diffSum += Math.abs(frame[i] - state.prevFrame[i]);
        }
        const avgDiff = diffSum / (frame.length / 16);
        state.opticalOpposing = avgDiff > 18;
      }
      state.prevFrame = new Uint8ClampedArray(frame);
    }, 350);
  } catch (error) {
    setVerdict(`Edge camera unavailable (${error.name || error.message}). Continuing with GPS/IMU only.`);
  }
}

/* ---------- indoor trajectory replays (labelled simulated) ---------- */

function stopReplay() {
  if (state.simTimer) {
    clearInterval(state.simTimer);
    state.simTimer = null;
  }
}

function runReplay(label, samples) {
  if (state.liveActive) stopLiveSensors();
  stopReplay();
  setText("sensor-mode", `SIMULATED REPLAY · ${label}`);
  setVerdict(`Streaming simulated trace: ${label}…`);

  let step = 1;
  state.simTimer = setInterval(async () => {
    const slice = samples.slice(0, step);
    drawTrace(slice, null);
    updateGateHud(slice[slice.length - 1], null);
    if (step >= samples.length) {
      stopReplay();
      await submitWindow(samples, true);
    }
    step += 1;
  }, 450);
}

function buildSilkBoardWrongWay() {
  const base = Date.now();
  return [
    { lat: 12.9171, lng: 77.6218, speed_mps: 6.4, heading_deg: 78, accuracy_m: 10, timestamp_ms: base, optical_flow_opposing: true },
    { lat: 12.9172, lng: 77.6224, speed_mps: 6.8, heading_deg: 79, accuracy_m: 11, timestamp_ms: base + 1000, optical_flow_opposing: true },
    { lat: 12.9173, lng: 77.6230, speed_mps: 7.1, heading_deg: 77, accuracy_m: 9, timestamp_ms: base + 2000, optical_flow_opposing: true },
    { lat: 12.9174, lng: 77.6236, speed_mps: 6.9, heading_deg: 78, accuracy_m: 10, timestamp_ms: base + 3000, optical_flow_opposing: true },
  ];
}

function buildMarathahalliLegal() {
  const base = Date.now();
  return [
    { lat: 12.9582, lng: 77.7009, speed_mps: 8.2, heading_deg: 170, accuracy_m: 12, timestamp_ms: base },
    { lat: 12.9574, lng: 77.7010, speed_mps: 8.5, heading_deg: 171, accuracy_m: 11, timestamp_ms: base + 1000 },
    { lat: 12.9566, lng: 77.7012, speed_mps: 8.4, heading_deg: 169, accuracy_m: 12, timestamp_ms: base + 2000 },
    { lat: 12.9558, lng: 77.7014, speed_mps: 8.1, heading_deg: 170, accuracy_m: 10, timestamp_ms: base + 3000 },
  ];
}

function buildHebbalNoisy() {
  const base = Date.now();
  return [
    { lat: 13.0368, lng: 77.5968, speed_mps: 5.5, heading_deg: 2, accuracy_m: 180, timestamp_ms: base },
    { lat: 13.0362, lng: 77.5970, speed_mps: 5.8, heading_deg: 4, accuracy_m: 175, timestamp_ms: base + 1000 },
    { lat: 13.0356, lng: 77.5971, speed_mps: 5.4, heading_deg: 1, accuracy_m: 190, timestamp_ms: base + 2000 },
    { lat: 13.0350, lng: 77.5972, speed_mps: 5.6, heading_deg: 3, accuracy_m: 165, timestamp_ms: base + 3000 },
  ];
}

function buildDelhiCpWrongWay() {
  const base = Date.now();
  return [
    { lat: 28.6342, lng: 77.2175, speed_mps: 6.2, heading_deg: 260, accuracy_m: 10, timestamp_ms: base, optical_flow_opposing: true },
    { lat: 28.6343, lng: 77.2184, speed_mps: 6.6, heading_deg: 261, accuracy_m: 11, timestamp_ms: base + 1000, optical_flow_opposing: true },
    { lat: 28.6345, lng: 77.2193, speed_mps: 6.9, heading_deg: 259, accuracy_m: 9, timestamp_ms: base + 2000, optical_flow_opposing: true },
    { lat: 28.6346, lng: 77.2202, speed_mps: 6.7, heading_deg: 260, accuracy_m: 10, timestamp_ms: base + 3000, optical_flow_opposing: true },
  ];
}

document.getElementById("btn-live-sensor").addEventListener("click", () => {
  if (state.liveActive) stopLiveSensors();
  else startLiveSensors();
});
document.getElementById("btn-camera-flow").addEventListener("click", toggleEdgeCamera);
document.getElementById("btn-sync-bundle").addEventListener("click", syncBundle);
document.getElementById("sim-silk-opposing").addEventListener("click", () => runReplay("Bengaluru Silk Board wrong-way", buildSilkBoardWrongWay()));
document.getElementById("sim-delhi-opposing")?.addEventListener("click", () => runReplay("Delhi Connaught Place wrong-way", buildDelhiCpWrongWay()));
document.getElementById("sim-marathahalli-legal").addEventListener("click", () => runReplay("Marathahalli legal", buildMarathahalliLegal()));
document.getElementById("sim-hebbal-noisy").addEventListener("click", () => runReplay("Hebbal noisy GPS", buildHebbalNoisy()));

window.addEventListener("online", syncBundle);
refreshBundleCount();
