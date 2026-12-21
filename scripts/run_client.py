"""CLI measurement and placement-ranking runner for Repeater Griffin."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Callable, Optional, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from dashboard.charts import MATPLOTLIB_AVAILABLE, save_all_charts  # noqa: E402
from hotspot.manager import check_hotspot_status  # noqa: E402
from measurement.precheck import run_precheck  # noqa: E402
from measurement.runner import run_position_experiment  # noqa: E402
from placement.model import apply_model, load_model, save_model, train_model  # noqa: E402
from placement.ranker import PlacementReport, rank_from_raw_records  # noqa: E402
from storage.csv_handler import append_processed_summary, load_raw_measurements  # noqa: E402
from utils.config import AppSettings, DEFAULT_SETTINGS_PATH, load_settings  # noqa: E402
from utils.eta import format_duration, remaining_seconds  # noqa: E402
from utils.logger import setup_logging  # noqa: E402
from utils.positions import label_positions, load_floorplan_layout, position_names  # noqa: E402


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run Repeater Griffin measurements or compute rankings from CSV."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_SETTINGS_PATH,
        help="Path to settings JSON file (default: config/settings.json).",
    )
    parser.add_argument(
        "--position",
        type=str,
        default="",
        help="Candidate position label to test (e.g., P1).",
    )
    parser.add_argument(
        "--server",
        type=str,
        default="",
        help="Override iperf3 server IP.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="Override iperf3 port.",
    )
    parser.add_argument(
        "--duration",
        type=int,
        default=0,
        help="Override iperf3 test duration in seconds.",
    )
    parser.add_argument(
        "--repetitions",
        type=int,
        default=0,
        help="Override number of repetitions per direction.",
    )
    parser.add_argument(
        "--ping-target",
        type=str,
        default="",
        help="Override ping target IP/host.",
    )
    parser.add_argument(
        "--rank-only",
        action="store_true",
        help="Skip live tests; compute rankings and graphs from existing raw CSV data.",
    )
    parser.add_argument(
        "--round",
        action="store_true",
        help="Guided round: walk through placement.candidate_positions, measuring each after you move the repeater.",
    )
    parser.add_argument(
        "--train",
        action="store_true",
        help="Train the placement model on the raw CSV (needs >= 10 repeat sessions) and save it.",
    )
    return parser.parse_args(argv)


def _print_report(report: PlacementReport, names: Optional[dict[str, str]] = None) -> None:
    names = names or {}
    pos_w = max([6] + [len(names.get(ev.candidate_position, ev.candidate_position)) for ev in report.ranked_positions])
    print("\n=== Placement Ranking Report (throughput = hotspot link, repeater -> client) ===")
    print(
        f"{'Rank':<6} {'Pos':<{pos_w}} {'Dist(m)':>8} {'Dir':<5} {'Med Up':>10} {'Med Down':>10} {'Score':>10} "
        f"{'Med RTT':>10} {'Loss %':>8} {'Sess':>5} {'P(best)':>8} {'Next 80% (Mbps)':>16}  Status"
    )
    print("-" * (119 + pos_w))
    for ev in report.ranked_positions:
        rank_s = f"#{ev.rank}" if ev.rank is not None else "-"
        dist_s = f"{ev.distance_from_router_m:.1f}" if ev.distance_from_router_m is not None else "-"
        dir_s = ev.direction_from_router or "-"
        up_s = f"{ev.median_upload_mbps:.2f}" if ev.median_upload_mbps is not None else "-"
        down_s = f"{ev.median_download_mbps:.2f}" if ev.median_download_mbps is not None else "-"
        score_s = f"{ev.score_mbps:.2f}" if ev.score_mbps is not None else "-"
        rtt_s = f"{ev.median_rtt_ms:.2f}" if ev.median_rtt_ms is not None else "-"
        loss_s = f"{ev.median_packet_loss_pct:.2f}" if ev.median_packet_loss_pct is not None else "-"
        sess_s = str(ev.session_count) if ev.session_count else "-"
        p_best_s = f"{ev.p_best:.0%}" if ev.p_best is not None else "-"
        range_s = (
            f"{ev.predicted_low_mbps:.0f}-{ev.predicted_high_mbps:.0f}"
            if ev.predicted_low_mbps is not None and ev.predicted_high_mbps is not None
            else "-"
        )
        print(
            f"{rank_s:<6} {names.get(ev.candidate_position, ev.candidate_position):<{pos_w}} {dist_s:>8} {dir_s:<5} {up_s:>10} {down_s:>10} "
            f"{score_s:>10} {rtt_s:>10} {loss_s:>8} {sess_s:>5} {p_best_s:>8} {range_s:>16}  {ev.status}"
        )
    print("\n" + label_positions(report.recommendation_text, names))


def _rank(settings: AppSettings, layout) -> Optional[PlacementReport]:
    """Rank the raw CSV and add the model's P(best)/ranges when a usable model exists."""
    records = load_raw_measurements(settings.raw_csv_path)
    if not records:
        return None
    report = rank_from_raw_records(
        records,
        tie_threshold_pct=settings.placement.tie_threshold_pct,
        required_repetitions=settings.iperf3.repetitions,
        layout=layout,
    )
    model = load_model(settings.model_path)
    if model is None:
        print(f"Note: no trained model at {settings.model_path}; run --train to add P(best) and ranges.")
    else:
        apply_model(report, records, model)
    return report


