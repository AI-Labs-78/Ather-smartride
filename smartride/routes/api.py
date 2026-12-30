"""REST JSON API routes powering interactive charts and Phase 1 controls."""

from flask import Blueprint, Response, jsonify, request, send_file
from pathlib import Path

from config import BASE_DIR
from smartride.db import reset_demo_data
from smartride.services.assistant_service import (
    DEFAULT_SESSION_ID,
    clear_messages,
    generate_reply,
    get_assistant_status,
    get_messages,
)
from smartride.services.battery_intelligence_service import (
    delete_imported_records,
    generate_battery_report,
    get_battery_analytics,
    import_charging_csv,
    import_telemetry_csv,
)
from smartride.services.gemini_client import GeminiError
from smartride.services.maintenance_intelligence_service import (
    add_service_record,
    delete_service_record,
    generate_monthly_maintenance_report,
    get_maintenance_dashboard_bundle,
    get_service_records,
)
from smartride.services.range_ml_service import (
    get_ml_status,
    predict_range_ml,
    train_and_evaluate_models,
)
from smartride.services.telemetry_service import (
    calculate_range_estimate,
    get_battery_modules,
    get_charging_sessions,
    get_dashboard_summary,
    get_maintenance_items,
    get_profile,
    get_telemetry_series,
    toggle_maintenance_ack,
    update_profile,
)

api_bp = Blueprint("api", __name__)


@api_bp.route("/health", methods=["GET"])
def health():
    return jsonify(
        {
            "status": "ok",
            "app": "Ather SmartRide",
            "phase": 1,
            "demo_mode": True,
            "connected_to_ather": False,
        }
    )


@api_bp.route("/dashboard", methods=["GET"])
def api_dashboard():
    return jsonify(get_dashboard_summary())


@api_bp.route("/battery", methods=["GET"])
def api_battery():
    return jsonify(
        {
            "profile": get_profile(),
            "telemetry": get_telemetry_series(14),
            "modules": get_battery_modules(),
            "charging_sessions": get_charging_sessions(),
            "is_demo": True,
        }
    )


@api_bp.route("/battery/analytics", methods=["GET"])
def api_battery_analytics():
    window = str(request.args.get("window", "all")).lower()
    if window not in ("7d", "14d", "30d", "all"):
        window = "all"
    return jsonify(get_battery_analytics(window=window))


@api_bp.route("/battery/report", methods=["GET"])
def api_battery_report():
    period = str(request.args.get("period", "weekly")).lower()
    if period not in ("weekly", "monthly"):
        period = "weekly"
    fmt = str(request.args.get("format", "json")).lower()
    report = generate_battery_report(period=period)
    if fmt in ("md", "markdown"):
        return Response(
            report["markdown"],
            mimetype="text/markdown",
            headers={
                "Content-Disposition": f'attachment; filename="ather_smartride_{period}_battery_report.md"'
            },
        )
    return jsonify(report)


@api_bp.route("/battery/import/telemetry", methods=["POST"])
def api_battery_import_telemetry():
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"error": "Please select a telemetry CSV file to upload."}), 400
    if not file.filename.lower().endswith(".csv"):
        return jsonify({"error": "Only .csv files are accepted."}), 400
    raw = file.read(5 * 1024 * 1024 + 1)
    if len(raw) > 5 * 1024 * 1024:
        return jsonify({"error": "CSV file exceeds 5 MB limit."}), 400
    try:
        result = import_telemetry_csv(raw)
        return jsonify(result), (200 if result["imported_count"] > 0 else 400)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/battery/import/charging", methods=["POST"])
def api_battery_import_charging():
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"error": "Please select a charging CSV file to upload."}), 400
    if not file.filename.lower().endswith(".csv"):
        return jsonify({"error": "Only .csv files are accepted."}), 400
    raw = file.read(5 * 1024 * 1024 + 1)
    if len(raw) > 5 * 1024 * 1024:
        return jsonify({"error": "CSV file exceeds 5 MB limit."}), 400
    try:
        result = import_charging_csv(raw)
        return jsonify(result), (200 if result["imported_count"] > 0 else 400)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/battery/sample-csv/<kind>", methods=["GET"])
def api_battery_sample_csv(kind: str):
    files = {
        "telemetry": Path(BASE_DIR) / "sample_data" / "ather_450x_telemetry_sample.csv",
        "charging": Path(BASE_DIR) / "sample_data" / "ather_450x_charging_sample.csv",
    }
    path = files.get(kind)
    if not path or not path.is_file():
        return jsonify({"error": "Sample CSV type not found."}), 404
    return send_file(path, as_attachment=True, download_name=path.name, mimetype="text/csv")


@api_bp.route("/battery/imported", methods=["DELETE"])
def api_battery_delete_imported():
    deleted = delete_imported_records()
    return jsonify(
        {
            "message": (
                f"Removed {deleted['deleted_telemetry']} imported telemetry and "
                f"{deleted['deleted_charging']} imported charging record(s). DEMO baseline kept."
            ),
            **deleted,
        }
    )


@api_bp.route("/range/estimate", methods=["POST"])
def api_range_estimate():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON body."}), 400
    try:
        result = calculate_range_estimate(payload)
        return jsonify(result)
    except (TypeError, ValueError) as exc:
        return jsonify({"error": f"Invalid parameter value: {exc}"}), 400


