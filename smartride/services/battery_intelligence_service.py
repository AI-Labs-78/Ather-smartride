"""Phase 3 Battery Intelligence analytics engine using Pandas, NumPy, and scikit-learn.

Key design guarantees:
- Strictly distinguishes measured/imported values, DEMO DATA, calculated estimates, and missing data.
- Never equates current battery percentage (SoC %) with battery health (SoH %).
- Never claims to measure individual cell health without real cell-level BMS telemetry.
- Never fabricates missing temperature or voltage readings (preserves NULL / NaN gaps).
"""

from __future__ import annotations

import io
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.linear_model import LinearRegression

from smartride.db import get_db
from smartride.services.telemetry_service import get_profile

ALLOWED_MODES = ("SmartEco", "Eco", "Ride", "Sport", "Warp")
ALLOWED_CHARGER_TYPES = ("AC Slow", "DC Fast")
MIN_SESSIONS_FOR_CAPACITY_EST = 4
MIN_ROWS_FOR_SOH_TREND = 8
MIN_ROWS_FOR_ISO_FOREST = 12


def _clean_json_value(value: Any) -> Any:
    """Convert NumPy/Pandas scalars and NaN/Inf into JSON-safe Python values."""
    if value is None:
        return None
    if isinstance(value, (float, np.floating)):
        if np.isnan(value) or np.isinf(value):
            return None
        return float(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if pd.isna(value):
        return None
    return value


def _records_clean(df: pd.DataFrame) -> list[dict[str, Any]]:
    records = []
    for row in df.to_dict(orient="records"):
        records.append({k: _clean_json_value(v) for k, v in row.items()})
    return records


def _load_dataframes() -> tuple[pd.DataFrame, pd.DataFrame]:
    db = get_db()
    tel_rows = db.execute(
        """
        SELECT id, recorded_date, distance_km, soc_pct, soh_pct, battery_temp_c,
               pack_voltage_v, efficiency_wh_km, regen_pct, dominant_mode,
               predicted_range_km, data_source, is_demo
        FROM telemetry_logs
        ORDER BY recorded_date ASC
        """
    ).fetchall()
    chg_rows = db.execute(
        """
        SELECT id, session_date, start_time, location, charger_type,
               start_soc, end_soc, energy_kwh, duration_min, peak_temp_c,
               data_source, is_demo
        FROM charging_sessions
        ORDER BY session_date ASC, start_time ASC
        """
    ).fetchall()

    df_tel = pd.DataFrame([dict(r) for r in tel_rows])
    df_chg = pd.DataFrame([dict(r) for r in chg_rows])

    if not df_tel.empty:
        df_tel["dt"] = pd.to_datetime(df_tel["recorded_date"], errors="coerce")
        for col in ("distance_km", "soc_pct", "soh_pct", "battery_temp_c", "pack_voltage_v", "efficiency_wh_km", "regen_pct", "predicted_range_km"):
            df_tel[col] = pd.to_numeric(df_tel[col], errors="coerce")
        df_tel = df_tel.sort_values("dt").reset_index(drop=True)

    if not df_chg.empty:
        df_chg["dt"] = pd.to_datetime(df_chg["session_date"], errors="coerce")
        for col in ("start_soc", "end_soc", "energy_kwh", "duration_min", "peak_temp_c"):
            df_chg[col] = pd.to_numeric(df_chg[col], errors="coerce")
        df_chg["delta_soc"] = df_chg["end_soc"] - df_chg["start_soc"]
        df_chg["avg_charge_kw"] = np.where(
            df_chg["duration_min"] > 0,
            df_chg["energy_kwh"] / (df_chg["duration_min"] / 60.0),
            np.nan,
        )
        # Accounting for ~90% AC / ~92% DC wall-to-battery charging efficiency estimate
        eff_factor = np.where(df_chg["charger_type"] == "DC Fast", 0.92, 0.90)
        df_chg["implied_pack_kwh"] = np.where(
            df_chg["delta_soc"] >= 20.0,
            (df_chg["energy_kwh"] * eff_factor) / (df_chg["delta_soc"] / 100.0),
            np.nan,
        )
        df_chg = df_chg.sort_values(["dt", "start_time"]).reset_index(drop=True)

    return df_tel, df_chg


def _filter_window(df: pd.DataFrame, window: str) -> pd.DataFrame:
    if df.empty or window == "all":
        return df.copy()
    days_map = {"7d": 7, "14d": 14, "30d": 30}
    days = days_map.get(window)
    if not days:
        return df.copy()
    max_dt = df["dt"].max()
    cutoff = max_dt - timedelta(days=days - 1)
    return df[df["dt"] >= cutoff].copy().reset_index(drop=True)


def estimate_battery_health(
    df_tel: pd.DataFrame,
    df_chg: pd.DataFrame,
    nominal_capacity_kwh: float,
) -> dict[str, Any]:
    """Estimate battery health ONLY when sufficient historical data exists."""
    soh_series = df_tel.dropna(subset=["soh_pct"]) if not df_tel.empty else pd.DataFrame()
    cap_series = df_chg.dropna(subset=["implied_pack_kwh"]) if not df_chg.empty else pd.DataFrame()
    # Keep physically plausible implied capacities (50% - 115% of nominal pack)
    if not cap_series.empty:
        cap_series = cap_series[
            (cap_series["implied_pack_kwh"] >= nominal_capacity_kwh * 0.50)
            & (cap_series["implied_pack_kwh"] <= nominal_capacity_kwh * 1.15)
        ]

    has_capacity_est = len(cap_series) >= MIN_SESSIONS_FOR_CAPACITY_EST
    has_soh_trend = len(soh_series) >= MIN_ROWS_FOR_SOH_TREND

    methodology_notes = [
        "Battery Health (SoH %) is NOT equal to current battery percentage (SoC %).",
        "Individual battery cell health cannot be measured without live cell-level BMS telemetry.",
        "Implied capacity estimate uses charging sessions with >= 20% SoC gain and assumed wall-to-pack efficiency (90% AC / 92% DC).",
        "Linear degradation trend uses scikit-learn LinearRegression across dated SoH records when >= 8 points exist.",
    ]

    if not has_capacity_est and not has_soh_trend:
        return {
            "status": "insufficient_data",
            "estimated_soh_pct": None,
            "uncertainty_pct": None,
            "confidence_label": "Insufficient Data",
            "method_used": "None (thresholds not met)",
            "degradation_slope_per_30d_pct": None,
            "degradation_pattern": "Not enough historical records to detect degradation.",
            "r2_score": None,
            "capacity_sample_count": int(len(cap_series)),
            "soh_sample_count": int(len(soh_series)),
            "thresholds": {
                "min_charging_sessions": MIN_SESSIONS_FOR_CAPACITY_EST,
                "min_soh_records": MIN_ROWS_FOR_SOH_TREND,
            },
            "implied_capacity_kwh": None,
            "nominal_capacity_kwh": nominal_capacity_kwh,
            "methodology": methodology_notes,
            "is_estimate": True,
            "cell_level_available": False,
        }

    capacity_est_pct = None
    capacity_std_pct = None
    implied_mean_kwh = None
    if has_capacity_est:
        implied_vals = cap_series["implied_pack_kwh"].to_numpy(dtype=float)
        implied_mean_kwh = float(np.mean(implied_vals))
        implied_std_kwh = float(np.std(implied_vals, ddof=1)) if len(implied_vals) > 1 else 0.12
        capacity_est_pct = float(np.clip((implied_mean_kwh / nominal_capacity_kwh) * 100.0, 50.0, 100.0))
        capacity_std_pct = float(max(1.8, (implied_std_kwh / nominal_capacity_kwh) * 100.0 + 1.5))

    slope_per_30d = None
    r2_val = None
    latest_soh_trend = None
    soh_residual_std = None
    degradation_pattern = "Insufficient SoH trend points"

    if has_soh_trend:
        base_dt = soh_series["dt"].min()
        x_days = (soh_series["dt"] - base_dt).dt.days.to_numpy(dtype=float).reshape(-1, 1)
        y_soh = soh_series["soh_pct"].to_numpy(dtype=float)
        if np.ptp(x_days) > 0:
            reg = LinearRegression().fit(x_days, y_soh)
            preds = reg.predict(x_days)
            slope_per_30d = float(reg.coef_[0] * 30.0)
            latest_soh_trend = float(np.clip(preds[-1], 50.0, 100.0))
            residuals = y_soh - preds
            soh_residual_std = float(np.std(residuals, ddof=1)) if len(residuals) > 2 else 0.4
            ss_tot = float(np.sum((y_soh - np.mean(y_soh)) ** 2))
            r2_val = float(1.0 - np.sum(residuals ** 2) / ss_tot) if ss_tot > 0 else 1.0

            if slope_per_30d > -0.25:
                degradation_pattern = "Stable (minimal short-term decline)"
            elif slope_per_30d > -0.8:
                degradation_pattern = "Gradual wear pattern observed"
            else:
                degradation_pattern = "Faster-than-typical decline — verify with service center"
        else:
            latest_soh_trend = float(np.mean(y_soh))
            soh_residual_std = 1.2
            degradation_pattern = "Single-date snapshot (no time span yet)"

    # Combine honestly without overstating confidence
    if has_soh_trend and has_capacity_est:
        est_soh = round(0.65 * latest_soh_trend + 0.35 * capacity_est_pct, 1)
        uncertainty = round(max(1.8, (soh_residual_std or 0.5) + 0.35 * (capacity_std_pct or 2.5)), 1)
        method_used = "Combined scikit-learn SoH LinearRegression + Charging Capacity Proxy"
        confidence_label = "Moderate (Demo/Estimated)" if uncertainty <= 3.5 else "Low-Moderate"
    elif has_soh_trend:
        est_soh = round(latest_soh_trend, 1)
        uncertainty = round(max(1.2, (soh_residual_std or 0.5) + 0.8), 1)
        method_used = "scikit-learn LinearRegression on Historical SoH Records"
        confidence_label = "Moderate (Record-Based Estimate)"
    else:
        est_soh = round(capacity_est_pct, 1)
        uncertainty = round(max(2.5, capacity_std_pct or 3.0), 1)
        method_used = "Implied Energy-to-SoC Charging Session Proxy"
        confidence_label = "Low-Moderate (Proxy Estimate)"

    # Lower confidence if dataset mixes demo rows
    is_demo_mix = bool(
        (not df_tel.empty and (df_tel["data_source"] == "demo").any())
        or (not df_chg.empty and (df_chg["data_source"] == "demo").any())
    )

    return {
        "status": "estimated",
        "estimated_soh_pct": est_soh,
        "uncertainty_pct": uncertainty,
        "range_low_pct": round(max(0.0, est_soh - uncertainty), 1),
        "range_high_pct": round(min(100.0, est_soh + uncertainty), 1),
        "confidence_label": confidence_label,
        "method_used": method_used,
        "degradation_slope_per_30d_pct": round(slope_per_30d, 2) if slope_per_30d is not None else None,
        "degradation_pattern": degradation_pattern,
        "r2_score": round(r2_val, 3) if r2_val is not None else None,
        "capacity_sample_count": int(len(cap_series)),
        "soh_sample_count": int(len(soh_series)),
        "implied_capacity_kwh": round(implied_mean_kwh, 2) if implied_mean_kwh is not None else None,
        "nominal_capacity_kwh": nominal_capacity_kwh,
        "contains_demo_data": is_demo_mix,
        "methodology": methodology_notes,
        "is_estimate": True,
        "cell_level_available": False,
    }


def detect_anomalies(df_tel: pd.DataFrame) -> dict[str, Any]:
    """Identify unusual changes in recorded readings via IsolationForest or robust z-score."""
    if df_tel.empty or len(df_tel) < 5:
        return {
            "method": "Insufficient data (< 5 records)",
            "count": 0,
            "items": [],
            "anomaly_dates": [],
        }

    feature_cols = ["efficiency_wh_km", "soc_pct"]
    if df_tel["battery_temp_c"].notna().sum() >= max(5, len(df_tel) // 2):
        feature_cols.append("battery_temp_c")

    valid_df = df_tel.dropna(subset=feature_cols).copy()
    anomalies: list[dict[str, Any]] = []
    method = "IQR / Z-Score Threshold"

    if len(valid_df) >= MIN_ROWS_FOR_ISO_FOREST:
        method = "scikit-learn IsolationForest"
        X = valid_df[feature_cols].to_numpy(dtype=float)
        model = IsolationForest(contamination=0.14, random_state=42)
        preds = model.fit_predict(X)
        valid_df["is_anomaly"] = preds == -1
    else:
        eff_mean = valid_df["efficiency_wh_km"].mean()
        eff_std = valid_df["efficiency_wh_km"].std(ddof=0) or 1.0
        z_eff = np.abs((valid_df["efficiency_wh_km"] - eff_mean) / eff_std)
        valid_df["is_anomaly"] = z_eff >= 1.8

    eff_median = float(df_tel["efficiency_wh_km"].median())
    temp_vals = df_tel["battery_temp_c"].dropna()
    temp_median = float(temp_vals.median()) if not temp_vals.empty else None

    flagged = valid_df[valid_df["is_anomaly"]]
    for _, row in flagged.iterrows():
        reasons = []
        eff_diff = row["efficiency_wh_km"] - eff_median
        if abs(eff_diff) >= 3.5:
            direction = "above" if eff_diff > 0 else "below"
            reasons.append(f"Energy use {row['efficiency_wh_km']:.1f} Wh/km ({abs(eff_diff):.1f} {direction} median)")
        if temp_median is not None and pd.notna(row["battery_temp_c"]) and abs(row["battery_temp_c"] - temp_median) >= 2.2:
            direction = "higher" if row["battery_temp_c"] > temp_median else "lower"
            reasons.append(f"Pack temp {row['battery_temp_c']:.1f} °C ({direction} than typical)")
        if row["soc_pct"] <= 20:
            reasons.append(f"Low SoC reading ({row['soc_pct']:.0f}%)")
        if row["soc_pct"] >= 96:
            reasons.append(f"Very high SoC ({row['soc_pct']:.0f}%)")
        if not reasons:
            reasons.append(f"Unusual combined profile ({row['dominant_mode']} mode, {row['efficiency_wh_km']:.1f} Wh/km)")

        anomalies.append(
            {
                "recorded_date": row["recorded_date"],
                "data_source": row["data_source"],
                "dominant_mode": row["dominant_mode"],
                "efficiency_wh_km": _clean_json_value(row["efficiency_wh_km"]),
                "battery_temp_c": _clean_json_value(row["battery_temp_c"]),
                "soc_pct": _clean_json_value(row["soc_pct"]),
                "reason": "; ".join(reasons),
            }
        )

    return {
        "method": method,
        "count": len(anomalies),
        "items": anomalies,
        "anomaly_dates": [a["recorded_date"] for a in anomalies],
    }


def analyze_charging_habits(df_chg: pd.DataFrame) -> dict[str, Any]:
    """Analyze charging duration, AC/DC mix, SoC bands, and generate recommendations."""
    if df_chg.empty:
        return {
            "total_sessions": 0,
            "ac_count": 0,
            "dc_count": 0,
            "dc_share_pct": 0.0,
            "total_energy_kwh": 0.0,
            "avg_duration_min": None,
            "avg_charge_kw": None,
            "deep_discharge_count": 0,
            "high_charge_count": 0,
            "ac_avg_peak_temp_c": None,
            "dc_avg_peak_temp_c": None,
            "temp_readings_present": 0,
            "recommendations": [
                "No charging sessions logged yet. Import a charging CSV or keep logging AC/DC sessions to unlock habit recommendations."
            ],
        }

    ac_df = df_chg[df_chg["charger_type"] != "DC Fast"]
    dc_df = df_chg[df_chg["charger_type"] == "DC Fast"]
    total = len(df_chg)
    dc_share = round((len(dc_df) / total) * 100.0, 1)
    deep_count = int((df_chg["start_soc"] < 20).sum())
    high_count = int((df_chg["end_soc"] > 90).sum())
    ac_peaks = ac_df["peak_temp_c"].dropna()
    dc_peaks = dc_df["peak_temp_c"].dropna()
    valid_kw = df_chg["avg_charge_kw"].dropna()

    recs: list[str] = []
    if dc_share >= 35:
        recs.append(
            f"DC fast charging accounts for {dc_share}% of sessions. Favor AC home charging for daily commutes to lower thermal stress."
        )
    else:
        recs.append(
            f"Good charging balance: {round(100 - dc_share, 1)}% AC slow charging vs. {dc_share}% DC fast charging."
        )
    if deep_count >= 2:
        recs.append(
            f"{deep_count} session(s) started below 20% SoC. Try plugging in around 20–30% for gentler lithium cycling."
        )
    if high_count >= 2:
        recs.append(
            f"{high_count} session(s) charged past 90% SoC. Stopping around 80–85% on normal days reduces high-voltage dwell (occasionally charge to 100% AC for balancing)."
        )
    if not ac_peaks.empty and not dc_peaks.empty:
        diff = float(dc_peaks.mean() - ac_peaks.mean())
        if diff >= 3.0:
            recs.append(
                f"Recorded DC peak temperatures average +{diff:.1f} °C higher than AC sessions. Allow a short cool-down after brisk rides before fast charging."
            )
    if len(recs) == 1:
        recs.append("Maintain weekly cold tyre-pressure checks and smooth regen usage to keep charging frequency low.")

    return {
        "total_sessions": total,
        "ac_count": int(len(ac_df)),
        "dc_count": int(len(dc_df)),
        "dc_share_pct": dc_share,
        "total_energy_kwh": round(float(df_chg["energy_kwh"].sum()), 2),
        "avg_duration_min": round(float(df_chg["duration_min"].mean()), 1),
        "avg_charge_kw": round(float(valid_kw.mean()), 2) if not valid_kw.empty else None,
        "deep_discharge_count": deep_count,
        "high_charge_count": high_count,
        "ac_avg_peak_temp_c": round(float(ac_peaks.mean()), 1) if not ac_peaks.empty else None,
        "dc_avg_peak_temp_c": round(float(dc_peaks.mean()), 1) if not dc_peaks.empty else None,
        "temp_readings_present": int(df_chg["peak_temp_c"].notna().sum()),
        "recommendations": recs,
    }


def _summarize_slice(df: pd.DataFrame) -> dict[str, Any]:
    if df.empty:
        return {
            "days": 0,
            "distance_km": 0.0,
            "avg_soc_pct": None,
            "avg_eff_wh_km": None,
            "avg_temp_c": None,
            "avg_regen_pct": None,
        }
    temp_s = df["battery_temp_c"].dropna()
    regen_s = df["regen_pct"].dropna()
    return {
        "days": int(len(df)),
        "distance_km": round(float(df["distance_km"].sum()), 1),
        "avg_soc_pct": round(float(df["soc_pct"].mean()), 1),
        "avg_eff_wh_km": round(float(df["efficiency_wh_km"].mean()), 1),
        "avg_temp_c": round(float(temp_s.mean()), 1) if not temp_s.empty else None,
        "avg_regen_pct": round(float(regen_s.mean()), 1) if not regen_s.empty else None,
    }


def build_period_comparison(df_tel: pd.DataFrame) -> dict[str, Any]:
    """Compare recent 7-day slice vs. previous 7-day slice."""
    if df_tel.empty:
        return {"available": False, "recent": _summarize_slice(df_tel), "previous": _summarize_slice(df_tel)}

    max_dt = df_tel["dt"].max()
    recent_start = max_dt - timedelta(days=6)
    prev_start = recent_start - timedelta(days=7)

    recent_df = df_tel[df_tel["dt"] >= recent_start]
    prev_df = df_tel[(df_tel["dt"] >= prev_start) & (df_tel["dt"] < recent_start)]

    recent_stats = _summarize_slice(recent_df)
    prev_stats = _summarize_slice(prev_df)

    def delta(a, b):
        return round(a - b, 1) if (a is not None and b is not None) else None

    return {
        "available": len(prev_df) >= 2 and len(recent_df) >= 2,
        "recent_label": "Last 7 Logged Days",
        "previous_label": "Prior 7 Logged Days",
        "recent": recent_stats,
        "previous": prev_stats,
        "deltas": {
            "distance_km": delta(recent_stats["distance_km"], prev_stats["distance_km"]),
            "avg_eff_wh_km": delta(recent_stats["avg_eff_wh_km"], prev_stats["avg_eff_wh_km"]),
            "avg_soc_pct": delta(recent_stats["avg_soc_pct"], prev_stats["avg_soc_pct"]),
            "avg_temp_c": delta(recent_stats["avg_temp_c"], prev_stats["avg_temp_c"]),
        },
    }


def get_battery_analytics(window: str = "all") -> dict[str, Any]:
    """Return full Phase 3 battery analytics bundle for dashboard & Plotly charts."""
    profile = get_profile()
    nominal_kwh = float(profile.get("battery_variant_kwh", 2.9))
    df_tel_all, df_chg_all = _load_dataframes()

    df_tel = _filter_window(df_tel_all, window)
    df_chg = _filter_window(df_chg_all, window)

    # Rolling 3-point efficiency average (real computed curve, never imputes NaN temps)
    if not df_tel.empty:
        df_tel["eff_rolling_avg"] = (
            df_tel["efficiency_wh_km"].rolling(window=3, min_periods=1).mean().round(2)
        )
        df_tel["energy_consumed_kwh"] = (
            (df_tel["distance_km"] * df_tel["efficiency_wh_km"]) / 1000.0
        ).round(2)

    health = estimate_battery_health(df_tel_all, df_chg_all, nominal_kwh)
    anomalies = detect_anomalies(df_tel)
    habits = analyze_charging_habits(df_chg)
    comparison = build_period_comparison(df_tel_all)

    temp_present = int(df_tel["battery_temp_c"].notna().sum()) if not df_tel.empty else 0
    temp_missing = int(df_tel["battery_temp_c"].isna().sum()) if not df_tel.empty else 0
    volt_present = int(df_tel["pack_voltage_v"].notna().sum()) if not df_tel.empty else 0
    imported_tel_count = int((df_tel_all["data_source"] == "imported_csv").sum()) if not df_tel_all.empty else 0
    imported_chg_count = int((df_chg_all["data_source"] == "imported_csv").sum()) if not df_chg_all.empty else 0

    telemetry_records = (
        _records_clean(df_tel.drop(columns=["dt"])) if not df_tel.empty else []
    )
    charging_records = (
        _records_clean(df_chg.drop(columns=["dt"]).sort_values(["session_date", "start_time"], ascending=False))
        if not df_chg.empty
        else []
    )

    latest_soc = _clean_json_value(df_tel["soc_pct"].iloc[-1]) if not df_tel.empty else None
    avg_eff = round(float(df_tel["efficiency_wh_km"].mean()), 1) if not df_tel.empty else None
    total_energy_consumed = (
        round(float(df_tel["energy_consumed_kwh"].sum()), 2) if not df_tel.empty else 0.0
    )
    temp_avg = (
        round(float(df_tel["battery_temp_c"].dropna().mean()), 1) if temp_present > 0 else None
    )

    return {
        "window": window,
        "profile": profile,
        "summary": {
            "latest_soc_pct": latest_soc,
            "avg_efficiency_wh_km": avg_eff,
            "total_energy_consumed_kwh": total_energy_consumed,
            "avg_temp_c": temp_avg,
            "temp_readings_present": temp_present,
            "temp_readings_missing": temp_missing,
            "voltage_readings_present": volt_present,
            "records_count": int(len(df_tel)),
            "imported_telemetry_count": imported_tel_count,
            "imported_charging_count": imported_chg_count,
            "has_imported_data": (imported_tel_count + imported_chg_count) > 0,
        },
        "health_estimate": health,
        "anomalies": anomalies,
        "charging_habits": habits,
        "period_comparison": comparison,
        "telemetry": telemetry_records,
        "charging_sessions": charging_records,
        "disclaimers": [
            "Current battery percentage (SoC %) is separate from estimated Battery Health (SoH %).",
            "Individual cell-level health cannot be measured without live cell-level BMS data.",
            "Missing temperature or voltage values remain blank (null) and are never fabricated.",
        ],
    }


def generate_battery_report(period: str = "weekly") -> dict[str, Any]:
    """Generate a structured weekly or monthly battery report + Markdown export."""
    period_key = "monthly" if period == "monthly" else "weekly"
    days = 30 if period_key == "monthly" else 7
    profile = get_profile()
    df_tel_all, df_chg_all = _load_dataframes()

    if not df_tel_all.empty:
        max_dt = df_tel_all["dt"].max()
        cutoff = max_dt - timedelta(days=days - 1)
        df_tel = df_tel_all[df_tel_all["dt"] >= cutoff].copy()
        start_label = df_tel["recorded_date"].min()
        end_label = df_tel["recorded_date"].max()
    else:
        df_tel = df_tel_all
        start_label = "N/A"
        end_label = "N/A"

    if not df_chg_all.empty:
        cutoff_chg = (df_tel_all["dt"].max() if not df_tel_all.empty else df_chg_all["dt"].max()) - timedelta(days=days - 1)
        df_chg = df_chg_all[df_chg_all["dt"] >= cutoff_chg].copy()
    else:
        df_chg = df_chg_all

    slice_summary = _summarize_slice(df_tel)
    habits = analyze_charging_habits(df_chg)
    anomalies = detect_anomalies(df_tel)
    health = estimate_battery_health(df_tel_all, df_chg_all, float(profile.get("battery_variant_kwh", 2.9)))

    demo_rows = int((df_tel["data_source"] == "demo").sum()) if not df_tel.empty else 0
    csv_rows = int((df_tel["data_source"] == "imported_csv").sum()) if not df_tel.empty else 0
    temp_present = int(df_tel["battery_temp_c"].notna().sum()) if not df_tel.empty else 0
    temp_missing = int(df_tel["battery_temp_c"].isna().sum()) if not df_tel.empty else 0

    health_line = (
        f"{health['estimated_soh_pct']}% ± {health['uncertainty_pct']}% ({health['method_used']})"
        if health["status"] == "estimated"
        else "Insufficient historical data for a reliable estimate"
    )
    temp_line = (
        f"{slice_summary['avg_temp_c']} °C average ({temp_present} recorded, {temp_missing} missing)"
        if slice_summary["avg_temp_c"] is not None
        else f"Unavailable ({temp_missing} missing temperature readings)"
    )

    md_lines = [
        f"# Ather SmartRide — {period_key.title()} Battery Report",
        f"**Scooter:** {profile.get('model_name')} ({profile.get('battery_variant_kwh')} kWh)",
        f"**Window:** {start_label} to {end_label} ({slice_summary['days']} logged day(s))",
        f"**Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        f"**Data Provenance:** {csv_rows} CSV-imported record(s), {demo_rows} DEMO DATA record(s)",
        "",
        "## Key Metrics",
        f"- **Distance Logged:** {slice_summary['distance_km']} km",
        f"- **Average Battery Percentage (SoC):** {slice_summary['avg_soc_pct'] if slice_summary['avg_soc_pct'] is not None else 'N/A'}%",
        f"- **Average Energy Consumption:** {slice_summary['avg_eff_wh_km'] if slice_summary['avg_eff_wh_km'] is not None else 'N/A'} Wh/km",
        f"- **Battery Temperature:** {temp_line}",
        f"- **Estimated Battery Health (SoH):** {health_line}",
        "",
        "## Charging Summary",
        f"- **Sessions:** {habits['total_sessions']} ({habits['ac_count']} AC Slow / {habits['dc_count']} DC Fast)",
        f"- **Energy Added:** {habits['total_energy_kwh']} kWh",
        f"- **Average Duration:** {habits['avg_duration_min'] if habits['avg_duration_min'] is not None else 'N/A'} min",
        f"- **Deep Discharges (<20% SoC):** {habits['deep_discharge_count']}",
        f"- **High Charges (>90% SoC):** {habits['high_charge_count']}",
        "",
        f"## Unusual Readings ({anomalies['count']} detected via {anomalies['method']})",
    ]
    if anomalies["items"]:
        for a in anomalies["items"]:
            md_lines.append(f"- **{a['recorded_date']}:** {a['reason']}")
    else:
        md_lines.append("- No unusual readings flagged in this reporting window.")

    md_lines.extend(["", "## Recommendations"])
    for rec in habits["recommendations"]:
        md_lines.append(f"- {rec}")

    md_lines.extend(
        [
            "",
            "---",
            "*Disclaimer: Battery percentage (SoC) does not equal Battery Health (SoH). "
            "Individual cell health is unavailable without live cell-level BMS telemetry. "
            "Not connected to Ather servers.*",
        ]
    )

    return {
        "period": period_key,
        "window_days": days,
        "start_date": start_label,
        "end_date": end_label,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "provenance": {
            "imported_csv_rows": csv_rows,
            "demo_rows": demo_rows,
            "temp_readings_present": temp_present,
            "temp_readings_missing": temp_missing,
        },
        "metrics": slice_summary,
        "charging": habits,
        "health_estimate": health,
        "anomalies": anomalies,
        "recommendations": habits["recommendations"],
        "markdown": "\n".join(md_lines),
    }


def _parse_optional_float(val: Any, min_v: float, max_v: float, field_name: str) -> tuple[float | None, str | None]:
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return None, None
    s = str(val).strip()
    if not s or s.lower() in ("nan", "null", "none", "n/a", "-"):
        return None, None
    try:
        num = float(s)
    except ValueError:
        return None, f"Invalid number for '{field_name}': {s!r}"
    if num < min_v or num > max_v:
        return None, f"'{field_name}' out of bounds ({min_v} to {max_v}): {num}"
    return round(num, 2), None


def import_telemetry_csv(raw_bytes: bytes) -> dict[str, Any]:
    """Validate and upsert telemetry CSV records into SQLite, preserving missing values."""
    if not raw_bytes:
        raise ValueError("Uploaded CSV file is empty.")
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("CSV file must be UTF-8 encoded text.") from exc

    try:
        df = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
    except Exception as exc:
        raise ValueError(f"Could not parse CSV file: {exc}") from exc

    df.columns = [str(c).strip().lower() for c in df.columns]
    required = {"recorded_date", "distance_km", "soc_pct", "efficiency_wh_km"}
    missing_cols = sorted(required - set(df.columns))
    if missing_cols:
        raise ValueError(f"Missing required column(s): {', '.join(missing_cols)}")

    valid_rows = []
    errors = []
    missing_temp_count = 0
    missing_volt_count = 0

    for idx, row in df.iterrows():
        line_no = idx + 2
        date_raw = str(row.get("recorded_date", "")).strip()
        try:
            dt_str = pd.to_datetime(date_raw, format="mixed").strftime("%Y-%m-%d")
        except Exception:
            errors.append(f"Row {line_no}: invalid date '{date_raw}'")
            continue

        dist, err = _parse_optional_float(row.get("distance_km"), 0.0, 500.0, "distance_km")
        if err or dist is None:
            errors.append(f"Row {line_no}: {err or 'distance_km is required'}")
            continue

        soc, err = _parse_optional_float(row.get("soc_pct"), 0.0, 100.0, "soc_pct")
        if err or soc is None:
            errors.append(f"Row {line_no}: {err or 'soc_pct is required'}")
            continue

        eff, err = _parse_optional_float(row.get("efficiency_wh_km"), 5.0, 120.0, "efficiency_wh_km")
        if err or eff is None:
            errors.append(f"Row {line_no}: {err or 'efficiency_wh_km is required'}")
            continue

        temp_c, err = _parse_optional_float(row.get("battery_temp_c"), -10.0, 80.0, "battery_temp_c")
        if err:
            errors.append(f"Row {line_no}: {err}")
            continue
        if temp_c is None:
            missing_temp_count += 1

        volt_v, err = _parse_optional_float(row.get("pack_voltage_v"), 30.0, 90.0, "pack_voltage_v")
        if err:
            errors.append(f"Row {line_no}: {err}")
            continue
        if volt_v is None:
            missing_volt_count += 1

        soh, err = _parse_optional_float(row.get("soh_pct"), 40.0, 100.0, "soh_pct")
        if err:
            errors.append(f"Row {line_no}: {err}")
            continue

        regen, err = _parse_optional_float(row.get("regen_pct"), 0.0, 60.0, "regen_pct")
        if err:
            errors.append(f"Row {line_no}: {err}")
            continue

        pred_range, err = _parse_optional_float(row.get("predicted_range_km"), 0.0, 250.0, "predicted_range_km")
        if err:
            errors.append(f"Row {line_no}: {err}")
            continue

        mode_raw = str(row.get("dominant_mode", "SmartEco")).strip() or "SmartEco"
        matched_mode = next((m for m in ALLOWED_MODES if m.lower() == mode_raw.lower()), "SmartEco")

        valid_rows.append(
            (dt_str, dist, soc, soh, temp_c, volt_v, eff, regen, matched_mode, pred_range)
        )

    if not valid_rows:
        return {
            "imported_count": 0,
            "skipped_count": len(errors),
            "missing_temp_count": missing_temp_count,
            "missing_voltage_count": missing_volt_count,
            "errors": errors[:25],
            "message": "No valid rows found in CSV.",
        }

    db = get_db()
    for vals in valid_rows:
        db.execute(
            """
            INSERT INTO telemetry_logs (
                recorded_date, distance_km, soc_pct, soh_pct, battery_temp_c,
                pack_voltage_v, efficiency_wh_km, regen_pct, dominant_mode,
                predicted_range_km, data_source, is_demo
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'imported_csv', 0)
            ON CONFLICT(recorded_date) DO UPDATE SET
                distance_km = excluded.distance_km,
                soc_pct = excluded.soc_pct,
                soh_pct = excluded.soh_pct,
                battery_temp_c = excluded.battery_temp_c,
                pack_voltage_v = excluded.pack_voltage_v,
                efficiency_wh_km = excluded.efficiency_wh_km,
                regen_pct = excluded.regen_pct,
                dominant_mode = excluded.dominant_mode,
                predicted_range_km = excluded.predicted_range_km,
                data_source = 'imported_csv',
                is_demo = 0
            """,
            vals,
        )
    db.commit()

    return {
        "imported_count": len(valid_rows),
        "skipped_count": len(errors),
        "missing_temp_count": missing_temp_count,
        "missing_voltage_count": missing_volt_count,
        "errors": errors[:25],
        "message": f"Imported {len(valid_rows)} telemetry record(s) into SQLite (missing temps/voltages preserved as blank).",
    }


def import_charging_csv(raw_bytes: bytes) -> dict[str, Any]:
    """Validate and insert charging session CSV records into SQLite."""
    if not raw_bytes:
        raise ValueError("Uploaded CSV file is empty.")
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("CSV file must be UTF-8 encoded text.") from exc

    try:
        df = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
    except Exception as exc:
        raise ValueError(f"Could not parse CSV file: {exc}") from exc

    df.columns = [str(c).strip().lower() for c in df.columns]
    required = {"session_date", "start_soc", "end_soc", "energy_kwh", "duration_min"}
    missing_cols = sorted(required - set(df.columns))
    if missing_cols:
        raise ValueError(f"Missing required column(s): {', '.join(missing_cols)}")

    valid_rows = []
    errors = []
    missing_temp_count = 0

    for idx, row in df.iterrows():
        line_no = idx + 2
        date_raw = str(row.get("session_date", "")).strip()
        try:
            dt_str = pd.to_datetime(date_raw, format="mixed").strftime("%Y-%m-%d")
        except Exception:
            errors.append(f"Row {line_no}: invalid session_date '{date_raw}'")
            continue

        start_soc, err = _parse_optional_float(row.get("start_soc"), 0.0, 100.0, "start_soc")
        if err or start_soc is None:
            errors.append(f"Row {line_no}: {err or 'start_soc is required'}")
            continue
        end_soc, err = _parse_optional_float(row.get("end_soc"), 0.0, 100.0, "end_soc")
        if err or end_soc is None:
            errors.append(f"Row {line_no}: {err or 'end_soc is required'}")
            continue
        if end_soc <= start_soc:
            errors.append(f"Row {line_no}: end_soc ({end_soc}) must be greater than start_soc ({start_soc})")
            continue

        energy, err = _parse_optional_float(row.get("energy_kwh"), 0.05, 10.0, "energy_kwh")
        if err or energy is None:
            errors.append(f"Row {line_no}: {err or 'energy_kwh is required'}")
            continue

        dur_f, err = _parse_optional_float(row.get("duration_min"), 1.0, 1440.0, "duration_min")
        if err or dur_f is None:
            errors.append(f"Row {line_no}: {err or 'duration_min is required'}")
            continue

        peak_temp, err = _parse_optional_float(row.get("peak_temp_c"), -10.0, 80.0, "peak_temp_c")
        if err:
            errors.append(f"Row {line_no}: {err}")
            continue
        if peak_temp is None:
            missing_temp_count += 1

        start_time = str(row.get("start_time", "00:00")).strip() or "00:00"
        location = (str(row.get("location", "Imported Charger")).strip() or "Imported Charger")[:80]
        ctype_raw = str(row.get("charger_type", "AC Slow")).strip()
        charger_type = "DC Fast" if "dc" in ctype_raw.lower() or "fast" in ctype_raw.lower() else "AC Slow"

        valid_rows.append(
            (dt_str, start_time, location, charger_type, start_soc, end_soc, energy, int(round(dur_f)), peak_temp)
        )

    if not valid_rows:
        return {
            "imported_count": 0,
            "skipped_count": len(errors),
            "missing_temp_count": missing_temp_count,
            "errors": errors[:25],
            "message": "No valid charging rows found in CSV.",
        }

    db = get_db()
    for vals in valid_rows:
        db.execute(
            """
            INSERT INTO charging_sessions (
                session_date, start_time, location, charger_type,
                start_soc, end_soc, energy_kwh, duration_min, peak_temp_c,
                data_source, is_demo
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'imported_csv', 0)
            """,
            vals,
        )
    db.commit()

    return {
        "imported_count": len(valid_rows),
        "skipped_count": len(errors),
        "missing_temp_count": missing_temp_count,
        "errors": errors[:25],
        "message": f"Imported {len(valid_rows)} charging session(s) into SQLite.",
    }


def delete_imported_records() -> dict[str, int]:
    """Delete only user-imported CSV records, preserving DEMO DATA baseline."""
    db = get_db()
    t_cur = db.execute("DELETE FROM telemetry_logs WHERE data_source = 'imported_csv'")
    c_cur = db.execute("DELETE FROM charging_sessions WHERE data_source = 'imported_csv'")
    db.commit()
    return {
        "deleted_telemetry": t_cur.rowcount,
        "deleted_charging": c_cur.rowcount,
    }
