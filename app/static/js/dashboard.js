/* Traffic intelligence dashboard, driven entirely by saved reports. */

const map = L.map("map").setView([12.9716, 77.5946], 11);
L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
}).addTo(map);

const reportLayer = L.layerGroup().addTo(map);
const hotspotLayer = L.layerGroup().addTo(map);

const STATUS_COLOURS = {
  unverified: "#93a3c0",
  corroborated: "#35d0a5",
  possible_duplicate: "#f5c062",
};

let firstFit = true;

function renderStats(summary) {
  document.getElementById("stat-total").textContent = summary.total;
  document.getElementById("stat-hotspots").textContent = summary.hotspot_count;
  document.getElementById("stat-corroborated").textContent = summary.corroborated;
  document.getElementById("stat-unverified").textContent = summary.unverified;
  document.getElementById("stat-duplicates").textContent = summary.possible_duplicates;
  document.getElementById("sample-note").textContent = summary.sample_total
    ? `${summary.sample_total} of these reports are labelled sample data; ${summary.citizen_total} submitted through the app.`
    : "No sample data in this database — every report was submitted through the app.";
}

function renderHotspots(payload) {
  hotspotLayer.clearLayers();
  const list = document.getElementById("hotspot-list");
  if (!payload.hotspots.length) {
    list.innerHTML =
      '<li class="list-item"><span>No hotspots yet. Two reports within 150 m start one.</span></li>';
    return;
  }
  list.innerHTML = "";
  payload.hotspots.forEach((spot) => {
    // True geographic radius (150 m clusters are a few pixels at city zoom),
    // plus an amber centroid node so the hotspot is still findable.
    L.circle([spot.lat, spot.lng], {
      radius: Math.max(spot.radius_m, 85),
      color: "#ffb224",
      weight: 2,
      opacity: 0.95,
      dashArray: "6 6",
      fillColor: "#ffb224",
      fillOpacity: 0.2,
    }).addTo(hotspotLayer);

    L.circleMarker([spot.lat, spot.lng], {
      radius: 5,
      color: "#05070b",
      weight: 2,
      fillColor: "#ffb224",
      fillOpacity: 1,
    })
      .addTo(hotspotLayer)
      .bindPopup(
        `<strong>${spot.count} reports</strong><br>within ${spot.radius_m} m<br>` +
          `Peak: ${escapeHtml(BAND_LABELS[spot.peak_band] || spot.peak_band)}<br>` +
          `${escapeHtml(timeAgo(spot.last_seen))}`
      );

    const top = Object.entries(spot.categories).sort((a, b) => b[1] - a[1])[0];
    const item = document.createElement("li");
    item.className = "list-item hotspot-item";
    item.innerHTML = `
      <span>
        <span class="dot dot-${escapeHtml(top[0])}"></span>
        <strong>${spot.count} reports</strong> · ${escapeHtml(categoryLabel(top[0]))}
        <small>${escapeHtml(BAND_LABELS[spot.peak_band] || spot.peak_band)} · last ${escapeHtml(timeAgo(spot.last_seen))}</small>
        <button class="witness-btn" type="button" data-witness="${escapeHtml(spot.latest_report_id)}">
          👁 I saw this too${spot.witnesses ? ` · ${spot.witnesses}` : ""}
        </button>
      </span>
      <span class="mono">${spot.lat.toFixed(4)}, ${spot.lng.toFixed(4)}</span>`;
    item.addEventListener("click", (event) => {
      if (event.target.closest(".witness-btn")) return;
      map.setView([spot.lat, spot.lng], 16);
    });
    item.style.cursor = "pointer";
    list.appendChild(item);
  });
}

function renderReports(payload) {
  reportLayer.clearLayers();
  if (!payload.reports.length) return;
  const bounds = [];
  payload.reports.forEach((report) => {
    bounds.push([report.lat, report.lng]);
    const colour = STATUS_COLOURS[report.status] || "#93a3c0";
    L.circleMarker([report.lat, report.lng], {
      radius: 8,
      color: "#05070b",
      weight: 2,
      fillColor: colour,
      fillOpacity: 0.9,
    })
      .addTo(reportLayer)
      .bindPopup(
        `<strong>${escapeHtml(categoryLabel(report.category))}</strong><br>` +
          `${escapeHtml(report.description.slice(0, 110))}${report.description.length > 110 ? "…" : ""}<br>` +
          `<span class="mono">${escapeHtml(report.public_id)}</span><br>` +
          `${escapeHtml(timeAgo(report.created_at))} · ${escapeHtml(STATUS_LABELS[report.status])}` +
          (report.is_sample ? "<br><em>sample data</em>" : "")
      );
  });
  if (firstFit && bounds.length) {
    map.fitBounds(bounds, { padding: [30, 30], maxZoom: 14 });
    firstFit = false;
  }
}

