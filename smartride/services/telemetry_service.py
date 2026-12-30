"""Service layer aggregating SQLite demo telemetry for views and APIs."""

from smartride.db import get_db
from smartride.demo_data import RIDE_MODE_SPECS


def _rows_to_dicts(rows) -> list[dict]:
    return [dict(row) for row in rows]


def get_profile() -> dict:
    db = get_db()
    row = db.execute("SELECT * FROM scooter_profile WHERE id = 1").fetchone()
    return dict(row) if row else {}


def update_profile(payload: dict) -> dict:
    db = get_db()
    current = get_profile()

    allowed_modes = tuple(RIDE_MODE_SPECS.keys())
    preferred_mode = payload.get("preferred_mode", current["preferred_mode"])
    if preferred_mode not in allowed_modes:
        raise ValueError(f"Unsupported riding mode: {preferred_mode}")

    battery_variant = float(payload.get("battery_variant_kwh", current["battery_variant_kwh"]))
    if battery_variant not in (2.9, 3.7):
        raise ValueError("Battery variant must be either 2.9 or 3.7 kWh.")

    odometer_km = float(payload.get("odometer_km", current["odometer_km"]))
    if odometer_km < 0 or odometer_km > 250000:
        raise ValueError("Odometer must be between 0 and 250,000 km.")

    rider_weight_kg = float(payload.get("rider_weight_kg", current["rider_weight_kg"]))
    if rider_weight_kg < 30 or rider_weight_kg > 200:
        raise ValueError("Rider weight must be between 30 and 200 kg.")

    preferred_unit = payload.get("preferred_unit", current["preferred_unit"])
    if preferred_unit not in ("km", "mi"):
        raise ValueError("Distance unit must be 'km' or 'mi'.")

    temp_unit = payload.get("temp_unit", current["temp_unit"])
    if temp_unit not in ("C", "F"):
        raise ValueError("Temperature unit must be 'C' or 'F'.")

    nickname = str(payload.get("nickname", current["nickname"])).strip()[:60]
    if not nickname:
        raise ValueError("Scooter nickname cannot be empty.")

    city = str(payload.get("city", current["city"])).strip()[:60] or current["city"]

    db.execute(
        """
        UPDATE scooter_profile
        SET nickname = ?,
            battery_variant_kwh = ?,
            odometer_km = ?,
            city = ?,
            preferred_mode = ?,
            preferred_unit = ?,
            temp_unit = ?,
            rider_weight_kg = ?,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = 1
        """,
        (
            nickname,
            battery_variant,
            round(odometer_km, 1),
            city,
            preferred_mode,
            preferred_unit,
            temp_unit,
            round(rider_weight_kg, 1),
        ),
    )
    db.commit()
    return get_profile()


