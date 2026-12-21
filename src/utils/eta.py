"""Time estimates for one measurement session (mirrors the step order in measurement/runner.py)."""

from __future__ import annotations

from utils.config import AppSettings

# shortcut: fixed per-run overhead (1.5 s runner cooldown + ~1 s iperf3 connect); time real runs if ETAs drift.
RUN_OVERHEAD_SEC = 2.5
PING_INTERVAL_SEC = 1.0


def session_step_seconds(settings: AppSettings) -> list[float]:
    """Expected seconds per progress step: each upload run, each download run, then the ping."""
    reps = max(1, int(settings.iperf3.repetitions))
    run = settings.iperf3.duration_sec + max(0, settings.iperf3.omit_sec) + RUN_OVERHEAD_SEC
    return [float(run)] * (2 * reps) + [settings.ping.packet_count * PING_INTERVAL_SEC]


def remaining_seconds(settings: AppSettings, step: int, elapsed_in_step: float = 0.0) -> float:
    """Seconds left when progress step `step` (1-based, as the runner reports it) has run for elapsed_in_step."""
    steps = session_step_seconds(settings)
    if step < 1:
        return sum(steps)
    if step > len(steps):
        return 0.0
    # A slow step never eats into the time budgeted for the steps after it.
    return max(0.0, steps[step - 1] - elapsed_in_step) + sum(steps[step:])


def format_duration(seconds: float) -> str:
    """'2 min 05 s' or '40 s'."""
    total = int(round(seconds))
    minutes, secs = divmod(total, 60)
    return f"{minutes} min {secs:02d} s" if minutes else f"{secs} s"
