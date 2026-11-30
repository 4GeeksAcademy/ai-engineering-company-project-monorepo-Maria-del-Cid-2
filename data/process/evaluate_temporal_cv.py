"""Expanding-window, recursive cross-validation for the Nexova sales forecast."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestRegressor
from sklearn.model_selection import TimeSeriesSplit

from .sales_forecast import (
    DEFAULT_DATA_PATH,
    TRAIN_END,
    TRAIN_START,
    build_features,
    load_sales_data,
    make_recursive_features,
    temporal_split,
)
from .train_sales_forecast import FEATURE_COLUMNS

CV_FOLD_COUNT = 5
CV_VALIDATION_MONTHS = 12


def make_temporal_folds(
    training_data: pd.DataFrame,
    n_splits: int = CV_FOLD_COUNT,
    validation_months: int = CV_VALIDATION_MONTHS,
) -> list[tuple[np.ndarray, np.ndarray]]:
    """Return expanding-window folds without sorting, shuffling, or overlap."""
    if "month" not in training_data:
        raise ValueError("training_data must contain a month column")
    months = pd.to_datetime(training_data["month"], errors="raise").reset_index(drop=True)
    if months.isna().any() or months.duplicated().any() or not months.is_monotonic_increasing:
        raise ValueError("training months must be unique and chronologically ordered")
    if n_splits < 2 or validation_months < 1:
        raise ValueError("n_splits must be >= 2 and validation_months must be positive")
    if len(months) <= n_splits * validation_months:
        raise ValueError("not enough months for the requested expanding-window folds")

    splitter = TimeSeriesSplit(n_splits=n_splits, test_size=validation_months)
    folds = list(splitter.split(np.arange(len(months))))
    previous_validation_end = -1
    for train_indices, validation_indices in folds:
        if not len(train_indices) or not len(validation_indices):
            raise ValueError("each temporal fold must have training and validation rows")
        if train_indices[-1] >= validation_indices[0]:
            raise ValueError("training rows must precede validation rows in every fold")
        if not np.all(np.diff(train_indices) > 0) or not np.all(np.diff(validation_indices) > 0):
            raise ValueError("fold indices must preserve chronological order")
        if validation_indices[0] <= previous_validation_end:
            raise ValueError("validation folds must advance chronologically without overlap")
        previous_validation_end = int(validation_indices[-1])
    return folds


def _regression_errors(actual: np.ndarray, predicted: np.ndarray) -> tuple[float, float]:
    if len(actual) == 0 or len(actual) != len(predicted):
        raise ValueError("actual and predicted values must have equal nonzero lengths")
    if not np.isfinite(actual).all() or not np.isfinite(predicted).all():
        raise ValueError("actual and predicted values must be finite")
    residuals = actual - predicted
    return float(np.mean(np.abs(residuals))), float(np.sqrt(np.mean(residuals**2)))


def evaluate_one_fold(
    fold_number: int,
    fold_train: pd.DataFrame,
    fold_validation: pd.DataFrame,
) -> dict[str, Any]:
    """Fit on one fold and validate recursively using no validation actuals as features."""
    if fold_train.empty or fold_validation.empty:
        raise ValueError("fold training and validation periods cannot be empty")
    train = fold_train.loc[:, ["month", "revenue_usd"]].copy().reset_index(drop=True)
    validation = fold_validation.loc[:, ["month", "revenue_usd"]].copy().reset_index(drop=True)
    train["month"] = pd.to_datetime(train["month"], errors="raise")
    validation["month"] = pd.to_datetime(validation["month"], errors="raise")
    if train["month"].max() >= validation["month"].min():
        raise ValueError("fold training months must precede validation months")
    if not train["month"].is_monotonic_increasing or not validation["month"].is_monotonic_increasing:
        raise ValueError("fold months must be chronologically ordered")

    # Rebuild features only from this fold's training history. The first 12
    # months are warm-up rows, so each fold starts without future information.
    features = build_features(train)
    usable = features.loc[:, FEATURE_COLUMNS].notna().all(axis=1)
    x_train = features.loc[usable, FEATURE_COLUMNS]
    y_train = train.loc[usable, "revenue_usd"]
    if x_train.empty:
        raise ValueError("fold has no training rows after the 12-month feature warm-up")

    model = RandomForestRegressor(
        n_estimators=300,
        max_depth=5,
        min_samples_split=4,
        min_samples_leaf=2,
        max_features=0.8,
        random_state=42,
        n_jobs=-1,
    )
    model.fit(x_train, y_train)

    train_mae, train_rmse = _regression_errors(
        y_train.to_numpy(dtype=float), model.predict(x_train).astype(float)
    )
    history = train["revenue_usd"].astype(float).tolist()
    validation_predictions: list[float] = []
    for month in validation["month"]:
        row = make_recursive_features(month, history, len(history)).loc[:, FEATURE_COLUMNS]
        prediction = float(model.predict(row)[0])
        if not np.isfinite(prediction) or prediction <= 0:
            raise ValueError(f"invalid forecast generated for {month:%Y-%m}")
        validation_predictions.append(prediction)
        history.append(prediction)

    validation_mae, validation_rmse = _regression_errors(
        validation["revenue_usd"].to_numpy(dtype=float),
        np.asarray(validation_predictions, dtype=float),
    )
    # A rolling one-step forecast may use each previous validation actual once
    # it has been observed. This keeps the model and target months fixed while
    # separating recursive error accumulation from the generalization gap.
    observed_history = train["revenue_usd"].astype(float).tolist()
    one_step_predictions: list[float] = []
    for month, actual in zip(validation["month"], validation["revenue_usd"]):
        row = make_recursive_features(month, observed_history, len(observed_history)).loc[:, FEATURE_COLUMNS]
        one_step_predictions.append(float(model.predict(row)[0]))
        observed_history.append(float(actual))
    one_step_mae, one_step_rmse = _regression_errors(
        validation["revenue_usd"].to_numpy(dtype=float),
        np.asarray(one_step_predictions, dtype=float),
    )
    return {
        "fold": fold_number,
        "training_start": train["month"].iloc[0].date().isoformat(),
        "training_end": train["month"].iloc[-1].date().isoformat(),
        "training_months": len(train),
        "training_target_rows": len(x_train),
        "validation_start": validation["month"].iloc[0].date().isoformat(),
        "validation_end": validation["month"].iloc[-1].date().isoformat(),
        "validation_months": len(validation),
        "train_mae_usd": train_mae,
        "train_rmse_usd": train_rmse,
        "validation_mae_usd": validation_mae,
        "validation_rmse_usd": validation_rmse,
        "validation_one_step_mae_usd": one_step_mae,
        "validation_one_step_rmse_usd": one_step_rmse,
        "validation_actual_usd": validation["revenue_usd"].astype(float).tolist(),
        "validation_predicted_usd": validation_predictions,
        "validation_one_step_predicted_usd": one_step_predictions,
    }


def evaluate_temporal_cv(data_path: str = str(DEFAULT_DATA_PATH)) -> dict[str, Any]:
    """Evaluate the fixed model across five annual folds inside 2016–2023 only."""
    data = load_sales_data(data_path)
    training_data, holdout = temporal_split(data)
    if training_data["month"].min() != TRAIN_START or training_data["month"].max() != TRAIN_END:
        raise ValueError("cross-validation must use the complete 2016–2023 training period")
    if holdout["month"].min() <= training_data["month"].max():
        raise ValueError("the 2024–2025 holdout must remain separate from cross-validation")

    folds = make_temporal_folds(training_data)
    rows = [
        evaluate_one_fold(
            fold_number,
            training_data.iloc[train_indices].reset_index(drop=True),
            training_data.iloc[validation_indices].reset_index(drop=True),
        )
        for fold_number, (train_indices, validation_indices) in enumerate(folds, start=1)
    ]
    metrics = (
        "train_mae_usd",
        "train_rmse_usd",
        "validation_mae_usd",
        "validation_rmse_usd",
        "validation_one_step_mae_usd",
        "validation_one_step_rmse_usd",
    )
    summary = {
        metric: {
            "mean": float(pd.Series([row[metric] for row in rows]).mean()),
            "std": float(pd.Series([row[metric] for row in rows]).std(ddof=1)),
        }
        for metric in metrics
    }
    return {
        "method": "expanding-window TimeSeriesSplit; no shuffle; 12-month validation horizon",
        "training_period": {"start": str(TRAIN_START.date()), "end": str(TRAIN_END.date())},
        "fold_count": len(rows),
        "validation_months_per_fold": CV_VALIDATION_MONTHS,
        "holdout_period_excluded": {"start": "2024-01-01", "end": "2025-12-01"},
        "folds": rows,
        "summary": summary,
        "gap_decomposition": {
            "rmse_train_to_validation_one_step_usd": summary["validation_one_step_rmse_usd"]["mean"]
            - summary["train_rmse_usd"]["mean"],
            "rmse_validation_recursion_increase_usd": summary["validation_rmse_usd"]["mean"]
            - summary["validation_one_step_rmse_usd"]["mean"],
            "rmse_total_train_to_recursive_validation_usd": summary["validation_rmse_usd"]["mean"]
            - summary["train_rmse_usd"]["mean"],
            "mae_train_to_validation_one_step_usd": summary["validation_one_step_mae_usd"]["mean"]
            - summary["train_mae_usd"]["mean"],
            "mae_validation_recursion_increase_usd": summary["validation_mae_usd"]["mean"]
            - summary["validation_one_step_mae_usd"]["mean"],
            "interpretation": (
                "The validation recursion increase is the same-fold difference between 12-month "
                "recursive and rolling one-step errors. The remaining train-to-one-step gap "
                "combines in-sample optimism/possible overfitting with temporal differences."
            ),
        },
    }


if __name__ == "__main__":
    import json

    print(json.dumps(evaluate_temporal_cv(), indent=2))