function renderChart(payload) {
  const svg = document.getElementById("chart");
  const width = 520;
  const height = 200;
  const padLeft = 6;
  const padBottom = 22;
  const max = Math.max(1, ...payload.hours.map((h) => h.count));
  const barWidth = (width - padLeft * 2) / 24 - 4;

  let bars = "";
  payload.hours.forEach((entry, index) => {
    const barHeight = ((height - padBottom - 8) * entry.count) / max;
    const x = padLeft + index * ((width - padLeft * 2) / 24) + 2;
    const y = height - padBottom - barHeight;
    bars += `<rect class="bar" x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${barWidth.toFixed(1)}" height="${Math.max(
      barHeight,
      entry.count ? 2 : 0
    ).toFixed(1)}" rx="2"><title>${entry.hour}:00 · ${entry.count} reports</title></rect>`;
    if (index % 3 === 0) {
      bars += `<text class="axis" x="${(x + barWidth / 2).toFixed(1)}" y="${height - 6}" text-anchor="middle">${entry.hour}</text>`;
    }
  });

  svg.innerHTML =
    bars +
    `<line class="baseline" x1="${padLeft}" y1="${height - padBottom}" x2="${width - padLeft}" y2="${height - padBottom}"></line>`;

  const bands = document.getElementById("band-list");
  bands.innerHTML = payload.bands
    .map(
      (band) =>
        `<span class="badge badge-unverified">${escapeHtml(BAND_LABELS[band.band] || band.band)}: ${band.count}</span>`
    )
    .join(" ");
}

function renderCategories(summary) {
  const node = document.getElementById("category-list");
  const entries = Object.entries(summary.categories);
  if (!entries.length) {
    node.innerHTML = '<li class="list-item"><span>No reports yet.</span></li>';
    return;
  }
  const total = entries.reduce((sum, [, count]) => sum + count, 0);
  node.innerHTML = entries
    .sort((a, b) => b[1] - a[1])
    .map(
      ([category, count]) => `
      <li class="list-item">
        <span><span class="dot dot-${escapeHtml(category)}"></span> ${escapeHtml(categoryLabel(category))}</span>
        <span class="mono">${count} · ${Math.round((count / total) * 100)}%</span>
      </li>`
    )
    .join("");
}

