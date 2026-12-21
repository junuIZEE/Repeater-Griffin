"""Quick connection pre-check run before a measurement session (writes nothing to the CSV)."""

from __future__ import annotations

import time
from typing import Optional

from measurement.latency import LatencyResult, measure_latency
from measurement.throughput import ThroughputResult, measure_throughput
from utils.config import AppSettings

PROBE_SECONDS = 2
PING_COUNT = 2
SETTLE_SECONDS = 1.5  # same pause the runner leaves between iperf3 runs, so the server frees its socket


def precheck_message(
    probe: ThroughputResult,
    ping: LatencyResult,
    server_ip: str,
    port: int,
) -> Optional[str]:
    """None when the iperf3 probe worked, else one plain sentence saying what to do."""
    if probe.status == "success":
        return None
    if probe.status == "missing_executable":
        return (
            "iperf3 is not installed on this laptop. Install it (winget install iperf3) "
            "or set iperf3.executable_path in config/settings.json."
        )
    ping_ok = ping.status in ("success", "partial_loss")
    if not ping_ok:
        return (
            f"Cannot reach {ping.target}. Connect this laptop to the repeater laptop's Mobile Hotspot "
            "Wi-Fi and check the server IP in the settings."
        )
    if "busy" in (probe.error_message or "").lower():
        return f"The iperf3 server at {server_ip}:{port} is busy with another test. Wait a minute and retry."
    if probe.status in ("connection_failed", "timeout"):
        return (
            f"No iperf3 server at {server_ip}:{port}. Start it on the repeater laptop (start_server.bat) "
            "and allow iperf3 through its Windows Firewall."
        )
    return f"The iperf3 test to {server_ip}:{port} failed: {probe.error_message or probe.status}."


def run_precheck(settings: AppSettings) -> Optional[str]:
    """Ping plus a ~2 s iperf3 probe against the configured server; see precheck_message."""
    ip, port = settings.iperf3.server_ip, settings.iperf3.port
    probe = measure_throughput(
        server_ip=ip,
        port=port,
        duration_sec=PROBE_SECONDS,
        direction="upload",
        executable_path=settings.iperf3.executable_path,
        timeout_buffer_sec=5,
    )
    if probe.status == "success":
        time.sleep(SETTLE_SECONDS)
        return None
    ping = measure_latency(
        target=ip,
        packet_count=PING_COUNT,
        timeout_ms=1000,
    )
    return precheck_message(probe, ping, ip, port)
