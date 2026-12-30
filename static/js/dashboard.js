/** Dashboard charts (DEMO DATA) powered by Plotly.js. */
window.SmartRide.onReady(() => {
  const data = window.SMARTRIDE_DASHBOARD_DATA;
  if (!data || !Array.isArray(data.telemetry) || data.telemetry.length === 0) return;

  const profile = data.profile || {};
  const distUnit = profile.preferred_unit || "km";
  const tempUnit = profile.temp_unit || "C";
  const variantScale = Number(profile.battery_variant_kwh || 2.9) <= 3.1 ? 1.0 : 3.7 / 2.9;

  const dates = data.telemetry.map((d) => d.recorded_date.slice(5));
  const ranges = data.telemetry.map((d) =>
    Number(window.SmartRide.formatDist(d.predicted_range_km * variantScale, distUnit))
  );
  const eff = data.telemetry.map((d) => d.efficiency_wh_km);
  const temps = data.telemetry.map((d) =>
    d.battery_temp_c !== null ? Number(window.SmartRide.formatTemp(d.battery_temp_c, tempUnit)) : null
  );
  const soh = data.telemetry.map((d) => d.soh_pct);

  // 1. Predicted Range & Energy Efficiency
  window.SmartRide.renderChart(
    "dashboardRangeChart",
    [
      {
        x: dates,
        y: ranges,
        name: `Pred. Range (${distUnit})`,
        type: "scatter",
        mode: "lines+markers",
        line: { color: "#f5f5f5", width: 2, shape: "spline" },
        marker: { size: 5, color: "#f5f5f5" },
        fill: "tozeroy",
        fillcolor: "rgba(255, 255, 255, 0.05)",
      },
      {
        x: dates,
        y: eff,
        name: "Efficiency (Wh/km)",
        type: "bar",
        yaxis: "y2",
        marker: { color: "rgba(255, 255, 255, 0.14)", line: { color: "rgba(255, 255, 255, 0.28)", width: 0.75 } },
      },
    ],
    {
      yaxis: {
        title: { text: distUnit, font: { size: 10, color: "#f5f5f5" } },
        gridcolor: "rgba(255, 255, 255, 0.06)",
      },
      yaxis2: {
        title: { text: "Wh/km", font: { size: 10, color: "#8a8a8a" } },
        overlaying: "y",
        side: "right",
        showgrid: false,
        range: [18, 42],
      },
      bargap: 0.45,
      margin: { t: 32, r: 50, b: 36, l: 46 },
    }
  );

  // 2. Battery SoH & Temperature Trend
  window.SmartRide.renderChart(
    "dashboardBatteryChart",
    [
      {
        x: dates,
        y: temps,
        name: `Pack Temp (°${tempUnit})`,
        type: "scatter",
        mode: "lines+markers",
        line: { color: "#f5f5f5", width: 2, shape: "spline" },
        marker: { size: 5, color: "#f5f5f5" },
      },
      {
        x: dates,
        y: soh,
        name: "Est. SoH (%)",
        type: "scatter",
        mode: "lines",
        yaxis: "y2",
        line: { color: "#8a8a8a", width: 1.8, dash: "dot" },
      },
    ],
    {
      yaxis: {
        title: { text: `°${tempUnit}`, font: { size: 10, color: "#f5f5f5" } },
        gridcolor: "rgba(255, 255, 255, 0.06)",
      },
      yaxis2: {
        title: { text: "SoH %", font: { size: 10, color: "#8a8a8a" } },
        overlaying: "y",
        side: "right",
        showgrid: false,
        range: [94, 98.5],
      },
      margin: { t: 32, r: 52, b: 36, l: 46 },
    }
  );

  // 3. Riding Mode Distribution Donut
  const modeCounts = {};
  data.telemetry.forEach((row) => {
    modeCounts[row.dominant_mode] = (modeCounts[row.dominant_mode] || 0) + 1;
  });
  const modeColors = {
    SmartEco: "#f5f5f5",
    Eco: "#bdbdbd",
    Ride: "#8a8a8a",
    Sport: "#5a5a5a",
    Warp: "#333333",
  };
  const labels = Object.keys(modeCounts);
  const values = Object.values(modeCounts);

  window.SmartRide.renderChart(
    "dashboardModeChart",
    [
      {
        labels,
        values,
        type: "pie",
        hole: 0.64,
        textinfo: "label+percent",
        textfont: { color: "#f5f5f5", size: 10, family: "JetBrains Mono, monospace" },
        marker: {
          colors: labels.map((l) => modeColors[l] || "#a3a3a3"),
          line: { color: "#0f0f0f", width: 2 },
        },
      },
    ],
    {
      showlegend: false,
      margin: { t: 10, r: 10, b: 10, l: 10 },
    }
  );
});
