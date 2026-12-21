"""Placement model trained on raw measurements.

Learns how much a position's bottleneck throughput varies from one measurement
session to the next, then predicts for every tested position the probability
that it is truly the best placement and the throughput range a new session
there should deliver.
"""

from __future__ import annotations

import json
import math
import random
import statistics
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Sequence

from placement.ranker import PlacementReport, PositionEvaluation
from storage.csv_handler import RawMeasurementRecord
from utils.logger import get_logger

logger = get_logger(__name__)

Z_80 = 1.2815515655446004  # standard-normal quantile for a two-sided 80% range
CONTENDER_MIN_P_BEST = 0.05
DONE_MIN_P_BEST = 0.95  # leader's P(best) at which more sessions are no longer worth it
MONTE_CARLO_DRAWS = 4000
# Sessions beyond the first at each position. With fewer, sigma is too noisy to trust:
# 3 sessions of the sample's P1 gave 0.135 instead of 0.246, inflating P(best) from 85% to 99%.
MIN_REPEAT_SESSIONS = 10


@dataclass
class PlacementModel:
    """Parameters learned from repeated measurement sessions."""

    session_sigma_log: float  # SD of ln(session bottleneck Mbps) around its position's level
    training_sessions: int
    training_positions: int
    interval_coverage_pct: float  # leave-one-session-out hit rate of the 80% range
    trained_at: str


def _sessions_by_position(
    records: Sequence[RawMeasurementRecord],
) -> dict[str, dict[str, tuple[list[float], list[float]]]]:
    """Successful upload/download runs per position, split by session (experiment_id)."""
    sessions: dict[str, dict[str, tuple[list[float], list[float]]]] = defaultdict(
        lambda: defaultdict(lambda: ([], []))
    )
    for rec in records:
        pos = (rec.candidate_position or "").strip()
        if not pos:
            continue
        direction = (rec.test_direction or "").strip().lower()
        ups, downs = sessions[pos][rec.experiment_id]
        if direction in ("upload", "combined", "both") and (rec.upload_throughput_mbps or 0) > 0:
            ups.append(rec.upload_throughput_mbps)
        if direction in ("download", "combined", "both") and (rec.download_throughput_mbps or 0) > 0:
            downs.append(rec.download_throughput_mbps)
    return sessions


def train_model(records: Sequence[RawMeasurementRecord]) -> PlacementModel:
    """Fit the session noise of ln(min(median upload, median download)) per session."""
    logs = [
        [
            math.log(min(statistics.median(ups), statistics.median(downs)))
            for ups, downs in by_session.values()
            if ups and downs
        ]
        for by_session in _sessions_by_position(records).values()
    ]
    repeated = [ys for ys in logs if len(ys) >= 2]
    dof = sum(len(ys) - 1 for ys in repeated)
    if dof < MIN_REPEAT_SESSIONS:
        raise ValueError(
            f"Training needs at least {MIN_REPEAT_SESSIONS} repeat sessions (sessions beyond the "
            f"first at each position, e.g. two full rounds of 10 positions); found {dof}."
        )
    sigma = math.sqrt(sum((y - statistics.fmean(ys)) ** 2 for ys in repeated for y in ys) / dof)

    # Self-check: does the 80% range around the other sessions catch ~80% of each held-out one?
    hits = total = 0
    for ys in repeated:
        for i, y in enumerate(ys):
            rest = ys[:i] + ys[i + 1 :]
            hits += abs(y - statistics.fmean(rest)) <= Z_80 * sigma * math.sqrt(1 + 1 / len(rest))
            total += 1

    return PlacementModel(
        session_sigma_log=round(sigma, 4),
        training_sessions=total,
        training_positions=len(repeated),
        interval_coverage_pct=round(100.0 * hits / total, 1),
        trained_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )


def save_model(model: PlacementModel, path: Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(asdict(model), indent=2) + "\n", encoding="utf-8")
    return target


