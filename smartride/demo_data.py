"""Realistic, clearly labeled DEMO DATA for the Ather 450X (4th Gen) scooter.

All values in this module are synthetic sample readings created for Phase 1
UI/architecture validation. They are NOT retrieved from Ather servers or a
live scooter.
"""

from datetime import datetime, timedelta

SCOOTER_PROFILE_DEFAULT = {
    "nickname": "Ather 450X 2.9 kWh — Demo Unit",
    "model_name": "Ather 450X (4th Gen)",
    "battery_variant_kwh": 2.9,
    "motor_peak_kw": 6.4,
    "peak_torque_nm": 26.0,
    "odometer_km": 6842.5,
    "purchase_year": 2025,
    "city": "Bengaluru",
    "preferred_mode": "SmartEco",
    "preferred_unit": "km",
    "temp_unit": "C",
    "rider_weight_kg": 72,
    "software_label": "AtherStack Demo Build (4th Gen · Not Connected)",
    "connection_status": "Offline — Demo Data Only",
    "is_demo": 1,
}

# Realistic riding mode efficiency factors (demo baselines for 2.9 kWh / 3.7 kWh packs)
RIDE_MODE_SPECS = {
    "SmartEco": {
        "label": "SmartEco",
        "base_range_3_7": 132,
        "base_range_2_9": 104,
        "avg_speed_kmph": 34,
        "wh_per_km": 28.0,
        "color": "#14b8a6",
        "description": "Adaptive efficiency balancing city pace with range preservation.",
    },
    "Eco": {
        "label": "Eco",
        "base_range_3_7": 126,
        "base_range_2_9": 99,
        "avg_speed_kmph": 32,
        "wh_per_km": 29.4,
        "color": "#2dd4bf",
        "description": "Steady throttle mapping tuned for maximum predictable mileage.",
    },
    "Ride": {
        "label": "Ride",
        "base_range_3_7": 110,
        "base_range_2_9": 86,
        "avg_speed_kmph": 44,
        "wh_per_km": 33.6,
        "color": "#00e5ff",
        "description": "Everyday balanced acceleration suitable for mixed urban traffic.",
    },
    "Sport": {
        "label": "Sport",
        "base_range_3_7": 94,
        "base_range_2_9": 74,
        "avg_speed_kmph": 54,
        "wh_per_km": 39.4,
        "color": "#38bdf8",
        "description": "Crisp overtakes and higher peak power draw on open roads.",
    },
    "Warp": {
        "label": "Warp",
        "base_range_3_7": 82,
        "base_range_2_9": 64,
        "avg_speed_kmph": 62,
        "wh_per_km": 45.1,
        "color": "#f59e0b",
        "description": "Full 6.4 kW PMSM output for rapid acceleration bursts.",
    },
}


def build_demo_telemetry(days: int = 14) -> list[dict]:
    """Generate deterministic daily demo telemetry rows ending today."""
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    pattern = [
        (38.4, 84, 96.6, 30.8, 28.4, 18.2, "SmartEco", 78),
        (42.1, 78, 96.6, 31.6, 29.1, 17.5, "Ride", 75),
        (29.6, 88, 96.5, 29.4, 27.6, 19.8, "SmartEco", 82),
        (51.2, 69, 96.5, 33.2, 33.4, 14.1, "Sport", 66),
        (34.8, 82, 96.5, 30.1, 28.9, 17.9, "Eco", 77),
        (22.5, 91, 96.5, 28.5, 26.8, 21.0, "SmartEco", 85),
        (46.0, 74, 96.4, 32.4, 31.2, 15.8, "Ride", 71),
        (36.3, 80, 96.4, 30.9, 28.7, 18.6, "SmartEco", 76),
        (49.5, 72, 96.4, 34.1, 34.8, 13.4, "Warp", 63),
        (31.0, 86, 96.4, 29.8, 27.9, 19.2, "SmartEco", 81),
        (40.7, 79, 96.3, 31.5, 29.5, 17.2, "Ride", 74),
        (27.8, 89, 96.3, 29.1, 27.2, 20.4, "Eco", 83),
        (44.2, 76, 96.3, 32.0, 30.1, 16.5, "SmartEco", 74),
        (35.6, 81, 96.3, 31.2, 28.5, 18.9, "SmartEco", 77),
    ]
    rows = []
    for idx in range(days):
        dt = today - timedelta(days=(days - 1 - idx))
        dist, soc, soh, temp_c, wh_km, regen, mode, pred_range = pattern[idx % len(pattern)]
        rows.append(
            {
                "recorded_date": dt.strftime("%Y-%m-%d"),
                "distance_km": dist,
                "soc_pct": soc,
                "soh_pct": soh,
                "battery_temp_c": temp_c,
                "efficiency_wh_km": wh_km,
                "regen_pct": regen,
                "dominant_mode": mode,
                "predicted_range_km": pred_range,
                "is_demo": 1,
            }
        )
    return rows


