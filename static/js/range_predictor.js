/**
 * Phase 4 ML-Powered Range Prediction frontend controller.
 * Drives live predictions against the saved joblib scikit-learn bundle
 * and renders Actual vs. Predicted, Model Comparison, Feature Importance,
 * and Mode Comparison charts with Plotly.js.
 */
window.SmartRide.onReady(() => {
  let mlStatus = window.SMARTRIDE_ML_STATUS;
  let lastPred = window.SMARTRIDE_INITIAL_ML_PRED;
  const form = document.getElementById("mlRangeForm");
  if (!mlStatus || !form) return;

  const modelSelect = document.getElementById("mlModelSelect");
  const socSlider = document.getElementById("mlSoc");
  const socLabel = document.getElementById("mlSocLabel");
  const predictBtn = document.getElementById("predictBtn");
  const retrainBtn = document.getElementById("retrainModelsBtn");

  function escapeHtml(text) {
    const div = document.createElement("div");
    div.textContent = String(text ?? "");
    return div.innerHTML;
  }

  function syncSocLabel() {
    if (socLabel && socSlider) socLabel.textContent = `${socSlider.value}%`;
  }

  function renderPrediction(pred) {
    if (!pred) return;
    lastPred = pred;

    document.getElementById("usedModelLabel").textContent = `${pred.model_used.name} · DEMO ESTIMATE`;
    document.getElementById("mlPredRange").textContent = pred.predicted_range_km;
    document.getElementById("mlPredInterval").textContent = `${pred.uncertainty_interval.low_km} – ${pred.uncertainty_interval.high_km} km`;

    const hc = pred.historical_comparison || {};
    document.getElementById("mlHistAvg").textContent =
      hc.historical_avg_range_km !== null && hc.historical_avg_range_km !== undefined
        ? `${hc.historical_avg_range_km} km`
        : "N/A";
    document.getElementById("mlHistDelta").textContent =
      hc.delta_vs_avg_km !== null && hc.delta_vs_avg_km !== undefined
        ? `${hc.delta_vs_avg_km >= 0 ? "+" : ""}${hc.delta_vs_avg_km.toFixed(1)} km`
        : "N/A";
    document.getElementById("mlModelScore").textContent =
      `${pred.model_used.r2_score} · ${pred.model_used.rmse_km} km`;
    document.getElementById("mlDisclaimer").textContent = pred.disclaimer;

    const tipsList = document.getElementById("mlTipsList");
    if (tipsList) {
      tipsList.innerHTML = (pred.efficiency_tips || []).map((t) => `<li>${escapeHtml(t)}</li>`).join("");
    }

    const modes = pred.mode_comparison || [];
    window.SmartRide.renderChart(
      "mlModeComparisonChart",
      [
        {
          x: modes.map((m) => m.mode),
          y: modes.map((m) => m.predicted_km),
          type: "bar",
          marker: {
            color: modes.map((m) => (m.selected ? "#f5f5f5" : "rgba(255, 255, 255, 0.16)")),
            line: { color: "rgba(255, 255, 255, 0.28)", width: 0.75 },
          },
          text: modes.map((m) => `${m.predicted_km} km`),
          textposition: "outside",
          textfont: { color: "#a3a3a3", size: 10 },
        },
      ],
      {
        yaxis: { title: { text: "Estimated Range (km)", font: { size: 11 } }, rangemode: "tozero" },
        margin: { t: 26, r: 16, b: 36, l: 52 },
      }
    );
  }

  function renderEvaluationCharts(status, selectedModelKey) {
    const key = selectedModelKey || status.best_model_key;

    // 1. Actual vs. Predicted scatter
    const pts = (status.actual_vs_predicted && status.actual_vs_predicted[key]) || [];
    const vals = pts.flatMap((p) => [p.actual_km, p.predicted_km]);
    const minV = vals.length ? Math.floor(Math.min(...vals)) : 0;
    const maxV = vals.length ? Math.ceil(Math.max(...vals)) : 120;

    window.SmartRide.renderChart(
      "mlActualPredChart",
      [
        {
          x: pts.map((p) => p.actual_km),
          y: pts.map((p) => p.predicted_km),
          name: "Test Sample",
          type: "scatter",
          mode: "markers",
          marker: { size: 7, color: "#f5f5f5", opacity: 0.88, line: { color: "#080808", width: 1 } },
        },
        {
          x: [minV, maxV],
          y: [minV, maxV],
          name: "Ideal y = x",
          type: "scatter",
          mode: "lines",
          line: { color: "#787878", width: 1.5, dash: "dash" },
        },
      ],
      {
        xaxis: { title: { text: "Actual Demo Range (km)", font: { size: 11 } } },
        yaxis: { title: { text: "Predicted Range (km)", font: { size: 11 } } },
        margin: { t: 28, r: 18, b: 46, l: 52 },
      }
    );

    // 2. Model Performance Comparison (MAE & RMSE)
    const metrics = status.models_metrics || [];
    window.SmartRide.renderChart(
      "mlModelCompChart",
      [
        {
          x: metrics.map((m) => m.name.replace(" Regressor", "")),
          y: metrics.map((m) => m.mae_km),
          name: "MAE (km)",
          type: "bar",
          marker: { color: "#787878" },
          text: metrics.map((m) => m.mae_km),
          textposition: "outside",
          textfont: { color: "#a3a3a3", size: 10 },
        },
        {
          x: metrics.map((m) => m.name.replace(" Regressor", "")),
          y: metrics.map((m) => m.rmse_km),
          name: "RMSE (km)",
          type: "bar",
          marker: { color: "#f5f5f5" },
          text: metrics.map((m) => m.rmse_km),
          textposition: "outside",
          textfont: { color: "#f5f5f5", size: 10 },
        },
      ],
      {
        barmode: "group",
        yaxis: { title: { text: "Error (km) — Lower is Better", font: { size: 11 } }, rangemode: "tozero" },
        margin: { t: 32, r: 16, b: 46, l: 52 },
      }
    );

    // 3. Feature Importance
    const imps = ((status.feature_importances && status.feature_importances[key]) || []).slice().reverse();
    window.SmartRide.renderChart(
      "mlFeatureImpChart",
      [
        {
          y: imps.map((i) => i.feature),
          x: imps.map((i) => i.importance_pct),
          type: "bar",
          orientation: "h",
          marker: { color: "#e5e5e5" },
          text: imps.map((i) => `${i.importance_pct.toFixed(1)}%`),
          textposition: "outside",
          textfont: { color: "#a3a3a3", size: 10 },
        },
      ],
      {
        xaxis: { title: { text: "Relative Importance (%)", font: { size: 11 } }, rangemode: "tozero" },
        yaxis: { automargin: true },
        margin: { t: 18, r: 44, b: 42, l: 170 },
      }
    );
  }

  function updateMetricsTable(status) {
    const tbody = document.getElementById("mlMetricsTableBody");
    const trainedAt = document.getElementById("trainedAtText");
    if (trainedAt) trainedAt.textContent = status.trained_at;
    if (tbody) {
      tbody.innerHTML = (status.models_metrics || [])
        .map(
          (m) => `
          <tr class="${m.key === status.best_model_key ? "best-model-row" : ""}">
            <td><strong>${escapeHtml(m.name)}</strong>${
            m.key === status.best_model_key
              ? '<span class="badge badge-teal" style="margin-left:0.35rem;">Best</span>'
              : ""
          }</td>
            <td class="mono">${m.mae_km}</td>
            <td class="mono">${m.mse_km2}</td>
            <td class="mono">${m.rmse_km}</td>
            <td class="mono">${m.cv_rmse_km}</td>
            <td class="mono text-cyan">${m.r2_score}</td>
          </tr>`
        )
        .join("");
    }
  }

  function collectPayload() {
    const selectedVariant = form.querySelector('input[name="battery_variant_kwh"]:checked');
    const tempVal = document.getElementById("mlTemp").value.trim();
    const elevVal = document.getElementById("mlElev").value.trim();
    return {
      model_key: modelSelect.value,
      battery_variant_kwh: selectedVariant ? Number(selectedVariant.value) : 2.9,
      soc_pct: Number(socSlider.value),
      efficiency_wh_km: Number(document.getElementById("mlEff").value),
      avg_speed_kmph: Number(document.getElementById("mlSpeed").value),
      riding_mode: document.getElementById("mlMode").value,
      distance_travelled_km: Number(document.getElementById("mlDist").value || 0),
      ambient_temp_c: tempVal === "" ? null : Number(tempVal),
      elevation_gain_m: elevVal === "" ? null : Number(elevVal),
      rider_weight_kg: Number(document.getElementById("mlWeight").value || 72),
    };
  }

  async function runPredict() {
    predictBtn.disabled = true;
    predictBtn.textContent = "Predicting…";
    try {
      const pred = await window.SmartRide.apiRequest("/api/range/ml/predict", {
        method: "POST",
        body: JSON.stringify(collectPayload()),
      });
      renderPrediction(pred);
      renderEvaluationCharts(mlStatus, modelSelect.value);
    } catch (err) {
      window.SmartRide.showToast(err.message, "error");
    } finally {
      predictBtn.disabled = false;
      predictBtn.textContent = "Predict Remaining Range";
    }
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    runPredict();
  });

  socSlider?.addEventListener("input", syncSocLabel);
  modelSelect?.addEventListener("change", () => {
    renderEvaluationCharts(mlStatus, modelSelect.value);
    runPredict();
  });

  retrainBtn?.addEventListener("click", async () => {
    retrainBtn.disabled = true;
    retrainBtn.textContent = "Training…";
    try {
      const fresh = await window.SmartRide.apiRequest("/api/range/ml/train", {
        method: "POST",
        body: JSON.stringify({ regenerate_dataset: false }),
      });
      mlStatus = fresh;
      updateMetricsTable(mlStatus);
      renderEvaluationCharts(mlStatus, modelSelect.value);
      await runPredict();
      window.SmartRide.showToast("All 3 models retrained & saved via joblib.");
    } catch (err) {
      window.SmartRide.showToast(err.message, "error");
    } finally {
      retrainBtn.disabled = false;
      retrainBtn.textContent = "Retrain Models";
    }
  });

  syncSocLabel();
  renderPrediction(lastPred);
  renderEvaluationCharts(mlStatus, modelSelect.value);
});
