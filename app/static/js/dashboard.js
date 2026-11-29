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
    item.className = "list-item";
    item.innerHTML = `
      <span>
        <span class="dot dot-${escapeHtml(top[0])}"></span>
        <strong>${spot.count} reports</strong> · ${escapeHtml(categoryLabel(top[0]))}
        <small>${escapeHtml(BAND_LABELS[spot.peak_band] || spot.peak_band)} · last ${escapeHtml(timeAgo(spot.last_seen))}</small>
      </span>
      <span class="mono">${spot.lat.toFixed(4)}, ${spot.lng.toFixed(4)}</span>`;
    item.addEventListener("click", () => map.setView([spot.lat, spot.lng], 16));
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

async function load() {
  const status = document.getElementById("filter-status").value;
  const category = document.getElementById("filter-category").value;
  const note = document.getElementById("load-note");
  try {
    const query = new URLSearchParams({ limit: "300" });
    if (status !== "all") query.set("status", status);
    if (category !== "all") query.set("category", category);

    const [summary, hotspots, byHour, reports] = await Promise.all([
      api("/api/analytics/summary"),
      api("/api/analytics/hotspots"),
      api("/api/analytics/by-hour"),
      api(`/api/reports?${query.toString()}`),
    ]);

    renderStats(summary);
    renderHotspots(hotspots);
    renderChart(byHour);
    renderCategories(summary);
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