def build_demo_charging_sessions() -> list[dict]:
    """Generate recent demo charging session entries."""
    now = datetime.now()
    entries = [
        (0, "21:15", "Ather Duo Home (Demo)", "AC Slow", 24, 81, 1.77, 140, 31.4),
        (2, "19:40", "Ather Grid — Indiranagar (Demo)", "DC Fast", 18, 80, 1.89, 55, 36.2),
        (4, "22:05", "Ather Duo Home (Demo)", "AC Slow", 31, 90, 1.83, 148, 29.9),
        (6, "13:20", "Ather Grid — Koramangala (Demo)", "DC Fast", 22, 78, 1.71, 50, 37.5),
        (8, "21:50", "Ather Duo Home (Demo)", "AC Slow", 19, 85, 2.05, 164, 30.6),
        (11, "20:10", "Ather Duo Home (Demo)", "AC Slow", 27, 80, 1.65, 132, 29.4),
    ]
    rows = []
    for days_ago, start_time, location, charger_type, start_soc, end_soc, energy, duration, peak_temp in entries:
        dt = (now - timedelta(days=days_ago)).strftime("%Y-%m-%d")
        rows.append(
            {
                "session_date": dt,
                "start_time": start_time,
                "location": location,
                "charger_type": charger_type,
                "start_soc": start_soc,
                "end_soc": end_soc,
                "energy_kwh": energy,
                "duration_min": duration,
                "peak_temp_c": peak_temp,
                "is_demo": 1,
            }
        )
    return rows


def build_demo_battery_modules() -> list[dict]:
    """Generate simulated thermal and voltage snapshot across 6 logical pack zones."""
    return [
        {"zone_label": "Module A1", "voltage_v": 4.02, "temp_c": 30.4, "delta_mv": 6, "health_pct": 96.5},
        {"zone_label": "Module A2", "voltage_v": 4.01, "temp_c": 31.1, "delta_mv": 9, "health_pct": 96.3},
        {"zone_label": "Module B1", "voltage_v": 4.02, "temp_c": 31.6, "delta_mv": 8, "health_pct": 96.2},
        {"zone_label": "Module B2", "voltage_v": 4.01, "temp_c": 31.9, "delta_mv": 11, "health_pct": 96.1},
        {"zone_label": "Module C1", "voltage_v": 4.02, "temp_c": 30.9, "delta_mv": 7, "health_pct": 96.4},
        {"zone_label": "Module C2", "voltage_v": 4.02, "temp_c": 30.6, "delta_mv": 5, "health_pct": 96.5},
    ]