def load_model(path: Path) -> Optional[PlacementModel]:
    """Return the saved model, or None if none is trained yet or the file is unusable."""
    target = Path(path)
    if not target.exists():
        return None
    try:
        model = PlacementModel(**json.loads(target.read_text(encoding="utf-8")))
        model.session_sigma_log = float(model.session_sigma_log)
        if not (math.isfinite(model.session_sigma_log) and model.session_sigma_log > 0):
            raise ValueError("session_sigma_log must be a positive number")
    except (OSError, ValueError, TypeError) as exc:
        # The model is optional: a broken file must not stop the dashboard from opening.
        logger.warning("Ignoring unusable placement model %s: %s", target, exc)
        return None
    return model


def apply_model(
    report: PlacementReport,
    records: Sequence[RawMeasurementRecord],
    model: PlacementModel,
) -> None:
    """Add P(best) and an 80% new-session range to each ranked position and the recommendation."""
    available = [ev for ev in report.ranked_positions if ev.is_available and ev.score_mbps]
    best = report.best_position
    if not available or best is None:
        return

    sessions = _sessions_by_position(records)
    for ev in available:
        ev.session_count = max(
            1, sum(1 for ups, downs in sessions[ev.candidate_position].values() if ups or downs)
        )
        half_width = Z_80 * model.session_sigma_log * math.sqrt(1 + 1 / ev.session_count)
        ev.predicted_low_mbps = round(ev.score_mbps * math.exp(-half_width), 3)
        ev.predicted_high_mbps = round(ev.score_mbps * math.exp(half_width), 3)

    # Sessions, not runs, are the independent samples: runs inside one session share its conditions.
    rng = random.Random(0)
    wins = dict.fromkeys((ev.candidate_position for ev in available), 0)
    for _ in range(MONTE_CARLO_DRAWS):
        winner = max(
            available,
            key=lambda ev: math.log(ev.score_mbps)
            + rng.gauss(0.0, model.session_sigma_log / math.sqrt(ev.session_count)),
        )
        wins[winner.candidate_position] += 1
    for ev in available:
        ev.p_best = wins[ev.candidate_position] / MONTE_CARLO_DRAWS

    text = (
        f"Model prediction: {best.candidate_position} has a {best.p_best:.0%} chance of being "
        f"the best placement; a new session there should deliver "
        f"{best.predicted_low_mbps:.0f}-{best.predicted_high_mbps:.0f} Mbps bottleneck throughput "
        f"(80% range, from {best.session_count} measured session(s))."
    )
    contenders = [ev for ev in available if ev is not best and ev.p_best >= CONTENDER_MIN_P_BEST]
    if contenders:
        peers = ", ".join(f"{ev.candidate_position} ({ev.p_best:.0%})" for ev in contenders)
        text += f" Too close to call against {peers}: measure these positions again to separate them."
    report.recommendation_text = f"{report.recommendation_text} {text} {next_step(report)[1]}"


def next_step(report: PlacementReport) -> tuple[Optional[str], str]:
    """(position to measure next or None when decided, guidance sentence). Needs apply_model first."""
    scored: list[PositionEvaluation] = sorted(
        (ev for ev in report.ranked_positions if ev.p_best is not None),
        key=lambda ev: ev.p_best,
        reverse=True,
    )
    if not scored:
        return None, ""
    leader = scored[0]
    if leader.p_best >= DONE_MIN_P_BEST:
        return None, f"Done: place the repeater at {leader.candidate_position}."
    contenders = [ev for ev in scored if ev.p_best >= CONTENDER_MIN_P_BEST]
    if len(contenders) < 2:  # leader below 95% but the rest is spread thin: separate it from the runner-up
        contenders = scored[:2]
    # Another session of the least-measured contender shrinks the uncertainty the most.
    pick = min(contenders, key=lambda ev: ev.session_count)
    return pick.candidate_position, f"Measure {pick.candidate_position} next."
