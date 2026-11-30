"""Create a temporal learning curve from the forecast cross-validation folds."""

from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt

from .evaluate_temporal_cv import evaluate_temporal_cv

EVAL_DIR = Path(__file__).resolve().parents[1] / "eval"
PLOT_PATH = EVAL_DIR / "forecast_learning_curve.png"


def create_learning_curve() -> Path:
    """Plot in-sample and recursive validation errors by effective train size."""
    result = evaluate_temporal_cv()
    folds = result["folds"]
    x_values = [fold["training_target_rows"] for fold in folds]
    month_counts = [fold["training_months"] for fold in folds]

    fig, axes = plt.subplots(1, 2, figsize=(12, 5.5), layout="constrained")
    series = (
        ("MAE", "train_mae_usd", "validation_one_step_mae_usd", "validation_mae_usd"),
        ("RMSE", "train_rmse_usd", "validation_one_step_rmse_usd", "validation_rmse_usd"),
    )
    for axis, (metric_name, train_key, one_step_key, recursive_key) in zip(axes, series):
        train_values = [fold[train_key] for fold in folds]
        one_step_values = [fold[one_step_key] for fold in folds]
        recursive_values = [fold[recursive_key] for fold in folds]
        axis.plot(x_values, train_values, marker="o", linewidth=2, label="Entrenamiento")
        axis.plot(x_values, one_step_values, marker="o", linewidth=2, label="Validación de un paso")
        axis.plot(x_values, recursive_values, marker="o", linewidth=2, label="Validación recursiva (12 meses)")
        axis.set_title(f"{metric_name} por tamaño de entrenamiento")
        axis.set_xlabel("Filas útiles de entrenamiento (tras warm-up de 12 meses)")
        axis.set_ylabel(f"{metric_name} (USD)")
        axis.set_xticks(x_values, [f"{count}\n({months} meses)" for count, months in zip(x_values, month_counts)])
        axis.grid(True, alpha=0.3)
        axis.legend()

    fig.suptitle("Curva de aprendizaje temporal · folds anuales expansivos 2019–2023")
    fig.text(
        0.5,
        -0.015,
        "Cada punto valida 12 meses en orden cronológico; las predicciones de validación se generan recursivamente.",
        ha="center",
        fontsize=9,
    )
    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(PLOT_PATH, dpi=160, bbox_inches="tight")
    plt.close(fig)
    return PLOT_PATH


if __name__ == "__main__":
    print(create_learning_curve())
