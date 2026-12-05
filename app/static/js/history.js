/* Report history: every saved report with its ID and status. */

async function loadLedger() {
  const card = document.getElementById("ledger-card");
  const summary = document.getElementById("ledger-summary");
  const blocksEl = document.getElementById("ledger-blocks");
  if (!card || !summary) return;
  try {
    const chain = await api("/api/evidence/chain?limit=8");
    card.classList.toggle("is-broken", !chain.verified);
    summary.innerHTML = chain.verified
      ? `<strong>VERIFIED</strong> · ${chain.entries} entries · head <span class="mono">${escapeHtml(chain.head.slice(0, 16))}…</span>`
      : `<strong>BROKEN</strong> at entry #${chain.broken.seq} (${escapeHtml(chain.broken.reason)})`;
    if (blocksEl) {
      blocksEl.innerHTML = (chain.recent || [])
        .map(
          (b) => `<div class="ledger-block">
            <span>#${b.seq} · ${escapeHtml(b.kind)} · <strong>${escapeHtml(b.ref)}</strong></span>
            <span>${escapeHtml(b.prev_hash.slice(0, 8))}… → ${escapeHtml(b.hash.slice(0, 12))}…</span>
          </div>`
        )
        .join("");
    }
  } catch (error) {
    summary.textContent = `Could not verify ledger: ${error.message}`;
  }
}

async function loadHistory() {
  const status = document.getElementById("filter-status").value;
  const category = document.getElementById("filter-category").value;
  const sourceEl = document.getElementById("filter-source");
  const source = sourceEl ? sourceEl.value : "all";
  const body = document.getElementById("history-body");
  const countNode = document.getElementById("history-count");
  const note = document.getElementById("history-note");

  const query = new URLSearchParams({ limit: "200" });
  if (status !== "all") query.set("status", status);
  if (category !== "all") query.set("category", category);
  if (source !== "all") query.set("source", source);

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
            <td>${escapeHtml(formatTime(report.created_at))}<br><small class="hint">${escapeHtml(timeAgo(report.created_at))} · ${escapeHtml(inputChannelLabel(report.input_channel))}</small></td>
            <td>${escapeHtml(categoryLabel(report.category))}<br><small class="hint">${escapeHtml(vehiclesLabel(report.vehicles))}</small></td>
            <td>${escapeHtml(report.description)}</td>
            <td>
              <a href="${mapUrl}" target="_blank" rel="noopener">${report.lat.toFixed(4)}, ${report.lng.toFixed(4)}</a>
              <br><small class="hint">${escapeHtml(report.location_label || "no label")} · ${report.location_source === "gps" ? "GPS" : "manual"}</small>
            </td>
            <td>${badge(report.status)}${
              report.witnesses
                ? `<br><small class="hint">${report.witnesses} witness${report.witnesses === 1 ? "" : "es"}</small>`
                : ""
            }${
              report.duplicate_of
                ? `<br><small class="hint">dup of <span class="mono">${escapeHtml(report.duplicate_of)}</span></small>`
                : ""
            }
            <div class="btn-row witness-actions" style="margin-top: 6px; gap: 6px;">
              <button class="witness-btn" type="button" data-witness="${escapeHtml(report.public_id)}">I saw this too</button>
              <button class="witness-btn" type="button" data-proof="${escapeHtml(report.public_id)}">Verify proof</button>
              <button class="witness-btn" type="button" data-tamper="${escapeHtml(report.public_id)}">Tamper test</button>
            </div>
            <div class="proof-slot" id="proof-${escapeHtml(report.public_id)}"></div>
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
  const tamperBtn = event.target.closest("[data-tamper]");
  if (tamperBtn) {
    const publicId = tamperBtn.getAttribute("data-tamper");
    const slot = document.getElementById(`proof-${publicId}`);
    tamperBtn.disabled = true;
    try {
      const sim = await api("/api/evidence/tamper-check", {
        method: "POST",
        body: JSON.stringify({ public_id: publicId }),
      });
      if (slot) {
        slot.className = "proof-strip is-broken";
        slot.textContent =
          `DRY-RUN TAMPER TEST (DB unchanged): #${sim.seq} stored ${sim.stored_hash.slice(0, 10)}… ` +
          `!= mutated ${sim.tampered_hash.slice(0, 10)}… → TAMPERING DETECTED`;
      }
      tamperBtn.textContent = "✓ tamper caught";
    } catch (error) {
      if (slot) slot.textContent = `Tamper check failed: ${error.message}`;
    } finally {
      tamperBtn.disabled = false;
    }
    return;
  }

  const proofBtn = event.target.closest("[data-proof]");
  if (proofBtn) {
    const publicId = proofBtn.getAttribute("data-proof");
    const slot = document.getElementById(`proof-${publicId}`);
    proofBtn.disabled = true;
    try {
      const proof = await api(`/api/evidence/report/${encodeURIComponent(publicId)}`);
      if (slot) {
        slot.className = `proof-strip${proof.chain.verified ? "" : " is-broken"}`;
        slot.textContent =
          `#${proof.entry.seq} · ${proof.entry.hash.slice(0, 12)}… · ` +
          `${proof.witness_entries.length} witness link(s) · ` +
          (proof.chain.verified ? "VERIFIED against chain head" : "CHAIN BROKEN");
      }
      proofBtn.textContent = proof.chain.verified ? "✓ proof verified" : "✗ chain broken";
    } catch (error) {
      if (slot) slot.textContent = `Proof failed: ${error.message}`;
      proofBtn.disabled = false;
    }
    return;
  }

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
    await Promise.all([loadHistory(), loadLedger()]);
  } catch (error) {
    button.disabled = false;
    button.textContent = "Retry confirmation";
    document.getElementById("history-note").textContent = `Witness failed: ${error.message}`;
  }
});

document.getElementById("filter-status").addEventListener("change", loadHistory);
document.getElementById("filter-category").addEventListener("change", loadHistory);
document.getElementById("filter-source")?.addEventListener("change", loadHistory);
document.getElementById("btn-verify-chain")?.addEventListener("click", loadLedger);
document.getElementById("btn-toggle-blocks")?.addEventListener("click", (event) => {
  const blocks = document.getElementById("ledger-blocks");
  if (!blocks) return;
  blocks.hidden = !blocks.hidden;
  event.currentTarget.textContent = blocks.hidden ? "Inspect blocks" : "Hide blocks";
});

loadLedger();
loadHistory();

let historyPoll = null;
if ("EventSource" in window) {
  let streamTimer = null;
  const stream = new EventSource("/api/analytics/stream");
  stream.addEventListener("mode", (event) => {
    try {
      const info = JSON.parse(event.data || "{}");
      if (info.mode === "serverless") {
        stream.close();
        if (!historyPoll) {
          historyPoll = setInterval(() => {
            if (!document.hidden) {
              loadLedger();
              loadHistory();
            }
          }, 4500);
        }
      }
    } catch (_) {
      stream.close();
    }
  });
  stream.addEventListener("update", () => {
    clearTimeout(streamTimer);
    streamTimer = setTimeout(() => {
      if (!document.hidden) {
        loadLedger();
        loadHistory();
      }
    }, 150);
  });
}