def get_telemetry_series(limit: int = 14) -> list[dict]:
    db = get_db()
    rows = db.execute(
        """
        SELECT * FROM telemetry_logs
        ORDER BY recorded_date DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return list(reversed(_rows_to_dicts(rows)))


def get_charging_sessions() -> list[dict]:
    db = get_db()
    rows = db.execute(
        "SELECT * FROM charging_sessions ORDER BY session_date DESC, start_time DESC"
    ).fetchall()
    return _rows_to_dicts(rows)


def get_battery_modules() -> list[dict]:
    db = get_db()
    rows = db.execute("SELECT * FROM battery_modules ORDER BY zone_label ASC").fetchall()
    return _rows_to_dicts(rows)


def get_maintenance_items() -> list[dict]:
    db = get_db()
    rows = db.execute(
        "SELECT * FROM maintenance_items ORDER BY health_score ASC, due_in_km ASC"
    ).fetchall()
    return _rows_to_dicts(rows)


def toggle_maintenance_ack(item_id: int, acknowledged: bool) -> dict | None:
    db = get_db()
    existing = db.execute(
        "SELECT * FROM maintenance_items WHERE id = ?", (item_id,)
    ).fetchone()
    if not existing:
        return None
    db.execute(
        "UPDATE maintenance_items SET acknowledged = ? WHERE id = ?",
        (1 if acknowledged else 0, item_id),
    )
    db.commit()
    updated = db.execute(
        "SELECT * FROM maintenance_items WHERE id = ?", (item_id,)
    ).fetchone()
    return dict(updated)


def get_insights(limit: int = 6) -> list[dict]:
    db = get_db()
    rows = db.execute(
        "SELECT * FROM ai_insights ORDER BY id ASC LIMIT ?", (limit,)
    ).fetchall()
    return _rows_to_dicts(rows)


def get_dashboard_summary() -> dict:
    profile = get_profile()
    telemetry = get_telemetry_series(14)
    maintenance = get_maintenance_items()
    insights = get_insights(4)

    latest = telemetry[-1] if telemetry else None
    previous = telemetry[-2] if len(telemetry) >= 2 else latest

    avg_maintenance_score = (
        round(sum(item["health_score"] for item in maintenance) / len(maintenance))
        if maintenance
        else 0
    )
    high_priority_count = sum(
        1 for item in maintenance if item["severity"] in ("high", "medium") and not item["acknowledged"]
    )
    total_distance_14d = round(sum(row["distance_km"] for row in telemetry), 1)
    avg_efficiency = (
        round(sum(row["efficiency_wh_km"] for row in telemetry) / len(telemetry), 1)
        if telemetry
        else 0.0
    )
    regen_vals = [row["regen_pct"] for row in telemetry if row["regen_pct"] is not None]
    avg_regen = round(sum(regen_vals) / len(regen_vals), 1) if regen_vals else 0.0

    battery_temp_c = latest["battery_temp_c"] if latest else None
    temp_available = battery_temp_c is not None

    if avg_maintenance_score >= 85 and high_priority_count == 0:
        maintenance_label = "Optimal"
        maintenance_status = "optimal"
    elif high_priority_count >= 1:
        maintenance_label = "Attention Needed"
        maintenance_status = "warning"
    else:
        maintenance_label = "Healthy"
        maintenance_status = "good"

    # Scale predicted range relative to the 2.9 kWh demo baseline when user switches to 3.7 kWh in Settings
    variant_scale = 1.0 if float(profile.get("battery_variant_kwh", 2.9)) <= 3.1 else (3.7 / 2.9)
    pred_raw = latest["predicted_range_km"] if (latest and latest["predicted_range_km"] is not None) else 0
    predicted_range = round(pred_raw * variant_scale)

    return {
        "profile": profile,
        "latest": latest,
        "previous": previous,
        "telemetry": telemetry,
        "insights": insights,
        "metrics": {
            "soh_pct": latest["soh_pct"] if latest else None,
            "soc_pct": latest["soc_pct"] if latest else None,
            "predicted_range_km": predicted_range,
            "battery_temp_c": battery_temp_c,
            "battery_temp_available": temp_available,
            "maintenance_score": avg_maintenance_score,
            "maintenance_label": maintenance_label,
            "maintenance_status": maintenance_status,
            "open_maintenance_alerts": high_priority_count,
            "distance_14d_km": total_distance_14d,
            "avg_efficiency_wh_km": avg_efficiency,
            "avg_regen_pct": avg_regen,
        },
        "data_source": "DEMO DATA — Not connected to Ather servers",
    }


def calculate_range_estimate(params: dict) -> dict:
    """Deterministic Phase 1 physics-inspired range preview (non-ML demo model)."""
    profile = get_profile()
    variant = float(params.get("battery_variant_kwh", profile.get("battery_variant_kwh", 2.9)))
    if variant not in (2.9, 3.7):
        variant = 2.9

    mode = params.get("mode", profile.get("preferred_mode", "SmartEco"))
    if mode not in RIDE_MODE_SPECS:
        mode = "SmartEco"

    soc_pct = max(5.0, min(100.0, float(params.get("soc_pct", 81.0))))
    rider_weight_kg = max(40.0, min(180.0, float(params.get("rider_weight_kg", profile.get("rider_weight_kg", 72.0)))))
    pillion = bool(params.get("pillion", False))
    ambient_temp_c = max(5.0, min(50.0, float(params.get("ambient_temp_c", 28.0))))
    terrain = params.get("terrain", "flat")
    traffic = params.get("traffic", "moderate")
    regen_level = params.get("regen_level", "standard")
    soh_pct = max(70.0, min(100.0, float(params.get("soh_pct", 96.3))))

    spec = RIDE_MODE_SPECS[mode]
    full_range_km = spec["base_range_3_7"] if variant >= 3.5 else spec["base_range_2_9"]

    total_payload = rider_weight_kg + (60.0 if pillion else 0.0)
    weight_delta = max(-0.04, min(0.22, (total_payload - 75.0) * 0.0019))
    weight_factor = 1.0 - weight_delta

    terrain_factors = {"flat": 1.0, "rolling": 0.92, "hilly": 0.80}
    terrain_factor = terrain_factors.get(terrain, 1.0)

    traffic_factors = {"light": 1.04, "moderate": 0.96, "heavy": 0.89}
    traffic_factor = traffic_factors.get(traffic, 0.96)

    # Optimal lithium operating band ~22-34 °C
    if 22 <= ambient_temp_c <= 34:
        temp_factor = 1.0
    elif ambient_temp_c < 22:
        temp_factor = max(0.84, 1.0 - (22 - ambient_temp_c) * 0.009)
    else:
        temp_factor = max(0.88, 1.0 - (ambient_temp_c - 34) * 0.007)

    regen_factors = {"low": 0.97, "standard": 1.0, "high": 1.05}
    regen_factor = regen_factors.get(regen_level, 1.0)

    soh_factor = soh_pct / 100.0
    soc_factor = soc_pct / 100.0

    estimated_km = (
        full_range_km
        * soc_factor
        * soh_factor
        * weight_factor
        * terrain_factor
        * traffic_factor
        * temp_factor
        * regen_factor
    )
    estimated_km = round(max(1.0, estimated_km), 1)
    energy_available_kwh = round(variant * soc_factor * soh_factor, 2)
    effective_wh_per_km = round((energy_available_kwh * 1000) / estimated_km, 1)

    # Reserve margin +/- 8%
    low_km = round(estimated_km * 0.92, 1)
    high_km = round(estimated_km * 1.07, 1)

    # Factor breakdown impacts (km gained/lost relative to neutral full-baseline scaled to current SoC & SoH)
    base_scaled = full_range_km * soc_factor * soh_factor
    impacts = [
        {"factor": "Payload", "delta_km": round(base_scaled * (weight_factor - 1.0), 1)},
        {"factor": "Terrain", "delta_km": round(base_scaled * (terrain_factor - 1.0), 1)},
        {"factor": "Traffic", "delta_km": round(base_scaled * (traffic_factor - 1.0), 1)},
        {"factor": "Temperature", "delta_km": round(base_scaled * (temp_factor - 1.0), 1)},
        {"factor": "MagicTwist Regen", "delta_km": round(base_scaled * (regen_factor - 1.0), 1)},
    ]

    mode_comparison = []
    for m_key, m_spec in RIDE_MODE_SPECS.items():
        m_full = m_spec["base_range_3_7"] if variant >= 3.5 else m_spec["base_range_2_9"]
        m_est = round(
            max(
                1.0,
                m_full
                * soc_factor
                * soh_factor
                * weight_factor
                * terrain_factor
                * traffic_factor
                * temp_factor
                * regen_factor,
            ),
            1,
        )
        mode_comparison.append(
            {
                "mode": m_key,
                "estimated_km": m_est,
                "color": m_spec["color"],
                "selected": m_key == mode,
            }
        )

    return {
        "estimated_range_km": estimated_km,
        "confidence_low_km": low_km,
        "confidence_high_km": high_km,
        "baseline_km": round(base_scaled, 1),
        "energy_available_kwh": energy_available_kwh,
        "effective_wh_per_km": effective_wh_per_km,
        "mode": mode,
        "battery_variant_kwh": variant,
        "impacts": impacts,
        "mode_comparison": mode_comparison,
        "model_note": "DEMO CALCULATION — Phase 1 deterministic heuristic, not a trained ML model.",
    }
