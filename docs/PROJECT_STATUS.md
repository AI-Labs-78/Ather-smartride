# Ather SmartRide — Project Status

**Target Vehicle Profile:** Ather 450X — 4th Generation (`2.9 kWh` battery pack)  
**Design System:** Minimalist Black-and-White Editorial Dashboard  
**Last Updated:** 2026-12-30

> **Connectivity Notice:** This application currently operates on local SQLite **DEMO / SYNTHETIC DATA** and manually entered/imported records. Official Ather API / live vehicle telemetry integration is under investigation and is **not yet implemented**.

---

## Phase Summary

| Phase | Module | Status | Verification |
|---|---|---|---|
| **Phase 1** | Foundation & Overview Dashboard | **Implemented** | Verified locally (routes, APIs, SQLite seeding, responsive UI) |
| **Phase 2** | AI Scooter Assistant (Gemini API + 6-Intent Routing) | **Implemented** | Verified locally + live Gemini diagnostic (`gemini-3.5-flash-lite`, HTTP `200`, `832 ms`) |
| **Phase 3** | Battery Intelligence System (Pandas / NumPy / sklearn) | **Implemented** | Verified locally (analytics, SoH gating, `IsolationForest`, CSV validation, reports) |
| **Phase 4** | Intelligent Range Prediction System (ML + `joblib`) | **Implemented** | Verified locally (leakage-free pipeline, 3-model benchmark, `joblib` reload, input validation) |
| **Phase 5** | AI-Powered Predictive Maintenance System | **Implemented** | Verified locally (service CRUD, anomaly audit, reminders, timeline, monthly reports) |
| **Phase 6** | Real Vehicle Integration & Production Deployment | **Planned** | Not started — under investigation |

---

## Detailed Breakdown

### Phase 1: Dashboard & Platform Foundation
- **Implemented:**
  - Flask application factory (`smartride/__init__.py`) with modular `pages` and `api` blueprints.
  - SQLite persistence (`smartride/db.py`) with idempotent demo seeding (`Ather 450X (4th Gen)`, `2.9 kWh`).
  - Editorial monochrome landing dashboard (`ATHER SMARTRIDE` / `INTELLIGENCE FOR EVERY RIDE.`), KPI band, vehicle profile panel, dark Plotly charts, numbered insights, custom `404`/`500` pages, and Settings profile editor/reset.
- **Tested:** All 6 HTML routes, static assets, error handlers, unit/profile updates, and live startup.

### Phase 2: AI Scooter Assistant
- **Implemented:**
  - Dependency-free Gemini REST API client (`smartride/services/gemini_client.py`) using `x-goog-api-key` header and default `gemini-3.5-flash-lite`.
  - Typed error handling for `404` model not found, `401`/`403` auth failure (key scrubbed), `429` rate limit, and `504` timeout.
  - Priority-ordered **6-intent query classifier** (`BATTERY_CARE`, `BATTERY_PERFORMANCE`, `RANGE_ADVICE`, `CHARGING_ADVICE`, `MAINTENANCE`, `GENERAL_SCOOTER`).
  - Grounded scooter context separating stored demo records, calculated estimates, and missing/unavailable readings.
  - Multi-turn SQLite session memory, typing indicator, XSS-safe Markdown rendering, clear-chat confirmation, safety/hardware-control guardrails, and **Local Demo Analyzer** fallback with live engine status badge.
- **Tested:** All 5 target owner questions, intent separation (`BATTERY_CARE` vs `BATTERY_PERFORMANCE`), mocked `404`/`401`/`429`/`504` error handling, and one live `generateContent` test against `gemini-3.5-flash-lite` (`HTTP 200`, exact match `ATHER TEST SUCCESS`, `832.3 ms`).

### Phase 3: Battery Intelligence
- **Implemented:**
  - Pandas + NumPy + scikit-learn engine (`smartride/services/battery_intelligence_service.py`).
  - Time-window filtering (`7d`, `14d`, `30d`, `all`), SoC history, Wh/km + rolling avg + `IsolationForest` anomaly chart, temperature trend preserving `NULL` gaps, charging duration vs. energy scatter, and 7-day period comparison.
  - Battery health estimate (`LinearRegression` + implied charging capacity proxy for `2.9 kWh` nominal pack) with uncertainty band (`±%`), methodology disclosure, and strict insufficient-data gating.
  - Weekly/monthly reports (JSON + downloadable Markdown).
  - Validated UTF-8 CSV imports for telemetry & charging logs with `DEMO` vs `CSV` provenance tagging and downloadable sample CSV templates.
- **Tested:** All 4 time windows, insufficient-data gating, missing temperature/voltage `NULL` preservation, invalid/mixed CSV rejection, report exports, and imported-row cleanup.

### Phase 4: Intelligent Range Predictor
- **Implemented:**
  - Reproducible synthetic demo dataset (`sample_data/ather_450x_range_demo_dataset.csv`) weighted for `2.9 kWh` (`75%` `2.9 kWh` / `25%` `3.7 kWh`), containing intentional missing values, duplicates, and outliers.
  - Leakage-free preprocessing (`train_test_split` before fitting `SimpleImputer`, `StandardScaler`, `OneHotEncoder` inside scikit-learn `Pipeline`).
  - Compares **Linear Regression**, **Random Forest Regressor**, and **Gradient Boosting Regressor** using `MAE`, `MSE`, `RMSE`, 5-fold CV `RMSE`, and `R²`.
  - Saves trained bundle via `joblib` (`instance/models/range_model_bundle.joblib`, gitignored).
  - Interactive prediction form with input validation, approx. 95% residual prediction interval, mode/historical comparisons, efficiency tips, and Actual vs. Predicted / Benchmark / Feature Importance Plotly charts.
- **Tested:** Latest `2.9 kWh` retrain metrics on synthetic demo test split (`Linear Regression` best: `MAE 2.32 km`, `RMSE 2.75 km`, `R² 0.9888`), predictions across all 3 models, blank-field imputation, and `400` validation rejections.

### Phase 5: Predictive Maintenance
- **Implemented:**
  - SQLite `service_records` table with manual entry CRUD and `3` seeded demo records.
  - Multi-signal statistical anomaly detection (energy `IsolationForest`, non-null temperature spikes/trend, charging behaviour audit, diagnostic trend deltas) explicitly separated from confirmed faults.
  - Proactive reminders with why-to-inspect explanations and authorised-service safety flags, subsystem checklist with persistent acknowledge toggles, and chronological activity timeline.
  - Monthly maintenance report using Gemini API (when configured) with grounded local fallback and Markdown download.
- **Tested:** Service CRUD + date/odometer validation, overview aggregation, mocked Gemini report & `429` fallback, Markdown export, and live server response.

### Phase 6: Real Vehicle Integration & Deployment *(Planned)*
- **Planned / Under Investigation:**
  - Investigate official or authorised Ather telemetry / data-export interfaces.
  - Real rider dataset onboarding and model recalibration (replacing synthetic demo data).
  - Formal `pytest` automated test suite & GitHub Actions CI workflow.
  - Authentication, multi-vehicle support, bundled local Plotly.js, and production WSGI deployment (`Waitress`/`Gunicorn` + HTTPS).
