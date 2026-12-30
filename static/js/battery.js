/**
 * Phase 3 Battery Intelligence frontend controller.
 * Renders 5 interactive Plotly.js visualisations, updates time windows,
 * switches/downloads weekly & monthly reports, and handles CSV uploads.
 */
window.SmartRide.onReady(() => {
  let analytics = window.SMARTRIDE_BATTERY_ANALYTICS;
  if (!analytics) return;

  function tempConv(valC, unit) {
    if (valC === null || valC === undefined) return null;
    return unit === "F" ? Number(((valC * 9) / 5 + 32).toFixed(1)) : Number(Number(valC).toFixed(1));
  }

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = String(text ?? "");
    return div.innerHTML;
  }

  function renderAll(data) {
    analytics = data;
    const tempUnit = (data.profile && data.profile.temp_unit) || "C";
    const s = data.summary || {};
    const h = data.health_estimate || {};
    const tel = data.telemetry || [];
    const chg = data.charging_sessions || [];
    const an = data.anomalies || { items: [], anomaly_dates: [] };
    const ch = data.charging_habits || { recommendations: [] };
    const cmp = data.period_comparison || {};

    // KPI Updates
    const kpiHealth = document.getElementById("kpiHealthEst");
    if (kpiHealth) {
      kpiHealth.textContent =
        h.status === "estimated"
          ? `${h.estimated_soh_pct} ± ${h.uncertainty_pct}`
          : "Insufficient Data";
    }
    const kpiSoc = document.getElementById("kpiLatestSoc");
    if (kpiSoc) kpiSoc.textContent = s.latest_soc_pct !== null ? Math.round(s.latest_soc_pct) : "N/A";
    const kpiTemp = document.getElementById("kpiAvgTemp");
    if (kpiTemp) kpiTemp.textContent = s.avg_temp_c !== null ? tempConv(s.avg_temp_c, tempUnit) : "Unavailable";
    const kpiEff = document.getElementById("kpiAvgEff");
    if (kpiEff) kpiEff.textContent = s.avg_efficiency_wh_km !== null ? s.avg_efficiency_wh_km.toFixed(1) : "N/A";

    // Health Card Updates
    const methodSub = document.getElementById("healthMethodSubtitle");
    if (methodSub) methodSub.textContent = `Method: ${h.method_used || "N/A"}`;
    const bandEl = document.getElementById("healthBandText");
    if (bandEl) {
      bandEl.textContent = h.status === "estimated" ? `${h.range_low_pct}% – ${h.range_high_pct}%` : "Not enough data";
    }
    const slopeEl = document.getElementById("healthSlopeText");
    if (slopeEl) {
      slopeEl.textContent =
        h.degradation_slope_per_30d_pct !== null && h.degradation_slope_per_30d_pct !== undefined
          ? `${h.degradation_slope_per_30d_pct >= 0 ? "+" : ""}${h.degradation_slope_per_30d_pct.toFixed(2)}% / 30d`
          : "Unavailable";
    }
    const capEl = document.getElementById("healthCapText");
    if (capEl) {
      capEl.textContent =
        h.implied_capacity_kwh !== null && h.implied_capacity_kwh !== undefined
          ? `${h.implied_capacity_kwh} / ${h.nominal_capacity_kwh} kWh`
          : "Insufficient sessions";
    }
    const sampleEl = document.getElementById("healthSamplesText");
    if (sampleEl) sampleEl.textContent = `${h.soh_sample_count || 0} SoH · ${h.capacity_sample_count || 0} Chg`;
    const patternEl = document.getElementById("healthPatternText");
    if (patternEl) patternEl.innerHTML = `<strong>Pattern:</strong> ${escapeHtml(h.degradation_pattern || "N/A")}`;

    // Chart 1: Battery Percentage (SoC %) History
    const dates = tel.map((r) => r.recorded_date);
    window.SmartRide.renderChart(
      "batterySocChart",
      [
        {
          x: dates,
          y: tel.map((r) => r.soc_pct),
          name: "SoC (%)",
          type: "scatter",
          mode: "lines+markers",
          line: { color: "#f5f5f5", width: 2, shape: "spline" },
          marker: {
            size: 5,
            color: tel.map((r) => (r.data_source === "imported_csv" ? "#a3a3a3" : "#f5f5f5")),
          },
          fill: "tozeroy",
          fillcolor: "rgba(255, 255, 255, 0.05)",
        },
      ],
      {
        yaxis: { title: { text: "SoC (%)", font: { size: 11 } }, range: [0, 105] },
        margin: { t: 28, r: 20, b: 42, l: 48 },
      }
    );

    // Chart 2: Energy Consumption + Rolling Average + Anomaly Markers
    const anomalySet = new Set(an.anomaly_dates || []);
    const anomalyRows = tel.filter((r) => anomalySet.has(r.recorded_date));
    const energyTraces = [
      {
        x: dates,
        y: tel.map((r) => r.efficiency_wh_km),
        name: "Wh/km",
        type: "scatter",
        mode: "lines+markers",
        line: { color: "#f5f5f5", width: 1.8 },
        marker: { size: 5, color: "#f5f5f5" },
      },
      {
        x: dates,
        y: tel.map((r) => r.eff_rolling_avg),
        name: "3-Day Rolling Avg",
        type: "scatter",
        mode: "lines",
        line: { color: "#8a8a8a", width: 1.8, dash: "dash" },
      },
    ];
    if (anomalyRows.length > 0) {
      energyTraces.push({
        x: anomalyRows.map((r) => r.recorded_date),
        y: anomalyRows.map((r) => r.efficiency_wh_km),
        name: "Flagged Anomaly",
        type: "scatter",
        mode: "markers",
        marker: {
          size: 10,
          color: "#d96b75",
          symbol: "diamond",
          line: { color: "#0f0f0f", width: 1 },
        },
      });
    }
    window.SmartRide.renderChart("batteryEnergyChart", energyTraces, {
      yaxis: { title: { text: "Wh/km", font: { size: 11 } } },
      margin: { t: 32, r: 20, b: 42, l: 48 },
    });

    // Chart 3: Temperature Trends (actual non-null only, connectgaps: false)
    const tempSeries = tel.map((r) => tempConv(r.battery_temp_c, tempUnit));
    const hasTemp = tempSeries.some((v) => v !== null);
    if (!hasTemp) {
      const tempContainer = document.getElementById("batteryThermalChart");
      if (tempContainer) {
        tempContainer.innerHTML =
          '<div class="chart-fallback">No battery temperature readings recorded in this window. Missing temperatures are never fabricated.</div>';
      }
    } else {
      window.SmartRide.renderChart(
        "batteryThermalChart",
        [
          {
            x: dates,
            y: tempSeries,
            name: `Battery Temp (°${tempUnit})`,
            type: "scatter",
            mode: "lines+markers",
            connectgaps: false,
            line: { color: "#d4d4d4", width: 2 },
            marker: { size: 5, color: "#f5f5f5" },
          },
        ],
        {
          yaxis: { title: { text: `°${tempUnit}`, font: { size: 11 } } },
          margin: { t: 28, r: 20, b: 42, l: 48 },
        }
      );
    }

    // Chart 4: Charging Patterns (Duration vs Energy Added)
    const acRows = chg.filter((r) => r.charger_type !== "DC Fast");
    const dcRows = chg.filter((r) => r.charger_type === "DC Fast");
    window.SmartRide.renderChart(
      "batteryChargingChart",
      [
        {
          x: acRows.map((r) => r.duration_min),
          y: acRows.map((r) => r.energy_kwh),
          text: acRows.map((r) => `${r.session_date} (${r.start_soc}%→${r.end_soc}%)`),
          name: "AC Slow",
          type: "scatter",
          mode: "markers",
          marker: { size: 10, color: "#f5f5f5", line: { color: "#0f0f0f", width: 1 } },
        },
        {
          x: dcRows.map((r) => r.duration_min),
          y: dcRows.map((r) => r.energy_kwh),
          text: dcRows.map((r) => `${r.session_date} (${r.start_soc}%→${r.end_soc}%)`),
          name: "DC Fast",
          type: "scatter",
          mode: "markers",
          marker: { size: 11, color: "#d4a74a", symbol: "triangle-up", line: { color: "#0f0f0f", width: 1 } },
        },
      ],
      {
        xaxis: { title: { text: "Duration (min)", font: { size: 11 } } },
        yaxis: { title: { text: "Energy Added (kWh)", font: { size: 11 } } },
        margin: { t: 30, r: 20, b: 46, l: 50 },
      }
    );

    // Chart 5: Historical Period Comparison
    if (cmp && cmp.available) {
      const rec = cmp.recent || {};
      const prev = cmp.previous || {};
      window.SmartRide.renderChart(
        "batteryComparisonChart",
        [
          {
            x: ["Avg SoC (%)", "Avg Eff (Wh/km)", "Avg Regen (%)"],
            y: [prev.avg_soc_pct || 0, prev.avg_eff_wh_km || 0, prev.avg_regen_pct || 0],
            name: cmp.previous_label || "Prior 7d",
            type: "bar",
            marker: { color: "#404040" },
          },
          {
            x: ["Avg SoC (%)", "Avg Eff (Wh/km)", "Avg Regen (%)"],
            y: [rec.avg_soc_pct || 0, rec.avg_eff_wh_km || 0, rec.avg_regen_pct || 0],
            name: cmp.recent_label || "Last 7d",
            type: "bar",
            marker: { color: "#f5f5f5" },
          },
        ],
        {
          barmode: "group",
          margin: { t: 32, r: 16, b: 42, l: 42 },
        }
      );
    } else {
      const cmpEl = document.getElementById("batteryComparisonChart");
      if (cmpEl) {
        cmpEl.innerHTML =
          '<div class="chart-fallback">Need at least 2 logged days in both recent and prior 7-day windows for historical comparison.</div>';
      }
    }

    // Anomaly list
    const anList = document.getElementById("anomalyList");
    const anMethod = document.getElementById("anomalyMethodLabel");
    const anBadge = document.getElementById("anomalyCountBadge");
    if (anMethod) anMethod.textContent = `Detection: ${an.method || "N/A"}`;
    if (anBadge) {
      anBadge.textContent = `${an.count || 0} Flagged`;
      anBadge.className = `badge ${(an.count || 0) > 0 ? "badge-amber" : "badge-teal"}`;
    }
    if (anList) {
      if (an.items && an.items.length) {
        anList.innerHTML = an.items
          .map(
            (item) => `
            <div class="anomaly-item">
              <div class="anomaly-head">
                <span class="mono">${escapeHtml(item.recorded_date)}</span>
                <span class="badge ${item.data_source === "imported_csv" ? "badge-cyan" : "badge-demo"}">
                  ${item.data_source === "imported_csv" ? "CSV" : "DEMO"}
                </span>
              </div>
              <p>${escapeHtml(item.reason)}</p>
            </div>`
          )
          .join("");
      } else {
        anList.innerHTML = '<p class="muted">No unusual readings detected in this window.</p>';
      }
    }

    // Recommendations
    const habitList = document.getElementById("habitRecList");
    if (habitList) {
      habitList.innerHTML = (ch.recommendations || []).map((r) => `<li>${escapeHtml(r)}</li>`).join("");
    }

    // Charging table
    const tbody = document.getElementById("chargingTableBody");
    const sumLine = document.getElementById("chargingSummaryLine");
    if (sumLine) {
      sumLine.textContent = `${ch.total_sessions || 0} session(s) · ${ch.total_energy_kwh || 0} kWh added · Avg duration: ${
        ch.avg_duration_min !== null && ch.avg_duration_min !== undefined ? ch.avg_duration_min : "N/A"
      } min`;
    }
    if (tbody) {
      tbody.innerHTML = chg
        .map((row) => {
          const tVal = tempConv(row.peak_temp_c, tempUnit);
          const tempCell =
            tVal !== null
              ? `<span class="${row.peak_temp_c >= 36 ? "text-warn" : "text-cyan"}">${tVal} °${tempUnit}</span>`
              : '<span class="muted">Unavailable</span>';
          return `
            <tr>
              <td class="mono">${escapeHtml(row.session_date)} <span class="muted">${escapeHtml(row.start_time)}</span></td>
              <td>${escapeHtml(row.location)}</td>
              <td><span class="badge ${row.charger_type === "DC Fast" ? "badge-amber" : "badge-teal"}">${escapeHtml(row.charger_type)}</span></td>
              <td class="mono">${Math.round(row.start_soc)}% → ${Math.round(row.end_soc)}%</td>
              <td class="mono">${Number(row.energy_kwh).toFixed(2)} kWh</td>
              <td class="mono">${row.duration_min} min</td>
              <td class="mono">${tempCell}</td>
              <td><span class="badge ${row.data_source === "imported_csv" ? "badge-cyan" : "badge-demo"}">${
            row.data_source === "imported_csv" ? "CSV" : "DEMO"
          }</span></td>
            </tr>`;
        })
        .join("");
    }
  }

  async function refreshAnalytics(windowKey = "all") {
    try {
      const data = await window.SmartRide.apiRequest(`/api/battery/analytics?window=${windowKey}`);
      renderAll(data);
    } catch (err) {
      window.SmartRide.showToast(err.message, "error");
    }
  }

  // Time window pills
  const winPills = document.querySelectorAll("#windowFilterGroup .filter-pill");
  winPills.forEach((pill) => {
    pill.addEventListener("click", () => {
      winPills.forEach((p) => p.classList.remove("active"));
      pill.classList.add("active");
      refreshAnalytics(pill.getAttribute("data-window"));
    });
  });

  // Report switcher
  const reportPills = document.querySelectorAll("[data-report-period]");
  const reportPreview = document.getElementById("reportMarkdownPreview");
  const downloadBtn = document.getElementById("downloadReportBtn");
  reportPills.forEach((pill) => {
    pill.addEventListener("click", async () => {
      reportPills.forEach((p) => p.classList.remove("active"));
      pill.classList.add("active");
      const period = pill.getAttribute("data-report-period");
      if (downloadBtn) downloadBtn.href = `/api/battery/report?period=${period}&format=md`;
      try {
        const rep = await window.SmartRide.apiRequest(`/api/battery/report?period=${period}`);
        if (reportPreview) reportPreview.textContent = rep.markdown;
      } catch (err) {
        window.SmartRide.showToast(err.message, "error");
      }
    });
  });

  // CSV Upload handler
  const resultBox = document.getElementById("importResultBox");
  function showImportResult(res, isError = false) {
    if (!resultBox) return;
    resultBox.hidden = false;
    resultBox.className = `import-result ${isError ? "import-error" : "import-ok"}`;
    let html = `<strong>${escapeHtml(res.message || res.error || "Upload completed.")}</strong>`;
    if (res.skipped_count > 0 || (res.errors && res.errors.length)) {
      html += `<ul class="import-err-list">${(res.errors || []).map((e) => `<li>${escapeHtml(e)}</li>`).join("")}</ul>`;
    }
    if (typeof res.missing_temp_count === "number" && res.missing_temp_count > 0) {
      html += `<p class="muted" style="margin:0.35rem 0 0">${res.missing_temp_count} blank temperature cell(s) preserved as NULL (not fabricated).</p>`;
    }
    resultBox.innerHTML = html;
  }

  async function handleCsvUpload(formId, inputId, endpoint) {
    const form = document.getElementById(formId);
    const input = document.getElementById(inputId);
    form?.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!input.files || !input.files.length) {
        window.SmartRide.showToast("Please choose a CSV file first.", "error");
        return;
      }
      const fd = new FormData();
      fd.append("file", input.files[0]);
      try {
        const resp = await fetch(endpoint, { method: "POST", body: fd });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          showImportResult(data, true);
          window.SmartRide.showToast(data.error || data.message || "CSV import failed.", "error");
          return;
        }
        showImportResult(data, false);
        window.SmartRide.showToast(data.message);
        input.value = "";
        const activeWin = document.querySelector("#windowFilterGroup .filter-pill.active");
        await refreshAnalytics(activeWin ? activeWin.getAttribute("data-window") : "all");
        const activeRep = document.querySelector("[data-report-period].active");
        if (activeRep) activeRep.click();
      } catch (err) {
        showImportResult({ error: err.message }, true);
        window.SmartRide.showToast(err.message, "error");
      }
    });
  }

  handleCsvUpload("telemetryUploadForm", "telemetryFileInput", "/api/battery/import/telemetry");
  handleCsvUpload("chargingUploadForm", "chargingFileInput", "/api/battery/import/charging");

  document.getElementById("clearImportedBtn")?.addEventListener("click", async () => {
    const ok = window.confirm("Delete only CSV-imported records while keeping the DEMO DATA baseline?");
    if (!ok) return;
    try {
      const res = await window.SmartRide.apiRequest("/api/battery/imported", { method: "DELETE" });
      window.SmartRide.showToast(res.message);
      await refreshAnalytics("all");
      if (resultBox) resultBox.hidden = true;
    } catch (err) {
      window.SmartRide.showToast(err.message, "error");
    }
  });

  renderAll(analytics);
});
