"""SQLite database helpers, schema creation, and idempotent demo seeding."""

import sqlite3
from pathlib import Path

from flask import current_app, g

from smartride.demo_data import (
    INITIAL_ASSISTANT_MESSAGES,
    SCOOTER_PROFILE_DEFAULT,
    build_demo_battery_modules,
    build_demo_charging_sessions,
    build_demo_insights,
    build_demo_maintenance_items,
    build_demo_telemetry,
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS scooter_profile (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    nickname TEXT NOT NULL,
    model_name TEXT NOT NULL,
    battery_variant_kwh REAL NOT NULL DEFAULT 2.9,
    motor_peak_kw REAL NOT NULL DEFAULT 6.4,
    peak_torque_nm REAL NOT NULL DEFAULT 26.0,
    odometer_km REAL NOT NULL DEFAULT 6842.5,
    purchase_year INTEGER NOT NULL DEFAULT 2025,
    city TEXT NOT NULL DEFAULT 'Bengaluru',
    preferred_mode TEXT NOT NULL DEFAULT 'SmartEco',
    preferred_unit TEXT NOT NULL DEFAULT 'km',
    temp_unit TEXT NOT NULL DEFAULT 'C',
    rider_weight_kg REAL NOT NULL DEFAULT 72.0,
    software_label TEXT NOT NULL,
    connection_status TEXT NOT NULL,
    is_demo INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS telemetry_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recorded_date TEXT NOT NULL UNIQUE,
    distance_km REAL NOT NULL,
    soc_pct REAL NOT NULL,
    soh_pct REAL,
    battery_temp_c REAL,
    pack_voltage_v REAL,
    efficiency_wh_km REAL NOT NULL,
    regen_pct REAL,
    dominant_mode TEXT NOT NULL,
    predicted_range_km REAL,
    data_source TEXT NOT NULL DEFAULT 'demo',
    is_demo INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS charging_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    location TEXT NOT NULL,
    charger_type TEXT NOT NULL,
    start_soc REAL NOT NULL,
    end_soc REAL NOT NULL,
    energy_kwh REAL NOT NULL,
    duration_min INTEGER NOT NULL,
    peak_temp_c REAL,
    data_source TEXT NOT NULL DEFAULT 'demo',
    is_demo INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS battery_modules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    zone_label TEXT NOT NULL UNIQUE,
    voltage_v REAL NOT NULL,
    temp_c REAL,
    delta_mv INTEGER NOT NULL,
    health_pct REAL NOT NULL,
    is_demo INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS maintenance_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    component TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL,
    health_score INTEGER NOT NULL,
    status TEXT NOT NULL,
    due_in_km INTEGER NOT NULL,
    last_checked_km INTEGER NOT NULL,
    interval_km INTEGER NOT NULL,
    recommended_action TEXT NOT NULL,
    severity TEXT NOT NULL,
    acknowledged INTEGER NOT NULL DEFAULT 0,
    is_demo INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS ai_insights (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    category TEXT NOT NULL,
    severity TEXT NOT NULL,
    summary TEXT NOT NULL,
    created_at TEXT NOT NULL,
    is_demo INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS assistant_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL DEFAULT 'default',
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    source_tag TEXT NOT NULL DEFAULT 'Local Demo Analyzer',
    mode TEXT NOT NULL DEFAULT 'local_fallback',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS service_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    service_date TEXT NOT NULL,
    odometer_km REAL NOT NULL,
    service_type TEXT NOT NULL,
    parts_replaced TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    next_service_date TEXT,
    service_center TEXT NOT NULL DEFAULT '',
    cost_inr REAL,
    data_source TEXT NOT NULL DEFAULT 'manual',
    is_demo INTEGER NOT NULL DEFAULT 0,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""


def get_db() -> sqlite3.Connection:
    """Return a request-scoped SQLite connection."""
    if "db" not in g:
        db_path = Path(current_app.config["DATABASE_PATH"])
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        g.db = conn
    return g.db


def close_db(exception=None) -> None:
    """Close the request-scoped database connection if open."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db() -> None:
    """Create schema tables, run additive migrations, and seed demo data if empty."""
    db = get_db()
    db.executescript(SCHEMA_SQL)
    _ensure_assistant_columns(db)
    _ensure_battery_columns(db)
    _seed_service_records_if_empty(db)

    profile_exists = db.execute("SELECT 1 FROM scooter_profile WHERE id = 1").fetchone()
    if not profile_exists:
        _seed_demo_data(db)
    db.commit()


def _seed_service_records_if_empty(db: sqlite3.Connection) -> None:
    """Seed realistic clearly labeled DEMO service records if none exist."""
    from datetime import datetime, timedelta

    existing = db.execute("SELECT 1 FROM service_records LIMIT 1").fetchone()
    if existing:
        return

    today = datetime.now()
    demo_records = [
        (
            (today - timedelta(days=260)).strftime("%Y-%m-%d"),
            1240.0,
            "Scheduled Service",
            "None (inspection only)",
            "Initial checkup, brake calibration, belt tension verified, firmware note logged. [DEMO]",
            (today - timedelta(days=110)).strftime("%Y-%m-%d"),
            "Ather Space — Indiranagar (Demo)",
            650.0,
        ),
        (
            (today - timedelta(days=112)).strftime("%Y-%m-%d"),
            5012.5,
            "Scheduled Service",
            "Front brake pads, wiper/dust seal",
            "5,000 km periodic service. Tyre tread normal, belt cleaned, fluid scheduled for next visit. [DEMO]",
            (today + timedelta(days=24)).strftime("%Y-%m-%d"),
            "Ather Space — Koramangala (Demo)",
            1480.0,
        ),
        (
            (today - timedelta(days=34)).strftime("%Y-%m-%d"),
            6210.0,
            "Tyre & Alignment",
            "None",
            "Cold tyre pressure adjusted (30 PSI front / 32 PSI rear). Visual rim check passed. [DEMO]",
            (today + timedelta(days=56)).strftime("%Y-%m-%d"),
            "Ather Space — Koramangala (Demo)",
            250.0,
        ),
    ]
    for rec in demo_records:
        db.execute(
            """
            INSERT INTO service_records (
                service_date, odometer_km, service_type, parts_replaced, notes,
                next_service_date, service_center, cost_inr, data_source, is_demo
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'demo', 1)
            """,
            rec,
        )


def _ensure_battery_columns(db: sqlite3.Connection) -> None:
    """Add Phase 3 provenance and optional voltage columns safely."""
    tel_info = db.execute("PRAGMA table_info(telemetry_logs)").fetchall()
    tel_cols = {row["name"] for row in tel_info}
    needs_nullable_rebuild = any(
        row["name"] in ("soh_pct", "regen_pct", "predicted_range_km") and row["notnull"] == 1
        for row in tel_info
    )
    if needs_nullable_rebuild:
        voltage_expr = "pack_voltage_v" if "pack_voltage_v" in tel_cols else "NULL"
        source_expr = "data_source" if "data_source" in tel_cols else "'demo'"
        db.execute(
            """
            CREATE TABLE telemetry_logs_v3 (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                recorded_date TEXT NOT NULL UNIQUE,
                distance_km REAL NOT NULL,
                soc_pct REAL NOT NULL,
                soh_pct REAL,
                battery_temp_c REAL,
                pack_voltage_v REAL,
                efficiency_wh_km REAL NOT NULL,
                regen_pct REAL,
                dominant_mode TEXT NOT NULL,
                predicted_range_km REAL,
                data_source TEXT NOT NULL DEFAULT 'demo',
                is_demo INTEGER NOT NULL DEFAULT 1
            )
            """
        )
        db.execute(
            f"""
            INSERT INTO telemetry_logs_v3 (
                id, recorded_date, distance_km, soc_pct, soh_pct, battery_temp_c,
                pack_voltage_v, efficiency_wh_km, regen_pct, dominant_mode,
                predicted_range_km, data_source, is_demo
            )
            SELECT
                id, recorded_date, distance_km, soc_pct, soh_pct, battery_temp_c,
                {voltage_expr}, efficiency_wh_km, regen_pct, dominant_mode,
                predicted_range_km, {source_expr}, is_demo
            FROM telemetry_logs
            """
        )
        db.execute("DROP TABLE telemetry_logs")
        db.execute("ALTER TABLE telemetry_logs_v3 RENAME TO telemetry_logs")
    else:
        if "pack_voltage_v" not in tel_cols:
            db.execute("ALTER TABLE telemetry_logs ADD COLUMN pack_voltage_v REAL")
        if "data_source" not in tel_cols:
            db.execute(
                "ALTER TABLE telemetry_logs ADD COLUMN data_source TEXT NOT NULL DEFAULT 'demo'"
            )

    chg_cols = {
        row["name"] for row in db.execute("PRAGMA table_info(charging_sessions)").fetchall()
    }
    if "data_source" not in chg_cols:
        db.execute(
            "ALTER TABLE charging_sessions ADD COLUMN data_source TEXT NOT NULL DEFAULT 'demo'"
        )


def _ensure_assistant_columns(db: sqlite3.Connection) -> None:
    """Add Phase 2 columns to existing Phase 1 assistant_messages table safely."""
    cols = {
        row["name"]
        for row in db.execute("PRAGMA table_info(assistant_messages)").fetchall()
    }
    if "session_id" not in cols:
        db.execute(
            "ALTER TABLE assistant_messages ADD COLUMN session_id TEXT NOT NULL DEFAULT 'default'"
        )
    if "mode" not in cols:
        db.execute(
            "ALTER TABLE assistant_messages ADD COLUMN mode TEXT NOT NULL DEFAULT 'local_fallback'"
        )


def reset_demo_data() -> None:
    """Reset all tables back to fresh Phase 1 demo defaults."""
    db = get_db()
    tables = [
        "scooter_profile",
        "telemetry_logs",
        "charging_sessions",
        "battery_modules",
        "maintenance_items",
        "ai_insights",
        "assistant_messages",
        "service_records",
    ]
    for table in tables:
        db.execute(f"DELETE FROM {table}")
    _seed_demo_data(db)
    _seed_service_records_if_empty(db)
    db.commit()


def _seed_demo_data(db: sqlite3.Connection) -> None:
    """Populate tables with realistic DEMO DATA."""
    p = SCOOTER_PROFILE_DEFAULT
    db.execute(
        """
        INSERT INTO scooter_profile (
            id, nickname, model_name, battery_variant_kwh, motor_peak_kw,
            peak_torque_nm, odometer_km, purchase_year, city, preferred_mode,
            preferred_unit, temp_unit, rider_weight_kg, software_label,
            connection_status, is_demo
        ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            p["nickname"],
            p["model_name"],
            p["battery_variant_kwh"],
            p["motor_peak_kw"],
            p["peak_torque_nm"],
            p["odometer_km"],
            p["purchase_year"],
            p["city"],
            p["preferred_mode"],
            p["preferred_unit"],
            p["temp_unit"],
            p["rider_weight_kg"],
            p["software_label"],
            p["connection_status"],
            p["is_demo"],
        ),
    )

    for row in build_demo_telemetry(14):
        db.execute(
            """
            INSERT INTO telemetry_logs (
                recorded_date, distance_km, soc_pct, soh_pct, battery_temp_c,
                efficiency_wh_km, regen_pct, dominant_mode, predicted_range_km, is_demo
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["recorded_date"],
                row["distance_km"],
                row["soc_pct"],
                row["soh_pct"],
                row["battery_temp_c"],
                row["efficiency_wh_km"],
                row["regen_pct"],
                row["dominant_mode"],
                row["predicted_range_km"],
                row["is_demo"],
            ),
        )

    for session in build_demo_charging_sessions():
        db.execute(
            """
            INSERT INTO charging_sessions (
                session_date, start_time, location, charger_type, start_soc,
                end_soc, energy_kwh, duration_min, peak_temp_c, is_demo
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session["session_date"],
                session["start_time"],
                session["location"],
                session["charger_type"],
                session["start_soc"],
                session["end_soc"],
                session["energy_kwh"],
                session["duration_min"],
                session["peak_temp_c"],
                session["is_demo"],
            ),
        )

    for mod in build_demo_battery_modules():
        db.execute(
            """
            INSERT INTO battery_modules (
                zone_label, voltage_v, temp_c, delta_mv, health_pct, is_demo
            ) VALUES (?, ?, ?, ?, ?, 1)
            """,
            (
                mod["zone_label"],
                mod["voltage_v"],
                mod["temp_c"],
                mod["delta_mv"],
                mod["health_pct"],
            ),
        )

    for item in build_demo_maintenance_items():
        db.execute(
            """
            INSERT INTO maintenance_items (
                component, category, health_score, status, due_in_km,
                last_checked_km, interval_km, recommended_action, severity, is_demo
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (
                item["component"],
                item["category"],
                item["health_score"],
                item["status"],
                item["due_in_km"],
                item["last_checked_km"],
                item["interval_km"],
                item["recommended_action"],
                item["severity"],
            ),
        )

    for insight in build_demo_insights():
        db.execute(
            """
            INSERT INTO ai_insights (title, category, severity, summary, created_at, is_demo)
            VALUES (?, ?, ?, ?, ?, 1)
            """,
            (
                insight["title"],
                insight["category"],
                insight["severity"],
                insight["summary"],
                insight["created_at"],
            ),
        )

    for msg in INITIAL_ASSISTANT_MESSAGES:
        db.execute(
            """
            INSERT INTO assistant_messages (role, content, source_tag)
            VALUES (?, ?, ?)
            """,
            (msg["role"], msg["content"], msg["source_tag"]),
        )
