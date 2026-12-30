# Ather SmartRide

An AI-powered electric vehicle intelligence platform designed around the **Ather 450X (4th Generation, 2.9 kWh)** electric scooter. Built with Python, Flask, SQLite, Pandas, NumPy, scikit-learn, Plotly.js, and the Google Gemini API inside a minimalist, black-and-white editorial dashboard.

> **Disclaimer — Demo Data & Vehicle Connectivity:**
> All battery readings, battery health estimates, range predictions, charging logs, maintenance indicators, and vehicle telemetry displayed by default are **DEMO / SYNTHETIC DATA** or manually entered/imported records stored locally in SQLite. **Official Ather API / live vehicle telemetry integration is under investigation and is NOT yet implemented.** This application is **not currently connected to an actual Ather scooter or Ather servers**.

---

## Problem Statement

Electric scooter owners typically see only instantaneous surface metrics (such as current battery percentage and a single dashboard range estimate). They rarely have a unified, transparent tool to inspect historical efficiency trends, distinguish current charge (`SoC`) from estimated health (`SoH`), compare range sensitivity under realistic riding factors, track manual service logs alongside statistical anomalies, or ask context-aware EV care questions.

## Project Objectives

- Provide a clean, responsive, monochrome web dashboard tailored to the **Ather 450X (4th Generation, 2.9 kWh)**.
- Deliver an **intent-aware AI Scooter Assistant** powered by Gemini API with grounded scooter context and a transparent local fallback analyzer.
- Perform statistical **battery analytics**, anomaly detection, charging-habit reviews, and CSV data management without fabricating missing readings.
- Train and compare **leakage-free ML regression models** to estimate remaining riding range with uncertainty intervals.
- Support **predictive maintenance** with manual service records, reminders, activity timelines, statistical anomaly flags, and monthly reports.

---

## Key Features

- **Overview Dashboard (`/`)** — Minimalist black-and-white landing cockpit featuring `ATHER SMARTRIDE` branding, Ather 450X (4th Gen, 2.9 kWh) profile readout, oversized KPI numerals (battery health estimate, predicted range, battery temperature with unavailable-state support, vehicle health), dark Plotly charts, numbered insights, and quick links to all modules.
- **AI Scooter Assistant (`/assistant`)** — Multi-turn conversational UI backed by Google Gemini REST API (`gemini-3.5-flash-lite` default) with SQLite session history, **6-intent query routing** (`BATTERY_CARE`, `BATTERY_PERFORMANCE`, `RANGE_ADVICE`, `CHARGING_ADVICE`, `MAINTENANCE`, `GENERAL_SCOOTER`), typing indicator, XSS-safe Markdown rendering, explicit `Using Gemini` vs. `Using Local Demo Analyzer` status indicators, safety guardrails, and graceful handling for `404`/`401`/`429`/timeout errors.
- **Battery Intelligence (`/battery`)** — Pandas + NumPy + scikit-learn analytics with `7d`/`14d`/`30d`/`all` filtering, SoH estimation gated on data sufficiency (`LinearRegression` + implied charging capacity proxy with `±%` uncertainty), `IsolationForest` anomaly detection, 5 dark monochrome Plotly visualisations, weekly/monthly Markdown reports, sample CSV downloads, and validated UTF-8 CSV imports preserving blank temperatures/voltages as `NULL`.
- **Intelligent Range Predictor (`/range-predictor`)** — Leakage-free `Pipeline` comparison of **Linear Regression**, **Random Forest Regressor**, and **Gradient Boosting Regressor** evaluated on a clearly labeled synthetic demo dataset (`MAE`, `MSE`, `RMSE`, 5-fold CV `RMSE`, `R²`), persisted via `joblib`, with interactive inputs, ~95% residual prediction intervals, mode/historical comparisons, efficiency tips, and Actual vs. Predicted / Benchmark / Feature Importance Plotly charts.
- **Predictive Maintenance (`/maintenance`)** — SQLite `service_records` CRUD (manual entry + demo logs), multi-signal statistical anomaly detection (energy, non-null temperature trends, charging habits, diagnostic deltas), upcoming reminders with authorised-service safety flags, subsystem watchlist with persistent acknowledge toggles, chronological activity timeline, and Gemini/local **Monthly Maintenance Reports** with Markdown export.
- **Settings (`/settings`)** — Local profile editor (model nickname, `2.9`/`3.7 kWh` pack selector, preferred riding mode, odometer, rider weight, `km`/`mi`, `°C`/`°F`), connectivity disclosure, and one-click demo database reset.

---

## Technology Stack

