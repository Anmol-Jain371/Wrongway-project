/* Traffic intelligence dashboard, driven entirely by saved reports. */

const map = L.map("map", { zoomControl: true, worldCopyJump: true }).setView(
  [12.9716, 77.5946],
  11
);

/* Satellite first: a commuter identifies a stretch faster from above than from
   a street map, and it is the view a patrol actually uses. The basemap module
   fails over between orbital providers by itself (see basemap.js). */
const basemap = OrbitsBasemap.install(map, {
  mount: document.getElementById("basemap-controls"),
  scale: true,
});

const reportLayer = L.layerGroup().addTo(map);
const hotspotLayer = L.layerGroup().addTo(map);
const patrolLayer = L.layerGroup();
const topologyLayer = L.layerGroup();

/* ------------------------------------------------------------------
   Risk bloom — a hand-rolled canvas density layer.

   No heatmap plugin: report coordinates are splatted as radial gradients
   inside a dedicated pane, above the imagery and below the markers. It is
   recomputed on every view change and can be narrowed by the hour lens.
   ------------------------------------------------------------------ */
const RiskBloomLayer = L.Layer.extend({
  initialize(points) {
    this._points = points || [];
  },

  onAdd(map) {
    this._map = map;
    if (!map.getPane("bloom")) {
      const pane = map.createPane("bloom");
      pane.style.zIndex = 350;
      pane.style.pointerEvents = "none";
    }
    this._canvas = L.DomUtil.create("canvas", "risk-bloom");
    this._canvas.style.position = "absolute";
    map.getPane("bloom").appendChild(this._canvas);
    map.on("moveend zoomend viewreset resize", this._redraw, this);
    this._redraw();
  },

  onRemove(map) {
    map.off("moveend zoomend viewreset resize", this._redraw, this);
    if (this._canvas) L.DomUtil.remove(this._canvas);
    this._canvas = null;
    this._map = null;
  },

  setPoints(points) {
    this._points = points || [];
    if (this._map) this._redraw();
  },

  _redraw() {
    const map = this._map;
    const canvas = this._canvas;
    if (!map || !canvas) return;

    const size = map.getSize();
    canvas.width = size.x;
    canvas.height = size.y;
    L.DomUtil.setPosition(canvas, map.containerPointToLayerPoint([0, 0]));

    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, size.x, size.y);
    if (!this._points.length) return;

    // The blob radius grows with zoom, so a single report reads as a smear
    // of a few blocks at street level and a dot at city level.
    const radius = Math.max(30, Math.min(180, 40 * Math.pow(1.5, map.getZoom() - 12)));
    ctx.globalCompositeOperation = "lighter";

    this._points.forEach((point) => {
      const p = map.latLngToContainerPoint([point.lat, point.lng]);
      const r = radius * Math.min(1.7, 0.65 + (point.weight || 1) * 0.15);
      if (p.x < -r || p.y < -r || p.x > size.x + r || p.y > size.y + r) return;

      const gradient = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, r);
      gradient.addColorStop(0, "rgba(236, 150, 40, 0.5)");
      gradient.addColorStop(0.4, "rgba(217, 72, 31, 0.24)");
      gradient.addColorStop(1, "rgba(217, 48, 31, 0)");
      ctx.fillStyle = gradient;
      ctx.beginPath();
      ctx.arc(p.x, p.y, r, 0, Math.PI * 2);
      ctx.fill();
    });

    ctx.globalCompositeOperation = "source-over";
  },
});

const bloomLayer = new RiskBloomLayer([]);

let reportMarkers = []; // { marker, hour }
let reportPoints = []; // { lat, lng, hour, weight }
let hourWindow = null; // start of a 3-hour window, or null for every hour
let patrolData = null;
let topologyData = null;

const padHour = (hour) => String(hour).padStart(2, "0");

/* The API already resolves each report's hour in the reporting zone. Using the
   browser's clock here would put the lens 5h30m out of step with the server's
   night bands, which was a real defect. */
function reportHour(report) {
  if (Number.isInteger(report.hour)) return report.hour;
  const date = new Date(report.created_at);
  return Number.isNaN(date.getTime()) ? null : date.getHours();
}

function inHourWindow(hour) {
  if (hourWindow === null || hour === null) return true;
  return (hour - hourWindow + 24) % 24 < 3;
}

function activePoints() {
  return reportPoints.filter((point) => inHourWindow(point.hour));
}

