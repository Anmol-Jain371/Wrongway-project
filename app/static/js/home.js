/* Home page: report count, language choice and a small hotspot preview. */

const languageSelect = document.getElementById("language");
const startButton = document.getElementById("start-report");

if (languageSelect) {
  languageSelect.value = savedLanguage();
  languageSelect.addEventListener("change", () => {
    rememberLanguage(languageSelect.value);
    startButton.href = `/report?lang=${encodeURIComponent(languageSelect.value)}`;
  });
  startButton.href = `/report?lang=${encodeURIComponent(languageSelect.value)}`;
}

async function loadHome() {
  const totalNode = document.getElementById("stat-total");
  const hotspotNode = document.getElementById("stat-hotspots");
  const duplicateNode = document.getElementById("stat-duplicates");
  const listNode = document.getElementById("hotspot-list");
  const noteNode = document.getElementById("hotspot-note");

  try {
    const [summary, hotspots] = await Promise.all([
      api("/api/analytics/summary"),
      api("/api/analytics/hotspots"),
    ]);

    totalNode.textContent = summary.total;
    hotspotNode.textContent = summary.hotspot_count;
    duplicateNode.textContent = summary.possible_duplicates;

    if (!hotspots.hotspots.length) {
      listNode.innerHTML = '<li class="list-item"><span>No hotspots yet — they need at least two reports close together.</span></li>';
      return;
    }

    listNode.innerHTML = hotspots.hotspots
      .slice(0, 4)
      .map((spot) => {
        const top = Object.entries(spot.categories).sort((a, b) => b[1] - a[1])[0];
        return `
          <li class="list-item">
            <span>
              <span class="dot dot-${escapeHtml(top ? top[0] : "other")}"></span>
              <strong>${spot.count} reports</strong> within ${spot.radius_m} m
              <small>${escapeHtml(BAND_LABELS[spot.peak_band] || spot.peak_band)} · ${escapeHtml(categoryLabel(top ? top[0] : "other"))}</small>
            </span>
            <span class="mono">${spot.lat.toFixed(4)}, ${spot.lng.toFixed(4)}</span>
          </li>`;
      })
      .join("");
  } catch (error) {
    noteNode.textContent = `Could not load dashboard data: ${error.message}`;
    noteNode.className = "error";
  }
}

loadHome();