| Layer | Technologies |
|---|---|
| **Backend** | Python 3.15+, Flask 3.1+ (application factory & modular blueprints) |
| **Database** | SQLite (Python stdlib `sqlite3` with additive migrations) |
| **Data & ML** | Pandas, NumPy, scikit-learn, joblib |
| **AI Integration** | Google Gemini REST API (`generateContent`, `x-goog-api-key` header) |
| **Frontend** | HTML5, Jinja2 reusable macros/partials, CSS3 monochrome design system, vanilla ES6 JavaScript |
| **Visualisations** | Plotly.js (CDN with graceful offline fallback message) |

---

## System Architecture

```text
Browser (HTML / CSS / Vanilla JS / Plotly.js)
        │
        ▼
Flask App Factory (smartride/__init__.py)
  ├── Pages Blueprint (smartride/routes/pages.py)  ──► Jinja2 Templates
  └── REST API Blueprint (smartride/routes/api.py) ──► Domain Services
                                                         ├── telemetry_service.py
                                                         ├── assistant_service.py ──► gemini_client.py ──► Gemini API (optional)
                                                         ├── battery_intelligence_service.py (Pandas / NumPy / sklearn)
                                                         ├── range_ml_service.py (sklearn Pipelines + joblib)
                                                         └── maintenance_intelligence_service.py (stats + Gemini report)
                                                                    │
                                                                    ▼
                                                        SQLite (instance/smartride.db)
                                                        & Saved Model (instance/models/*.joblib)
```

---

## Project Folder Structure

```text
Ather-smartride/
├── app.py                              # Flask entry point
├── config.py                           # Environment & .env configuration loader
├── requirements.txt                    # Verified runtime dependencies
├── .env.example                        # Safe placeholder environment variables
├── .gitignore                          # Excludes .env, SQLite DB, models, caches
├── README.md                           # Project documentation
├── docs/
│   └── PROJECT_STATUS.md               # Phase-by-phase implementation & test status
├── sample_data/
│   ├── ather_450x_telemetry_sample.csv # Sample telemetry CSV (2.9 kWh, includes null cells)
│   ├── ather_450x_charging_sample.csv  # Sample charging CSV (2.9 kWh)
│   └── ather_450x_range_demo_dataset.csv # Synthetic ML range training dataset
├── smartride/
│   ├── __init__.py                     # Application factory & error handlers
│   ├── db.py                           # SQLite schema, migrations & demo seeding
│   ├── demo_data.py                    # Default Ather 450X (4th Gen, 2.9 kWh) demo data
│   ├── routes/
│   │   ├── pages.py                    # HTML routes for all 6 views
│   │   └── api.py                      # REST JSON / CSV / Markdown API endpoints
│   └── services/
│       ├── telemetry_service.py        # Dashboard & heuristic range preview service
│       ├── gemini_client.py            # Dependency-free Gemini REST API client
│       ├── assistant_service.py        # 6-intent router, context builder & guardrails
│       ├── battery_intelligence_service.py # Battery analytics, reports & CSV import
│       ├── range_ml_service.py         # ML training, evaluation & joblib inference
│       └── maintenance_intelligence_service.py # Service CRUD, anomalies & monthly reports
├── templates/
│   ├── base.html                       # Application shell
│   ├── components/                     # Reusable Jinja2 macros, sidebar & topbar
│   ├── pages/                          # Dashboard, Assistant, Battery, Range, Maintenance, Settings
│   └── errors/                         # Custom 404 & 500 views
└── static/
    ├── css/                            # Monochrome design system (variables, base, components, pages)
    ├── js/                             # Page controllers & dark monochrome Plotly charts
    └── img/
        └── ather-mark.svg              # Minimalist monochrome brand mark
```

> *Runtime-generated and gitignored directories:* `instance/` holds `smartride.db` and `models/range_model_bundle.joblib`, which are created automatically on first startup/training.

---

## Installation Instructions (Windows PowerShell)

1. **Clone the repository and enter the folder:**
   ```powershell
   git clone <your-repository-url>
   cd Ather-smartride
   ```

2. **(Recommended) Create and activate a virtual environment:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

3. **Install dependencies:**
   ```powershell
   python -m pip install -r requirements.txt
   ```

4. **Configure environment variables:**
   ```powershell
   Copy-Item .env.example .env
   ```
   Edit `.env` with your own values (see below).

5. **Run the Flask application:**
   ```powershell
   python app.py
   ```
   Open `http://127.0.0.1:5000` in your browser.

---

## Environment Variable Configuration

All secrets and environment-specific settings are read via `config.py` (which loads a root `.env` file without overriding non-empty OS environment variables):