function applyHourLens() {
  reportMarkers.forEach(({ marker, hour }) => {
    const visible = inHourWindow(hour);
    marker.setStyle({
      opacity: visible ? 1 : 0.2,
      fillOpacity: visible ? 0.9 : 0.08,
    });
  });

  if (map.hasLayer(bloomLayer)) bloomLayer.setPoints(activePoints());

  const label = document.getElementById("hour-lens-label");
  const input = document.getElementById("hour-lens");
  if (!label || !input) return;

  if (hourWindow === null) {
    label.textContent = "all hours";
    label.classList.remove("is-active");
  } else {
    const shown = activePoints().length;
    label.textContent =
      `${padHour(hourWindow)}:00–${padHour((hourWindow + 2) % 24)}:59 · ` +
      `${shown} report${shown === 1 ? "" : "s"}`;
    label.classList.add("is-active");
  }
  input.style.setProperty("--at", `${(Number(input.value) / 24) * 100}%`);
}

const STATUS_COLOURS = {
  unverified: "#a8b0ba",
  corroborated: "#2f9e78",
  possible_duplicate: "#d99a2b",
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

/* Hotspot geometry is drawn twice: a fixed-size dashed ring at city zoom, where
   a true 150 m circle is smaller than a marker and vanishes under it, and the
   real geographic circle from zoom 15 where 150 m is legible. The ring is
   schematic; the popup always prints the true radius. */
let hotspotData = [];
let voiceSummary = null;
let voiceMapData = null;
let voiceCorridors = null;

function drawHotspotShapes() {
  hotspotLayer.clearLayers();
  const zoom = map.getZoom();

  hotspotData.forEach((spot) => {
    if (zoom >= 15) {
      L.circle([spot.lat, spot.lng], {
        radius: spot.radius_m,
        color: "#b06f00",
        weight: 2,
        opacity: 0.95,
        dashArray: "6 6",
        fillColor: "#d08700",
        fillOpacity: 0.12,
      }).addTo(hotspotLayer);
    } else {
      L.circleMarker([spot.lat, spot.lng], {
        radius: 17,
        color: "#b06f00",
        weight: 2,
        opacity: 0.95,
        dashArray: "5 5",
        fillColor: "#d08700",
        fillOpacity: 0.07,
      }).addTo(hotspotLayer);
    }

    L.circleMarker([spot.lat, spot.lng], {
      radius: 2.5,
      stroke: false,
      fillColor: "#b06f00",
      fillOpacity: 0.9,
    })
      .addTo(hotspotLayer)
      .bindPopup(
        `<strong>${spot.count} reports</strong><br>within ${spot.radius_m} m<br>` +
          `Peak: ${escapeHtml(BAND_LABELS[spot.peak_band] || spot.peak_band)}<br>` +
          `${escapeHtml(timeAgo(spot.last_seen))}`
      );
  });
}

map.on("zoomend", () => {
  if (hotspotData.length) drawHotspotShapes();
});

/* Does this cluster survive a change of radius and seed count? The server
   re-clusters it six ways; the row prints the answer rather than implying the
   default parameters are the truth. */
function stabilityFlag(spot) {
  const grade = spot.stability;
  if (!grade) return "";
  const tone =
    grade.verdict === "stable" ? "is-stable" : grade.verdict === "sensitive" ? "is-sensitive" : "";
  const support = grade.support ? ` · ${grade.support}` : "";
  return `<span class="spot-flag ${tone}" title="${escapeHtml(grade.note || "")}">${grade.kept}/${grade.configs} settings${support}</span>`;
}

function renderHotspots(payload) {
  hotspotData = payload.hotspots;
  drawHotspotShapes();
  const list = document.getElementById("hotspot-list");
  if (!payload.hotspots.length) {
    list.innerHTML =
      '<li class="list-item"><span>No hotspots yet. Two reports within 150 m start one.</span></li>';
    return;
  }
  list.innerHTML = "";
  payload.hotspots.forEach((spot) => {
    const top = Object.entries(spot.categories).sort((a, b) => b[1] - a[1])[0];
    const item = document.createElement("li");
    item.className = "list-item hotspot-item";
    item.innerHTML = `
      <span>
        <span class="dot dot-${escapeHtml(top[0])}"></span>
        <strong>${spot.location_label ? escapeHtml(spot.location_label) : `${spot.count} reports`}</strong>
        · ${spot.location_label ? `${spot.count} reports · ` : ""}${escapeHtml(categoryLabel(top[0]))}
        ${stabilityFlag(spot)}
        <small>${escapeHtml(BAND_LABELS[spot.peak_band] || spot.peak_band)} · last ${escapeHtml(timeAgo(spot.last_seen))}</small>
        <button class="witness-btn" type="button" data-witness="${escapeHtml(spot.latest_report_id)}">
          I saw this too${spot.witnesses ? ` · ${spot.witnesses}` : ""}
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

function vectorEndpoint(lat, lng, bearingDeg, metres) {
  const rad = (bearingDeg * Math.PI) / 180;
  const dLat = (metres * Math.cos(rad)) / 111320;
  const dLng = (metres * Math.sin(rad)) / (111320 * Math.max(0.01, Math.cos((lat * Math.PI) / 180)));
  return [lat + dLat, lng + dLng];
}

function renderReports(payload) {
  reportLayer.clearLayers();
  reportMarkers = [];
  reportPoints = [];

  payload.reports.forEach((report) => {
    const colour = STATUS_COLOURS[report.status] || "#a8b0ba";
    const hour = reportHour(report);
    const vectorNote =
      report.observed_bearing_deg !== null && report.observed_bearing_deg !== undefined
        ? `<br>vector ${Math.round(report.observed_bearing_deg)}°` +
          (report.vector_opposing
            ? ` · <strong style="color:#df5a1f;">opposing one-way (${report.heading_delta_deg}° delta)</strong>`
            : report.vector_status
            ? ` · ${escapeHtml(report.vector_status.replace(/_/g, " "))}`
            : "")
        : "";
    const marker = L.circleMarker([report.lat, report.lng], {
      radius: 8,
      color: report.vector_opposing ? "#df5a1f" : "#14171a",
      weight: report.vector_opposing ? 2.5 : 2,
      fillColor: colour,
      fillOpacity: 0.9,
    })
      .addTo(reportLayer)
      .bindPopup(
        `<strong>${escapeHtml(categoryLabel(report.category))}</strong><br>` +
          `${escapeHtml(report.description.slice(0, 110))}${report.description.length > 110 ? "…" : ""}<br>` +
          `<span class="mono">${escapeHtml(report.public_id)}</span><br>` +
          `${escapeHtml(timeAgo(report.created_at))} · ${escapeHtml(STATUS_LABELS[report.status])}` +
          (hour === null ? "" : `<br>reporting-zone hour ${padHour(hour)}:00`) +
          vectorNote +
          (report.is_sample ? "<br><em>sample data</em>" : "")
      );

    if (report.observed_bearing_deg !== null && report.observed_bearing_deg !== undefined) {
      const vecColor = report.vector_opposing ? "#df5a1f" : "#2f9e78";
      const end = vectorEndpoint(report.lat, report.lng, report.observed_bearing_deg, 65);
      L.polyline([[report.lat, report.lng], end], {
        color: vecColor,
        weight: 2.5,
        dashArray: report.vector_opposing ? "5 4" : null,
        opacity: 0.95,
      }).addTo(reportLayer);
      L.marker(end, {
        interactive: false,
        icon: L.divIcon({
          className: "topology-arrow",
          html: `<span style="display:inline-block;transform:rotate(${report.observed_bearing_deg}deg);color:${vecColor};font-size:13px;font-weight:700;text-shadow:0 0 2px #fff;">▲</span>`,
          iconSize: [14, 14],
          iconAnchor: [7, 7],
        }),
      }).addTo(reportLayer);
    }

    reportMarkers.push({ marker, hour });
    reportPoints.push({ lat: report.lat, lng: report.lng, hour, weight: 1 });
  });

  /* bounds fitting is handled in load() from the map API response */
  applyHourLens();
}

function renderPatrolOnMap(payload) {
  patrolLayer.clearLayers();
  if (!payload || !payload.stops || payload.stops.length < 2) return;

  L.polyline(
    payload.stops.map((stop) => [stop.lat, stop.lng]),
    { color: "#38b98d", weight: 2, opacity: 0.9, dashArray: "2 9", lineCap: "round" }
  ).addTo(patrolLayer);

  payload.stops.forEach((stop) => {
    L.marker([stop.lat, stop.lng], {
      keyboard: false,
      icon: L.divIcon({
        className: "patrol-pin",
        html: `<span>${stop.order}</span>`,
        iconSize: [24, 24],
        iconAnchor: [12, 12],
      }),
    })
      .addTo(patrolLayer)
      .bindPopup(
        `<strong>Stop ${stop.order} · ${escapeHtml(stop.label)}</strong><br>` +
          `${stop.count} report${stop.count === 1 ? "" : "s"} · risk ${stop.risk_score}`
      );
  });
}

function togglePatrol() {
  const button = document.getElementById("btn-patrol");
  const on = !map.hasLayer(patrolLayer);

  if (on) {
    renderPatrolOnMap(patrolData);
    if (!patrolData || !patrolData.stops || patrolData.stops.length < 2) {
      button.textContent = "Need 2 named roads";
      setTimeout(() => {
        button.textContent = "Patrol route";
      }, 1800);
      return;
    }
    map.addLayer(patrolLayer);
    map.fitBounds(L.latLngBounds(patrolData.stops.map((stop) => [stop.lat, stop.lng])), {
      padding: [40, 40],
      maxZoom: 14,
    });
  } else {
    map.removeLayer(patrolLayer);
  }

  button.setAttribute("aria-pressed", String(on));
  button.classList.toggle("is-active", on);
}

function renderTopologyOnMap(payload) {
  topologyLayer.clearLayers();
  if (!payload || !payload.segments) return;

  if (Array.isArray(payload.osm_ways)) {
    payload.osm_ways.forEach((way) => {
      if (!way.points || way.points.length < 2) return;
      L.polyline(way.points, {
        color: "#0b7285",
        weight: 2,
        opacity: 0.45,
      })
        .addTo(topologyLayer)
        .bindPopup(
          `<strong>${escapeHtml(way.name || "Mapped one-way")}</strong><br>` +
            `OSM oneway=yes · ${escapeHtml(way.highway || "road")}`
        );
    });
  }

  payload.segments.forEach((seg) => {
    const color = seg.oneway ? (seg.wrong_way_count > 0 ? "#df5a1f" : "#0b7285") : "#6d7378";
    const line = L.polyline([seg.start, seg.end], {
      color,
      weight: seg.oneway ? 4 : 2.5,
      opacity: 0.9,
      dashArray: seg.oneway ? null : "6 6",
    }).addTo(topologyLayer);

    const popup =
      `<strong>${escapeHtml(seg.road_name)}</strong><br>` +
      `${seg.oneway ? `One-way · ${escapeHtml(seg.legal_direction)} (${seg.legal_bearing_deg}°)` : "Divided two-way arterial"}<br>` +
      `${seg.report_count} report${seg.report_count === 1 ? "" : "s"} (${seg.wrong_way_count} wrong-way)`;
    line.bindPopup(popup);

    if (seg.oneway) {
      L.marker(seg.end, {
        keyboard: false,
        icon: L.divIcon({
          className: "topology-arrow",
          html: `<span style="display:inline-block;transform:rotate(${seg.legal_bearing_deg}deg);color:${color};font-size:14px;font-weight:700;line-height:1;text-shadow:0 0 3px #fff;">▲</span>`,
          iconSize: [16, 16],
          iconAnchor: [8, 8],
        }),
      })
        .addTo(topologyLayer)
        .bindPopup(popup);
    }
  });
}

async function toggleTopology() {
  const button = document.getElementById("btn-topology");
  const on = !map.hasLayer(topologyLayer);
  if (on) {
    const source = document.getElementById("filter-source")?.value || "all";
    const url = source !== "all" ? `/api/analytics/topology?source=${encodeURIComponent(source)}` : "/api/analytics/topology";
    topologyData = await api(url);
    renderTopologyOnMap(topologyData);
    map.addLayer(topologyLayer);
  } else {
    map.removeLayer(topologyLayer);
  }
  button.setAttribute("aria-pressed", String(on));
  button.classList.toggle("is-active", on);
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
            ${corridor.contested ? "· <em>contested</em>" : ""}
            ${corridor.cooling ? "· cooling" : ""}
            ${corridor.chronic ? "· chronic" : ""
          </div>
          ${forecast ? sparkline(forecast.hourly) : ""}
          <div class="corridor-bar"><span style="--w:${Math.round((corridor.risk_score / max) * 100)}%"></span></div>
        </div>
        <div class="corridor-side">
          <span class="corridor-score">${corridor.risk_score}</span>
          <div class="corridor-actions">
            <button class="mini-btn corridor-map" type="button"
              data-lat="${corridor.lat}" data-lng="${corridor.lng}"
              data-label="${escapeHtml(corridor.label)}">Map</button>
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

  const mapButton = event.target.closest(".corridor-map");
  if (mapButton) {
    map.flyTo(
      [Number(mapButton.getAttribute("data-lat")), Number(mapButton.getAttribute("data-lng"))],
      16,
      { duration: 0.8 }
    );
    return;
  }

  const briefButton = event.target.closest(".corridor-brief");
  if (briefButton) {
    // Opens the printable one-corridor document rather than dumping text.
    const src = document.getElementById("filter-source")?.value || "all";
    const srcQs = src !== "all" ? `&source=${encodeURIComponent(src)}` : "";
    const target = `/brief?label=${encodeURIComponent(briefButton.getAttribute("data-label"))}${srcQs}`;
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

function renderTrends(payload) {
  const list = document.getElementById("trend-list");
  const rising = (payload.corridors || []).filter((item) => item.rising);
  if (!rising.length) {
    list.innerHTML = '<li class="list-item"><span>No corridor is rising this week.</span></li>';
    return;
  }
  list.innerHTML = rising
    .slice(0, 6)
    .map(
      (item) =>
        `<li class="list-item">
          <span><strong>${escapeHtml(item.label)}</strong>
            <small>+${item.delta} report${Math.abs(item.delta) === 1 ? "" : "s"} this week (${item.this_week} vs ${item.last_week})</small></span>
          <span class="mono">${item.risk_score}</span>
        </li>`
    )
    .join("");
}

function renderPatrol(payload) {
  const list = document.getElementById("patrol-list");
  const km = document.getElementById("patrol-km");
  if (!payload.stops || !payload.stops.length) {
    list.innerHTML = '<li class="list-item"><span>Need at least two named corridors.</span></li>';
    km.textContent = "—";
    return;
  }
  km.textContent = `${payload.total_km} km total`;
  list.innerHTML = payload.stops
    .map(
      (stop) =>
        `<li class="corridor">
          <span class="corridor-rank">${stop.order}</span>
          <div class="corridor-body">
            <div class="corridor-name">${escapeHtml(stop.label)}</div>
            <div class="corridor-meta">${stop.count} report${stop.count === 1 ? "" : "s"} · risk ${stop.risk_score}</div>
          </div>
        </li>`
    )
    .join("");
}

function renderMatrix(payload) {
  const table = document.getElementById("matrix-table");
  const max = Math.max(
    1,
    ...payload.vehicles.flatMap((vehicle) =>
      payload.categories.map((category) => payload.counts[vehicle][category])
    )
  );
  const header =
    `<thead><tr><th>Vehicle</th>${payload.categories
      .map((category) => `<th>${escapeHtml(category.replace(/_/g, " "))}</th>`)
      .join("")}<th>Total</th></tr></thead>`;
  const rows = payload.vehicles
    .map((vehicle) => {
      const total = payload.categories.reduce(
        (sum, category) => sum + payload.counts[vehicle][category],
        0
      );
      const cells = payload.categories
        .map((category) => {
          const value = payload.counts[vehicle][category];
          const intensity = value ? Math.round((value / max) * 100) : 0;
          return `<td style="background: rgba(255, 178, 36, ${intensity / 250});">${value || "·"}</td>`;
        })
        .join("");
      return `<tr><td><strong>${escapeHtml(VEHICLE_LABELS[vehicle] || vehicle)}</strong></td>${cells}<td class="mono">${total}</td></tr>`;
    })
    .join("");
  table.innerHTML = `${header}<tbody>${rows}</tbody>`;
}

function renderLivePulse(reports) {
  const bar = document.getElementById("live-pulse");
  if (!bar) return;
  if (!reports || !reports.length) {
    bar.hidden = true;
    bar.innerHTML = "";
    return;
  }
  const latest = [...reports]
    .sort((a, b) => (a.created_at < b.created_at ? 1 : -1))
    .slice(0, 3);
  bar.hidden = false;
  bar.innerHTML =
    `<span class="live-pulse-label">Latest incoming</span>` +
    latest
      .map(
        (r) => `<button class="pulse-item" type="button" data-pulse-lat="${r.lat}" data-pulse-lng="${r.lng}">
          <span class="mono">${escapeHtml(r.public_id)}</span>
          <span>${escapeHtml(r.location_label || r.road_name || categoryLabel(r.category))}</span>
          <small>${escapeHtml(timeAgo(r.created_at))} · ${escapeHtml(inputChannelLabel(r.input_channel))}</small>
        </button>`
      )
      .join("");
}

document.addEventListener("click", (event) => {
  const pulseBtn = event.target.closest("[data-pulse-lat]");
  if (!pulseBtn) return;
  const lat = Number(pulseBtn.getAttribute("data-pulse-lat"));
  const lng = Number(pulseBtn.getAttribute("data-pulse-lng"));
  if (Number.isFinite(lat) && Number.isFinite(lng)) {
    map.flyTo([lat, lng], 16, { duration: 0.7 });
  }
});

let syncModeLabel = "Live · SSE";

async function refreshHealthMeta() {
  const node = document.getElementById("storage-mode");
  if (!node) return;
  try {
    const h = await fetch("/api/health").then((r) => (r.ok ? r.json() : null));
    if (h) {
      const dbLabel = h.storage_backend === "postgres" ? "Postgres · live" : "SQLite · live";
      node.textContent = h.asr_configured ? `${dbLabel} + ASR` : dbLabel;
    }
  } catch (_) {
    /* leave default */
  }
}
refreshHealthMeta();

async function load() {
  const status = document.getElementById("filter-status").value;
  const category = document.getElementById("filter-category").value;
  const sourceEl = document.getElementById("filter-source");
  const source = sourceEl ? sourceEl.value : "all";
  const note = document.getElementById("load-note");
  try {
    const mapQuery = new URLSearchParams();
    if (status !== "all") mapQuery.set("status", status);
    if (category !== "all") mapQuery.set("category", category);
    if (source !== "all") mapQuery.set("source", source);
    const qs = mapQuery.toString();
    const srcQs = source !== "all" ? `source=${encodeURIComponent(source)}` : "";
    const withSrc = (url) => (srcQs ? `${url}${url.includes("?") ? "&" : "?"}${srcQs}` : url);

    const exportGeo = document.getElementById("btn-export-geojson");
    const exportCsv = document.getElementById("btn-export-csv");
    if (exportGeo) exportGeo.href = `/api/analytics/export.geojson${qs ? `?${qs}` : ""}`;
    if (exportCsv) exportCsv.href = `/api/analytics/export.csv${qs ? `?${qs}` : ""}`;

    const [summary, mapData, byHour, corridors, clock, forecast, trends, patrol, matrix] =
      await Promise.all([
        api(withSrc("/api/analytics/summary")),
        api(`/api/analytics/map?${qs}`),
        api(withSrc("/api/analytics/by-hour")),
        api(withSrc("/api/analytics/corridors")),
        api(withSrc("/api/analytics/clock")),
        api(withSrc("/api/analytics/forecast")),
        api(withSrc("/api/analytics/trends")),
        api(withSrc("/api/analytics/patrol-route")),
        api(withSrc("/api/analytics/matrix")),
      ]);
    voiceSummary = summary;
    voiceMapData = mapData;
    voiceCorridors = corridors;

    renderStats(summary);
    renderHotspots({ hotspots: mapData.hotspots });
    renderChart(byHour);
    renderCategories(summary);
    renderForecast(forecast);
    renderCorridors(corridors);
    renderClock(clock);
    renderReports({ reports: mapData.reports });
    renderLivePulse(mapData.reports);
    if (firstFit && mapData.bounds && mapData.reports.length) {
      map.fitBounds(
        [
          [mapData.bounds.min_lat, mapData.bounds.min_lng],
          [mapData.bounds.max_lat, mapData.bounds.max_lng],
        ],
        { padding: [30, 30], maxZoom: 14 }
      );
      firstFit = false;
    }
    renderTrends(trends);
    renderPatrol(patrol);
    renderMatrix(matrix);

    patrolData = patrol;
    if (map.hasLayer(patrolLayer)) renderPatrolOnMap(patrol);
    if (map.hasLayer(topologyLayer)) {
      topologyData = await api(withSrc("/api/analytics/topology"));
      renderTopologyOnMap(topologyData);
    }
    const stamp = new Date().toLocaleTimeString("en-IN", {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
    note.textContent = `${stamp} · ${syncModeLabel}`;
    note.className = "hint";
  } catch (error) {
    note.textContent = `Could not load analytics: ${error.message}`;
    note.className = "error";
  }
}

const dashVoiceButton = document.getElementById("btn-dash-voice");
const dashVoiceReply = document.getElementById("dash-voice-reply");
let dashRecorder = null;
let dashTranscript = "";

function dashSay(message) {
  dashVoiceReply.textContent = message;
  if (!window.speechSynthesis || !window.SpeechSynthesisUtterance) return;
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(message);
  utterance.lang = "en-IN";
  window.speechSynthesis.speak(utterance);
}

async function askWrongway(raw) {
  const command = raw.trim().toLowerCase();
  if (!command) return dashSay("I did not hear a command. Please try again.");
  if (/\b(i saw this too|saw this too|confirm nearby|confirm report|corroborate)\b/.test(command)) {
    try {
      const position = await new Promise((resolve, reject) => navigator.geolocation.getCurrentPosition(resolve, reject, {
        enableHighAccuracy: true, timeout: 5000, maximumAge: 10000,
      }));
      const { latitude, longitude } = position.coords;
      const nearby = await api(`/api/reports/nearby?lat=${latitude}&lng=${longitude}&radius_m=150`);
      const target = (nearby.nearby || []).find((item) => !item.is_sample);
      if (!target) return dashSay("No recent citizen report within 150 metres to confirm.");
      const result = await api(`/api/reports/${encodeURIComponent(target.public_id)}/witness`, {
        method: "POST",
        body: JSON.stringify({ voter: voterToken() }),
      });
      await load();
      map.setView([latitude, longitude], 16);
      return dashSay(result.already_confirmed ? "You already confirmed this report." : "Your witness confirmation was recorded.");
    } catch (error) {
      return dashSay(`Could not corroborate report: ${error.message}`);
    }
  }
  const source = document.getElementById("filter-source");
  if (/\b(live|citizen)\b/.test(command)) {
    source.value = "citizen";
    await load();
    return dashSay(`${voiceSummary?.citizen_total ?? voiceSummary?.total ?? 0} citizen reports are shown.`);
  }
  if (/\b(all|reset)\b/.test(command)) {
    document.getElementById("filter-status").value = "all";
    document.getElementById("filter-category").value = "all";
    source.value = "all";
    document.getElementById("hour-lens").value = "24";
    hourWindow = null;
    await load();
    applyHourLens();
    return dashSay(`Showing all ${voiceSummary?.total ?? 0} reports, including labelled samples.`);
  }
  const top = voiceCorridors?.corridors?.[0];
  if (/\b(evening|night|morning)\b/.test(command)) {
    hourWindow = /night/.test(command) ? 21 : /evening/.test(command) ? 18 : 8;
    document.getElementById("hour-lens").value = String(hourWindow);
    applyHourLens();
    return dashSay(`Showing ${activePoints().length} reports in the ${/night/.test(command) ? "night" : /evening/.test(command) ? "evening" : "morning"} window.`);
  }
  if (/\bbrief\b/.test(command)) {
    if (!top) return dashSay("No named corridor has reports yet.");
    window.open(`/brief?label=${encodeURIComponent(top.label)}`, "_blank", "noopener");
    return dashSay(`Opening the brief for ${top.label}.`);
  }
  if (/\b(worst|top|hotspot)\b/.test(command)) {
    if (!top) return dashSay("No named corridor has reports yet.");
    if (top.lat != null && top.lng != null) map.setView([top.lat, top.lng], 16);
    return dashSay(`Top corridor is ${top.label} with ${top.count} reports.`);
  }
  const named = voiceCorridors?.corridors?.find((item) => command.includes(item.label.toLowerCase()) ||
    item.label.toLowerCase().includes(command.replace(/^(show|find|where is)\s+/, "")));
  const report = voiceMapData?.reports?.find((item) =>
    (item.location_label || "").toLowerCase().includes(command.replace(/^(show|find|where is)\s+/, "")));
  if (named || report) {
    const place = named || report;
    map.setView([place.lat, place.lng], 15);
    return dashSay(`${named ? `${named.label}: ${named.count} reports` : `Showing ${report.location_label}`}.`);
  }
  dashSay("I could not find that command or place in the loaded reports.");
}

dashRecorder = new VoiceRecorder({
  lang: "en-IN",
  onTranscript: (value, interim) => {
    dashTranscript = value;
    dashVoiceReply.textContent = interim ? `Heard: ${value}` : `Searching: ${value}`;
    if (!interim && value.trim()) { dashRecorder.stop(); askWrongway(value); }
  },
  onState: (value) => dashVoiceButton.setAttribute("aria-pressed", String(value === "listening" || value === "audio-only")),
  onError: (message) => { dashVoiceReply.textContent = message; },
  onAudio: async (_url, blob) => {
    if (dashTranscript.trim() || !blob || !navigator.onLine) return;
    try {
      const form = new FormData();
      form.append("file", blob, `voice.${blob.type.includes("mp4") ? "m4a" : "webm"}`);
      form.append("language", "en-IN");
      const response = await fetch("/api/transcribe", { method: "POST", body: form });
      if (response.ok) { const result = await response.json(); if (result.text) askWrongway(result.text); }
    } catch (_) { dashVoiceReply.textContent = "Voice service unavailable. Try again."; }
  },
});
dashVoiceButton.addEventListener("click", () => {
  if (dashRecorder.active || dashRecorder.starting) return dashRecorder.stop();
  dashTranscript = "";
  dashVoiceReply.textContent = "Listening…";
  dashRecorder.start();
});

document.getElementById("filter-status").addEventListener("change", load);
document.getElementById("filter-category").addEventListener("change", load);
document.getElementById("filter-source")?.addEventListener("change", () => {
  topologyData = null;
  load();
});
document.getElementById("btn-refresh").addEventListener("click", load);

const qrModal = document.getElementById("qr-modal");
const qrOpenBtn = document.getElementById("btn-judge-qr");
const qrCloseBtn = document.getElementById("qr-close");
const qrCopyBtn = document.getElementById("qr-copy");
const qrImg = document.getElementById("qr-svg-img");
const qrTargetNode = document.getElementById("qr-target-url");

function openQrModal() {
  if (!qrModal) return;
  const targetUrl = `${window.location.origin}/report`;
  if (qrImg) qrImg.src = `/api/analytics/qr.svg?url=${encodeURIComponent(targetUrl)}`;
  if (qrTargetNode) qrTargetNode.textContent = targetUrl;
  qrModal.hidden = false;
}

if (qrOpenBtn && qrModal) {
  qrOpenBtn.addEventListener("click", openQrModal);
  if (qrCloseBtn) qrCloseBtn.addEventListener("click", () => { qrModal.hidden = true; });
  qrModal.addEventListener("click", (event) => {
    if (event.target === qrModal) qrModal.hidden = true;
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !qrModal.hidden) qrModal.hidden = true;
  });
  if (qrCopyBtn) {
    qrCopyBtn.addEventListener("click", async () => {
      const ok = await copyText(`${window.location.origin}/report`);
      const prev = qrCopyBtn.textContent;
      qrCopyBtn.textContent = ok ? "Copied" : "Copy failed";
      setTimeout(() => { qrCopyBtn.textContent = prev; }, 1600);
    });
  }
}

document.getElementById("btn-bloom").addEventListener("click", (event) => {
  const on = !map.hasLayer(bloomLayer);
  if (on) {
    bloomLayer.setPoints(activePoints());
    bloomLayer.addTo(map);
  } else {
    map.removeLayer(bloomLayer);
  }
  event.currentTarget.setAttribute("aria-pressed", String(on));
  event.currentTarget.classList.toggle("is-active", on);
});

document.getElementById("btn-patrol").addEventListener("click", togglePatrol);
document.getElementById("btn-topology").addEventListener("click", toggleTopology);

document.getElementById("hour-lens").addEventListener("input", (event) => {
  const value = Number(event.target.value);
  hourWindow = value >= 24 ? null : value;
  applyHourLens();
});

const bloomBtn = document.getElementById("btn-bloom");
if (bloomBtn) {
  bloomLayer.addTo(map);
  bloomBtn.setAttribute("aria-pressed", "true");
  bloomBtn.classList.add("is-active");
}
const topoBtn = document.getElementById("btn-topology");
if (topoBtn) {
  map.addLayer(topologyLayer);
  topoBtn.setAttribute("aria-pressed", "true");
  topoBtn.classList.add("is-active");
}

load();
let pollTimer = setInterval(() => {
  if (!document.hidden) load();
}, 15000);

if ("EventSource" in window) {
  let streamTimer = null;
  const stream = new EventSource("/api/analytics/stream");
  stream.addEventListener("mode", (event) => {
    try {
      const info = JSON.parse(event.data || "{}");
      if (info.mode === "serverless") {
        stream.close();
        syncModeLabel = "Live · 5s sync";
        clearInterval(pollTimer);
        pollTimer = setInterval(() => {
          if (!document.hidden) load();
        }, 4500);
      }
    } catch (_) {
      stream.close();
    }
  });
  stream.addEventListener("update", () => {
    clearTimeout(streamTimer);
    streamTimer = setTimeout(() => {
      if (!document.hidden) load();
    }, 150);
  });
}
