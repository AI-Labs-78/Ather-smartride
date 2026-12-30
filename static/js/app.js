/**
 * Shared client utilities for Ather SmartRide (Phase 1).
 * Handles responsive sidebar drawer, toast alerts, JSON fetch wrapper,
 * and shared Plotly.js dark automotive styling.
 */
(function () {
  const PLOTLY_CONFIG = {
    responsive: true,
    displayModeBar: false,
  };

  function getBaseLayout(overrides = {}) {
    return Object.assign(
      {
        paper_bgcolor: "rgba(0,0,0,0)",
        plot_bgcolor: "rgba(0,0,0,0)",
        font: {
          family: "JetBrains Mono, Inter, system-ui, sans-serif",
          color: "#8a8a8a",
          size: 11,
        },
        margin: { t: 28, r: 20, b: 42, l: 48 },
        xaxis: {
          gridcolor: "rgba(255, 255, 255, 0.06)",
          linecolor: "rgba(255, 255, 255, 0.12)",
          zerolinecolor: "rgba(255, 255, 255, 0.16)",
          tickfont: { color: "#787878", size: 10 },
        },
        yaxis: {
          gridcolor: "rgba(255, 255, 255, 0.06)",
          linecolor: "rgba(255, 255, 255, 0.12)",
          zerolinecolor: "rgba(255, 255, 255, 0.16)",
          tickfont: { color: "#787878", size: 10 },
        },
        legend: {
          orientation: "h",
          y: 1.16,
          x: 0,
          font: { color: "#a3a3a3", size: 10 },
        },
        hoverlabel: {
          bgcolor: "#0f0f0f",
          bordercolor: "rgba(255, 255, 255, 0.35)",
          font: { color: "#f5f5f5", family: "JetBrains Mono, monospace", size: 11 },
        },
      },
      overrides
    );
  }

  function renderChart(containerId, traces, layoutOverrides = {}) {
    const el = document.getElementById(containerId);
    if (!el) return;

    if (typeof window.Plotly === "undefined") {
      el.innerHTML =
        '<div class="chart-fallback">Plotly.js could not be loaded (check network access for CDN). Data remains available in page cards and tables.</div>';
      return;
    }

    el.innerHTML = "";
    const layout = getBaseLayout(layoutOverrides);
    window.Plotly.newPlot(el, traces, layout, PLOTLY_CONFIG);
  }

  function showToast(message, type = "info") {
    const container = document.getElementById("toastContainer");
    if (!container) return;
    const toast = document.createElement("div");
    toast.className = `toast ${type === "error" ? "toast-error" : ""}`;
    toast.textContent = message;
    container.appendChild(toast);
    window.setTimeout(() => {
      toast.style.opacity = "0";
      toast.style.transform = "translateY(6px)";
      window.setTimeout(() => toast.remove(), 220);
    }, 3400);
  }

  async function apiRequest(url, options = {}) {
    const config = Object.assign(
      {
        headers: { "Content-Type": "application/json" },
      },
      options
    );
    const response = await fetch(url, config);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.error || `Request failed (${response.status})`);
    }
    return data;
  }

  function initSidebarDrawer() {
    const sidebar = document.getElementById("sidebar");
    const toggle = document.getElementById("sidebarToggle");
    const closeBtn = document.getElementById("sidebarClose");
    const backdrop = document.getElementById("sidebarBackdrop");
    if (!sidebar) return;

    function setOpen(open) {
      sidebar.classList.toggle("open", open);
      if (backdrop) backdrop.classList.toggle("open", open);
      if (toggle) toggle.setAttribute("aria-expanded", String(open));
    }

    toggle?.addEventListener("click", () => setOpen(!sidebar.classList.contains("open")));
    closeBtn?.addEventListener("click", () => setOpen(false));
    backdrop?.addEventListener("click", () => setOpen(false));
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") setOpen(false);
    });
  }

  function formatTemp(valueC, unit) {
    if (valueC === null || valueC === undefined) return null;
    return unit === "F" ? Number((valueC * 9) / 5 + 32).toFixed(1) : Number(valueC).toFixed(1);
  }

  function formatDist(valueKm, unit) {
    if (valueKm === null || valueKm === undefined) return null;
    return unit === "mi" ? Number(valueKm * 0.621371).toFixed(1) : Number(valueKm).toFixed(1);
  }

  document.addEventListener("DOMContentLoaded", initSidebarDrawer);

  window.SmartRide = {
    renderChart,
    showToast,
    apiRequest,
    formatTemp,
    formatDist,
    onReady(callback) {
      const start = () => {
        if (typeof window.Plotly !== "undefined") {
          callback();
        } else {
          window.setTimeout(callback, 120);
        }
      };
      if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", start);
      } else {
        start();
      }
    },
  };
})();
