"""Command line entry point.

    python -m goalforecast download                  # fetch + cache all data
    python -m goalforecast backtest --sport soccer   # walk-forward evaluation -> reports/
    python -m goalforecast train --sport all         # fit final models -> models/registry/
    python -m goalforecast models                    # list registered versions
    python -m goalforecast serve                     # run the API (uvicorn)
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time

from goalforecast import config


def _sports(arg: str) -> list[str]:
    return ["soccer", "nfl"] if arg == "all" else [arg]


def cmd_download(args: argparse.Namespace) -> None:
    from goalforecast.data.nfl import load_nfl_schedule
    from goalforecast.data.soccer import load_soccer, load_soccer_fixtures

    soccer = load_soccer()
    fixtures = load_soccer_fixtures()
    nfl = load_nfl_schedule()
    print(f"soccer: {len(soccer)} matches, seasons {soccer['season'].min()}-{soccer['season'].max()}")
    print(f"soccer fixtures: {len(fixtures)} upcoming")
    print(f"nfl: {len(nfl)} games ({nfl['home_score'].notna().sum()} played)")
    print(f"cached under {config.DATA_DIR}")


def cmd_backtest(args: argparse.Namespace) -> None:
    from goalforecast.evaluation import backtest as bt
    from goalforecast.evaluation.report import write_report

    for sport in _sports(args.sport):
        t0 = time.time()
        if sport == "soccer":
            preds = bt.soccer_walk_forward(calibration=args.calibration)
            report = bt.evaluate_soccer(preds)
        else:
            preds = bt.nfl_walk_forward(calibration=args.calibration)
            report = bt.evaluate_nfl(preds)
        report["calibration_method"] = args.calibration
        report["runtime_seconds"] = round(time.time() - t0, 1)
        pred_dir = config.REPORT_DIR / "predictions"
        pred_dir.mkdir(parents=True, exist_ok=True)
        suffix = "" if args.calibration == "sigmoid" else f"_{args.calibration}"
        preds.to_csv(pred_dir / f"{sport}_walk_forward{suffix}.csv.gz", index=False)
        if args.calibration == "sigmoid":
            paths = write_report(report)
            print(paths["md"].read_text())
        else:  # alternative calibration: summary only, keeps the main report stable
            out = config.REPORT_DIR / f"{sport}_backtest{suffix}.json"
            out.write_text(json.dumps({"overall": report["overall"], "ece": report.get("ece", report.get("ece_home_win"))}, indent=2))
            print(json.dumps(report["overall"], indent=2))


def cmd_train(args: argparse.Namespace) -> None:
    from goalforecast.training import train_and_register

    for sport in _sports(args.sport):
        version = train_and_register(sport)
        print(f"registered {version}")


def cmd_models(args: argparse.Namespace) -> None:
    from goalforecast.registry import ModelRegistry

    for meta in ModelRegistry().list():
        flag = "*" if meta["is_latest"] else " "
        print(f"{flag} {meta['version']}  trained on {meta['training_data']['rows']} rows up to {meta['state_as_of']}")


def cmd_serve(args: argparse.Namespace) -> None:
    import uvicorn

    uvicorn.run("goalforecast.api.app:create_app", factory=True, host=args.host, port=args.port, reload=False)


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(prog="goalforecast")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("download").set_defaults(func=cmd_download)
    b = sub.add_parser("backtest")
    b.add_argument("--sport", choices=["soccer", "nfl", "all"], default="all")
    b.add_argument("--calibration", choices=["sigmoid", "isotonic"], default="sigmoid")
    b.set_defaults(func=cmd_backtest)
    t = sub.add_parser("train")
    t.add_argument("--sport", choices=["soccer", "nfl", "all"], default="all")
    t.set_defaults(func=cmd_train)
    sub.add_parser("models").set_defaults(func=cmd_models)
    s = sub.add_parser("serve")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(func=cmd_serve)
    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    sys.exit(main())
