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
      listNode.innerHTML = '<li class="spot-empty">No hotspots yet — they need at least two reports close together.</li>';
      return;
    }

    const nearby = hotspots.hotspots.slice(0, 4);
    const busiest = Math.max(...nearby.map((spot) => spot.count));

    listNode.innerHTML = nearby
      .map((spot, index) => {
        const top = Object.entries(spot.categories).sort((a, b) => b[1] - a[1])[0];
        const width = Math.max(10, Math.round((spot.count / busiest) * 100));
        return `
          <li class="spot-row">
            <span class="spot-rank">${String(index + 1).padStart(2, "0")}</span>
            <div class="spot-main">
              <div class="spot-line">
                <span class="dot dot-${escapeHtml(top ? top[0] : "other")}"></span>
                <strong>${spot.location_label ? escapeHtml(spot.location_label) : `${spot.count} reports`}</strong>
                <span class="spot-radius">${spot.location_label ? `${spot.count} reports · ` : ""}within ${spot.radius_m} m</span>
              </div>
              <div class="spot-bar"><i style="width:${width}%"></i></div>
              <div class="spot-meta">
                <span>${escapeHtml(BAND_LABELS[spot.peak_band] || spot.peak_band)}</span>
                <span class="sep">${escapeHtml(categoryLabel(top ? top[0] : "other"))}</span>
              </div>
            </div>
            <span class="spot-coords">${spot.lat.toFixed(4)}<br>${spot.lng.toFixed(4)}</span>
          </li>`;
      })
      .join("");
  } catch (error) {
    noteNode.textContent = `Could not load dashboard data: ${error.message}`;
    noteNode.className = "error";
  }
}

loadHome();

if ("IntersectionObserver" in window && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
  const stops = document.querySelectorAll(".journey-stop");
  document.documentElement.classList.add("js-journey");
  const observer = new IntersectionObserver((entries) => {
    entries.forEach((entry) => {
      if (entry.isIntersecting) {
        entry.target.classList.add("is-visible");
        observer.unobserve(entry.target);
      }
    });
  }, { threshold: 0.12 });
  stops.forEach((stop) => observer.observe(stop));
}
