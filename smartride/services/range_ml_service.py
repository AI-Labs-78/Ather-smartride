"""Phase 4 Intelligent Range Prediction System (scikit-learn + joblib).

Design & honesty guarantees:
- Trains strictly on a clearly labeled SYNTHETIC DEMO dataset (never claims real-world accuracy).
- Prevents data leakage by fitting imputation, scaling, and encoding strictly inside
  scikit-learn Pipelines AFTER the train/test split.
- Compares Linear Regression, Random Forest Regressor, and Gradient Boosting Regressor.
- Evaluates MAE, MSE, RMSE, and R² on the held-out test set and persists the trained
  bundle using joblib.
- Clearly explains that predictions are statistical estimates, NOT guaranteed riding range.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import KFold, cross_val_score, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from config import BASE_DIR, INSTANCE_DIR
from smartride.services.telemetry_service import get_profile, get_telemetry_series

DATASET_PATH = Path(BASE_DIR) / "sample_data" / "ather_450x_range_demo_dataset.csv"
MODEL_BUNDLE_PATH = Path(INSTANCE_DIR) / "models" / "range_model_bundle.joblib"

VALID_MODES = ("SmartEco", "Eco", "Ride", "Sport", "Warp")
MODE_EFF_BASE = {
    "SmartEco": 28.0,
    "Eco": 29.4,
    "Ride": 33.6,
    "Sport": 39.4,
    "Warp": 45.1,
}
MODE_SPEED_BASE = {
    "SmartEco": 34.0,
    "Eco": 31.0,
    "Ride": 43.0,
    "Sport": 54.0,
    "Warp": 62.0,
}

NUMERIC_FEATURES = [
    "soc_pct",
    "efficiency_wh_km",
    "avg_speed_kmph",
    "distance_travelled_km",
    "ambient_temp_c",
    "elevation_gain_m",
    "battery_variant_kwh",
    "rider_weight_kg",
    "usable_energy_wh",
    "physics_range_proxy_km",
]
CATEGORICAL_FEATURES = ["riding_mode"]
TARGET_COL = "remaining_range_km"


def generate_demo_dataset(path: Path = DATASET_PATH, n_rows: int = 360, seed: int = 42) -> Path:
    """Create a reproducible, clearly labeled synthetic Ather 450X demo dataset.

    Includes a small number of realistic missing values, duplicates, and outliers
    so preprocessing steps are genuinely exercised.
    """
    rng = np.random.default_rng(seed)
    path.parent.mkdir(parents=True, exist_ok=True)

    modes = rng.choice(VALID_MODES, size=n_rows, p=[0.28, 0.20, 0.24, 0.17, 0.11])
    variants = rng.choice([2.9, 3.7], size=n_rows, p=[0.75, 0.25])
    soc = rng.uniform(10.0, 100.0, size=n_rows).round(1)
    rider_weight = np.clip(rng.normal(74.0, 13.0, size=n_rows), 45.0, 125.0).round(1)
    ambient_temp = np.clip(rng.normal(29.0, 6.2, size=n_rows), 10.0, 44.0).round(1)
    elevation_gain = np.clip(rng.gamma(shape=1.8, scale=42.0, size=n_rows), 0.0, 320.0).round(1)
    distance_travelled = np.clip((100.0 - soc) * rng.uniform(0.65, 1.15, size=n_rows), 0.0, 118.0).round(1)

    efficiency = []
    avg_speed = []
    rem_range = []

    for i in range(n_rows):
        mode = modes[i]
        base_e = MODE_EFF_BASE[mode]
        base_s = MODE_SPEED_BASE[mode]

        speed_i = float(np.clip(rng.normal(base_s, 6.0), 16.0, 82.0))
        # Subtle realistic physical influences
        temp_penalty = max(0.0, 22.0 - ambient_temp[i]) * 0.28 + max(0.0, ambient_temp[i] - 34.0) * 0.22
        weight_penalty = (rider_weight[i] - 74.0) * 0.08
        elev_penalty = elevation_gain[i] * 0.025
        speed_penalty = max(0.0, speed_i - 42.0) * 0.16

        eff_i = base_e + temp_penalty + weight_penalty + elev_penalty + speed_penalty + rng.normal(0.0, 2.2)
        eff_i = float(np.clip(eff_i, 20.0, 64.0))

        # Usable energy remaining in Wh (mild pack reserve buffer & realistic noise)
        usable_wh = variants[i] * 1000.0 * (soc[i] / 100.0) * rng.uniform(0.94, 0.98)
        true_range = usable_wh / eff_i
        # Add realistic non-linear urban variance so tree models vs linear regression differentiate meaningfully
        nonlin_adj = -0.00045 * (elevation_gain[i] ** 1.35) + (1.8 if mode in ("SmartEco", "Eco") and speed_i < 38 else 0.0)
        range_i = float(np.clip(true_range + nonlin_adj + rng.normal(0.0, 2.9), 2.5, 165.0))

        efficiency.append(round(eff_i, 1))
        avg_speed.append(round(speed_i, 1))
        rem_range.append(round(range_i, 1))

    df = pd.DataFrame(
        {
            "soc_pct": soc,
            "efficiency_wh_km": efficiency,
            "avg_speed_kmph": avg_speed,
            "distance_travelled_km": distance_travelled,
            "ambient_temp_c": ambient_temp,
            "elevation_gain_m": elevation_gain,
            "riding_mode": modes,
            "battery_variant_kwh": variants,
            "rider_weight_kg": rider_weight,
            "remaining_range_km": rem_range,
            "data_origin": "SYNTHETIC_DEMO",
        }
    )

    # Inject realistic missing values in optional sensors (~6-8%)
    missing_temp_idx = rng.choice(df.index, size=24, replace=False)
    missing_elev_idx = rng.choice(df.index, size=28, replace=False)
    df.loc[missing_temp_idx, "ambient_temp_c"] = np.nan
    df.loc[missing_elev_idx, "elevation_gain_m"] = np.nan

    # Inject 4 extreme outliers to exercise IQR outlier analysis
    outlier_idx = rng.choice(df.index, size=4, replace=False)
    df.loc[outlier_idx[:2], "efficiency_wh_km"] = [94.5, 102.0]
    df.loc[outlier_idx[2:], "remaining_range_km"] = [215.0, 228.0]

    # Inject 6 duplicate rows to exercise deduplication
    dup_rows = df.sample(n=6, random_state=seed)
    df = pd.concat([df, dup_rows], ignore_index=True)

    df.to_csv(path, index=False)
    return path


def _engineer_features(df: pd.DataFrame) -> pd.DataFrame:
    """Pure row-wise feature engineering (zero cross-row or target leakage)."""
    out = df.copy()
    out["usable_energy_wh"] = (
        out["battery_variant_kwh"].astype(float) * 1000.0 * (out["soc_pct"].astype(float) / 100.0)
    )
    safe_eff = np.maximum(out["efficiency_wh_km"].astype(float), 5.0)
    out["physics_range_proxy_km"] = out["usable_energy_wh"] / safe_eff
    return out


def _build_preprocessor() -> ColumnTransformer:
    numeric_pipe = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
        ]
    )
    categorical_pipe = Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="most_frequent")),
            ("onehot", OneHotEncoder(handle_unknown="ignore", sparse_output=False)),
        ]
    )
    return ColumnTransformer(
        transformers=[
            ("num", numeric_pipe, NUMERIC_FEATURES),
            ("cat", categorical_pipe, CATEGORICAL_FEATURES),
        ]
    )


def _extract_feature_importance(pipeline: Pipeline, model_key: str) -> list[dict[str, Any]]:
    pre: ColumnTransformer = pipeline.named_steps["preprocessor"]
    est = pipeline.named_steps["model"]
    cat_encoder: OneHotEncoder = pre.named_transformers_["cat"].named_steps["onehot"]
    cat_names = list(cat_encoder.get_feature_names_out(CATEGORICAL_FEATURES))
    feature_names = list(NUMERIC_FEATURES) + cat_names

    if hasattr(est, "feature_importances_"):
        raw_imp = np.asarray(est.feature_importances_, dtype=float)
        kind = "Gini / Split Importance"
    elif hasattr(est, "coef_"):
        raw_imp = np.abs(np.asarray(est.coef_, dtype=float))
        kind = "Normalized |Coefficient|"
    else:
        return []

    total = float(raw_imp.sum()) or 1.0
    normalized = (raw_imp / total) * 100.0
    pairs = sorted(
        zip(feature_names, normalized),
        key=lambda x: x[1],
        reverse=True,
    )[:10]

    label_map = {
        "physics_range_proxy_km": "Physics Range Proxy (Wh ÷ Wh/km)",
        "usable_energy_wh": "Usable Energy Remaining (Wh)",
        "soc_pct": "Battery SoC (%)",
        "efficiency_wh_km": "Energy Consumption (Wh/km)",
        "avg_speed_kmph": "Avg Speed (km/h)",
        "distance_travelled_km": "Distance Travelled (km)",
        "ambient_temp_c": "Ambient Temp (°C)",
        "elevation_gain_m": "Elevation Gain (m)",
        "battery_variant_kwh": "Battery Pack Variant (kWh)",
        "rider_weight_kg": "Rider Weight (kg)",
    }

    return [
        {
            "feature": label_map.get(name, name.replace("riding_mode_", "Mode: ")),
            "importance_pct": round(float(val), 2),
            "kind": kind,
        }
        for name, val in pairs
    ]


def train_and_evaluate_models(force_regenerate_csv: bool = False) -> dict[str, Any]:
    """Run preprocessing, train & compare 3 regressors, evaluate on test split, save via joblib."""
    if force_regenerate_csv or not DATASET_PATH.is_file():
        generate_demo_dataset(DATASET_PATH)

    raw_df = pd.read_csv(DATASET_PATH)
    raw_count = int(len(raw_df))

    # 1. Missing value audit (imputed strictly AFTER split inside Pipeline!)
    missing_counts = {
        col: int(raw_df[col].isna().sum())
        for col in ("ambient_temp_c", "elevation_gain_m", "soc_pct", "efficiency_wh_km")
        if col in raw_df.columns
    }

    # 2. Duplicate removal
    dedup_df = raw_df.drop_duplicates().reset_index(drop=True)
    duplicates_removed = raw_count - int(len(dedup_df))

    # 3. IQR Outlier analysis on efficiency & target range
    outlier_mask = pd.Series(False, index=dedup_df.index)
    for col in ("efficiency_wh_km", TARGET_COL):
        q1 = dedup_df[col].quantile(0.25)
        q3 = dedup_df[col].quantile(0.75)
        iqr = q3 - q1
        lower = q1 - 2.0 * iqr
        upper = q3 + 2.0 * iqr
        outlier_mask |= (dedup_df[col] < lower) | (dedup_df[col] > upper)

    outliers_removed = int(outlier_mask.sum())
    clean_df = dedup_df[~outlier_mask].reset_index(drop=True)

    # 4. Row-wise feature engineering
    feat_df = _engineer_features(clean_df)
    X = feat_df[NUMERIC_FEATURES + CATEGORICAL_FEATURES]
    y = feat_df[TARGET_COL].astype(float)

    # 5. Train/Test Split BEFORE fitting any imputer/scaler/encoder
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.20, random_state=42
    )

    model_specs = {
        "linear_regression": (
            "Linear Regression",
            LinearRegression(),
        ),
        "random_forest": (
            "Random Forest Regressor",
            RandomForestRegressor(
                n_estimators=180, max_depth=12, min_samples_leaf=2, random_state=42, n_jobs=1
            ),
        ),
        "gradient_boosting": (
            "Gradient Boosting Regressor",
            GradientBoostingRegressor(
                n_estimators=160, learning_rate=0.06, max_depth=3, random_state=42
            ),
        ),
    }

    trained_pipelines: dict[str, Pipeline] = {}
    metrics_list: list[dict[str, Any]] = []
    actual_vs_pred: dict[str, list[dict[str, float]]] = {}
    feature_importances: dict[str, list[dict[str, Any]]] = {}
    residual_stds: dict[str, float] = {}

    cv = KFold(n_splits=5, shuffle=True, random_state=42)

    for key, (label, estimator) in model_specs.items():
        pipe = Pipeline(
            steps=[
                ("preprocessor", _build_preprocessor()),
                ("model", estimator),
            ]
        )
        # 5-fold CV strictly on training split
        cv_scores = cross_val_score(
            pipe, X_train, y_train, cv=cv, scoring="neg_root_mean_squared_error"
        )
        cv_rmse = float(-np.mean(cv_scores))

        # Fit on full training split and evaluate once on held-out test set
        pipe.fit(X_train, y_train)
        y_pred = pipe.predict(X_test)

        mae = float(mean_absolute_error(y_test, y_pred))
        mse = float(mean_squared_error(y_test, y_pred))
        rmse = float(np.sqrt(mse))
        r2 = float(r2_score(y_test, y_pred))
        res_std = float(np.std(y_test.to_numpy() - y_pred, ddof=1))

        trained_pipelines[key] = pipe
        residual_stds[key] = res_std
        feature_importances[key] = _extract_feature_importance(pipe, key)
        actual_vs_pred[key] = [
            {"actual_km": round(float(a), 1), "predicted_km": round(float(p), 1)}
            for a, p in zip(y_test.to_numpy(), y_pred)
        ]
        metrics_list.append(
            {
                "key": key,
                "name": label,
                "mae_km": round(mae, 2),
                "mse_km2": round(mse, 2),
                "rmse_km": round(rmse, 2),
                "cv_rmse_km": round(cv_rmse, 2),
                "r2_score": round(r2, 4),
                "residual_std_km": round(res_std, 2),
            }
        )

    best_entry = min(metrics_list, key=lambda m: m["rmse_km"])
    best_key = best_entry["key"]

    bundle = {
        "trained_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "dataset_path": str(DATASET_PATH.name),
        "demo_data_only": True,
        "accuracy_disclaimer": (
            "Metrics reflect performance on a SYNTHETIC DEMO dataset only and do NOT represent "
            "guaranteed real-world Ather 450X range accuracy."
        ),
        "preprocessing": {
            "raw_rows": raw_count,
            "duplicates_removed": duplicates_removed,
            "outliers_removed_iqr": outliers_removed,
            "clean_rows": int(len(clean_df)),
            "train_rows": int(len(X_train)),
            "test_rows": int(len(X_test)),
            "missing_values_before_split": missing_counts,
            "imputation_policy": "Median (numeric) & Most Frequent (categorical) fit ONLY on training split inside Pipeline (no data leakage).",
        },
        "best_model_key": best_key,
        "best_model_name": best_entry["name"],
        "models_metrics": metrics_list,
        "actual_vs_predicted": actual_vs_pred,
        "feature_importances": feature_importances,
        "residual_stds": residual_stds,
        "pipelines": trained_pipelines,
        "feature_medians": {
            "ambient_temp_c": round(float(X_train["ambient_temp_c"].median()), 1),
            "elevation_gain_m": round(float(X_train["elevation_gain_m"].median()), 1),
        },
    }

    MODEL_BUNDLE_PATH.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, MODEL_BUNDLE_PATH)
    return _bundle_public_summary(bundle)


def _load_bundle() -> dict[str, Any]:
    if not MODEL_BUNDLE_PATH.is_file():
        train_and_evaluate_models()
    return joblib.load(MODEL_BUNDLE_PATH)


def _bundle_public_summary(bundle: dict[str, Any]) -> dict[str, Any]:
    return {
        "trained_at": bundle["trained_at"],
        "dataset_name": bundle["dataset_path"],
        "model_file": MODEL_BUNDLE_PATH.name,
        "demo_data_only": bundle["demo_data_only"],
        "accuracy_disclaimer": bundle["accuracy_disclaimer"],
        "preprocessing": bundle["preprocessing"],
        "best_model_key": bundle["best_model_key"],
        "best_model_name": bundle["best_model_name"],
        "models_metrics": bundle["models_metrics"],
        "actual_vs_predicted": bundle["actual_vs_predicted"],
        "feature_importances": bundle["feature_importances"],
        "feature_medians": bundle["feature_medians"],
    }


def get_ml_status() -> dict[str, Any]:
    bundle = _load_bundle()
    return _bundle_public_summary(bundle)


def _validate_float(payload: dict[str, Any], key: str, min_v: float, max_v: float, required: bool = True) -> float | None:
    raw = payload.get(key)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        if required:
            raise ValueError(f"'{key}' is required.")
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"'{key}' must be a valid number.") from exc
    if np.isnan(val) or np.isinf(val) or val < min_v or val > max_v:
        raise ValueError(f"'{key}' must be between {min_v} and {max_v}.")
    return val


def _build_efficiency_tips(inputs: dict[str, Any]) -> list[str]:
    tips = []
    mode = inputs["riding_mode"]
    eff = inputs["efficiency_wh_km"]
    speed = inputs["avg_speed_kmph"]
    temp = inputs["ambient_temp_c"]
    elev = inputs["elevation_gain_m"]

    if mode in ("Sport", "Warp"):
        tips.append(
            f"Switching from {mode} to SmartEco or Ride in city traffic can substantially lower Wh/km draw and extend estimated range."
        )
    if eff >= 35:
        tips.append(
            f"Entered consumption ({eff} Wh/km) is relatively high; smoother throttle roll-on and MagicTwist regen braking help recover energy."
        )
    if speed >= 52:
        tips.append(
            "Aerodynamic drag rises quickly above ~45–50 km/h on scooters. Cruising near 35–42 km/h typically delivers the strongest range."
        )
    if temp is not None and (temp < 18 or temp > 36):
        tips.append(
            f"Ambient temperature ({temp} °C) sits outside the mild ~22–34 °C lithium efficiency band, which can slightly reduce usable range."
        )
    if elev is not None and elev >= 100:
        tips.append(
            f"Notable elevation gain ({elev} m) increases climbing demand; plan extra reserve margin on uphill routes."
        )
    if not tips:
        tips.append(
            "Your selected parameters sit in an efficient Ather 450X operating zone. Check cold tyre PSI weekly to maintain low rolling resistance."
        )
    return tips


def predict_range_ml(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate user input, run saved joblib ML pipeline, and return interval + context."""
    profile = get_profile()
    bundle = _load_bundle()

    soc_pct = _validate_float(payload, "soc_pct", 5.0, 100.0, required=True)
    eff_wh_km = _validate_float(payload, "efficiency_wh_km", 15.0, 80.0, required=True)
    avg_speed = _validate_float(payload, "avg_speed_kmph", 10.0, 90.0, required=True)
    dist_travelled = _validate_float(payload, "distance_travelled_km", 0.0, 180.0, required=False)
    if dist_travelled is None:
        dist_travelled = 0.0

    variant = _validate_float(payload, "battery_variant_kwh", 2.9, 3.7, required=False)
    if variant not in (2.9, 3.7):
        variant = float(profile.get("battery_variant_kwh", 2.9))

    rider_weight = _validate_float(payload, "rider_weight_kg", 35.0, 160.0, required=False)
    if rider_weight is None:
        rider_weight = float(profile.get("rider_weight_kg", 72.0))

    ambient_temp = _validate_float(payload, "ambient_temp_c", -5.0, 52.0, required=False)
    elevation_gain = _validate_float(payload, "elevation_gain_m", 0.0, 600.0, required=False)

    mode = str(payload.get("riding_mode") or profile.get("preferred_mode") or "SmartEco").strip()
    if mode not in VALID_MODES:
        raise ValueError(f"Unsupported riding_mode '{mode}'. Choose from {', '.join(VALID_MODES)}.")

    model_key = str(payload.get("model_key") or bundle["best_model_key"]).strip()
    if model_key not in bundle["pipelines"]:
        model_key = bundle["best_model_key"]

    row_dict = {
        "soc_pct": soc_pct,
        "efficiency_wh_km": eff_wh_km,
        "avg_speed_kmph": avg_speed,
        "distance_travelled_km": dist_travelled,
        "ambient_temp_c": np.nan if ambient_temp is None else ambient_temp,
        "elevation_gain_m": np.nan if elevation_gain is None else elevation_gain,
        "riding_mode": mode,
        "battery_variant_kwh": variant,
        "rider_weight_kg": rider_weight,
    }
    input_df = _engineer_features(pd.DataFrame([row_dict]))[NUMERIC_FEATURES + CATEGORICAL_FEATURES]

    pipeline: Pipeline = bundle["pipelines"][model_key]
    pred_km = float(np.clip(pipeline.predict(input_df)[0], 1.0, 200.0))

    # Statistically justified ~95% prediction interval from held-out test residual std
    res_std = float(bundle["residual_stds"][model_key])
    interval_half = round(1.96 * res_std, 1)
    low_km = round(max(1.0, pred_km - interval_half), 1)
    high_km = round(min(200.0, pred_km + interval_half), 1)

    # Compare across all 5 riding modes with same SoC / rider / temp / elevation
    mode_comparison = []
    for m in VALID_MODES:
        m_row = dict(row_dict)
        m_row["riding_mode"] = m
        m_row["efficiency_wh_km"] = MODE_EFF_BASE[m]
        m_row["avg_speed_kmph"] = MODE_SPEED_BASE[m]
        m_df = _engineer_features(pd.DataFrame([m_row]))[NUMERIC_FEATURES + CATEGORICAL_FEATURES]
        m_pred = round(float(np.clip(pipeline.predict(m_df)[0], 1.0, 200.0)), 1)
        mode_comparison.append(
            {
                "mode": m,
                "predicted_km": m_pred,
                "selected": m == mode,
            }
        )

    # Compare against historical SQLite telemetry range (DEMO / imported records)
    tel_rows = get_telemetry_series(30)
    hist_with_range = [r for r in tel_rows if r.get("predicted_range_km") is not None]
    hist_avg_range = None
    hist_same_mode_avg = None
    if hist_with_range:
        hist_avg_range = round(
            sum(r["predicted_range_km"] for r in hist_with_range) / len(hist_with_range), 1
        )
        same_mode_vals = [
            r["predicted_range_km"] for r in hist_with_range if r.get("dominant_mode") == mode
        ]
        if same_mode_vals:
            hist_same_mode_avg = round(sum(same_mode_vals) / len(same_mode_vals), 1)

    model_metric = next(m for m in bundle["models_metrics"] if m["key"] == model_key)

    return {
        "predicted_range_km": round(pred_km, 1),
        "uncertainty_interval": {
            "low_km": low_km,
            "high_km": high_km,
            "half_width_km": interval_half,
            "method": "±1.96 × held-out test residual std (approx. 95% interval on demo test split)",
        },
        "model_used": {
            "key": model_key,
            "name": model_metric["name"],
            "rmse_km": model_metric["rmse_km"],
            "r2_score": model_metric["r2_score"],
            "is_best": model_key == bundle["best_model_key"],
        },
        "historical_comparison": {
            "historical_avg_range_km": hist_avg_range,
            "historical_same_mode_avg_km": hist_same_mode_avg,
            "delta_vs_avg_km": (
                round(pred_km - hist_avg_range, 1) if hist_avg_range is not None else None
            ),
            "delta_vs_same_mode_km": (
                round(pred_km - hist_same_mode_avg, 1) if hist_same_mode_avg is not None else None
            ),
            "records_used": len(hist_with_range),
        },
        "inputs_used": {
            "soc_pct": soc_pct,
            "efficiency_wh_km": eff_wh_km,
            "avg_speed_kmph": avg_speed,
            "distance_travelled_km": dist_travelled,
            "riding_mode": mode,
            "battery_variant_kwh": variant,
            "rider_weight_kg": rider_weight,
            "ambient_temp_c": ambient_temp,
            "elevation_gain_m": elevation_gain,
            "temp_imputed": ambient_temp is None,
            "elevation_imputed": elevation_gain is None,
        },
        "mode_comparison": mode_comparison,
        "efficiency_tips": _build_efficiency_tips(
            {
                "riding_mode": mode,
                "efficiency_wh_km": eff_wh_km,
                "avg_speed_kmph": avg_speed,
                "ambient_temp_c": ambient_temp,
                "elevation_gain_m": elevation_gain,
            }
        ),
        "disclaimer": (
            "ESTIMATE ONLY — Not a guaranteed riding range. Model trained on a SYNTHETIC DEMO dataset "
            "saved via joblib; real-world range varies with traffic, road grade, tyre pressure, wind, and battery ageing."
        ),
        "demo_data_only": True,
    }
