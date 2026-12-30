/** Settings persistence and demo database reset handler. */
document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("settingsForm");
  const saveBtn = document.getElementById("saveSettingsBtn");
  const statusEl = document.getElementById("settingsStatus");
  const resetBtn = document.getElementById("resetDemoBtn");

  form?.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!form.reportValidity()) return;

    const payload = {
      nickname: document.getElementById("nickname").value.trim(),
      city: document.getElementById("city").value.trim(),
      battery_variant_kwh: Number(document.getElementById("batteryVariant").value),
      preferred_mode: document.getElementById("preferredMode").value,
      odometer_km: Number(document.getElementById("odometerKm").value),
      rider_weight_kg: Number(document.getElementById("riderWeightKg").value),
      preferred_unit: document.getElementById("preferredUnit").value,
      temp_unit: document.getElementById("tempUnit").value,
    };

    saveBtn.disabled = true;
    saveBtn.textContent = "Saving…";
    try {
      await window.SmartRide.apiRequest("/api/settings/profile", {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      if (statusEl) statusEl.textContent = "Saved to local SQLite demo profile.";
      window.SmartRide.showToast("Demo scooter profile updated.");
    } catch (err) {
      if (statusEl) statusEl.textContent = err.message;
      window.SmartRide.showToast(err.message, "error");
    } finally {
      saveBtn.disabled = false;
      saveBtn.textContent = "Save Preferences";
    }
  });

  resetBtn?.addEventListener("click", async () => {
    const confirmed = window.confirm(
      "Reset all Phase 1 DEMO DATA (profile, maintenance notes, and assistant chat) back to defaults?"
    );
    if (!confirmed) return;

    resetBtn.disabled = true;
    resetBtn.textContent = "Resetting…";
    try {
      await window.SmartRide.apiRequest("/api/settings/reset-demo", { method: "POST" });
      window.SmartRide.showToast("Demo database reset. Reloading…");
      window.setTimeout(() => window.location.reload(), 650);
    } catch (err) {
      window.SmartRide.showToast(err.message, "error");
      resetBtn.disabled = false;
      resetBtn.textContent = "Reset Demo Data";
    }
  });
});
