/**
 * Phase 5 AI-Powered Predictive Maintenance frontend controller.
 * Handles Plotly health/due charts, severity filter pills, subsystem acknowledge,
 * manual service record CRUD, dynamic timeline/reminder refresh, and AI monthly report.
 */
window.SmartRide.onReady(() => {
  let items = window.SMARTRIDE_MAINTENANCE_ITEMS || [];

  const colorMap = { high: "#d96b75", medium: "#d4a74a", low: "#e5e5e5" };

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = String(text ?? "");
    return div.innerHTML;
  }

  function renderCharts(list) {
    window.SmartRide.renderChart(
      "maintenanceHealthChart",
      [
        {
          y: list.map((i) => i.component),
          x: list.map((i) => i.health_score),
          type: "bar",
          orientation: "h",
          marker: { color: list.map((i) => colorMap[i.severity] || "#f5f5f5") },
          text: list.map((i) => `${i.health_score}/100`),
          textposition: "inside",
          textfont: { color: "#080808", size: 10, family: "JetBrains Mono, monospace" },
        },
      ],
      {
        xaxis: { range: [0, 105], title: { text: "Score (0–100)", font: { size: 11 } } },
        yaxis: { automargin: true },
        margin: { t: 16, r: 22, b: 40, l: 170 },
      }
    );

    const sortedByDue = [...list].sort((a, b) => a.due_in_km - b.due_in_km);
    window.SmartRide.renderChart(
      "maintenanceDueChart",
      [
        {
          x: sortedByDue.map((i) => i.component.split("&")[0].trim()),
          y: sortedByDue.map((i) => i.due_in_km),
          type: "bar",
          marker: {
            color: sortedByDue.map((i) =>
              i.due_in_km <= 800 ? "#d96b75" : i.due_in_km <= 1500 ? "#d4a74a" : "#e5e5e5"
            ),
          },
          text: sortedByDue.map((i) => `${i.due_in_km} km`),
          textposition: "outside",
          textfont: { color: "#a3a3a3", size: 10 },
        },
      ],
      {
        yaxis: { title: { text: "km remaining", font: { size: 11 } }, rangemode: "tozero" },
        xaxis: { tickangle: -20, automargin: true },
        margin: { t: 24, r: 16, b: 70, l: 50 },
      }
    );
  }

  function renderServiceRecords(records) {
    const tbody = document.getElementById("serviceRecordsBody");
    if (!tbody) return;
    tbody.innerHTML = records
      .map(
        (rec) => `
        <tr data-record-id="${rec.id}">
          <td class="mono">${escapeHtml(rec.service_date)}<div class="muted">${rec.odometer_km} km</div></td>
          <td><strong>${escapeHtml(rec.service_type)}</strong>${
          rec.notes ? `<div class="muted" style="font-size:0.76rem;">${escapeHtml(rec.notes)}</div>` : ""
        }</td>
          <td style="font-size:0.82rem;">${escapeHtml(rec.parts_replaced || "—")}</td>
          <td class="mono">${escapeHtml(rec.next_service_date || "—")}</td>
          <td><span class="badge ${rec.data_source === "manual" ? "badge-cyan" : "badge-demo"}">${
          rec.data_source === "manual" ? "MANUAL" : "DEMO"
        }</span></td>
          <td><button type="button" class="btn btn-ghost btn-sm delete-record-btn" data-id="${rec.id}">Delete</button></td>
        </tr>`
      )
      .join("");
    bindDeleteButtons();
  }

  function renderTimeline(timeline) {
    const el = document.getElementById("activityTimeline");
    if (!el) return;
    el.innerHTML = timeline
      .map(
        (ev) => `
        <li class="timeline-item tone-${escapeHtml(ev.tone)}">
          <div class="timeline-dot"></div>
          <div class="timeline-body">
            <div class="timeline-head">
              <span class="mono muted">${escapeHtml(ev.date)}</span>
              <span class="badge badge-${["teal", "cyan", "amber", "danger"].includes(ev.tone) ? ev.tone : "neutral"}">${escapeHtml(ev.badge)}</span>
            </div>
            <strong>${escapeHtml(ev.title)}</strong>
            <p>${escapeHtml(ev.description)}</p>
          </div>
        </li>`
      )
      .join("");
  }

  function renderReminders(reminders) {
    const el = document.getElementById("remindersList");
    if (!el) return;
    if (!reminders.length) {
      el.innerHTML = '<p class="muted">No upcoming reminders at this time.</p>';
      return;
    }
    el.innerHTML = reminders
      .map(
        (rem) => `
        <article class="reminder-item reminder-${escapeHtml(rem.priority)}">
          <div class="reminder-top">
            <span class="badge badge-${rem.priority === "high" ? "danger" : rem.priority === "medium" ? "amber" : "teal"}">${escapeHtml(rem.priority)}</span>
            <span class="mono muted">${escapeHtml(rem.due_label)}</span>
          </div>
          <h3>${escapeHtml(rem.title)}</h3>
          <p>${escapeHtml(rem.why_inspect)}</p>
          <div class="reminder-meta">
            <span class="muted">${escapeHtml(rem.source)}</span>
            ${rem.safety_related ? '<span class="badge badge-danger">Authorised Inspection Suggested</span>' : ""}
          </div>
        </article>`
      )
      .join("");
  }

  async function refreshOverview() {
    const bundle = await window.SmartRide.apiRequest("/api/maintenance/overview");
    items = bundle.items || [];
    const kpis = bundle.kpis || {};
    const openEl = document.getElementById("openAlertCount");
    const svcEl = document.getElementById("kpiServiceCount");
    const anEl = document.getElementById("kpiAnomalyCount");
    if (openEl) openEl.textContent = String(kpis.reminders_count ?? 0);
    if (svcEl) svcEl.textContent = String(kpis.service_records_count ?? 0);
    if (anEl) anEl.textContent = String(kpis.anomaly_count ?? 0);
    renderServiceRecords(bundle.service_records || []);
    renderReminders(bundle.reminders || []);
    renderTimeline(bundle.timeline || []);
  }

  function bindDeleteButtons() {
    document.querySelectorAll(".delete-record-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = btn.getAttribute("data-id");
        if (!window.confirm("Delete this service record from SQLite?")) return;
        btn.disabled = true;
        try {
          await window.SmartRide.apiRequest(`/api/maintenance/records/${id}`, { method: "DELETE" });
          window.SmartRide.showToast("Service record deleted.");
          await refreshOverview();
        } catch (err) {
          window.SmartRide.showToast(err.message, "error");
          btn.disabled = false;
        }
      });
    });
  }

  // Filter pills
  const pills = document.querySelectorAll(".filter-pill");
  const rows = document.querySelectorAll("#maintenanceTable tbody tr");
  pills.forEach((pill) => {
    pill.addEventListener("click", () => {
      pills.forEach((p) => p.classList.remove("active"));
      pill.classList.add("active");
      const filter = pill.getAttribute("data-filter");
      rows.forEach((row) => {
        row.style.display = filter === "all" || row.getAttribute("data-severity") === filter ? "" : "none";
      });
    });
  });

  // Acknowledge buttons
  document.querySelectorAll(".ack-toggle-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const itemId = btn.getAttribute("data-id");
      const currentlyAck = btn.getAttribute("data-ack") === "true";
      btn.disabled = true;
      try {
        const res = await window.SmartRide.apiRequest(`/api/maintenance/${itemId}/ack`, {
          method: "PATCH",
          body: JSON.stringify({ acknowledged: !currentlyAck }),
        });
        const ack = Boolean(res.item.acknowledged);
        btn.setAttribute("data-ack", String(ack));
        btn.textContent = ack ? "Acknowledged" : "Mark Noted";
        btn.classList.toggle("btn-ghost", ack);
        btn.classList.toggle("btn-secondary", !ack);
        btn.closest("tr")?.classList.toggle("row-ack", ack);
        await refreshOverview();
        window.SmartRide.showToast(ack ? "Maintenance item marked as noted." : "Maintenance item reopened.");
      } catch (err) {
        window.SmartRide.showToast(err.message, "error");
      } finally {
        btn.disabled = false;
      }
    });
  });

  // Manual service record form
  const form = document.getElementById("serviceRecordForm");
  const saveBtn = document.getElementById("saveServiceBtn");
  const dateInput = document.getElementById("svcDate");
  if (dateInput && !dateInput.value) {
    dateInput.value = new Date().toISOString().slice(0, 10);
  }
  form?.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!form.reportValidity()) return;
    saveBtn.disabled = true;
    saveBtn.textContent = "Saving…";
    const costRaw = document.getElementById("svcCost").value.trim();
    const payload = {
      service_date: document.getElementById("svcDate").value,
      odometer_km: Number(document.getElementById("svcOdo").value),
      service_type: document.getElementById("svcType").value,
      next_service_date: document.getElementById("svcNextDate").value || null,
      parts_replaced: document.getElementById("svcParts").value.trim(),
      service_center: document.getElementById("svcCenter").value.trim(),
      notes: document.getElementById("svcNotes").value.trim(),
      cost_inr: costRaw === "" ? null : Number(costRaw),
    };
    try {
      await window.SmartRide.apiRequest("/api/maintenance/records", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      form.reset();
      if (dateInput) dateInput.value = new Date().toISOString().slice(0, 10);
      await refreshOverview();
      window.SmartRide.showToast("Manual service record saved to SQLite.");
    } catch (err) {
      window.SmartRide.showToast(err.message, "error");
    } finally {
      saveBtn.disabled = false;
      saveBtn.textContent = "Save Service Record";
    }
  });

  // Generate AI monthly maintenance report
  const genBtn = document.getElementById("genAiReportBtn");
  const preview = document.getElementById("maintReportPreview");
  const meta = document.getElementById("maintReportMeta");
  const warn = document.getElementById("maintReportWarning");
  genBtn?.addEventListener("click", async () => {
    genBtn.disabled = true;
    const orig = genBtn.textContent;
    genBtn.textContent = "Generating…";
    try {
      const rep = await window.SmartRide.apiRequest("/api/maintenance/report?ai=true");
      if (preview) preview.textContent = rep.markdown;
      if (meta) {
        meta.textContent = `Engine: ${rep.engine}${rep.model ? ` (${rep.model})` : ""} · Generated ${rep.generated_at}`;
      }
      if (warn) {
        warn.hidden = !rep.warning;
        warn.textContent = rep.warning || "";
      }
      window.SmartRide.showToast(
        rep.engine === "gemini" ? "Monthly report generated with Gemini AI." : "Generated local monthly report."
      );
    } catch (err) {
      window.SmartRide.showToast(err.message, "error");
    } finally {
      genBtn.disabled = false;
      genBtn.textContent = orig;
    }
  });

  bindDeleteButtons();
  renderCharts(items);
});
