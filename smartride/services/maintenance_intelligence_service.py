"""Phase 5 AI-Powered Predictive Maintenance Intelligence service.

Design & safety guarantees:
- Never diagnoses mechanical faults with certainty.
- Never invents missing sensor readings (strictly skips NULL temp/voltage values).
- Explicitly distinguishes actual recorded diagnostic/service entries from
  statistical anomalies.
- Always recommends authorised Ather Service Center inspection for safety-related items.
- Uses Gemini API (via GEMINI_API_KEY env var) for narrative monthly reports when
  configured, with a grounded local report generator fallback.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from flask import current_app
from sklearn.ensemble import IsolationForest

from smartride.db import get_db
from smartride.services.gemini_client import GeminiClient, GeminiError
from smartride.services.telemetry_service import get_maintenance_items, get_profile

ALLOWED_SERVICE_TYPES = (
    "Scheduled Service",
    "Brake Inspection",
    "Tyre & Alignment",
    "Belt & Drivetrain",
    "Battery / Thermal Check",
    "Software / Diagnostic",
    "Other",
)


def _rows_to_dicts(rows) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


def get_service_records() -> list[dict[str, Any]]:
    db = get_db()
    rows = db.execute(
        """
        SELECT id, service_date, odometer_km, service_type, parts_replaced,
               notes, next_service_date, service_center, cost_inr,
               data_source, is_demo, created_at
        FROM service_records
        ORDER BY service_date DESC, id DESC
        """
    ).fetchall()
    return _rows_to_dicts(rows)


def _parse_date_str(raw: Any, field_name: str, required: bool = True) -> str | None:
    s = str(raw or "").strip()
    if not s:
        if required:
            raise ValueError(f"'{field_name}' is required (YYYY-MM-DD).")
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError as exc:
        raise ValueError(f"'{field_name}' must be in YYYY-MM-DD format.") from exc


def add_service_record(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and insert a manual service record into SQLite."""
    service_date = _parse_date_str(payload.get("service_date"), "service_date", required=True)
    next_service_date = _parse_date_str(
        payload.get("next_service_date"), "next_service_date", required=False
    )

    try:
        odometer_km = float(payload.get("odometer_km"))
    except (TypeError, ValueError) as exc:
        raise ValueError("'odometer_km' must be a valid number.") from exc
    if odometer_km < 0 or odometer_km > 300000:
        raise ValueError("'odometer_km' must be between 0 and 300,000 km.")

    service_type = str(payload.get("service_type") or "").strip()
    if service_type not in ALLOWED_SERVICE_TYPES:
        raise ValueError(
            f"Unsupported service_type. Choose from: {', '.join(ALLOWED_SERVICE_TYPES)}."
        )

    parts_replaced = str(payload.get("parts_replaced") or "").strip()[:300]
    notes = str(payload.get("notes") or "").strip()[:1000]
    service_center = str(payload.get("service_center") or "").strip()[:120]

    cost_raw = payload.get("cost_inr")
    cost_inr = None
    if cost_raw is not None and str(cost_raw).strip() != "":
        try:
            cost_inr = float(cost_raw)
        except (TypeError, ValueError) as exc:
            raise ValueError("'cost_inr' must be a valid number.") from exc
        if cost_inr < 0 or cost_inr > 200000:
            raise ValueError("'cost_inr' must be between 0 and 200,000.")

    if next_service_date and next_service_date < service_date:
        raise ValueError("'next_service_date' cannot be earlier than 'service_date'.")

    db = get_db()
    cur = db.execute(
        """
        INSERT INTO service_records (
            service_date, odometer_km, service_type, parts_replaced, notes,
            next_service_date, service_center, cost_inr, data_source, is_demo
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'manual', 0)
        """,
        (
            service_date,
            round(odometer_km, 1),
            service_type,
            parts_replaced,
            notes,
            next_service_date,
            service_center,
            round(cost_inr, 2) if cost_inr is not None else None,
        ),
    )
    db.commit()
    row = db.execute("SELECT * FROM service_records WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


def delete_service_record(record_id: int) -> bool:
    db = get_db()
    cur = db.execute("DELETE FROM service_records WHERE id = ?", (record_id,))
    db.commit()
    return cur.rowcount > 0


def _load_telemetry_and_charging() -> tuple[pd.DataFrame, pd.DataFrame]:
    db = get_db()
    tel = db.execute("SELECT * FROM telemetry_logs ORDER BY recorded_date ASC").fetchall()
    chg = db.execute("SELECT * FROM charging_sessions ORDER BY session_date ASC, start_time ASC").fetchall()
    df_tel = pd.DataFrame([dict(r) for r in tel])
    df_chg = pd.DataFrame([dict(r) for r in chg])

    if not df_tel.empty:
        df_tel["dt"] = pd.to_datetime(df_tel["recorded_date"], errors="coerce")
        for col in ("distance_km", "soc_pct", "soh_pct", "battery_temp_c", "pack_voltage_v", "efficiency_wh_km", "regen_pct"):
            if col in df_tel.columns:
                df_tel[col] = pd.to_numeric(df_tel[col], errors="coerce")

    if not df_chg.empty:
        df_chg["dt"] = pd.to_datetime(df_chg["session_date"], errors="coerce")
        for col in ("start_soc", "end_soc", "energy_kwh", "duration_min", "peak_temp_c"):
            if col in df_chg.columns:
                df_chg[col] = pd.to_numeric(df_chg[col], errors="coerce")

    return df_tel, df_chg


def detect_maintenance_anomalies() -> dict[str, Any]:
    """Detect statistical anomalies across energy, temperature, charging, and diagnostics."""
    df_tel, df_chg = _load_telemetry_and_charging()
    anomalies: list[dict[str, Any]] = []
    unavailable_signals: list[str] = []

    if df_tel.empty:
        return {
            "count": 0,
            "items": [],
            "methods_used": [],
            "unavailable_signals": ["No telemetry logs available for anomaly detection."],
        }

    methods_used = []

    # 1. Unusual energy consumption (Wh/km) — IsolationForest or z-score
    eff_df = df_tel.dropna(subset=["efficiency_wh_km"]).copy()
    if len(eff_df) >= 12:
        methods_used.append("IsolationForest (Energy Consumption)")
        iso = IsolationForest(contamination=0.12, random_state=42)
        eff_df["flag"] = iso.fit_predict(eff_df[["efficiency_wh_km"]].to_numpy(dtype=float)) == -1
    elif len(eff_df) >= 5:
        methods_used.append("Z-Score (Energy Consumption)")
        mu = eff_df["efficiency_wh_km"].mean()
        sd = eff_df["efficiency_wh_km"].std(ddof=0) or 1.0
        eff_df["flag"] = np.abs((eff_df["efficiency_wh_km"] - mu) / sd) >= 1.8
    else:
        eff_df["flag"] = False

    eff_median = float(eff_df["efficiency_wh_km"].median()) if not eff_df.empty else 0.0
    for _, row in eff_df[eff_df["flag"]].iterrows():
        diff = float(row["efficiency_wh_km"] - eff_median)
        if diff >= 2.5:
            anomalies.append(
                {
                    "date": str(row["recorded_date"]),
                    "category": "Energy Consumption",
                    "classification": "Statistical Anomaly",
                    "severity": "medium" if diff >= 5.0 else "info",
                    "title": f"Elevated energy draw ({row['efficiency_wh_km']:.1f} Wh/km)",
                    "detail": f"Recorded {diff:+.1f} Wh/km above median ({eff_median:.1f} Wh/km) in {row['dominant_mode']} mode ({row['data_source']}).",
                    "why_inspect": "Sustained spikes can stem from Sport/Warp riding, hills, or heavy load — or mechanical drag such as low tyre pressure or brake rub. Consider checking cold tyre PSI and observing brake feel.",
                    "safety_related": False,
                }
            )

    # 2. Abnormal recorded temperature trends (non-null ONLY)
    temp_df = df_tel.dropna(subset=["battery_temp_c"]).copy()
    if temp_df.empty:
        unavailable_signals.append("Battery temperature readings are missing/unavailable.")
    elif len(temp_df) >= 4:
        methods_used.append("Threshold & Trend (Temperature)")
        temp_med = float(temp_df["battery_temp_c"].median())
        spikes = temp_df[temp_df["battery_temp_c"] >= temp_med + 2.8]
        for _, row in spikes.iterrows():
            anomalies.append(
                {
                    "date": str(row["recorded_date"]),
                    "category": "Temperature Trend",
                    "classification": "Statistical Anomaly",
                    "severity": "high" if row["battery_temp_c"] >= 38.0 else "medium",
                    "title": f"Warmer recorded pack temp ({row['battery_temp_c']:.1f} °C)",
                    "detail": f"Reading is {row['battery_temp_c'] - temp_med:+.1f} °C above median ({temp_med:.1f} °C). Source: {row['data_source']}.",
                    "why_inspect": "Higher readings often accompany ambient heat, fast charging, or spirited rides. If elevated temperatures persist during light riding or trigger dashboard warnings, arrange an authorised Ather Service Center check.",
                    "safety_related": bool(row["battery_temp_c"] >= 38.0),
                }
            )
        # Check linear trend across recorded temps
        if len(temp_df) >= 6:
            days = (temp_df["dt"] - temp_df["dt"].min()).dt.days.to_numpy(dtype=float)
            if np.ptp(days) > 0:
                slope = float(np.polyfit(days, temp_df["battery_temp_c"].to_numpy(dtype=float), 1)[0])
                if slope >= 0.25:
                    anomalies.append(
                        {
                            "date": str(temp_df["recorded_date"].iloc[-1]),
                            "category": "Temperature Trend",
                            "classification": "Statistical Anomaly",
                            "severity": "medium",
                            "title": f"Upward temperature slope ({slope:+.2f} °C/day)",
                            "detail": "Recent recorded pack temperatures trend warmer than earlier logs.",
                            "why_inspect": "May reflect seasonal weather changes or heavier charging load. Keep ventilation unobstructed and schedule an inspection if dashboard warnings appear.",
                            "safety_related": True,
                        }
                    )

    # 3. Unusual charging behaviour
    if not df_chg.empty:
        methods_used.append("Rule Audit (Charging Behaviour)")
        dc_count = int((df_chg["charger_type"] == "DC Fast").sum())
        total_chg = len(df_chg)
        dc_share = (dc_count / total_chg) * 100.0 if total_chg else 0.0
        deep_count = int((df_chg["start_soc"] < 20).sum())
        hot_chg = df_chg.dropna(subset=["peak_temp_c"])
        hot_sessions = hot_chg[hot_chg["peak_temp_c"] >= 36.0]

        if dc_share >= 33.0:
            anomalies.append(
                {
                    "date": str(df_chg["session_date"].iloc[-1]),
                    "category": "Charging Behaviour",
                    "classification": "Statistical Pattern",
                    "severity": "info",
                    "title": f"Elevated DC fast-charge ratio ({dc_share:.0f}%)",
                    "detail": f"{dc_count} of {total_chg} recorded charging sessions used DC Fast charging.",
                    "why_inspect": "Frequent fast charging is not a fault, but prioritizing AC home charging for daily use helps limit cumulative thermal stress.",
                    "safety_related": False,
                }
            )
        if deep_count >= 2:
            anomalies.append(
                {
                    "date": str(df_chg["session_date"].iloc[-1]),
                    "category": "Charging Behaviour",
                    "classification": "Statistical Pattern",
                    "severity": "info",
                    "title": f"Repeated low-SoC starts ({deep_count} sessions < 20%)",
                    "detail": "Multiple sessions began from deep discharge states.",
                    "why_inspect": "Routine deep discharges increase cell stress over time; plugging in near 20–30% SoC is generally gentler.",
                    "safety_related": False,
                }
            )
        for _, srow in hot_sessions.iterrows():
            anomalies.append(
                {
                    "date": str(srow["session_date"]),
                    "category": "Charging Behaviour",
                    "classification": "Statistical Anomaly",
                    "severity": "medium",
                    "title": f"Warm charging peak ({srow['peak_temp_c']:.1f} °C)",
                    "detail": f"{srow['charger_type']} session at {srow['location']} recorded {srow['peak_temp_c']:.1f} °C peak.",
                    "why_inspect": "Allowing a short cool-down after fast rides helps keep charging temps mild. For abnormal heat or odor, stop charging and contact authorised service.",
                    "safety_related": bool(srow["peak_temp_c"] >= 40.0),
                }
            )

    # 4. Changes in available diagnostic readings (SoH / regen / pack voltage)
    if "pack_voltage_v" not in df_tel.columns or df_tel["pack_voltage_v"].notna().sum() == 0:
        unavailable_signals.append("Pack voltage readings are not recorded (unavailable).")

    soh_df = df_tel.dropna(subset=["soh_pct"])
    if len(soh_df) >= 6:
        methods_used.append("Window Delta (Diagnostic Readings)")
        delta_soh = float(soh_df["soh_pct"].iloc[-1] - soh_df["soh_pct"].iloc[0])
        if delta_soh <= -0.8:
            anomalies.append(
                {
                    "date": str(soh_df["recorded_date"].iloc[-1]),
                    "category": "Diagnostic Trend",
                    "classification": "Statistical Anomaly",
                    "severity": "high",
                    "title": f"Noticeable SoH drop ({delta_soh:+.2f}%)",
                    "detail": "Recorded SoH estimates fell more steeply than typical short-term variance.",
                    "why_inspect": "Statistical shifts cannot confirm cell faults; an authorised Ather Service Center diagnostic check is recommended to verify pack health.",
                    "safety_related": True,
                }
            )

    unavailable_signals.append("Live BMS fault codes (DTCs) and individual cell voltages are not connected.")

    severity_rank = {"high": 0, "medium": 1, "info": 2}
    anomalies.sort(key=lambda a: (severity_rank.get(a["severity"], 3), a["date"]), reverse=False)

    return {
        "count": len(anomalies),
        "items": anomalies,
        "methods_used": methods_used,
        "unavailable_signals": unavailable_signals,
    }


def build_reminders_and_recommendations(
    service_records: list[dict[str, Any]],
    maintenance_items: list[dict[str, Any]],
    anomalies: dict[str, Any],
    profile: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build actionable maintenance reminders grounded in service records & trends."""
    reminders: list[dict[str, Any]] = []
    today = datetime.now().date()
    odo = float(profile.get("odometer_km", 0))

    # 1. Reminders from recorded next_service_date
    for rec in service_records:
        nsd = rec.get("next_service_date")
        if not nsd:
            continue
        try:
            due_dt = datetime.strptime(nsd, "%Y-%m-%d").date()
        except ValueError:
            continue
        days_left = (due_dt - today).days
        if days_left <= 45:
            overdue = days_left < 0
            reminders.append(
                {
                    "title": f"{rec['service_type']} — {'Overdue' if overdue else f'Due in {days_left} days'}",
                    "source": f"Service Record ({rec['data_source'].upper()})",
                    "priority": "high" if overdue or days_left <= 14 else "medium",
                    "due_label": nsd,
                    "why_inspect": (
                        f"Scheduled following your {rec['service_date']} visit ({rec['odometer_km']} km). "
                        f"Periodic checks help catch brake, belt, and tyre wear early."
                    ),
                    "safety_related": "Brake" in rec["service_type"] or "Battery" in rec["service_type"],
                }
            )

    # 2. Distance since last Scheduled Service
    scheduled = [r for r in service_records if r["service_type"] == "Scheduled Service"]
    if scheduled:
        last_sched = max(scheduled, key=lambda x: x["odometer_km"])
        km_since = odo - float(last_sched["odometer_km"])
        if km_since >= 4000:
            reminders.append(
                {
                    "title": f"{km_since:.0f} km logged since last Scheduled Service",
                    "source": "Actual/Demo Odometer Delta",
                    "priority": "medium" if km_since < 5000 else "high",
                    "due_label": "Within ~5,000 km interval",
                    "why_inspect": "Ather belt tension, brake pads, fluid condition, and bearings benefit from periodic authorised inspection every ~5,000 km.",
                    "safety_related": False,
                }
            )

    # 3. Subsystem items marked high/medium and unacknowledged
    for item in maintenance_items:
        if item["severity"] in ("high", "medium") and not item["acknowledged"]:
            reminders.append(
                {
                    "title": f"Inspect {item['component']}",
                    "source": "Subsystem Watchlist (DEMO)",
                    "priority": item["severity"],
                    "due_label": f"~{item['due_in_km']} km",
                    "why_inspect": item["recommended_action"],
                    "safety_related": item["category"] in ("Braking", "Battery"),
                }
            )

    # 4. High/medium statistical anomalies
    for an in anomalies.get("items", []):
        if an["severity"] in ("high", "medium"):
            reminders.append(
                {
                    "title": f"Review trend: {an['title']}",
                    "source": an["classification"],
                    "priority": an["severity"],
                    "due_label": an["date"],
                    "why_inspect": an["why_inspect"],
                    "safety_related": bool(an.get("safety_related")),
                }
            )

    rank = {"high": 0, "medium": 1, "info": 2}
    reminders.sort(key=lambda r: rank.get(r["priority"], 3))
    return reminders


def build_activity_timeline(
    service_records: list[dict[str, Any]],
    anomalies: dict[str, Any],
    maintenance_items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Merge service history, statistical anomalies, and noted checks chronologically."""
    events: list[dict[str, Any]] = []
    for rec in service_records:
        events.append(
            {
                "date": rec["service_date"],
                "kind": "service",
                "badge": "SERVICE LOG" if rec["data_source"] == "manual" else "DEMO SERVICE",
                "title": f"{rec['service_type']} @ {rec['odometer_km']} km",
                "description": rec["notes"] or rec["parts_replaced"] or "Logged service event.",
                "tone": "teal",
            }
        )
    for an in anomalies.get("items", [])[:6]:
        events.append(
            {
                "date": an["date"],
                "kind": "anomaly",
                "badge": "STAT. ANOMALY",
                "title": an["title"],
                "description": an["detail"],
                "tone": "danger" if an["severity"] == "high" else "amber",
            }
        )
    for item in maintenance_items:
        if item["acknowledged"]:
            events.append(
                {
                    "date": datetime.now().strftime("%Y-%m-%d"),
                    "kind": "ack",
                    "badge": "NOTED CHECK",
                    "title": f"Acknowledged: {item['component']}",
                    "description": f"Subsystem health index {item['health_score']}/100 ({item['status']}).",
                    "tone": "cyan",
                }
            )

    events.sort(key=lambda e: e["date"], reverse=True)
    return events[:16]


def get_maintenance_dashboard_bundle() -> dict[str, Any]:
    profile = get_profile()
    maintenance_items = get_maintenance_items()
    service_records = get_service_records()
    anomalies = detect_maintenance_anomalies()
    reminders = build_reminders_and_recommendations(
        service_records, maintenance_items, anomalies, profile
    )
    timeline = build_activity_timeline(service_records, anomalies, maintenance_items)

    avg_score = (
        round(sum(i["health_score"] for i in maintenance_items) / len(maintenance_items))
        if maintenance_items
        else 0
    )
    soon_count = sum(
        1 for i in maintenance_items if i["severity"] in ("high", "medium") and not i["acknowledged"]
    )
    optimal_count = sum(1 for i in maintenance_items if i["severity"] == "low")
    next_due_km = min((i["due_in_km"] for i in maintenance_items), default=0)

    gemini_client = GeminiClient(
        api_key=current_app.config.get("GEMINI_API_KEY", ""),
        model=current_app.config.get("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        timeout_seconds=int(current_app.config.get("GEMINI_TIMEOUT_SECONDS", 25)),
    )

    return {
        "profile": profile,
        "items": maintenance_items,
        "service_records": service_records,
        "anomalies": anomalies,
        "reminders": reminders,
        "timeline": timeline,
        "service_types": list(ALLOWED_SERVICE_TYPES),
        "kpis": {
            "avg_score": avg_score,
            "soon_count": soon_count,
            "optimal_count": optimal_count,
            "next_due_km": next_due_km,
            "anomaly_count": anomalies["count"],
            "service_records_count": len(service_records),
            "reminders_count": len(reminders),
        },
        "gemini_configured": gemini_client.is_configured,
        "disclaimer": (
            "Statistical anomalies are NOT mechanical fault diagnoses. "
            "For brakes, battery heat, swelling, odors, or warning lights, always consult an authorised Ather Service Center."
        ),
    }


def _build_local_monthly_report(bundle: dict[str, Any]) -> str:
    p = bundle["profile"]
    df_tel, df_chg = _load_telemetry_and_charging()
    cutoff = (
        df_tel["dt"].max() - timedelta(days=29)
        if not df_tel.empty
        else datetime.now() - timedelta(days=30)
    )
    recent_tel = df_tel[df_tel["dt"] >= cutoff] if not df_tel.empty else df_tel
    dist_30d = round(float(recent_tel["distance_km"].sum()), 1) if not recent_tel.empty else 0.0
    avg_eff = round(float(recent_tel["efficiency_wh_km"].mean()), 1) if not recent_tel.empty else None
    temp_vals = recent_tel["battery_temp_c"].dropna() if not recent_tel.empty else pd.Series(dtype=float)
    temp_str = f"{temp_vals.mean():.1f} °C avg ({len(temp_vals)} recorded)" if not temp_vals.empty else "Unavailable (no readings)"

    lines = [
        f"# Ather SmartRide — Monthly Maintenance Report",
        f"**Scooter:** {p.get('model_name')} ({p.get('battery_variant_kwh')} kWh) · Odometer: {p.get('odometer_km')} km (Demo)",
        f"**Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M')} · **Engine:** Local Report Generator",
        "",
        "## 1. Vehicle Usage Summary (Up to 30 Logged Days)",
        f"- **Distance Logged:** {dist_30d} km across {len(recent_tel)} day(s)",
        f"- **Average Energy Consumption:** {avg_eff if avg_eff is not None else 'N/A'} Wh/km",
        f"- **Battery Temperature:** {temp_str}",
        f"- **Charging Sessions Logged:** {len(df_chg)}",
        "",
        "## 2. Maintenance History Summary",
        f"- **Total Service Records:** {len(bundle['service_records'])}",
    ]
    for rec in bundle["service_records"][:4]:
        lines.append(
            f"  - **{rec['service_date']}** ({rec['odometer_km']} km) — {rec['service_type']} "
            f"[{rec['data_source'].upper()}]: {rec['parts_replaced'] or 'No parts listed'}"
        )

    lines.extend(["", f"## 3. Statistical Anomalies vs. Actual Diagnostics ({bundle['anomalies']['count']} flagged)"])
    if bundle["anomalies"]["items"]:
        for an in bundle["anomalies"]["items"]:
            lines.append(f"- **[{an['classification']}] {an['title']} ({an['date']}):** {an['detail']}")
    else:
        lines.append("- No unusual statistical trends detected in available records.")

    lines.append(f"- **Unavailable Diagnostics:** {'; '.join(bundle['anomalies']['unavailable_signals'])}")

    lines.extend(["", "## 4. Recommended Next Steps"])
    if bundle["reminders"]:
        for rem in bundle["reminders"][:5]:
            safety_tag = " *(Authorised inspection recommended)*" if rem["safety_related"] else ""
            lines.append(f"- **{rem['title']}** ({rem['due_label']}): {rem['why_inspect']}{safety_tag}")
    else:
        lines.append("- Continue routine tyre pressure checks, visual belt cleaning, and scheduled service intervals.")

    lines.extend(
        [
            "",
            "---",
            "*Disclaimer: This report does not diagnose mechanical or battery faults with certainty. "
            "Always visit an authorised Ather Service Center for safety-related concerns or dashboard warnings. "
            "Not connected to Ather servers.*",
        ]
    )
    return "\n".join(lines)


def generate_monthly_maintenance_report(*, use_ai: bool = True) -> dict[str, Any]:
    """Generate a monthly maintenance report using Gemini API when available, or local fallback."""
    bundle = get_maintenance_dashboard_bundle()
    client = GeminiClient(
        api_key=current_app.config.get("GEMINI_API_KEY", ""),
        model=current_app.config.get("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        timeout_seconds=int(current_app.config.get("GEMINI_TIMEOUT_SECONDS", 25)),
    )

    if use_ai and client.is_configured:
        system_prompt = (
            "You are an EV maintenance reporting assistant for Ather 450X (4th Gen) owners. "
            "Produce a concise, well-structured Markdown Monthly Maintenance Report with sections: "
            "1) Vehicle Usage Summary, 2) Maintenance History Summary, "
            "3) Statistical Anomalies vs. Actual Diagnostics, and 4) Recommended Next Steps.\n"
            "STRICT RULES: Never diagnose mechanical faults with certainty. Never invent missing sensor readings. "
            "Clearly label DEMO DATA and distinguish statistical anomalies from actual service/diagnostic records. "
            "Always recommend authorised Ather Service Center inspection for safety-related items."
        )
        context_payload = {
            "profile": bundle["profile"],
            "kpis": bundle["kpis"],
            "service_records": bundle["service_records"][:8],
            "anomalies": bundle["anomalies"],
            "reminders": bundle["reminders"][:8],
        }
        try:
            res = client.generate_chat_reply(
                system_instruction=system_prompt,
                history=[],
                user_message=(
                    "Generate the Monthly Maintenance Report from this exact JSON context:\n```json\n"
                    f"{json.dumps(context_payload, indent=2)}\n```"
                ),
                max_output_tokens=1100,
            )
            return {
                "markdown": res["text"],
                "engine": "gemini",
                "model": res["model"],
                "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "fallback_used": False,
                "warning": None,
            }
        except GeminiError as exc:
            # Return grounded local report alongside transparent warning
            return {
                "markdown": _build_local_monthly_report(bundle),
                "engine": "local_fallback",
                "model": None,
                "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "fallback_used": True,
                "warning": f"Gemini unavailable ({exc}). Generated grounded local report instead.",
            }

    return {
        "markdown": _build_local_monthly_report(bundle),
        "engine": "local_fallback",
        "model": None,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "fallback_used": not use_ai,
        "warning": (
            None
            if client.is_configured
            else "GEMINI_API_KEY not set — generated grounded local maintenance report."
        ),
    }