// 24 scaled hourly risk values as a tiny inline profile, so a corridor shows
// *when* it is dangerous, not only how much.
function sparkline(hourly) {
  if (!hourly || !hourly.length) return "";
  const max = Math.max(...hourly, 0.001);
  const points = hourly
    .map((value, hour) => {
      const x = (hour / 23) * 100;
      const y = 20 - (value / max) * 16;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  return `<svg class="spark" viewBox="0 0 100 22" preserveAspectRatio="none" aria-hidden="true">
    <polyline points="${points}"></polyline></svg>`;
}

let forecastByKey = new Map();

function renderForecast(payload) {
  const list = document.getElementById("forecast-list");
  const windowLabel = document.getElementById("forecast-window");
  forecastByKey = new Map(payload.corridors.map((corridor) => [corridor.key, corridor]));

  const first = payload.corridors[0];
  if (!first) {
    windowLabel.textContent = "—";
    list.innerHTML = '<p class="hint">No named corridors yet.</p>';
    document.getElementById("now-text").textContent =
      "No named stretch has reports yet — the first named report starts the record.";
    return;
  }
  windowLabel.textContent = `now ${String(payload.now_hour).padStart(2, "0")}:00 → ` +
    `${String(first.window_from).padStart(2, "0")}:00–${String(first.window_to).padStart(2, "0")}:00`;

  const pad = (hour) => String(hour).padStart(2, "0");
  document.getElementById("now-text").innerHTML =
    `<strong>${escapeHtml(first.label)}</strong> carries the most expected risk · ` +
    `index <span class="mono">${first.index}</span> · ` +
    `window <span class="mono">${pad(first.window_from)}:00–${pad(first.window_to)}:00</span> · ` +
    `${first.count} report${first.count === 1 ? "" : "s"} · ` +
    `confidence ${Math.round(first.confidence * 100)}%`;

  list.innerHTML = payload.corridors
    .slice(0, 3)
    .map((corridor) => {
      const delta = corridor.index - corridor.now_index;
      const trend = delta > 0.05 ? "up" : delta < -0.05 ? "down" : "flat";
      const arrow = trend === "up" ? "▲" : trend === "down" ? "▼" : "•";
      return `
      <div class="forecast-item is-${trend}">
        <div class="forecast-head">
          <span class="forecast-name">${escapeHtml(corridor.label)}</span>
          <span class="forecast-score">${corridor.index}</span>
        </div>
        <div class="forecast-trend">
          <span class="trend trend-${trend}">${arrow} ${trend === "flat" ? "steady" : `${Math.abs(delta).toFixed(1)} ${trend === "up" ? "worse" : "better"}`}</span>
          <span class="mono">${corridor.share_of_risk}% of expected risk</span>
        </div>
        <div class="conf" title="confidence from report count and how peaked the pattern is">
          <span style="--w:${Math.round(corridor.confidence * 100)}%"></span>
        </div>
        <div class="forecast-foot mono">
          confidence ${Math.round(corridor.confidence * 100)}% · ${corridor.count} report${corridor.count === 1 ? "" : "s"}
        </div>
      </div>`;
    })
    .join("");
}

function renderCorridors(payload) {
  const list = document.getElementById("corridor-list");
  if (!payload.corridors.length) {
    list.innerHTML =
      '<li class="list-item"><span>No named corridors yet — mention a landmark when you report and it ranks here.</span></li>';
    return;
  }
  const max = Math.max(...payload.corridors.map((corridor) => corridor.risk_score), 1);
  list.innerHTML = payload.corridors
    .map((corridor) => {
      const forecast = forecastByKey.get(corridor.key);
      return `
      <li class="corridor">
        <span class="corridor-rank">${corridor.rank}</span>
        <div class="corridor-body">
          <div class="corridor-name">${escapeHtml(corridor.label)}</div>
          <div class="corridor-meta">
            ${corridor.count} report${corridor.count === 1 ? "" : "s"}
            · ${corridor.witnesses} witness${corridor.witnesses === 1 ? "" : "es"}
            · ${Math.round(corridor.night_share * 100)}% at night
            · ${escapeHtml(categoryLabel(corridor.top_category))}
          </div>
          ${forecast ? sparkline(forecast.hourly) : ""}
          <div class="corridor-bar"><span style="--w:${Math.round((corridor.risk_score / max) * 100)}%"></span></div>
        </div>
        <div class="corridor-side">
          <span class="corridor-score">${corridor.risk_score}</span>
          <div class="corridor-actions">
            <button class="mini-btn corridor-share" type="button"
              data-label="${escapeHtml(corridor.label)}"
              data-count="${corridor.count}"
              data-night="${Math.round(corridor.night_share * 100)}"
              data-category="${escapeHtml(categoryLabel(corridor.top_category))}">Alert</button>
            <button class="mini-btn corridor-brief" type="button"
              data-label="${escapeHtml(corridor.label)}">Brief</button>
          </div>
        </div>
      </li>`;
    })
    .join("");
}

function renderClock(payload) {
  const svg = document.getElementById("clock");
  const note = document.getElementById("clock-note");
  const max = Math.max(1, ...payload.hours.map((entry) => entry.count));
  const peakHours = new Set([
    payload.peak.from,
    (payload.peak.from + 1) % 24,
    (payload.peak.from + 2) % 24,
  ]);
  const cx = 130;
  const cy = 130;
  const inner = 44;
  const outer = 100;

  let spokes = "";
  payload.hours.forEach((entry) => {
    const angle = ((entry.hour * 15 - 90) * Math.PI) / 180;
    const length = inner + (entry.count / max) * (outer - inner);
    const x1 = cx + Math.cos(angle) * inner;
    const y1 = cy + Math.sin(angle) * inner;
    const x2 = cx + Math.cos(angle) * length;
    const y2 = cy + Math.sin(angle) * length;
    const peak = peakHours.has(entry.hour);
    spokes += `<line class="clock-spoke${peak ? " is-peak" : ""}" x1="${x1.toFixed(1)}" y1="${y1.toFixed(
      1
    )}" x2="${x2.toFixed(1)}" y2="${y2.toFixed(1)}"><title>${entry.hour}:00 · ${entry.count} reports</title></line>`;
  });

  let labels = "";
  [0, 6, 12, 18].forEach((hour) => {
    const angle = ((hour * 15 - 90) * Math.PI) / 180;
    const x = cx + Math.cos(angle) * (outer + 16);
    const y = cy + Math.sin(angle) * (outer + 16) + 3.5;
    labels += `<text class="clock-label" x="${x.toFixed(1)}" y="${y.toFixed(1)}" text-anchor="middle">${String(
      hour
    ).padStart(2, "0")}</text>`;
  });

  svg.innerHTML =
    `<circle class="clock-ring" cx="${cx}" cy="${cy}" r="${outer + 8}"></circle>` +
    spokes +
    labels +
    `<text class="clock-total" x="${cx}" y="${cy - 2}" text-anchor="middle">${payload.total}</text>` +
    `<text class="clock-caption" x="${cx}" y="${cy + 16}" text-anchor="middle">reports</text>`;

  note.textContent = payload.total
    ? `Busiest window ${String(payload.peak.from).padStart(2, "0")}:00–${String(payload.peak.to).padStart(
        2,
        "0"
      )}:59 holds ${payload.peak.count} reports (${Math.round(payload.peak.share * 100)}%). ${Math.round(
        payload.night_share * 100
      )}% of everything happened at night.`
    : "No reports yet — the clock fills as citizens report.";
}

async function confirmWitness(publicId, button) {
  button.disabled = true;
  try {
    const record = await api(`/api/reports/${publicId}/witness`, {
      method: "POST",
      body: JSON.stringify({ voter: voterToken() }),
    });
    button.classList.add("is-confirmed");
    button.textContent = record.already_confirmed
      ? `\u2713 already confirmed \u00b7 ${record.witnesses}`
      : `\u2713 confirmed \u00b7 ${record.witnesses}`;
    await load();
  } catch (error) {
    button.disabled = false;
    button.textContent = "Retry confirmation";
    document.getElementById("load-note").textContent = `Witness failed: ${error.message}`;
  }
}

document.addEventListener("click", async (event) => {
  const witnessButton = event.target.closest("[data-witness]");
  if (witnessButton) {
    event.stopPropagation();
    confirmWitness(witnessButton.getAttribute("data-witness"), witnessButton);
    return;
  }

  const briefButton = event.target.closest(".corridor-brief");
  if (briefButton) {
    // Opens the printable one-corridor document rather than dumping text.
    const target = `/brief?label=${encodeURIComponent(briefButton.getAttribute("data-label"))}`;
    window.open(target, "_blank", "noopener");
    return;
  }

  const shareButton = event.target.closest(".corridor-share");
  if (shareButton) {
    const label = shareButton.getAttribute("data-label");
    const count = shareButton.getAttribute("data-count");
    const night = shareButton.getAttribute("data-night");
    const category = shareButton.getAttribute("data-category");
    const text =
      `\u26a0\ufe0f WRONGWAY alert \u2014 ${label}: ${count} citizen report${count === "1" ? "" : "s"} ` +
      `of ${category.toLowerCase()}, ${night}% of them at night. ` +
      `Crowd-reported, not officially verified. Drive carefully.`;
    const copied = await copyText(text);
    const original = shareButton.textContent;
    shareButton.textContent = copied ? "Copied for WhatsApp" : "Copy failed";
    setTimeout(() => {
      shareButton.textContent = original;
    }, 1800);
    return;
  }
});

async function load() {
  const status = document.getElementById("filter-status").value;
  const category = document.getElementById("filter-category").value;
  const note = document.getElementById("load-note");
  try {
    const query = new URLSearchParams({ limit: "300" });
    if (status !== "all") query.set("status", status);
    if (category !== "all") query.set("category", category);

    const [summary, hotspots, byHour, reports, corridors, clock, forecast] = await Promise.all([
      api("/api/analytics/summary"),
      api("/api/analytics/hotspots"),
      api("/api/analytics/by-hour"),
      api(`/api/reports?${query.toString()}`),
      api("/api/analytics/corridors"),
      api("/api/analytics/clock"),
      api("/api/analytics/forecast"),
    ]);

    renderStats(summary);
    renderHotspots(hotspots);
    renderChart(byHour);
    renderCategories(summary);
    renderForecast(forecast);
    renderCorridors(corridors);
    renderClock(clock);
    renderReports(reports);
    note.textContent = `Updated ${new Date().toLocaleTimeString("en-IN", {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    })}`;
    note.className = "hint";
  } catch (error) {
    note.textContent = `Could not load analytics: ${error.message}`;
    note.className = "error";
  }
}

document.getElementById("filter-status").addEventListener("change", load);
document.getElementById("filter-category").addEventListener("change", load);
document.getElementById("btn-refresh").addEventListener("click", load);

load();
setInterval(() => {
  if (!document.hidden) load();
}, 10000);
