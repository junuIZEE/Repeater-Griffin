"""Tests for the front-end helpers: pre-check messages, ETA, position names, CLI round mode."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from measurement.latency import LatencyResult
from measurement.precheck import precheck_message
from measurement.throughput import ThroughputResult
from utils.config import AppSettings
from utils.eta import format_duration, remaining_seconds, session_step_seconds
from utils.positions import label_positions, load_floorplan_layout, position_names, save_position_geometry

REPO_ROOT = Path(__file__).resolve().parents[1]


def _probe(status: str, error: str = "") -> ThroughputResult:
    return ThroughputResult("upload", "192.168.137.1", 5201, 2.0, status=status, error_message=error)


def _ping(status: str) -> LatencyResult:
    return LatencyResult("192.168.137.1", 2, status=status)


def test_precheck_message_mapping() -> None:
    ok, down = _ping("success"), _ping("timeout")
    assert precheck_message(_probe("success"), down, "192.168.137.1", 5201) is None

    no_server = precheck_message(_probe("connection_failed", "unable to connect"), ok, "192.168.137.1", 5201)
    assert no_server is not None and no_server.startswith("No iperf3 server at 192.168.137.1:5201.")
    assert "start_server.bat" in no_server
    assert "No iperf3 server" in precheck_message(_probe("timeout"), _ping("partial_loss"), "192.168.137.1", 5201)

    for ping_status in ("timeout", "unreachable", "error"):
        msg = precheck_message(_probe("connection_failed"), _ping(ping_status), "192.168.137.1", 5201)
        assert msg.startswith("Cannot reach 192.168.137.1.")

    assert "not installed" in precheck_message(_probe("missing_executable"), down, "192.168.137.1", 5201)
    busy = _probe("connection_failed", "the server is busy running a test. try again later")
    assert "busy" in precheck_message(busy, ok, "192.168.137.1", 5201)


def test_session_eta() -> None:
    settings = AppSettings()  # 3 reps x (20 s + 2 s omit + 2.5 s overhead) x 2 directions + 10 pings
    assert session_step_seconds(settings) == [24.5] * 6 + [10.0]
    assert remaining_seconds(settings, 0) == pytest.approx(157.0)
    assert remaining_seconds(settings, 1) == pytest.approx(157.0)
    assert remaining_seconds(settings, 2, elapsed_in_step=4.5) == pytest.approx(157.0 - 24.5 - 4.5)
    # An overrunning step never eats into later steps' time; past the end nothing is left.
    assert remaining_seconds(settings, 7, elapsed_in_step=60.0) == 0.0
    assert remaining_seconds(settings, 6, elapsed_in_step=60.0) == pytest.approx(10.0)
    assert remaining_seconds(settings, 8) == 0.0
    assert format_duration(157.0) == "2 min 37 s" and format_duration(40.2) == "40 s"


def test_position_names_load_label_and_survive_geometry_save(tmp_path: Path) -> None:
    path = tmp_path / "positions.json"
    path.write_text(
        json.dumps(
            {
                "positions": {
                    "P1": {"distance_m": 5.2, "direction": "S", "name": "hallway shelf"},
                    "P10": {"distance_m": 3.3, "direction": "W"},
                }
            }
        ),
        encoding="utf-8",
    )
    names = position_names(load_floorplan_layout(path))
    assert names == {"P1": "P1 (hallway shelf)"}
    assert label_positions("P1 beats P10; P1.", names) == "P1 (hallway shelf) beats P10; P1 (hallway shelf)."

    geom = save_position_geometry("P1", 6.0, "SE", 1, path=path)
    assert geom.name == "hallway shelf"
    assert position_names(load_floorplan_layout(path)) == {"P1": "P1 (hallway shelf)"}


def _load_run_client():
    spec = importlib.util.spec_from_file_location("run_client", REPO_ROOT / "scripts" / "run_client.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_round_mode_skips_retries_and_quits() -> None:
    run_round = _load_run_client().run_round
    answers = iter(["", "s", "", "", "q"])  # P1 measure, P2 skip, P3 pre-check fails then retry ok, P4 quit
    prompts: list[str] = []
    attempts: list[str] = []

    def ask(prompt: str) -> str:
        prompts.append(prompt)
        return next(answers)

    def measure(pos: str) -> bool:
        attempts.append(pos)
        return not (pos == "P3" and attempts.count("P3") == 1)

    measured = run_round(["P1", "P2", "P3", "P4", "P5"], measure, ask=ask, names={"P2": "P2 (desk)"})
    assert measured == ["P1", "P3"]
    assert attempts == ["P1", "P3", "P3"]
    assert "Move the repeater to P2 (desk)" in prompts[1]
    assert prompts[3].startswith("Fix the problem above")


def test_round_mode_stops_on_end_of_input() -> None:
    def ask(_prompt: str) -> str:
        raise EOFError

    assert _load_run_client().run_round(["P1"], lambda pos: True, ask=ask) == []


def test_result_card_never_calls_an_undecided_leader_best() -> None:
    from dashboard.components import result_card_text
    from placement.model import PlacementModel, apply_model
    from placement.ranker import rank_from_raw_records
    from storage.csv_handler import RawMeasurementRecord

    def session(pos: str, exp: str, mbps: float, rtt: float) -> list[RawMeasurementRecord]:
        return [
            RawMeasurementRecord(pos, "upload", "success", 1, upload_throughput_mbps=mbps, experiment_id=exp),
            RawMeasurementRecord(pos, "download", "success", 1, download_throughput_mbps=120.0, experiment_id=exp),
            RawMeasurementRecord(pos, "ping", "success", 1, rtt_ms=rtt, packet_loss_pct=0.0, experiment_id=exp),
        ]

    records = session("P1", "a", 100.0, 5.0) + session("P2", "b", 98.0, 3.0)
    report = rank_from_raw_records(records, tie_threshold_pct=10.0)
    names = {"P1": "P1 (desk)"}

    # Without a model: plain ranking plus the training note.
    headline, _, guidance, _ = result_card_text(report, names, ["P1", "P2"])
    assert headline == "Top-ranked so far: P2" and "No trained model" in guidance

    apply_model(report, records, PlacementModel(0.1, 0, 0, 0.0, ""))
    headline, details, guidance, suggestion = result_card_text(report, names, ["P1", "P2"])
    assert headline.startswith("Not decided yet. Leading: P1 (desk)")
    assert guidance.startswith("Too close to call.") and suggestion in ("P1", "P2")
    assert "hotspot link (repeater → client)" in details

    # Untested candidates are measured first; a confident leader is only "best of the tested".
    headline, details, guidance, suggestion = result_card_text(report, names, ["P1", "P2", "P3"])
    assert suggestion == "P3" and "Measure P3 next (not tested yet)." in guidance
    assert "not yet: P3" in details


def test_set_raw_csv_path_relative_inside_project_absolute_outside(tmp_path):
    from utils.config import AppSettings

    settings = AppSettings(project_root=tmp_path / "proj")
    settings.set_raw_csv_path(tmp_path / "proj" / "data" / "raw" / "router2.csv")
    assert settings.paths.raw_data_dir == "data/raw"
    assert settings.paths.raw_csv_filename == "router2.csv"
    assert settings.raw_csv_path == tmp_path / "proj" / "data" / "raw" / "router2.csv"

    settings.set_raw_csv_path(tmp_path / "elsewhere" / "x.csv")
    assert settings.raw_csv_path == (tmp_path / "elsewhere" / "x.csv").resolve()