def _measure(settings: AppSettings, position: str) -> bool:
    """Pre-check the connection, then run one session. False if the pre-check failed (nothing measured)."""
    print(f"Checking connection to {settings.iperf3.server_ip}:{settings.iperf3.port}...")
    problem = run_precheck(settings)
    if problem:
        print(f"Error: {problem}", file=sys.stderr)
        return False

    current = {"step": 0, "since": time.monotonic()}

    def on_progress(step: int, total: int, message: str) -> None:
        if step != current["step"]:
            current.update(step=step, since=time.monotonic())
        left = remaining_seconds(settings, step, time.monotonic() - current["since"])
        eta = f" (about {format_duration(left)} left)" if left >= 1 else ""
        print(f"[{step}/{total}] {message}{eta}")

    run_position_experiment(
        candidate_position=position,
        settings=settings,
        progress_callback=on_progress,
    )
    print("\a", end="", flush=True)  # beep: the session is over, the user may be away from the screen
    return True


def run_round(
    positions: Sequence[str],
    measure: Callable[[str], bool],
    ask: Callable[[str], str] = input,
    names: Optional[dict[str, str]] = None,
) -> list[str]:
    """Walk through positions; measure(pos) returns False to ask again for the same position."""
    names = names or {}
    measured: list[str] = []
    for pos in positions:
        prompt = f"\nMove the repeater to {names.get(pos, pos)}, then press Enter (s = skip, q = quit): "
        while True:
            try:
                answer = ask(prompt).strip().lower()
            except EOFError:
                return measured
            if answer == "q":
                return measured
            if answer == "s":
                break
            if measure(pos):
                measured.append(pos)
                break
            prompt = "Fix the problem above, then press Enter to retry (s = skip, q = quit): "
    return measured


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    settings = load_settings(args.config)
    settings.ensure_directories()
    setup_logging(log_file=settings.reports_path / "repeater_griffin_cli.log")

    if args.server:
        settings.iperf3.server_ip = args.server
    if args.port > 0:
        settings.iperf3.port = args.port
    if args.duration > 0:
        settings.iperf3.duration_sec = args.duration
    if args.repetitions > 0:
        settings.iperf3.repetitions = args.repetitions
    if args.ping_target:
        settings.ping.target = args.ping_target

    if args.train:
        try:
            model = train_model(load_raw_measurements(settings.raw_csv_path))
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1
        path = save_model(model, settings.model_path)
        print(
            f"Trained on {model.training_sessions} sessions at {model.training_positions} positions: "
            f"session noise sigma = {model.session_sigma_log:.3f} (ln Mbps), "
            f"80% range held-out coverage = {model.interval_coverage_pct:.1f}%."
        )
        print(f"Saved model to {path}")
        return 0

    hs = check_hotspot_status()
    print(f"This PC's hotspot (matters only on the repeater laptop): {hs.state} — {hs.summary}")

    layout = load_floorplan_layout()
    names = position_names(layout)

    if args.round:

        def measure_and_rank(pos: str) -> bool:
            if not _measure(settings, pos):
                return False
            report = _rank(settings, layout)
            if report is not None:
                _print_report(report, names)
            return True

        try:
            done = run_round(settings.placement.candidate_positions, measure_and_rank, names=names)
            print(f"\nRound finished: measured {len(done)} position(s).")
        except KeyboardInterrupt:
            print("\nRound stopped.")
    elif not args.rank_only:
        if not args.position:
            print(
                "Error: Provide --position <LABEL> (e.g., --position P1), --round or --rank-only.",
                file=sys.stderr,
            )
            return 1
        if not _measure(settings, args.position):
            return 1

    report = _rank(settings, layout)
    if report is None:
        print(f"No measurements found at {settings.raw_csv_path}.")
        return 0
    _print_report(report, names)
    append_processed_summary(settings.summary_csv_path, report.ranked_positions)

    if MATPLOTLIB_AVAILABLE:
        saved = save_all_charts(report, settings.graphs_path, layout=layout)
        print("\nSaved graphs:")
        for name, path in saved.items():
            print(f"  {name}: {path}")
    else:
        print("\nNote: matplotlib not installed; skipped graph generation.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