@api_bp.route("/range/ml/status", methods=["GET"])
def api_range_ml_status():
    return jsonify(get_ml_status())


@api_bp.route("/range/ml/train", methods=["POST"])
def api_range_ml_train():
    payload = request.get_json(silent=True) or {}
    regenerate = bool(payload.get("regenerate_dataset", False))
    try:
        summary = train_and_evaluate_models(force_regenerate_csv=regenerate)
        return jsonify({"message": "Models trained and saved via joblib.", **summary})
    except Exception as exc:
        return jsonify({"error": f"Training failed: {exc}"}), 500


@api_bp.route("/range/ml/predict", methods=["POST"])
def api_range_ml_predict():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON body."}), 400
    try:
        return jsonify(predict_range_ml(payload))
    except (TypeError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/maintenance", methods=["GET"])
def api_maintenance():
    return jsonify({"items": get_maintenance_items(), "is_demo": True})


@api_bp.route("/maintenance/<int:item_id>/ack", methods=["PATCH"])
def api_maintenance_ack(item_id: int):
    payload = request.get_json(silent=True) or {}
    acknowledged = bool(payload.get("acknowledged", True))
    updated = toggle_maintenance_ack(item_id, acknowledged)
    if updated is None:
        return jsonify({"error": "Maintenance item not found."}), 404
    return jsonify({"item": updated, "is_demo": True})


@api_bp.route("/maintenance/overview", methods=["GET"])
def api_maintenance_overview():
    return jsonify(get_maintenance_dashboard_bundle())


@api_bp.route("/maintenance/records", methods=["GET", "POST"])
def api_maintenance_records():
    if request.method == "GET":
        return jsonify({"records": get_service_records()})
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON body."}), 400
    try:
        record = add_service_record(payload)
        return jsonify({"record": record, "message": "Service record saved to SQLite."}), 201
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/maintenance/records/<int:record_id>", methods=["DELETE"])
def api_maintenance_record_delete(record_id: int):
    deleted = delete_service_record(record_id)
    if not deleted:
        return jsonify({"error": "Service record not found."}), 404
    return jsonify({"message": "Service record deleted.", "id": record_id})


@api_bp.route("/maintenance/report", methods=["GET"])
def api_maintenance_report():
    use_ai = str(request.args.get("ai", "true")).lower() not in ("0", "false", "no")
    fmt = str(request.args.get("format", "json")).lower()
    report = generate_monthly_maintenance_report(use_ai=use_ai)
    if fmt in ("md", "markdown"):
        return Response(
            report["markdown"],
            mimetype="text/markdown",
            headers={
                "Content-Disposition": 'attachment; filename="ather_smartride_monthly_maintenance_report.md"'
            },
        )
    return jsonify(report)


@api_bp.route("/assistant/status", methods=["GET"])
def api_assistant_status():
    session_id = str(request.args.get("session_id") or DEFAULT_SESSION_ID).strip()[:64] or DEFAULT_SESSION_ID
    return jsonify(get_assistant_status(session_id))


@api_bp.route("/assistant/messages", methods=["GET"])
def api_assistant_messages():
    session_id = str(request.args.get("session_id") or DEFAULT_SESSION_ID).strip()[:64] or DEFAULT_SESSION_ID
    return jsonify(
        {
            "messages": get_messages(session_id),
            "status": get_assistant_status(session_id),
            "is_demo": True,
        }
    )


@api_bp.route("/assistant/chat", methods=["POST"])
def api_assistant_chat():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON body."}), 400
    message = str(payload.get("message", ""))
    session_id = str(payload.get("session_id") or DEFAULT_SESSION_ID).strip()[:64] or DEFAULT_SESSION_ID
    use_fallback = bool(payload.get("use_fallback", False))
    try:
        result = generate_reply(
            message,
            session_id=session_id,
            use_fallback=use_fallback,
        )
        result["is_demo"] = True
        return jsonify(result)
    except ValueError as exc:
        return jsonify({"error": str(exc), "error_type": "validation"}), 400
    except GeminiError as exc:
        body = {
            "error": str(exc),
            "error_type": exc.error_type,
            "fallback_available": True,
        }
        if exc.retry_after is not None:
            body["retry_after"] = exc.retry_after
        return jsonify(body), exc.http_status


@api_bp.route("/assistant/clear", methods=["POST"])
def api_assistant_clear():
    payload = request.get_json(silent=True) or {}
    session_id = str(payload.get("session_id") or DEFAULT_SESSION_ID).strip()[:64] or DEFAULT_SESSION_ID
    return jsonify(
        {
            "messages": clear_messages(session_id),
            "status": get_assistant_status(session_id),
            "is_demo": True,
        }
    )


@api_bp.route("/settings/profile", methods=["GET", "PUT"])
def api_settings_profile():
    if request.method == "GET":
        return jsonify({"profile": get_profile(), "is_demo": True})
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON body."}), 400
    try:
        updated = update_profile(payload)
        return jsonify({"profile": updated, "message": "Demo profile saved.", "is_demo": True})
    except (TypeError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/settings/reset-demo", methods=["POST"])
def api_reset_demo():
    reset_demo_data()
    return jsonify(
        {
            "message": "Demo dataset reset to Phase 1 defaults.",
            "profile": get_profile(),
            "is_demo": True,
        }
    )
