"""Tests for chronological forecast cross-validation folds."""

import numpy as np
import pandas as pd

from data.process.evaluate_temporal_cv import evaluate_one_fold, make_temporal_folds


def test_expanding_folds_preserve_chronology_without_overlap_or_shuffle():
    months = pd.date_range("2016-01-01", periods=96, freq="MS")
    data = pd.DataFrame({"month": months, "revenue_usd": np.arange(1, 97, dtype=float)})

    folds = make_temporal_folds(data)

    assert len(folds) == 5
    previous_validation_end = -1
    previous_train_size = 0
    for train_indices, validation_indices in folds:
        assert len(validation_indices) == 12
        assert np.all(np.diff(train_indices) > 0)
        assert np.all(np.diff(validation_indices) > 0)
        assert train_indices[-1] < validation_indices[0]
        assert validation_indices[0] > previous_validation_end
        assert len(train_indices) > previous_train_size
        previous_validation_end = int(validation_indices[-1])
        previous_train_size = len(train_indices)

    assert [len(train_indices) for train_indices, _ in folds] == [36, 48, 60, 72, 84]


def test_validation_actuals_do_not_enter_recursive_validation_features():
    months = pd.date_range("2016-01-01", periods=48, freq="MS")
    data = pd.DataFrame({
        "month": months,
        "revenue_usd": 800_000 + np.arange(48, dtype=float) * 1_000,
    })
    train = data.iloc[:36].copy()
    validation = data.iloc[36:].copy()
    poisoned_validation = validation.copy()
    poisoned_validation["revenue_usd"] *= 10

    baseline = evaluate_one_fold(1, train, validation)
    altered = evaluate_one_fold(1, train, poisoned_validation)

    assert np.allclose(
        baseline["validation_predicted_usd"],
        altered["validation_predicted_usd"],
        rtol=1e-12,
        atol=1e-8,
    )
    assert baseline["validation_actual_usd"] != altered["validation_actual_usd"]
