/* Shared helpers: API access, labels, formatting, small UI utilities. */

const CATEGORY_LABELS = {
  wrong_way: "Wrong-way driving",
  wrong_side_parking: "Wrong-side parking",
  signal_violation: "Signal violation",
  dangerous_driving: "Dangerous driving",
  other: "Other",
};

const STATUS_LABELS = {
  unverified: "Unverified",
  possible_duplicate: "Possible duplicate",
  corroborated: "Corroborated",
};

const VEHICLE_LABELS = {
  two_wheeler: "Two-wheeler",
  car: "Car",
  auto: "Auto",
  bus: "Bus",
  truck: "Truck",
  unknown: "Unclear",
};

const LANGUAGE_LABELS = {
  "en-IN": "English",
  "kn-IN": "Kannada",
  "hi-IN": "Hindi",
  "ta-IN": "Tamil",
  "te-IN": "Telugu",
  "mr-IN": "Marathi",
};

const BAND_LABELS = {
  morning: "Morning (06–10)",
  afternoon: "Afternoon (10–16)",
  evening: "Evening (16–20)",
  night: "Night (20–06)",
};

const INPUT_CHANNEL_LABELS = {
  web_speech: "Web Speech",
  server_asr: "Server ASR",
  preset: "Preset",
  edge_sensor: "Edge Sensor",
  typed: "Typed",
};

function inputChannelLabel(channel) {
  return INPUT_CHANNEL_LABELS[channel] || "Typed";
}

const LANG_STORAGE_KEY = "wrongway.lang";

async function api(path, options = {}, _retried = false) {
  // Every request carries the signed device identity once it exists, so the
  // server never has to trust a token this browser made up by itself.
  const device = await deviceToken();
  const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
  if (device) headers["X-Wrongway-Device"] = device;
  const res = await fetch(path, { ...options, headers });
  if (res.status === 401 && device && !_retried) {
    // Handle rotated server keys or serverless cold-start ephemeral keys seamlessly.
    try {
      localStorage.removeItem(DEVICE_KEY);
    } catch (_) {
      /* ignore storage blocks */
    }
    devicePromise = null;
    return api(path, options, true);
  }
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") {
        message = body.detail;
      } else if (Array.isArray(body.detail) && body.detail.length) {
        message = body.detail.map((d) => d.msg || "invalid value").join("; ");
      }
    } catch (_) {
      /* keep the status message */
    }
    throw new Error(message);
  }
  return res.json();
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[ch]));
}

function badge(status) {
  return `<span class="badge badge-${status}">${escapeHtml(STATUS_LABELS[status] || status)}</span>`;
}

function sampleBadge(isSample) {
  return isSample ? ' <span class="badge badge-sample">sample</span>' : "";
}

function timeAgo(iso) {
  const then = new Date(iso).getTime();
  const minutes = Math.round((Date.now() - then) / 60000);
  if (Number.isNaN(minutes)) return "unknown";
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  return days === 1 ? "yesterday" : `${days} days ago`;
}

function formatTime(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString("en-IN", {
    day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", hour12: true,
  });
}

function categoryLabel(category) {
  return CATEGORY_LABELS[category] || category;
}

function vehiclesLabel(vehicles) {
  if (!vehicles || !vehicles.length) return "Vehicle unclear";
  return vehicles.map((v) => VEHICLE_LABELS[v] || v).join(", ");
}

function savedLanguage() {
  try {
    return localStorage.getItem(LANG_STORAGE_KEY) || "en-IN";
  } catch (_) {
    return "en-IN";
  }
}

function rememberLanguage(lang) {
  try {
    localStorage.setItem(LANG_STORAGE_KEY, lang);
  } catch (_) {
    /* storage may be blocked; the choice still applies this session */
  }
}

const VOTER_KEY = "wrongway.voter";
const DEVICE_KEY = "wrongway.device";
let devicePromise = null;

/* A token the server issued and signed. Clearing storage still loses it, but a
   client cannot mint one: every confirmation is attributable to a device the
   server has seen. Issued once per browser and cached. */
async function deviceToken() {
  try {
    const cached = localStorage.getItem(DEVICE_KEY);
    if (cached) return cached;
  } catch (_) {
    return "";
  }
  if (!devicePromise) {
    devicePromise = fetch("/api/devices", { method: "POST" })
      .then((res) => (res.ok ? res.json() : null))
      .then((body) => {
        if (!body || !body.token) return "";
        try {
          localStorage.setItem(DEVICE_KEY, body.token);
        } catch (_) {
          /* storage blocked: the session still works, unsigned */
        }
        return body.token;
      })
      .catch(() => "");
  }
  return devicePromise;
}

/* A random per-browser token so one device cannot inflate witness counts. */
function voterToken() {
  try {
    let token = localStorage.getItem(VOTER_KEY);
    if (!token) {
      token = Array.from(crypto.getRandomValues(new Uint8Array(12)))
        .map((byte) => byte.toString(16).padStart(2, "0"))
        .join("");
      localStorage.setItem(VOTER_KEY, token);
    }
    return token;
  } catch (_) {
    return `device${Math.random().toString(36).slice(2, 12)}`;
  }
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch (_) {
    const area = document.createElement("textarea");
    area.value = text;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    try {
      return document.execCommand("copy");
    } catch (error) {
      return false;
    } finally {
      area.remove();
    }
  }
}

function markActiveNav() {
  const path = window.location.pathname.replace(/\/$/, "") || "/";
  document.querySelectorAll("[data-nav]").forEach((link) => {
    const target = link.getAttribute("href").replace(/\/$/, "") || "/";
    if (target === path) link.classList.add("active");
  });
}

document.addEventListener("DOMContentLoaded", markActiveNav);

/* Offline shell: lets a citizen open the app on a dead stretch of road. */
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {
      /* service workers are a progressive enhancement */
    });
  });
}

let deferredInstallPrompt = null;
window.addEventListener("beforeinstallprompt", (event) => {
  event.preventDefault();
  deferredInstallPrompt = event;
  const nav = document.querySelector(".nav-links");
  if (!nav || nav.querySelector("[data-install-app]")) return;
  const btn = document.createElement("button");
  btn.setAttribute("data-install-app", "1");
  btn.type = "button";
  btn.className = "mini-btn";
  btn.textContent = "Install app";
  btn.addEventListener("click", async () => {
    if (!deferredInstallPrompt) return;
    deferredInstallPrompt.prompt();
    try {
      await deferredInstallPrompt.userChoice;
    } catch (_) {
      /* ignore cancelled prompt */
    }
    deferredInstallPrompt = null;
    btn.remove();
  });
  nav.appendChild(btn);
});
