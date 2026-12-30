"""HTML page routes for all six Ather SmartRide sections."""

from flask import Blueprint, render_template

from smartride.demo_data import RIDE_MODE_SPECS
from smartride.services.assistant_service import (
    build_scooter_context,
    get_assistant_status,
    get_messages,
)
from smartride.services.battery_intelligence_service import (
    generate_battery_report,
    get_battery_analytics,
)
from smartride.services.maintenance_intelligence_service import (
    generate_monthly_maintenance_report,
    get_maintenance_dashboard_bundle,
)
from smartride.services.range_ml_service import (
    get_ml_status,
    predict_range_ml,
)
from smartride.services.telemetry_service import (
    calculate_range_estimate,
    get_battery_modules,
    get_charging_sessions,
    get_dashboard_summary,
    get_maintenance_items,
    get_profile,
    get_telemetry_series,
)

pages_bp = Blueprint("pages", __name__)


@pages_bp.route("/")
def dashboard():
    summary = get_dashboard_summary()
    ml_status = get_ml_status()
    return render_template(
        "pages/dashboard.html",
        page_title="Dashboard",
        active_nav="dashboard",
        summary=summary,
        ml_status=ml_status,
    )


@pages_bp.route("/assistant")
def assistant():
    messages = get_messages()
    summary = get_dashboard_summary()
    assistant_status = get_assistant_status()
    assistant_context = build_scooter_context()
    return render_template(
        "pages/assistant.html",
        page_title="AI Scooter Assistant",
        active_nav="assistant",
        messages=messages,
        summary=summary,
        assistant_status=assistant_status,
        assistant_context=assistant_context,
    )


@pages_bp.route("/battery")
def battery():
    analytics = get_battery_analytics(window="all")
    weekly_report = generate_battery_report(period="weekly")
    return render_template(
        "pages/battery.html",
        page_title="Battery Intelligence",
        active_nav="battery",
        profile=analytics["profile"],
        analytics=analytics,
        weekly_report=weekly_report,
    )


@pages_bp.route("/range-predictor")
def range_predictor():
    profile = get_profile()
    latest_series = get_telemetry_series(1)
    latest = latest_series[-1] if latest_series else {"soc_pct": 81, "soh_pct": 96.3, "efficiency_wh_km": 28.5}
    ml_status = get_ml_status()
    initial_prediction = predict_range_ml(
        {
            "soc_pct": latest.get("soc_pct", 81),
            "efficiency_wh_km": latest.get("efficiency_wh_km", 28.5),
            "avg_speed_kmph": 34,
            "distance_travelled_km": latest.get("distance_km", 35),
            "riding_mode": profile.get("preferred_mode", "SmartEco"),
            "battery_variant_kwh": profile.get("battery_variant_kwh", 2.9),
            "rider_weight_kg": profile.get("rider_weight_kg", 72),
            "ambient_temp_c": 28,
            "elevation_gain_m": 45,
        }
    )
    return render_template(
        "pages/range_predictor.html",
        page_title="Intelligent Range Predictor",
        active_nav="range_predictor",
        profile=profile,
        latest=latest,
        ride_modes=RIDE_MODE_SPECS,
        ml_status=ml_status,
        initial_prediction=initial_prediction,
    )


@pages_bp.route("/maintenance")
def maintenance():
    bundle = get_maintenance_dashboard_bundle()
    initial_report = generate_monthly_maintenance_report(use_ai=False)
    return render_template(
        "pages/maintenance.html",
        page_title="Predictive Maintenance",
        active_nav="maintenance",
        profile=bundle["profile"],
        bundle=bundle,
        items=bundle["items"],
        kpis=bundle["kpis"],
        initial_report=initial_report,
    )


@pages_bp.route("/settings")
def settings():
    profile = get_profile()
    return render_template(
        "pages/settings.html",
        page_title="Settings",
        active_nav="settings",
        profile=profile,
        ride_modes=RIDE_MODE_SPECS,
    )
