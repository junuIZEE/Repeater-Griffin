"""Reusable Tkinter UI components for the Repeater Griffin dashboard."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk
from typing import Callable, Optional, Sequence

from hotspot.manager import HotspotStatus
from placement.model import DONE_MIN_P_BEST, next_step
from placement.ranker import PlacementReport
from utils.positions import COMPASS_OPTIONS, label_positions

HOTSPOT_LINK = "hotspot link (repeater → client)"


def _bind_dynamic_wrap(label: ttk.Label, parent: tk.Widget, padding: int = 24) -> None:
    """Keep a label's wraplength matched to its parent width on resize."""

    def _on_configure(event: tk.Event) -> None:  # type: ignore[type-arg]
        width = max(300, event.width - padding)
        label.configure(wraplength=width)

    parent.bind("<Configure>", _on_configure, add="+")


def create_scrolled_treeview(
    parent: tk.Widget,
    columns: Sequence[str],
    headings: dict[str, tuple[str, int, str]],
    height: int = 6,
) -> ttk.Treeview:
    """Create a ttk.Treeview wrapped in a frame with vertical and horizontal scrollbars."""
    wrapper = ttk.Frame(parent)
    wrapper.pack(fill="both", expand=True)

    tree = ttk.Treeview(wrapper, columns=columns, show="headings", height=height)
    y_scroll = ttk.Scrollbar(wrapper, orient="vertical", command=tree.yview)
    x_scroll = ttk.Scrollbar(wrapper, orient="horizontal", command=tree.xview)
    tree.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)

    for col_id in columns:
        label, width, anchor = headings[col_id]
        tree.heading(col_id, text=label)
        tree.column(col_id, width=width, minwidth=max(45, width // 2), anchor=anchor, stretch=True)

    tree.grid(row=0, column=0, sticky="nsew")
    y_scroll.grid(row=0, column=1, sticky="ns")
    x_scroll.grid(row=1, column=0, sticky="ew")
    wrapper.rowconfigure(0, weight=1)
    wrapper.columnconfigure(0, weight=1)
    return tree


class ConfigFrame(ttk.LabelFrame):
    """Configuration panel for iperf3 server, ping target, and test parameters."""

    def __init__(
        self,
        parent: tk.Widget,
        on_save: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(parent, text="Test Configuration", padding=8)
        self._on_save = on_save

        self.server_ip_var = tk.StringVar()
        self.port_var = tk.StringVar()
        self.duration_var = tk.StringVar()
        self.repetitions_var = tk.StringVar()
        self.ping_target_var = tk.StringVar()

        fields = [
            ("iperf3 Server IP:", self.server_ip_var, 15),
            ("Port:", self.port_var, 6),
            ("Duration (s):", self.duration_var, 5),
            ("Repetitions:", self.repetitions_var, 4),
            ("Ping Target IP:", self.ping_target_var, 15),
        ]

        for col_idx, (label_text, var, width) in enumerate(fields):
            base_col = col_idx * 2
            ttk.Label(self, text=label_text).grid(
                row=0, column=base_col, sticky="w", padx=(0, 4), pady=2
            )
            ttk.Entry(self, textvariable=var, width=width).grid(
                row=0, column=base_col + 1, sticky="w", padx=(0, 8), pady=2
            )

        save_col = len(fields) * 2
        self.columnconfigure(save_col, weight=1)
        ttk.Button(self, text="Save Config", command=self._handle_save).grid(
            row=0, column=save_col, sticky="e", padx=(4, 0), pady=2
        )

    def _handle_save(self) -> None:
        if self._on_save is not None:
            self._on_save()

    def set_values(
        self,
        server_ip: str,
        port: int,
        duration_sec: int,
        repetitions: int,
        ping_target: str,
    ) -> None:
        self.server_ip_var.set(server_ip)
        self.port_var.set(str(port))
        self.duration_var.set(str(duration_sec))
        self.repetitions_var.set(str(repetitions))
        self.ping_target_var.set(ping_target)


class HotspotStatusFrame(ttk.LabelFrame):
    """Panel showing Windows Mobile Hotspot state, adapter details, and controls."""

    def __init__(
        self,
        parent: tk.Widget,
        on_refresh: Optional[Callable[[], None]] = None,
        on_open_settings: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(parent, text="This PC's Mobile Hotspot (matters only on the repeater laptop)", padding=8)
        self._on_refresh = on_refresh
        self._on_open_settings = on_open_settings
        self._instructions = ""

        self.state_var = tk.StringVar(value="State: Checking...")
        self.detail_var = tk.StringVar(value="")

        self.state_label = ttk.Label(
            self,
            textvariable=self.state_var,
            font=("Segoe UI", 10, "bold"),
        )
        self.state_label.grid(row=0, column=0, sticky="w", padx=(0, 12))

        btn_frame = ttk.Frame(self)
        btn_frame.grid(row=0, column=1, sticky="e")
        ttk.Button(btn_frame, text="Refresh Status", command=self._handle_refresh).pack(
            side="left", padx=3
        )
        ttk.Button(
            btn_frame, text="Open Hotspot Settings", command=self._handle_open_settings
        ).pack(side="left", padx=3)
        ttk.Button(
            btn_frame, text="Setup Instructions", command=self._show_instructions
        ).pack(side="left", padx=3)

        detail_label = ttk.Label(self, textvariable=self.detail_var, wraplength=780)
        detail_label.grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))
        _bind_dynamic_wrap(detail_label, self)
        self.columnconfigure(0, weight=1)

    def _handle_refresh(self) -> None:
        if self._on_refresh is not None:
            self._on_refresh()

    def _handle_open_settings(self) -> None:
        if self._on_open_settings is not None:
            self._on_open_settings()

    def _show_instructions(self) -> None:
        messagebox.showinfo(
            "Windows Mobile Hotspot Instructions",
            self._instructions
            or "Open Windows Settings > Network & internet > Mobile hotspot and turn it On.",
        )

    def update_status(self, status: HotspotStatus) -> None:
        self._instructions = status.instructions
        if status.state != "enabled":
            # This app normally runs on the client, which never hosts the hotspot: not an error.
            self.state_var.set(
                "This PC is not hosting a hotspot (normal on the client laptop)."
                if status.state in ("disabled", "unsupported_os")
                else f"This PC's hotspot state: {status.state.replace('_', ' ')}."
            )
            self.detail_var.set(f"Detail: {status.summary}")
            return
        self.state_var.set("This PC is hosting the Mobile Hotspot.")

        adapter_text = ""
        if status.hotspot_adapter is not None:
            ips = ", ".join(status.hotspot_adapter.ipv4_addresses) or "no IPv4"
            adapter_text = (
                f" | Hotspot Adapter: {status.hotspot_adapter.name} "
                f"({status.hotspot_adapter.status}, {ips})"
            )
        self.detail_var.set(f"{status.summary}{adapter_text}")


class MeasurementControlFrame(ttk.LabelFrame):
    """Step-by-step flow: check the connection, pick a position, measure (progress, ETA, cancel)."""

    def __init__(
        self,
        parent: tk.Widget,
        positions: Sequence[str],
        on_check: Optional[Callable[[], None]] = None,
        on_start: Optional[Callable[[], None]] = None,
        on_cancel: Optional[Callable[[], None]] = None,
        on_mark_disconnected: Optional[Callable[[], None]] = None,
        on_position_selected: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__(parent, text="Measure a position", padding=8)
        self._on_position_selected = on_position_selected

        self.position_var = tk.StringVar(value=positions[0] if positions else "P1")
        self.distance_var = tk.StringVar(value="2.0")
        self.direction_var = tk.StringVar(value="N")
        self.walls_var = tk.StringVar(value="0")
        self.progress_var = tk.DoubleVar(value=0.0)
        self.status_var = tk.StringVar(value="Idle — ready to measure.")
        self.check_var = tk.StringVar(value="Not checked yet. Start Measurement also checks first.")
        self.suggestion_var = tk.StringVar(value="")
        bold = ("Segoe UI", 10, "bold")

        # Step 1: connection pre-check
        row1 = ttk.Frame(self)
        row1.pack(fill="x")
        ttk.Label(row1, text="1. Check connection", font=bold, width=22).pack(side="left")
        self.check_btn = ttk.Button(row1, text="Check Connection", command=lambda: _call(on_check))
        self.check_btn.pack(side="left", padx=(0, 8))
        check_lbl = ttk.Label(row1, textvariable=self.check_var, wraplength=600)
        check_lbl.pack(side="left", fill="x", expand=True)

        # Step 2: position
        row2 = ttk.Frame(self)
        row2.pack(fill="x", pady=(6, 0))
        ttk.Label(row2, text="2. Place repeater at", font=bold, width=22).pack(side="left")
        self.position_combo = ttk.Combobox(
            row2, textvariable=self.position_var, values=list(positions), width=6
        )
        self.position_combo.pack(side="left", padx=(0, 8))
        self.position_combo.bind("<<ComboboxSelected>>", self._handle_pos_change)
        ttk.Label(row2, text="Dist (m):").pack(side="left", padx=(0, 3))
        self.distance_entry = ttk.Entry(row2, textvariable=self.distance_var, width=6)
        self.distance_entry.pack(side="left", padx=(0, 8))
        ttk.Label(row2, text="Dir:").pack(side="left", padx=(0, 3))
        self.direction_combo = ttk.Combobox(
            row2, textvariable=self.direction_var, values=list(COMPASS_OPTIONS), width=4, state="readonly"
        )
        self.direction_combo.pack(side="left", padx=(0, 8))
        ttk.Label(row2, text="Walls:").pack(side="left", padx=(0, 3))
        self.walls_entry = ttk.Entry(row2, textvariable=self.walls_var, width=4)
        self.walls_entry.pack(side="left", padx=(0, 10))
        ttk.Label(row2, textvariable=self.suggestion_var, foreground="#1a5fb4").pack(side="left")

        # Step 3: measure
        row3 = ttk.Frame(self)
        row3.pack(fill="x", pady=(6, 0))
        ttk.Label(row3, text="3. Measure", font=bold, width=22).pack(side="left")
        self.start_btn = ttk.Button(row3, text="Start Measurement", command=lambda: _call(on_start))
        self.start_btn.pack(side="left", padx=(0, 3))
        self.cancel_btn = ttk.Button(row3, text="Cancel", command=lambda: _call(on_cancel), state="disabled")
        self.cancel_btn.pack(side="left", padx=3)
        self.disconnected_btn = ttk.Button(
            row3, text="Mark Unavailable / Disconnected", command=lambda: _call(on_mark_disconnected)
        )
        self.disconnected_btn.pack(side="left", padx=3)

        self.progress_bar = ttk.Progressbar(
            self, variable=self.progress_var, maximum=100.0, mode="determinate"
        )
        self.progress_bar.pack(fill="x", pady=(8, 2))
        ttk.Label(self, textvariable=self.status_var).pack(anchor="w")

    def _handle_pos_change(self, _event: tk.Event) -> None:  # type: ignore[type-arg]
        if self._on_position_selected is not None:
            self._on_position_selected(self.position_var.get().strip())

    def set_geometry_fields(self, distance_m: float, direction: str, walls: int) -> None:
        self.distance_var.set(f"{distance_m:.1f}")
        self.direction_var.set(direction)
        self.walls_var.set(str(walls))

    def set_running(self, running: bool) -> None:
        state = "disabled" if running else "normal"
        for widget in (self.check_btn, self.start_btn, self.disconnected_btn, self.position_combo):
            widget.config(state=state)
        self.cancel_btn.config(state="normal" if running else "disabled")

    def update_progress(self, step: int, total: int, message: str) -> None:
        pct = (step / total) * 100.0 if total > 0 else 0.0
        self.progress_var.set(min(100.0, max(0.0, pct)))
        self.status_var.set(message)


def _call(callback: Optional[Callable[[], None]]) -> None:
    if callback is not None:
        callback()


class LatestResultsFrame(ttk.LabelFrame):
    """Displays latest throughput runs, median RTT, and packet loss."""

    def __init__(self, parent: tk.Widget) -> None:
        super().__init__(parent, text="Latest Position Measurement Results", padding=8)
        self.summary_var = tk.StringVar(
            value="No active trial measured yet. Select a position and click Start Measurement."
        )
        summary_lbl = ttk.Label(self, textvariable=self.summary_var, wraplength=780)
        summary_lbl.pack(anchor="w", pady=(0, 4))
        _bind_dynamic_wrap(summary_lbl, self)

        columns = (
            "repetition",
            "direction",
            "throughput_mbps",
            "rtt_ms",
            "packet_loss_pct",
            "status",
        )
        headings = {
            "repetition": ("Rep", 55, "center"),
            "direction": ("Test Type", 100, "center"),
            "throughput_mbps": ("Throughput (Mbps)", 135, "center"),
            "rtt_ms": ("Median RTT (ms)", 125, "center"),
            "packet_loss_pct": ("Packet Loss (%)", 115, "center"),
            "status": ("Status", 160, "center"),
        }
        self.tree = create_scrolled_treeview(self, columns, headings, height=6)

    def clear_rows(self) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)

    def reset(self) -> None:
        self.clear_rows()
        self.summary_var.set(
            "No active trial measured yet. Select a position and click Start Measurement."
        )

    def add_row(
        self,
        repetition: int,
        direction: str,
        throughput_mbps: Optional[float],
        rtt_ms: Optional[float],
        packet_loss_pct: Optional[float],
        status: str,
    ) -> None:
        self.tree.insert(
            "",
            "end",
            values=(
                repetition,
                direction,
                f"{throughput_mbps:.2f}" if throughput_mbps is not None else "-",
                f"{rtt_ms:.2f}" if rtt_ms is not None else "-",
                f"{packet_loss_pct:.2f}" if packet_loss_pct is not None else "-",
                status,
            ),
        )


def result_card_text(
    report: Optional[PlacementReport],
    names: dict[str, str],
    candidates: Sequence[str],
) -> tuple[str, str, str, Optional[str]]:
    """(headline, details, guidance, position to measure next) for the result card.

    Never calls the leader "the best" unless the model is confident; untested candidates come first.
    """
    label = lambda pid: names.get(pid, pid)  # noqa: E731
    tested = set(report.tested_positions) if report is not None else set()
    untested = [pid for pid in candidates if pid not in tested]
    coverage = f"Tested {len(candidates) - len(untested)} of {len(candidates)} candidate positions" + (
        f"; not yet: {', '.join(label(p) for p in untested)}." if untested else "."
    )
    if untested:
        suggestion: Optional[str] = untested[0]
        guidance = f"Measure {label(untested[0])} next (not tested yet)."
    else:
        suggestion, guidance = None, ""

    best = report.best_position if report is not None else None
    if best is None:
        return (
            "No result yet",
            f"Measure positions to see which one gives the fastest {HOTSPOT_LINK}. {coverage}",
            guidance or "Check the connection, then measure a position.",
            suggestion,
        )
    if best.p_best is None:  # no usable trained model
        return (
            f"Top-ranked so far: {label(best.candidate_position)}",
            f"Bottleneck {best.score_mbps:.0f} Mbps on the {HOTSPOT_LINK}. {coverage}",
            "No trained model; run training to add P(best) and ranges."
            + (f" {guidance}" if guidance else ""),
            suggestion,
        )

    leader = max((ev for ev in report.ranked_positions if ev.p_best is not None), key=lambda ev: ev.p_best)
    if leader.p_best < DONE_MIN_P_BEST:
        headline = f"Not decided yet. Leading: {label(leader.candidate_position)}"
    elif untested:
        headline = f"Best of the tested positions: {label(leader.candidate_position)}"
    else:
        headline = f"Place the repeater at {label(leader.candidate_position)}"
    details = (
        f"P(best) {leader.p_best:.0%} · next session expected "
        f"{leader.predicted_low_mbps:.0f}–{leader.predicted_high_mbps:.0f} Mbps (80% range) "
        f"on the {HOTSPOT_LINK} · {leader.session_count} session(s). {coverage}"
    )
    if not untested:
        suggestion, model_guidance = next_step(report)
        guidance = label_positions(model_guidance, names)
    if "Too close to call" in report.recommendation_text:
        guidance = f"Too close to call. {guidance}"
    return headline, details, guidance, suggestion


class ResultCardFrame(ttk.LabelFrame):
    """The answer first: recommended position, its P(best), expected range and what to do next."""

    def __init__(self, parent: tk.Widget) -> None:
        super().__init__(parent, text="Result", padding=10)
        self.headline_var = tk.StringVar(value="No result yet")
        self.details_var = tk.StringVar(value="")
        self.guidance_var = tk.StringVar(value="")
        self.full_text_var = tk.StringVar(value="")

        ttk.Label(self, textvariable=self.headline_var, font=("Segoe UI", 15, "bold")).pack(anchor="w")
        labels = []
        for var, font, color in (
            (self.details_var, ("Segoe UI", 10), ""),
            (self.guidance_var, ("Segoe UI", 11, "bold"), "#1a5fb4"),
            (self.full_text_var, ("Segoe UI", 8), "#555555"),
        ):
            lbl = ttk.Label(self, textvariable=var, font=font, foreground=color, wraplength=780)
            lbl.pack(anchor="w", pady=(4, 0))
            _bind_dynamic_wrap(lbl, self)
            labels.append(lbl)
        self._guidance_label = labels[1]

    def update_card(
        self, headline: str, details: str, guidance: str, full_text: str = ""
    ) -> None:
        self.headline_var.set(headline)
        self.details_var.set(details)
        self.guidance_var.set(guidance)
        self._guidance_label.configure(foreground="#c01c28" if "Too close to call" in guidance else "#1a5fb4")
        self.full_text_var.set(full_text)


class RankingTableFrame(ttk.LabelFrame):
    """Placement ranking table with the model's P(best) and 80% range per position."""

    def __init__(self, parent: tk.Widget) -> None:
        super().__init__(parent, text=f"Placement Ranking (Mbps on the {HOTSPOT_LINK})", padding=8)

        columns = (
            "rank",
            "position",
            "sessions",
            "median_up",
            "median_down",
            "score",
            "p_best",
            "range",
            "median_rtt",
            "notes",
        )
        headings = {
            "rank": ("Rank", 50, "center"),
            "position": ("Position", 160, "w"),
            "sessions": ("Sessions", 80, "center"),
            "median_up": ("Med Up", 80, "center"),
            "median_down": ("Med Down", 100, "center"),
            "score": ("Bottleneck", 105, "center"),
            "p_best": ("P(best)", 75, "center"),
            "range": ("80% range", 105, "center"),
            "median_rtt": ("RTT (ms)", 80, "center"),
            "notes": ("Notes", 300, "w"),
        }
        self.tree = create_scrolled_treeview(self, columns, headings, height=10)

    def clear(self) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)

    def update_report(self, report: PlacementReport, names: Optional[dict[str, str]] = None) -> None:
        self.clear()
        names = names or {}
        for ev in report.ranked_positions:
            has_range = ev.predicted_low_mbps is not None and ev.predicted_high_mbps is not None
            self.tree.insert(
                "",
                "end",
                values=(
                    f"#{ev.rank}" if ev.rank is not None else "-",
                    names.get(ev.candidate_position, ev.candidate_position),
                    str(ev.session_count) if ev.session_count else "-",
                    f"{ev.median_upload_mbps:.1f}" if ev.median_upload_mbps is not None else "-",
                    f"{ev.median_download_mbps:.1f}" if ev.median_download_mbps is not None else "-",
                    f"{ev.score_mbps:.1f}" if ev.score_mbps is not None else "-",
                    f"{ev.p_best:.0%}" if ev.p_best is not None else "-",
                    f"{ev.predicted_low_mbps:.0f}–{ev.predicted_high_mbps:.0f}" if has_range else "-",
                    f"{ev.median_rtt_ms:.2f}" if ev.median_rtt_ms is not None else "-",
                    ev.notes if ev.is_available else f"Unavailable. {ev.notes}",
                ),
            )


class LogPanel(ttk.LabelFrame):
    """Scrollable status/event log panel."""

    def __init__(self, parent: tk.Widget) -> None:
        super().__init__(parent, text="Activity Log", padding=6)
        self.text = scrolledtext.ScrolledText(self, height=12, state="disabled", wrap="word")
        self.text.pack(fill="both", expand=True)

    def append_line(self, message: str) -> None:
        self.text.config(state="normal")
        self.text.insert("end", f"{message}\n")
        self.text.see("end")
        self.text.config(state="disabled")
