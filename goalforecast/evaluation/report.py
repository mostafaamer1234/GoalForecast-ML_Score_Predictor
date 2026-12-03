"""Write backtest results to JSON, Markdown tables and reliability diagrams."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from goalforecast import config  # noqa: E402

LABELS = {
    "base_rates": "Base rates (training-set outcome frequencies)",
    "elo": "Elo only (FiveThirtyEight-style)",
    "logistic": "Logistic regression (baseline)",
    "random_forest": "Random Forest (raw)",
    "random_forest_calibrated": "Random Forest + Platt calibration",
    "xgboost": "XGBoost (raw)",
    "xgboost_calibrated": "XGBoost + Platt calibration",
    "dixon_coles": "Dixon-Coles (weekly refit)",
    "margin_normal": "Margin regression -> Normal win prob",
    "ensemble": "Ensemble: LR + RF + XGB (calibrated)",
    "ensemble_full": "**Served ensemble** (LR + RF + XGB + structural model)",
    "market_open": "Bookmaker, Bet365 pre-match (de-margined)",
    "market_close": "Bookmaker closing line (de-margined)",
}


def _fmt(v: float, pct: bool = False) -> str:
    return f"{v:.1%}" if pct else f"{v:.4f}"


def metrics_table(overall: dict, cols: list[str]) -> str:
    head = "| Model | " + " | ".join(c.replace("_", " ") for c in cols) + " |"
    lines = [head, "|---" * (len(cols) + 1) + "|"]
    for model, row in overall.items():
        cells = [_fmt(row[c], pct=(c == "accuracy")) for c in cols]
        lines.append(f"| {LABELS.get(model, model)} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def by_season_table(by_season: dict, metric: str = "log_loss") -> str:
    models = list(next(iter(by_season.values())).keys())
    lines = ["| Season | " + " | ".join(models) + " |", "|---" * (len(models) + 1) + "|"]
    for season, rows in by_season.items():
        lines.append(f"| {season} | " + " | ".join(_fmt(rows[m][metric]) for m in models) + " |")
    return "\n".join(lines)


def bootstrap_table(boot: dict) -> str:
    lines = ["| Comparison (a - b) | Mean difference | 95% CI | Matches |", "|---|---|---|---|"]
    for name, r in boot.items():
        lo, hi = r["ci95"]
        lines.append(f"| {name} | {r['mean_diff']:+.4f} | [{lo:+.4f}, {hi:+.4f}] | {r['n']} |")
    return "\n".join(lines)


def reliability_plot(report: dict, path: Path, cls: str | None = None, models: list[str] | None = None) -> None:
    cal = report["calibration"]
    models = models or ["logistic", "xgboost", "xgboost_calibrated", report["served_model"], "market_close"]
    fig, ax = plt.subplots(figsize=(5.5, 5.5))
    ax.plot([0, 1], [0, 1], color="#999", lw=1, ls="--", label="perfect calibration")
    for m in models:
        t = cal[m][cls] if cls else cal[m]
        ax.plot(t["mean_predicted"], t["observed"], marker="o", ms=4, lw=1.5, label=LABELS.get(m, m).replace("**", ""))
    what = f"P({cls})" if cls else "P(home win)"
    ax.set_xlabel(f"Predicted {what} (decile bins)")
    ax.set_ylabel("Observed frequency")
    ax.set_title(f"{report['sport'].upper()} reliability, walk-forward test seasons")
    ax.legend(fontsize=7, loc="upper left")
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=120)
    plt.close(fig)


def write_report(report: dict, report_dir: Path | None = None) -> dict[str, Path]:
    report_dir = report_dir or config.REPORT_DIR
    report_dir.mkdir(parents=True, exist_ok=True)
    sport = report["sport"]
    paths = {"json": report_dir / f"{sport}_backtest.json", "md": report_dir / f"{sport}_backtest.md"}
    paths["json"].write_text(json.dumps(report, indent=2, default=float))

    md = [f"# {sport.upper()} walk-forward backtest", ""]
    if sport == "soccer":
        md += [
            f"{report['n_matches_common']} matches ({', '.join(report['leagues'])}), test seasons "
            f"{report['seasons'][0]}/{report['seasons'][0] + 1 - 2000} to {report['seasons'][-1]}/{report['seasons'][-1] + 1 - 2000}. "
            "Lower is better for log loss, Brier and RPS.",
            "",
            metrics_table(report["overall"], ["log_loss", "brier", "rps", "accuracy"]),
        ]
        for lg, rows in report["by_league"].items():
            md += ["", f"## {lg}", "", metrics_table(rows, ["log_loss", "brier", "rps", "accuracy"])]
        md += ["", "## Paired bootstrap, RPS", "", bootstrap_table(report["paired_bootstrap_rps"])]
        paths["fig_home"] = report_dir / "figures" / "soccer_reliability_home.png"
        paths["fig_draw"] = report_dir / "figures" / "soccer_reliability_draw.png"
        reliability_plot(report, paths["fig_home"], cls="H")
        reliability_plot(report, paths["fig_draw"], cls="D")
    else:
        md += [
            f"{report['n_games_common']} games, seasons {report['seasons'][0]}-{report['seasons'][-1]} "
            f"(regular season and playoffs, {report['n_ties_excluded']} ties excluded).",
            "",
            metrics_table(report["overall"], ["log_loss", "brier", "accuracy"]),
            "",
            "## Point spread and total",
            "",
            "| Quantity | Model | Vegas closing line |",
            "|---|---|---|",
            f"| Margin MAE (points) | {report['regression']['margin_mae_model']:.2f} | {report['regression']['margin_mae_vegas_spread']:.2f} |",
            f"| Margin RMSE (points) | {report['regression']['margin_rmse_model']:.2f} | {report['regression']['margin_rmse_vegas_spread']:.2f} |",
            f"| Total points MAE | {report['regression']['total_mae_model']:.2f} | {report['regression']['total_mae_vegas_total']:.2f} |",
        ]
        paths["fig_home"] = report_dir / "figures" / "nfl_reliability.png"
        reliability_plot(report, paths["fig_home"], models=["elo", "logistic", "xgboost", report["served_model"], "market_close"])
    md += [
        "",
        "## Paired bootstrap, log loss (negative = first model better)",
        "",
        bootstrap_table(report["paired_bootstrap_log_loss"]),
        "",
        "## Log loss by season",
        "",
        by_season_table(report["by_season"]),
        "",
    ]
    paths["md"].write_text("\n".join(md))
    return paths