| Variable | Description | Example / Default |
|---|---|---|
| `GEMINI_API_KEY` | Google Gemini API key (optional; enables live AI replies & reports) | `your_api_key_here` |
| `GEMINI_MODEL` | Gemini model identifier | `gemini-3.5-flash-lite` |
| `GEMINI_TIMEOUT_SECONDS` | Timeout in seconds for Gemini API requests (`5–90`) | `25` |
| `SMARTRIDE_SECRET_KEY` | Flask session secret key (set a strong random string in production) | `replace-with-a-random-secret-string` |
| `SMARTRIDE_DB_PATH` | Optional SQLite database file path | `instance/smartride.db` |
| `FLASK_DEBUG` | Enable Flask debug mode (`1` for local dev, `0` for production) | `1` |
| `PORT` | HTTP server port | `5000` |

*If `GEMINI_API_KEY` is omitted, the application runs cleanly using the **Local Demo Analyzer** fallback.*

---

## Module Descriptions

| Route | Module | Key API Endpoints |
|---|---|---|
| `/` | Overview Dashboard | `GET /api/dashboard`, `GET /api/health` |
| `/assistant` | AI Scooter Assistant | `GET /api/assistant/status`, `GET /api/assistant/messages`, `POST /api/assistant/chat`, `POST /api/assistant/clear` |
| `/battery` | Battery Intelligence | `GET /api/battery/analytics`, `GET /api/battery/report`, `POST /api/battery/import/telemetry`, `POST /api/battery/import/charging`, `GET /api/battery/sample-csv/<kind>`, `DELETE /api/battery/imported` |
| `/range-predictor` | Intelligent Range Predictor | `GET /api/range/ml/status`, `POST /api/range/ml/train`, `POST /api/range/ml/predict`, `POST /api/range/estimate` |
| `/maintenance` | Predictive Maintenance | `GET /api/maintenance/overview`, `GET/POST /api/maintenance/records`, `DELETE /api/maintenance/records/<id>`, `PATCH /api/maintenance/<id>/ack`, `GET /api/maintenance/report` |
| `/settings` | Profile & Data Settings | `GET/PUT /api/settings/profile`, `POST /api/settings/reset-demo` |

---

## Current Project Development Status

See [docs/PROJECT_STATUS.md](docs/PROJECT_STATUS.md) for the full phase-by-phase breakdown of implemented, tested, and planned features.

- **Phases 1–5:** Implemented and verified locally with automated smoke tests and a live Gemini API diagnostic test (`gemini-3.5-flash-lite`, HTTP `200`).
- **Phase 6 (Official Ather API / Live Vehicle Telemetry & Deployment):** Planned — not yet implemented.

---

## Future Improvements

- Investigate official/authorised Ather Energy data export or telemetry API options when available.
- Replace synthetic demo training datasets with real, anonymised rider telemetry once collected with consent.
- Add automated `pytest` unit/integration tests and CI workflow checks.
- Add user authentication, multi-vehicle profiles, and production WSGI deployment configuration (e.g., Gunicorn/Waitress).
- Bundle Plotly.js locally for fully offline browser rendering without CDN access.

---

## Security & Privacy Considerations

- **No hardcoded secrets:** API keys are loaded strictly from environment variables / `.env` (excluded via `.gitignore`) and sent in the `x-goog-api-key` HTTP header rather than URL query parameters.
- **Error scrubbing:** `gemini_client.py` redacts the configured API key from upstream error messages before returning them.
- **Local data isolation:** SQLite databases (`instance/smartride.db`) and trained model binaries (`instance/models/*.joblib`) are gitignored so personal service logs or imported CSVs are never committed.
- **XSS prevention:** Assistant Markdown output is strictly HTML-escaped before formatting.
- **Production checklist:** Set a strong random `SMARTRIDE_SECRET_KEY`, set `FLASK_DEBUG=0`, and run behind a proper WSGI server and HTTPS reverse proxy if exposing beyond localhost.

---

## Safety & Accuracy Disclaimer

- All sample readings, battery health estimates, range predictions, and maintenance indicators are **DEMO / SYNTHETIC** or user-entered values — **not live scooter telemetry**.
- Battery percentage (**SoC %**) is distinct from estimated battery health (**SoH %**). Individual cell-level health cannot be measured without real cell-level BMS data.
- Range predictions are **statistical estimates, not guaranteed riding range**.
- Statistical maintenance anomalies are **not confirmed mechanical fault diagnoses**. Always stop riding/charging and consult an **authorised Ather Service Center** for dashboard fault warnings, overheating, swelling, smoke, odors, leaks, brake issues, or other safety-related concerns.
- The assistant never generates commands to operate or bypass vehicle hardware, BMS protections, or firmware.
- *Ather SmartRide is an independent personal project and is not affiliated with, endorsed by, or connected to Ather Energy.*
