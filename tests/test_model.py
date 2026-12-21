"""Unit tests for the trained placement model (synthetic data only)."""

from __future__ import annotations

import json
import math
from dataclasses import asdict
from pathlib import Path

import pytest

from placement.model import PlacementModel, apply_model, load_model, next_step, save_model, train_model
from placement.ranker import rank_from_raw_records
from storage.csv_handler import RawMeasurementRecord


def _session(pos: str, exp: str, up: float, down: float, rtt: float = 4.0) -> list[RawMeasurementRecord]:
    return [
        RawMeasurementRecord(pos, "upload", "success", 1, upload_throughput_mbps=up, experiment_id=exp),
        RawMeasurementRecord(pos, "download", "success", 1, download_throughput_mbps=down, experiment_id=exp),
        RawMeasurementRecord(pos, "ping", "success", 1, rtt_ms=rtt, packet_loss_pct=0.0, experiment_id=exp),
    ]


def test_train_learns_session_noise_and_roundtrips(tmp_path: Path) -> None:
    # 5 positions x 3 sessions = 10 repeat sessions. Upload is the bottleneck and its
    # ln deviations per position are -0.2, 0, +0.2, so sigma = sqrt(5 * 0.08 / 10) = 0.2.
    records = []
    for pos, level in (("P1", 100.0), ("P2", 50.0), ("P3", 80.0), ("P4", 30.0), ("P5", 150.0)):
        for i, dev in enumerate((-0.2, 0.0, 0.2)):
            records += _session(pos, f"{pos}_{i}", level * math.exp(dev), 1000.0)
    # A failed session (no successful runs) must not count as a training session.
    records.append(RawMeasurementRecord("P1", "upload", "connection_failed", 1, experiment_id="P1_x"))

    model = train_model(records)
    assert model.session_sigma_log == pytest.approx(0.2, abs=1e-4)
    assert model.training_sessions == 15
    assert model.training_positions == 5

    path = save_model(model, tmp_path / "model.json")
    assert load_model(path) == model
    assert load_model(tmp_path / "missing.json") is None

    # A broken model file is ignored instead of crashing the caller (the dashboard opens without it).
    bad = tmp_path / "bad.json"
    for text in ("{not json", "[]", json.dumps({**asdict(model), "session_sigma_log": "abc"})):
        bad.write_text(text, encoding="utf-8")
        assert load_model(bad) is None


def test_train_refuses_too_few_repeat_sessions() -> None:
    # Three sessions at one position (2 repeat sessions) give a sigma too noisy to trust.
    records = [r for i, v in enumerate((90.0, 100.0, 110.0)) for r in _session("P1", f"s{i}", v, 500.0)]
    with pytest.raises(ValueError, match="at least 10 repeat sessions"):
        train_model(records)


def test_apply_model_clear_winner_vs_close_call() -> None:
    model = PlacementModel(
        session_sigma_log=0.1,
        training_sessions=0,
        training_positions=0,
        interval_coverage_pct=0.0,
        trained_at="",
    )

    # Clear winner measured over several sessions: P(best) ~ 1 and no contenders.
    clear = []
    for i in range(4):
        clear += _session("P1", f"a{i}", 200.0, 220.0) + _session("P2", f"b{i}", 100.0, 120.0)
    report = rank_from_raw_records(clear)
    apply_model(report, clear, model)
    best = report.best_position
    assert best is not None and best.candidate_position == "P1"
    assert best.p_best == pytest.approx(1.0, abs=0.01)
    assert best.session_count == 4
    # 80% new-session range: 200 * exp(+-1.2816 * 0.1 * sqrt(1 + 1/4)).
    assert best.predicted_low_mbps == pytest.approx(173.302, rel=1e-4)
    assert best.predicted_high_mbps == pytest.approx(230.811, rel=1e-4)
    assert "Too close to call" not in report.recommendation_text

    # One session each, 2% apart: the ranker's RTT tie-break puts P2 first although the
    # model slightly favours P1. The sentence must not call P2 "the best placement".
    close = _session("P1", "c", 100.0, 120.0, rtt=5.0) + _session("P2", "d", 98.0, 120.0, rtt=3.0)
    report = rank_from_raw_records(close, tie_threshold_pct=10.0)
    apply_model(report, close, model)
    p_best = {ev.candidate_position: ev.p_best for ev in report.ranked_positions}
    assert report.best_position is not None and report.best_position.candidate_position == "P2"
    assert sum(p_best.values()) == pytest.approx(1.0)
    assert 0.3 < p_best["P2"] < p_best["P1"] < 0.7
    assert "P2 has a" in report.recommendation_text
    assert "is the best placement" not in report.recommendation_text
    assert "Too close to call against P1" in report.recommendation_text


def test_next_step_guidance_done_vs_measure_least_measured_contender() -> None:
    model = PlacementModel(0.1, 0, 0, 0.0, "")

    clear = []
    for i in range(4):
        clear += _session("P1", f"a{i}", 200.0, 220.0) + _session("P2", f"b{i}", 100.0, 120.0)
    report = rank_from_raw_records(clear)
    apply_model(report, clear, model)
    assert next_step(report) == (None, "Done: place the repeater at P1.")
    assert report.recommendation_text.endswith("Done: place the repeater at P1.")

    # P1 and P2 are close; P2 has fewer sessions, P3 is far behind and not a contender.
    close = (
        _session("P1", "c0", 100.0, 120.0)
        + _session("P1", "c1", 104.0, 120.0)
        + _session("P1", "c2", 102.0, 120.0)
        + _session("P2", "d0", 101.0, 120.0)
        + _session("P3", "e0", 20.0, 30.0)
    )
    report = rank_from_raw_records(close)
    apply_model(report, close, model)
    assert next_step(report) == ("P2", "Measure P2 next.")
    assert "Measure P2 next." in report.recommendation_text
    assert "Done:" not in report.recommendation_text
