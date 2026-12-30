"""Phase 2 AI Scooter Assistant service for Ather SmartRide.

Integrates Google Gemini API (via environment variable `GEMINI_API_KEY`) with:
- Grounded scooter context assembled from SQLite records
- Multi-turn session conversation memory
- Explicit separation of stored DEMO records, calculated estimates, and missing info
- Strict safety guardrails (no definitive battery safety diagnosis, no hardware commands)
- Data-aware local fallback analyzer when Gemini is unconfigured or explicitly selected
"""

import json
from typing import Any

from flask import current_app

from smartride.db import get_db
from smartride.demo_data import RIDE_MODE_SPECS
from smartride.services.gemini_client import GeminiClient, GeminiError
from smartride.services.telemetry_service import (
    get_battery_modules,
    get_charging_sessions,
    get_dashboard_summary,
    get_insights,
    get_maintenance_items,
    get_telemetry_series,
)

DEFAULT_SESSION_ID = "default"

SYSTEM_INSTRUCTION = """You are **Ather SmartRide Assistant**, a knowledgeable, safety-conscious EV assistant built specifically for **Ather 450X (4th Generation)** electric scooter owners.

Your scope includes:
- Ather 450X (4th Gen) technical reference: 2.9 kWh / 3.7 kWh Li-ion battery options, 6.4 kW peak PMSM motor, 26 Nm torque, 12-inch alloy wheels, belt drive, front/rear disc brakes, IP67-rated battery pack, riding modes (SmartEco, Eco, Ride, Sport, Warp), MagicTwist regenerative braking, and Ather Duo / Ather Grid charging.
- Battery care, charging habits, range & Wh/km efficiency explanations, and general maintenance guidance.
- Interpreting the scooter context JSON supplied with every request (14-day logs, thermal curves, charging sessions, module balance snapshot, and maintenance items).

MANDATORY RULES (never violate):
1. **Truthfulness & Provenance:** Every stored telemetry reading provided below is currently **DEMO DATA** stored locally in SQLite — this app is **NOT connected to Ather servers** or a live scooter. Whenever citing data, clearly distinguish:
   - **Stored demo records** (rows present in the local SQLite log),
   - **Calculated estimates** (averages, trends, predicted range, health scores), and
   - **Missing / unavailable data** (live BMS readings, live cloud telemetry, odometer sync, or any `null`/absent sensors).
   Never invent live scooter readings or pretend a demo value is live telemetry.
2. **Battery Safety:** Never issue a definitive battery safety diagnosis (e.g., never declare a battery "100% safe to ride/charge" or diagnose internal short circuits/thermal runaway remotely). If the user describes physical damage, swelling, smoke, unusual odor, liquid leak, severe heat, sudden power cut, or dashboard battery fault warnings, clearly advise stopping use/charging, keeping distance in a ventilated area, and contacting an **authorized Ather Service Center** immediately.
3. **No Hardware Control:** Never generate commands, API calls, CAN-bus frames, scripts, firmware modifications, or instructions to operate, bypass, unlock, or override vehicle hardware, BMS, charger interlocks, or safety limits. Politely refuse if asked.
4. **Formatting:** Respond in crisp, scannable **Markdown** using short headings, bullet points, bold highlights, and compact tables where helpful. Keep answers practical and tailored to the user's Ather 450X context."""


def _make_gemini_client() -> GeminiClient:
    return GeminiClient(
        api_key=current_app.config.get("GEMINI_API_KEY", ""),
        model=current_app.config.get("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        api_base=current_app.config.get(
            "GEMINI_API_BASE",
            "https://generativelanguage.googleapis.com/v1beta/models",
        ),
        timeout_seconds=int(current_app.config.get("GEMINI_TIMEOUT_SECONDS", 25)),
    )


def get_assistant_status(session_id: str = DEFAULT_SESSION_ID) -> dict[str, Any]:
    """Return safe assistant configuration status (never exposes the API key)."""
    client = _make_gemini_client()
    db = get_db()
    count_row = db.execute(
        "SELECT COUNT(*) AS cnt FROM assistant_messages WHERE session_id = ?",
        (session_id,),
    ).fetchone()
    return {
        "gemini_configured": client.is_configured,
        "model": client.model,
        "active_mode": "gemini" if client.is_configured else "local_fallback",
        "connected_to_ather": False,
        "data_label": "DEMO DATA (Local SQLite)",
        "history_count": int(count_row["cnt"]) if count_row else 0,
        "setup_hint": (
            None
            if client.is_configured
            else "Copy .env.example to .env and set GEMINI_API_KEY to enable live Gemini responses."
        ),
    }