def build_demo_maintenance_items() -> list[dict]:
    """Generate realistic Ather 450X component maintenance estimates (DEMO DATA)."""
    return [
        {
            "component": "Drive Belt & Tension",
            "category": "Drivetrain",
            "health_score": 88,
            "status": "Good",
            "due_in_km": 3150,
            "last_checked_km": 5000,
            "interval_km": 5000,
            "recommended_action": "Visual tooth inspection and tension check at next 10,000 km service.",
            "severity": "low",
        },
        {
            "component": "Front & Rear Brake Pads",
            "category": "Braking",
            "health_score": 74,
            "status": "Monitor",
            "due_in_km": 1150,
            "last_checked_km": 5000,
            "interval_km": 4000,
            "recommended_action": "Inspect pad thickness closely; heavy city stops accelerate front wear.",
            "severity": "medium",
        },
        {
            "component": "Tyre Tread & Pressure (12\" Alloys)",
            "category": "Chassis",
            "health_score": 79,
            "status": "Good",
            "due_in_km": 2200,
            "last_checked_km": 6200,
            "interval_km": 1000,
            "recommended_action": "Verify cold PSI weekly (30 PSI front / 32 PSI rear typical demo target).",
            "severity": "low",
        },
        {
            "component": "Battery Cooling & Thermal Path",
            "category": "Battery",
            "health_score": 95,
            "status": "Optimal",
            "due_in_km": 8150,
            "last_checked_km": 5000,
            "interval_km": 10000,
            "recommended_action": "No anomaly detected in sample thermal curves; keep air vents unobstructed.",
            "severity": "low",
        },
        {
            "component": "Fork Seals & Suspension",
            "category": "Chassis",
            "health_score": 91,
            "status": "Optimal",
            "due_in_km": 5400,
            "last_checked_km": 5000,
            "interval_km": 10000,
            "recommended_action": "Sample damping profile steady. Inspect after monsoon riding.",
            "severity": "low",
        },
        {
            "component": "Brake Fluid & Caliper Service",
            "category": "Braking",
            "health_score": 68,
            "status": "Schedule Soon",
            "due_in_km": 650,
            "last_checked_km": 2500,
            "interval_km": 5000,
            "recommended_action": "Recommended brake fluid flush check in demo maintenance timeline.",
            "severity": "high",
        },
        {
            "component": "Belt Sprocket & Bearings",
            "category": "Drivetrain",
            "health_score": 90,
            "status": "Optimal",
            "due_in_km": 4800,
            "last_checked_km": 5000,
            "interval_km": 10000,
            "recommended_action": "Clean road dust periodically; avoid high-pressure wash directly on bearings.",
            "severity": "low",
        },
    ]


def build_demo_insights() -> list[dict]:
    """Generate recent rule-based / demo AI insights displayed on the dashboard."""
    now = datetime.now()
    return [
        {
            "title": "Regeneration recovery trending +6.2%",
            "category": "Efficiency",
            "severity": "positive",
            "summary": "Demo SmartEco commute logs show stronger MagicTwist energy recapture in stop-and-go segments, extending estimated urban range by ~5 km.",
            "created_at": (now - timedelta(hours=3)).strftime("%Y-%m-%d %H:%M"),
        },
        {
            "title": "Brake fluid inspection approaching",
            "category": "Maintenance",
            "severity": "warning",
            "summary": "Based on the synthetic odometer (6,842.5 km), front brake pad wear and brake fluid service fall within the next 650–1,150 km window.",
            "created_at": (now - timedelta(hours=11)).strftime("%Y-%m-%d %H:%M"),
        },
        {
            "title": "Fast-charge temperature spike monitored",
            "category": "Battery",
            "severity": "info",
            "summary": "Two sample DC fast-charge sessions reached 36.2–37.5 °C. Prioritizing AC home charging to 80–85% SoC helps preserve long-term lithium cell health.",
            "created_at": (now - timedelta(days=1, hours=4)).strftime("%Y-%m-%d %H:%M"),
        },
        {
            "title": "Predicted range steady in Bengaluru urban profile",
            "category": "Range",
            "severity": "positive",
            "summary": "Average demo efficiency of 28.5 Wh/km yields ~77 km remaining at 81% SoC in SmartEco mode on the 2.9 kWh pack.",
            "created_at": (now - timedelta(days=2, hours=2)).strftime("%Y-%m-%d %H:%M"),
        },
    ]


INITIAL_ASSISTANT_MESSAGES = [
    {
        "role": "assistant",
        "content": (
            "Welcome to **Ather SmartRide Assistant** (Phase 1 Demo Preview). "
            "I am currently running on a local, deterministic rule-based engine using clearly labeled **DEMO DATA** "
            "for your Ather 450X (4th Gen) profile — not connected to Ather servers or a live LLM yet.\n\n"
            "Try asking about **battery health**, **current range**, **charging habits**, **maintenance alerts**, or **riding mode tips**."
        ),
        "source_tag": "Demo Rule Engine",
    }
]
