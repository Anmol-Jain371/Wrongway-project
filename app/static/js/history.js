/* Report history: every saved report with its ID and status. */

async function loadHistory() {
  const status = document.getElementById("filter-status").value;
  const category = document.getElementById("filter-category").value;
  const body = document.getElementById("history-body");
  const countNode = document.getElementById("history-count");
  const note = document.getElementById("history-note");

  const query = new URLSearchParams({ limit: "200" });
  if (status !== "all") query.set("status", status);
  if (category !== "all") query.set("category", category);

  try {
    const payload = await api(`/api/reports?${query.toString()}`);
    countNode.textContent = `${payload.count} report${payload.count === 1 ? "" : "s"}`;
    note.textContent = "";

    if (!payload.reports.length) {
      body.innerHTML =
        '<tr><td colspan="6">No reports match these filters yet. <a href="/report">Submit one</a>.</td></tr>';
      return;
    }

    body.innerHTML = payload.reports
      .map((report) => {
        const mapUrl = `https://www.openstreetmap.org/?mlat=${report.lat}&mlon=${report.lng}#map=17/${report.lat}/${report.lng}`;
        return `
          <tr>
            <td class="mono">${escapeHtml(report.public_id)}${sampleBadge(report.is_sample)}</td>
            <td>${escapeHtml(formatTime(report.created_at))}<br><small class="hint">${escapeHtml(timeAgo(report.created_at))}</small></td>
            <td>${escapeHtml(categoryLabel(report.category))}<br><small class="hint">${escapeHtml(vehiclesLabel(report.vehicles))}</small></td>
            <td>${escapeHtml(report.description)}</td>
            <td>
              <a href="${mapUrl}" target="_blank" rel="noopener">${report.lat.toFixed(4)}, ${report.lng.toFixed(4)}</a>
              <br><small class="hint">${escapeHtml(report.location_label || "no label")} · ${report.location_source === "gps" ? "GPS" : "manual"}</small>
            </td>
            <td>${badge(report.status)}${
              report.witnesses
                ? `<br><small class="hint">👁 ${report.witnesses} witness${report.witnesses === 1 ? "" : "es"}</small>`
                : ""
            }${
              report.duplicate_of
                ? `<br><small class="hint">dup of <span class="mono">${escapeHtml(report.duplicate_of)}</span></small>`
                : ""
            }
            <button class="witness-btn" type="button" data-witness="${escapeHtml(report.public_id)}">👁 I saw this too</button>
            </td>
          </tr>`;
      })
      .join("");
  } catch (error) {
    note.textContent = `Could not load reports: ${error.message}`;
    note.className = "error";
  }
}

document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-witness]");
  if (!button) return;
  button.disabled = true;
  try {
    const record = await api(`/api/reports/${button.getAttribute("data-witness")}/witness`, {
      method: "POST",
      body: JSON.stringify({ voter: voterToken() }),
    });
    button.textContent = record.already_confirmed
      ? "✓ already confirmed"
      : `✓ confirmed · ${record.witnesses}`;
    await loadHistory();
  } catch (error) {
    button.disabled = false;
    button.textContent = "Retry confirmation";
    document.getElementById("history-note").textContent = `Witness failed: ${error.message}`;
  }
});

document.getElementById("filter-status").addEventListener("change", loadHistory);
document.getElementById("filter-category").addEventListener("change", loadHistory);
loadHistory();