def get_messages(session_id: str = DEFAULT_SESSION_ID) -> list[dict[str, Any]]:
    db = get_db()
    rows = db.execute(
        """
        SELECT id, session_id, role, content, source_tag, mode, created_at
        FROM assistant_messages
        WHERE session_id = ?
        ORDER BY id ASC
        """,
        (session_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def clear_messages(session_id: str = DEFAULT_SESSION_ID) -> list[dict[str, Any]]:
    db = get_db()
    db.execute("DELETE FROM assistant_messages WHERE session_id = ?", (session_id,))
    client = _make_gemini_client()
    if client.is_configured:
        welcome = (
            "Conversation cleared. **Gemini AI** is ready with your Ather 450X (4th Gen) "
            "**DEMO DATA** context.\n\n"
            "Try asking:\n"
            "- *Is my battery performance normal?*\n"
            "- *How can I improve my riding range?*\n"
            "- *What does my battery temperature trend indicate?*\n"
            "- *When might I need maintenance?*\n"
            "- *Explain my recent energy consumption.*"
        )
        source_tag = f"Gemini Assistant · {client.model}"
        mode = "gemini"
    else:
        welcome = (
            "Conversation cleared. `GEMINI_API_KEY` is not set, so I'm answering using the "
            "**Local Demo Analyzer** grounded in your SQLite **DEMO DATA** records.\n\n"
            "Ask about **battery performance**, **temperature trend**, **energy consumption**, "
            "**range tips**, **charging habits**, or **maintenance timing**."
        )
        source_tag = "Local Demo Analyzer (No API Key)"
        mode = "local_fallback"

    db.execute(
        """
        INSERT INTO assistant_messages (session_id, role, content, source_tag, mode)
        VALUES (?, 'assistant', ?, ?, ?)
        """,
        (session_id, welcome, source_tag, mode),
    )
    db.commit()
    return get_messages(session_id)


def build_scooter_context() -> dict[str, Any]:
    """Assemble structured, provenance-tagged scooter context from SQLite."""
    summary = get_dashboard_summary()
    profile = summary["profile"]
    telemetry = get_telemetry_series(14)
    modules = get_battery_modules()
    sessions = get_charging_sessions()
    maintenance = get_maintenance_items()
    insights = get_insights(4)

    temps = [r["battery_temp_c"] for r in telemetry if r.get("battery_temp_c") is not None]
    effs = [r["efficiency_wh_km"] for r in telemetry if r.get("efficiency_wh_km") is not None]
    regens = [r["regen_pct"] for r in telemetry if r.get("regen_pct") is not None]
    dists = [r["distance_km"] for r in telemetry if r.get("distance_km") is not None]
    sohs = [r["soh_pct"] for r in telemetry if r.get("soh_pct") is not None]

    # Temperature trend: compare first half vs second half
    temp_trend = "Unavailable"
    if len(temps) >= 4:
        mid = len(temps) // 2
        first_avg = sum(temps[:mid]) / mid
        second_avg = sum(temps[mid:]) / (len(temps) - mid)
        diff = round(second_avg - first_avg, 2)
        if diff > 0.6:
            temp_trend = f"Slightly rising (+{diff} °C between earlier and recent logs)"
        elif diff < -0.6:
            temp_trend = f"Slightly cooling ({diff} °C between earlier and recent logs)"
        else:
            temp_trend = f"Stable (delta {diff:+.2f} °C across 14-day window)"

    # Efficiency by dominant mode
    mode_eff: dict[str, list[float]] = {}
    for row in telemetry:
        mode_eff.setdefault(row["dominant_mode"], []).append(row["efficiency_wh_km"])
    avg_eff_by_mode = {
        mode: round(sum(vals) / len(vals), 1) for mode, vals in mode_eff.items()
    }

    # Charging split
    dc_sessions = [s for s in sessions if s["charger_type"] == "DC Fast"]
    ac_sessions = [s for s in sessions if s["charger_type"] != "DC Fast"]
    dc_peaks = [s["peak_temp_c"] for s in dc_sessions if s.get("peak_temp_c") is not None]
    ac_peaks = [s["peak_temp_c"] for s in ac_sessions if s.get("peak_temp_c") is not None]

    missing_items = [
        "Live Ather Cloud connection (offline — not connected to Ather servers)",
        "Real-time cell-level BMS stream & fault DTC codes",
        "Live GPS/elevation/wind/tyre-pressure sensor feeds",
    ]
    if any(r.get("battery_temp_c") is None for r in telemetry):
        missing_items.append("Some daily logs have missing battery temperature values")
    if not temps:
        missing_items.append("No battery temperature readings present in telemetry logs")

    latest = telemetry[-1] if telemetry else None
    soh_delta = round(sohs[-1] - sohs[0], 2) if len(sohs) >= 2 else None

    return {
        "data_provenance": "DEMO DATA stored locally in SQLite (NOT live readings from Ather servers)",
        "scooter_profile_demo": {
            "nickname": profile.get("nickname"),
            "model": profile.get("model_name"),
            "battery_variant_kwh": profile.get("battery_variant_kwh"),
            "motor_peak_kw": profile.get("motor_peak_kw"),
            "peak_torque_nm": profile.get("peak_torque_nm"),
            "odometer_km_demo": profile.get("odometer_km"),
            "city": profile.get("city"),
            "preferred_mode": profile.get("preferred_mode"),
            "rider_weight_kg": profile.get("rider_weight_kg"),
            "units": {
                "distance": profile.get("preferred_unit", "km"),
                "temperature": profile.get("temp_unit", "C"),
            },
        },
        "stored_demo_records_latest": {
            "latest_log": latest,
            "days_logged": len(telemetry),
            "charging_sessions_count": len(sessions),
            "battery_modules": modules,
            "maintenance_items": [
                {
                    "component": m["component"],
                    "category": m["category"],
                    "health_score": m["health_score"],
                    "status": m["status"],
                    "due_in_km": m["due_in_km"],
                    "severity": m["severity"],
                    "acknowledged": bool(m["acknowledged"]),
                    "recommended_action": m["recommended_action"],
                }
                for m in maintenance
            ],
            "recent_demo_insights": [
                {"title": i["title"], "category": i["category"], "summary": i["summary"]}
                for i in insights
            ],
        },
        "calculated_estimates": {
            "estimated_predicted_range_km": summary["metrics"]["predicted_range_km"],
            "maintenance_score_out_of_100": summary["metrics"]["maintenance_score"],
            "maintenance_status_label": summary["metrics"]["maintenance_label"],
            "total_distance_14d_km": round(sum(dists), 1),
            "avg_efficiency_wh_km": round(sum(effs) / len(effs), 1) if effs else None,
            "best_efficiency_wh_km": min(effs) if effs else None,
            "worst_efficiency_wh_km": max(effs) if effs else None,
            "avg_efficiency_by_mode_wh_km": avg_eff_by_mode,
            "avg_regen_pct": round(sum(regens) / len(regens), 1) if regens else None,
            "soh_14d_delta_pct": soh_delta,
            "temp_min_c": min(temps) if temps else None,
            "temp_max_c": max(temps) if temps else None,
            "temp_avg_c": round(sum(temps) / len(temps), 1) if temps else None,
            "temp_trend": temp_trend,
            "module_max_delta_mv": max((m["delta_mv"] for m in modules), default=None),
            "dc_fast_charge_count": len(dc_sessions),
            "ac_slow_charge_count": len(ac_sessions),
            "dc_avg_peak_temp_c": round(sum(dc_peaks) / len(dc_peaks), 1) if dc_peaks else None,
            "ac_avg_peak_temp_c": round(sum(ac_peaks) / len(ac_peaks), 1) if ac_peaks else None,
        },
        "missing_or_unavailable_data": missing_items,
    }


def _contains_hardware_control_request(text: str) -> bool:
    triggers = (
        "unlock bms",
        "override bms",
        "bypass bms",
        "bypass thermal",
        "turn off motor",
        "start scooter remotely",
        "disable brake",
        "flash firmware",
        "send can command",
        "can bus command",
        "operate hardware",
        "hack scooter",
        "force charge",
    )
    return any(t in text for t in triggers)


def _contains_safety_hazard(text: str) -> bool:
    hazards = (
        "smoke",
        "smoking",
        "fire",
        "burning",
        "swollen",
        "swelling",
        "bulg",
        "odor",
        "smell",
        "leak",
        "spark",
        "short circuit",
        "crash",
        "accident",
        "submerged",
        "flood",
    )
    return any(h in text for h in hazards)


INTENT_GUIDANCE = {
    "BATTERY_CARE": (
        "Provide practical, concise battery-care recommendations to extend lifespan "
        "(charging band, heat avoidance, storage habits, riding smoothness). "
        "Do NOT dump a battery diagnostic or SoH performance report."
    ),
    "BATTERY_PERFORMANCE": (
        "Analyze available battery records (SoH, SoC, temperature, voltage/balance if recorded, energy use). "
        "Explicitly distinguish ACTUAL (CSV-imported) readings, DEMO (synthetic) readings, "
        "CALCULATED ESTIMATES, and MISSING/UNAVAILABLE live BMS data. "
        "Never give a definitive battery safety diagnosis."
    ),
    "RANGE_ADVICE": (
        "Provide practical riding and energy-efficiency recommendations tailored to the Ather 450X "
        "(4th Gen, 2.9 kWh) to improve real-world riding range (modes, MagicTwist regen, throttle, tyres, payload)."
    ),
    "CHARGING_ADVICE": (
        "Provide clear charging guidance covering charging habits, duration, AC home vs. DC fast charging, "
        "80–85% daily habit vs. occasional 100% calibration, and cool-down practices."
    ),
    "MAINTENANCE": (
        "Provide Ather 450X maintenance guidance and upcoming service reminders from available records "
        "(belt, brakes, tyres, fluids, bearings, visual checks). Never diagnose mechanical faults with certainty."
    ),
    "GENERAL_SCOOTER": (
        "Answer the general Ather 450X (4th Generation, 2.9 kWh) question clearly and concisely, "
        "including connectivity/demo disclaimers if asked about live status."
    ),
}


def detect_query_intent(user_prompt: str) -> str:
    """Classify an owner question into one of the 6 SmartRide intents.

    Evaluated in priority order so care/advice questions never get misrouted
    into diagnostic battery performance reports.
    """
    text = (user_prompt or "").lower().strip()

    # 1. BATTERY_CARE — lifespan, longevity, protecting/preserving the battery
    care_phrases = (
        "battery life",
        "battery lifespan",
        "improve my battery",
        "extend battery",
        "preserve battery",
        "protect battery",
        "battery care",
        "care for my battery",
        "care for the battery",
        "take care of",
        "prolong battery",
        "keep battery healthy",
        "maintain battery",
        "save battery",
        "store scooter",
        "storage",
        "long term parking",
        "avoid degradation",
        "prevent degradation",
        "reduce degradation",
    )
    if any(p in text for p in care_phrases):
        return "BATTERY_CARE"

    # 2. CHARGING_ADVICE — habits, duration, AC vs DC fast charging
    charging_phrases = (
        "charging habit",
        "charge habit",
        "how should i charge",
        "when should i charge",
        "charging duration",
        "how long to charge",
        "charge time",
        "fast charg",
        "dc fast",
        "ac charg",
        "slow charg",
        "ather grid",
        "ather duo",
        "home charger",
        "overnight",
        "80%",
        "100%",
        "charge to 100",
        "plug in",
        "charger",
        "charging",
    )
    if any(p in text for p in charging_phrases):
        return "CHARGING_ADVICE"

    # 3. RANGE_ADVICE — riding range, mileage, energy efficiency
    range_phrases = (
        "riding range",
        "improve my range",
        "improve range",
        "increase range",
        "more range",
        "better range",
        "maximize range",
        "range tip",
        "mileage",
        "energy efficiency",
        "improve efficiency",
        "how far",
        "magictwist",
        "regen",
        "regenerative",
        "wh/km",
        "distance per charge",
        "save power",
        "save energy",
    )
    if any(p in text for p in range_phrases) or (
        "range" in text and not any(x in text for x in ("spec", "what is the range of"))
    ):
        return "RANGE_ADVICE"

    # 4. MAINTENANCE — service schedule, mechanical wear, vehicle care
    maint_phrases = (
        "service",
        "maintenance",
        "brake",
        "belt",
        "tyre",
        "tire",
        "fluid",
        "bearing",
        "fork",
        "suspension",
        "inspection",
        "vehicle care",
        "scooter care",
        "overdue",
        "wash",
        "clean",
    )
    if any(p in text for p in maint_phrases):
        return "MAINTENANCE"

    # 5. BATTERY_PERFORMANCE — health, SoH, voltage, temp, consumption report, condition
    perf_phrases = (
        "battery performance",
        "battery health",
        "battery condition",
        "battery status",
        "battery report",
        "battery normal",
        "is my battery",
        "soh",
        "state of health",
        "voltage",
        "cell balance",
        "cell health",
        "cell delta",
        "module",
        "temp",
        "thermal",
        "overheat",
        "heating",
        "hot",
        "degradation",
        "energy consumption",
        "consumption",
        "battery",
    )
    if any(p in text for p in perf_phrases):
        return "BATTERY_PERFORMANCE"

    # 6. GENERAL_SCOOTER — everything else
    return "GENERAL_SCOOTER"


def _generate_local_analysis(clean_prompt: str, ctx: dict[str, Any]) -> tuple[str, str]:
    """Intent-aware local fallback analyzer (clearly labeled, never invents readings)."""
    text = clean_prompt.lower()
    p = ctx["scooter_profile_demo"]
    est = ctx["calculated_estimates"]
    latest = ctx["stored_demo_records_latest"]["latest_log"] or {}
    maintenance = ctx["stored_demo_records_latest"]["maintenance_items"]
    modules = ctx["stored_demo_records_latest"]["battery_modules"]

    if _contains_hardware_control_request(text):
        return (
            "I cannot generate commands, scripts, or instructions to operate, bypass, or modify "
            "Ather 450X vehicle hardware, BMS protections, or firmware.\n\n"
            "I can instead explain how safety limits, riding modes, or charging protections work "
            "at a general informational level, or refer you to an **authorised Ather Service Center**.",
            "SAFETY_GUARDRAIL",
        )

    if _contains_safety_hazard(text):
        return (
            "### Important Safety Guidance\n"
            "I **cannot** provide a definitive remote battery safety diagnosis. If you observe smoke, "
            "burning odor, swelling, fluid leaks, sparks, impact/water damage, or abnormal overheating:\n\n"
            "- **Stop riding and stop charging** immediately.\n"
            "- Keep the scooter outdoors or in a well-ventilated area away from flammable materials.\n"
            "- Do **not** open the battery pack or attempt DIY repairs.\n"
            "- Contact **Ather Roadside Assistance / an authorised Ather Service Center** for an in-person inspection.",
            "SAFETY_GUIDANCE",
        )

    intent = detect_query_intent(clean_prompt)

    # 1. BATTERY_CARE — practical care recommendations (NO diagnostic report!)
    if intent == "BATTERY_CARE":
        return (
            f"### Battery Care Tips — {p['model']} ({p['battery_variant_kwh']} kWh)\n"
            "Here are practical habits that help extend lithium-ion battery lifespan over the long term:\n\n"
            "- **Daily Charge Window:** Aim to keep everyday charging between **20% and 80–85% SoC** rather than draining below 15% or sitting at 100% daily.\n"
            "- **Periodic Calibration:** Do an occasional **100% AC charge** (roughly once or twice a month) so the BMS can balance pack voltage.\n"
            "- **Prefer AC Slow Charging:** Use home AC charging for routine commutes and save DC fast charging for quick top-ups when needed.\n"
            "- **Manage Heat:** Avoid parking in harsh midday sun and give the scooter a short cool-down after spirited Sport/Warp rides before plugging in.\n"
            "- **Smooth Riding:** Progressive throttle input and **MagicTwist regenerative braking** reduce high-current discharge spikes.\n"
            "- **Storage Care:** If parking for more than a week or two, leave the pack around **50–60% SoC** in a cool, shaded spot.\n\n"
            "*Note: This is general battery-care guidance for your 2.9 kWh profile, not a diagnostic battery report. "
            "If you want to inspect your stored demo metrics, ask \"Is my battery performance normal?\"*",
            "BATTERY_CARE",
        )

    # 2. CHARGING_ADVICE — habits, duration, AC vs DC
    if intent == "CHARGING_ADVICE":
        ac_cnt = est.get("ac_slow_charge_count", 0)
        dc_cnt = est.get("dc_fast_charge_count", 0)
        return (
            f"### Charging Guidance — {p['model']} ({p['battery_variant_kwh']} kWh)\n"
            "**Recommended Charging Habits:**\n"
            "- **Everyday Top-Ups:** AC charge between **20% and 80–85% SoC** to reduce prolonged high-voltage dwell.\n"
            "- **Occasional Full Charge:** Charge to **100% on AC** periodically so cell balancing remains accurate.\n"
            "- **AC vs. DC Fast Charging:** Prefer your home AC charger for routine overnight/evening charges; reserve **Ather Grid DC fast chargers** for urgent trips.\n"
            "- **Typical Charge Time Guide:** On a **2.9 kWh** pack, AC home charging is gentler and takes roughly **2–3 hours** for a typical 20%→80% urban top-up, whereas DC fast charging reaches 80% much quicker while generating noticeably more heat.\n"
            "- **Heat Safety:** Let the scooter rest briefly after brisk rides before charging, and keep charging ports clean and dry.\n\n"
            f"*Context from local **DEMO DATA** ({ac_cnt} AC Slow / {dc_cnt} DC Fast sample sessions): "
            f"AC peak temp avg {est.get('ac_avg_peak_temp_c')} °C vs. DC peak temp avg {est.get('dc_avg_peak_temp_c')} °C (not live readings).*",
            "CHARGING_ADVICE",
        )

    # 3. RANGE_ADVICE — practical riding & efficiency tips
    if intent == "RANGE_ADVICE":
        return (
            f"### How to Improve Your Riding Range — {p['model']} ({p['battery_variant_kwh']} kWh)\n"
            "**Actionable Efficiency Recommendations:**\n"
            "- **Choose SmartEco / Eco in City Traffic:** These modes smooth peak throttle draw and preserve noticeably more energy per kilometre than Sport or Warp.\n"
            "- **Use MagicTwist Regen Actively:** Anticipate red lights and slow traffic so regenerative braking recovers kinetic energy instead of relying solely on friction brakes.\n"
            "- **Keep Cruise Speed Moderate:** Aerodynamic drag climbs quickly above ~45–50 km/h; steady urban speeds (~32–42 km/h) yield stronger Wh/km efficiency.\n"
            "- **Check Cold Tyre Pressure Weekly:** Under-inflated tyres increase rolling resistance and reduce achievable range.\n"
            "- **Avoid Hard Stops & Quick Launches:** Gentle acceleration saves both battery energy and front brake pad wear.\n"
            "- **Account for Load & Terrain:** Pillion passengers, uphill stretches, and hot/cold weather reduce effective range — plan buffer margin accordingly.\n\n"
            f"*Demo Reference:* Local **DEMO DATA** averages **{est['avg_efficiency_wh_km']} Wh/km** "
            f"(approx. **{est['estimated_predicted_range_km']} km** estimated at {latest.get('soc_pct')}% SoC in {p['preferred_mode']} mode — an estimate, not guaranteed range).",
            "RANGE_ADVICE",
        )

    # 4. MAINTENANCE — service timing, vehicle care, inspection advice
    if intent == "MAINTENANCE":
        due_items = sorted(maintenance, key=lambda x: x["due_in_km"])[:3]
        rows = "\n".join(
            f"| {m['component']} | {m['health_score']}/100 | {m['status']} | ~{m['due_in_km']} km |"
            for m in due_items
        )
        return (
            f"### Maintenance & Service Guidance — {p['model']} ({p['battery_variant_kwh']} kWh)\n"
            f"At the stored **DEMO** odometer of **{p['odometer_km_demo']} km**, the estimated maintenance score is "
            f"**{est['maintenance_score_out_of_100']}/100 ({est['maintenance_status_label']})**.\n\n"
            f"| Component *(DEMO)* | Est. Score | Status | Est. Due In |\n"
            f"|---|---|---|---|\n{rows}\n\n"
            "**General Care Checklist:**\n"
            "- **Scheduled Inspections:** Review brake pads, brake fluid, drive belt tension, and bearings roughly every **5,000 km** (or as advised by Ather).\n"
            "- **Weekly Habit:** Verify cold tyre PSI and gently brush road grit off the drive belt (avoid spraying high-pressure water directly on bearings/seals).\n"
            "- **Safety First:** For spongy brakes, squealing, unusual belt noise, or dashboard warnings, visit an **authorised Ather Service Center**.\n\n"
            "*Data note:* Physical pad thickness and live service-center logs are **unavailable** locally.",
            "MAINTENANCE",
        )

    # 5. BATTERY_PERFORMANCE — uses available records, clearly separates actual / demo / estimated / missing
    if intent == "BATTERY_PERFORMANCE":
        data_src = str(latest.get("data_source", "demo"))
        src_label = "CSV-imported (actual record)" if data_src == "imported_csv" else "DEMO DATA (synthetic sample)"
        temp_val = latest.get("battery_temp_c")
        volt_val = latest.get("pack_voltage_v")
        temp_text = (
            f"{temp_val} °C *(14-day range: {est['temp_min_c']}–{est['temp_max_c']} °C, trend: {est['temp_trend']})*"
            if temp_val is not None
            else "Unavailable (no recorded reading — never invented)"
        )
        volt_text = f"{volt_val} V" if volt_val is not None else "Unavailable (not recorded in local logs)"
        mod_min = min((m["delta_mv"] for m in modules), default=None)
        mod_max = est.get("module_max_delta_mv")

        if any(k in text for k in ("temp", "thermal", "heat", "hot")) and est["temp_avg_c"] is not None:
            headline = "### Battery Temperature & Thermal Trend"
        elif any(k in text for k in ("energy consumption", "consumption")):
            headline = "### Recent Battery Energy Consumption"
        else:
            headline = "### Battery Performance Assessment"

        return (
            f"{headline} — {p['model']} ({p['battery_variant_kwh']} kWh)\n"
            "**1. Provenance — Actual vs. Demo vs. Estimated Readings**\n"
            f"- **Latest log source:** {src_label} *(NOT live Ather Cloud telemetry)*\n"
            f"- **Current Battery % (SoC):** **{latest.get('soc_pct')}%** *(distinct from Battery Health / SoH)*\n"
            f"- **Battery Temperature:** {temp_text}\n"
            f"- **Pack Voltage:** {volt_text}\n"
            f"- **Estimated SoH *(calculated estimate)*:** **{latest.get('soh_pct')}%** (14-day delta: **{est['soh_14d_delta_pct']}%**)\n"
            f"- **Avg Energy Consumption *(computed)*:** **{est['avg_efficiency_wh_km']} Wh/km** across **{est['total_distance_14d_km']} km** (avg regen **{est['avg_regen_pct']}%**)\n"
            f"- **Simulated zone delta *(demo placeholder, not real cell telemetry)*:** {mod_min}–{mod_max} mV\n\n"
            "**2. Missing / Unavailable Data**\n"
            "- Live Ather BMS stream, fault codes (DTCs), and real individual cell-level voltages are **not connected**.\n\n"
            "**3. Interpretation**\n"
            "- Within the available local records, efficiency, temperature peaks, and estimated SoH look steady. "
            "However, dashboard data **cannot confirm physical battery safety** — consult an **authorised Ather Service Center** for any sudden drop, fault light, swelling, odor, or unusual heat.",
            "BATTERY_PERFORMANCE",
        )

    # 6. GENERAL_SCOOTER — specs, modes, connection status, general Q&A
    if any(k in text for k in ("connect", "server", "cloud", "live", "real", "api", "gemini")):
        return (
            "### Connection & AI Engine Status\n"
            "- **Ather Servers:** **NOT connected** — SmartRide runs locally and does not read live scooter data.\n"
            "- **Vehicle Profile:** **Ather 450X (4th Generation), 2.9 kWh** (`DEMO DATA` stored in SQLite).\n"
            "- **AI Engine:** Currently answering with the **Local Fallback** analyzer because `GEMINI_API_KEY` is not set in `.env`.\n\n"
            "Copy `.env.example` to `.env`, set `GEMINI_API_KEY`, and restart Flask to enable live Gemini responses.",
            "GENERAL_SCOOTER",
        )

    modes_list = "\n".join(
        f"- **{m}:** ~{spec['wh_per_km']} Wh/km demo baseline — {spec['description']}"
        for m, spec in RIDE_MODE_SPECS.items()
    )
    return (
        f"### Ather 450X (4th Generation) — 2.9 kWh Overview\n"
        f"- **Active Demo Profile:** **{p['model']}**, **{p['battery_variant_kwh']} kWh** Li-ion pack (IP67 rated)\n"
        f"- **Motor:** **{p['motor_peak_kw']} kW** peak PMSM · **{p['peak_torque_nm']} Nm** torque\n"
        f"- **Key Hardware:** Belt drive, 12\" alloys, front & rear disc brakes, MagicTwist regenerative braking\n\n"
        f"**Riding Modes:**\n{modes_list}\n\n"
        "*Ask me about **battery life tips**, **battery performance**, **improving range**, **charging habits**, or **when to service your scooter**.*",
        "GENERAL_SCOOTER",
    )


def _persist_turn(
    session_id: str,
    user_prompt: str,
    assistant_reply: str,
    source_tag: str,
    mode: str,
) -> dict[str, Any]:
    db = get_db()
    db.execute(
        """
        INSERT INTO assistant_messages (session_id, role, content, source_tag, mode)
        VALUES (?, 'user', ?, 'User', 'user')
        """,
        (session_id, user_prompt),
    )
    cur = db.execute(
        """
        INSERT INTO assistant_messages (session_id, role, content, source_tag, mode)
        VALUES (?, 'assistant', ?, ?, ?)
        """,
        (session_id, assistant_reply, source_tag, mode),
    )
    db.commit()
    row = db.execute(
        """
        SELECT id, session_id, role, content, source_tag, mode, created_at
        FROM assistant_messages
        WHERE id = ?
        """,
        (cur.lastrowid,),
    ).fetchone()
    return dict(row)


def generate_reply(
    user_prompt: str,
    *,
    session_id: str = DEFAULT_SESSION_ID,
    use_fallback: bool = False,
) -> dict[str, Any]:
    """Generate and persist an intent-aware reply using Gemini API or local fallback.

    Raises:
        ValueError: Invalid/empty user input.
        GeminiError: Upstream Gemini API failure when Gemini is active and
            `use_fallback` is False (so API callers receive accurate HTTP codes).
    """
    clean_prompt = (user_prompt or "").strip()
    if not clean_prompt:
        raise ValueError("Please enter a question for the assistant.")
    if len(clean_prompt) > 1200:
        raise ValueError("Message is too long (maximum 1,200 characters).")

    ctx = build_scooter_context()
    client = _make_gemini_client()
    intent = detect_query_intent(clean_prompt)

    # Deterministic local refusal for hardware control before spending tokens
    if _contains_hardware_control_request(clean_prompt.lower()):
        reply_text, topic = _generate_local_analysis(clean_prompt, ctx)
        msg = _persist_turn(
            session_id,
            clean_prompt,
            reply_text,
            f"Safety Guardrail · {topic}",
            "safety_guardrail",
        )
        return {"reply": msg, "mode": "safety_guardrail", "intent": topic, "model": None}

    if use_fallback or not client.is_configured:
        reply_text, resolved_intent = _generate_local_analysis(clean_prompt, ctx)
        mode = "local_fallback"
        source_tag = f"Local Fallback · {resolved_intent}"
        msg = _persist_turn(session_id, clean_prompt, reply_text, source_tag, mode)
        return {
            "reply": msg,
            "mode": mode,
            "engine_label": "Local Fallback",
            "intent": resolved_intent,
            "model": None,
            "gemini_configured": client.is_configured,
        }

    # Build multi-turn session history (excluding overly old turns)
    max_turns = int(current_app.config.get("GEMINI_MAX_HISTORY_TURNS", 12))
    prior_rows = get_messages(session_id)[-max_turns:]
    history = [{"role": r["role"], "content": r["content"]} for r in prior_rows]

    intent_note = INTENT_GUIDANCE.get(intent, INTENT_GUIDANCE["GENERAL_SCOOTER"])
    contextual_instruction = (
        f"{SYSTEM_INSTRUCTION}\n\n"
        f"### DETECTED QUERY INTENT: {intent}\n"
        f"{intent_note}\n\n"
        "### CURRENT SCOOTER CONTEXT (JSON — Ather 450X 4th Gen 2.9 kWh, LOCAL DEMO DATA)\n"
        f"```json\n{json.dumps(ctx, indent=2)}\n```"
    )

    result = client.generate_chat_reply(
        system_instruction=contextual_instruction,
        history=history,
        user_message=clean_prompt,
    )
    msg = _persist_turn(
        session_id,
        clean_prompt,
        result["text"],
        f"Gemini API · {result['model']} · {intent}",
        "gemini",
    )
    return {
        "reply": msg,
        "mode": "gemini",
        "engine_label": "Gemini API",
        "intent": intent,
        "model": result["model"],
        "usage": result.get("usage"),
        "gemini_configured": True,
    }
