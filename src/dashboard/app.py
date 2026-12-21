"""Main Tkinter desktop dashboard for Repeater Griffin."""

from __future__ import annotations

import queue
import shutil
import threading
import time
import tkinter as tk
from datetime import datetime, timezone
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Optional

from dashboard.charts import (
    MATPLOTLIB_AVAILABLE,
    build_ranking_figure,
    build_router_map_figure,
    build_rtt_figure,
    build_throughput_figure,
    save_all_charts,
)
from dashboard.components import (
    ConfigFrame,
    HotspotStatusFrame,
    LatestResultsFrame,
    LogPanel,
    MeasurementControlFrame,
    RankingTableFrame,
    ResultCardFrame,
    result_card_text,
)
from hotspot.manager import HotspotManager
from measurement.precheck import run_precheck
from measurement.runner import PositionExperimentResult, run_position_experiment
from placement.model import apply_model, load_model
from placement.ranker import PlacementReport, rank_from_raw_records
from storage.csv_handler import (
    RAW_CSV_COLUMNS,
    RawMeasurementRecord,
    append_processed_summary,
    append_raw_measurement,
    load_raw_measurements,
)
from utils.config import AppSettings, load_settings, save_settings
from utils.eta import format_duration, remaining_seconds
from utils.logger import get_logger
from utils.positions import (
    label_positions,
    load_floorplan_layout,
    position_names,
    save_position_geometry,
)

if MATPLOTLIB_AVAILABLE:
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
else:  # pragma: no cover
    FigureCanvasTkAgg = None  # type: ignore[misc,assignment]

logger = get_logger(__name__)


class RepeaterGriffinApp:
    """Tkinter GUI application coordinating hotspot checks, measurements, and ranking."""

    def __init__(
        self,
        root: tk.Tk,
        settings: Optional[AppSettings] = None,
        config_path: Optional[Path] = None,
    ) -> None:
        self.root = root
        self.config_path = config_path
        self.settings = settings or load_settings(config_path)
        self.settings.ensure_directories()

        self.hotspot_manager = HotspotManager()
        self._event_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._cancel_event = threading.Event()
        self._worker_thread: Optional[threading.Thread] = None
        self._latest_report: Optional[PlacementReport] = None
        self._chart_canvases: dict[str, Any] = {}
        self._names: dict[str, str] = {}
        self._running = False  # UI state; the worker thread may outlive its last event briefly
        self._measuring = False
        self._step = 0
        self._step_since = 0.0
        self._step_message = ""

        self.root.title("Repeater Griffin")
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        win_w = min(1140, max(860, screen_w - 80))
        win_h = min(820, max(620, screen_h - 90))
        self.root.geometry(f"{win_w}x{win_h}")
        self.root.minsize(780, 540)

        self._build_layout()
        self._populate_config_inputs()
        self.control_frame.status_var.set(
            f"Idle — one session takes about {format_duration(remaining_seconds(self.settings, 0))}."
        )
        self._sync_position_geometry(self.control_frame.position_var.get().strip())
        self.refresh_hotspot_status()
        self.reload_csv_and_rank(save_charts=False)
        self._poll_events()

    def _build_layout(self) -> None:
        outer = ttk.Frame(self.root)
        outer.pack(fill="both", expand=True)

        self._main_canvas = tk.Canvas(outer, highlightthickness=0)
        main_vscroll = ttk.Scrollbar(outer, orient="vertical", command=self._main_canvas.yview)
        self._main_canvas.configure(yscrollcommand=main_vscroll.set)

        main_vscroll.pack(side="right", fill="y")
        self._main_canvas.pack(side="left", fill="both", expand=True)

        container = ttk.Frame(self._main_canvas, padding=10)
        self._canvas_window = self._main_canvas.create_window(
            (0, 0), window=container, anchor="nw"
        )

        def _on_frame_configure(_event: tk.Event) -> None:  # type: ignore[type-arg]
            self._main_canvas.configure(scrollregion=self._main_canvas.bbox("all"))

        def _on_canvas_configure(event: tk.Event) -> None:  # type: ignore[type-arg]
            self._main_canvas.itemconfigure(self._canvas_window, width=event.width)

        container.bind("<Configure>", _on_frame_configure)
        self._main_canvas.bind("<Configure>", _on_canvas_configure)
        self._bind_mousewheel(self._main_canvas)

        header = ttk.Label(
            container,
            text="Repeater Griffin — find the best spot for the Wi-Fi repeater laptop",
            font=("Segoe UI", 13, "bold"),
        )
        header.pack(anchor="w", pady=(0, 8))

        # Which CSV new sessions are appended to. A new file per setup (e.g. a different router) keeps
        # rankings from different setups apart.
        file_frame = ttk.LabelFrame(container, text="Data file (new sessions are recorded here)", padding=6)
        file_frame.pack(fill="x", pady=(0, 6))
        self.data_file_var = tk.StringVar()
        ttk.Label(file_frame, textvariable=self.data_file_var, wraplength=700).pack(side="left", fill="x", expand=True)
        self.open_file_btn = ttk.Button(file_frame, text="Open Data File…", command=self._on_open_data_file)
        self.open_file_btn.pack(side="right", padx=3)
        self.new_file_btn = ttk.Button(file_frame, text="New Session File…", command=self._on_new_data_file)
        self.new_file_btn.pack(side="right", padx=3)
        self._show_data_file()

        self.result_card = ResultCardFrame(container)
        self.result_card.pack(fill="x", pady=(0, 6))

        self.control_frame = MeasurementControlFrame(
            container,
            positions=self.settings.placement.candidate_positions,
            on_check=self._on_check_connection,
            on_start=self._on_start_measurement,
            on_cancel=self._on_cancel_measurement,
            on_mark_disconnected=self._on_mark_disconnected,
            on_position_selected=self._sync_position_geometry,
        )
        self.control_frame.pack(fill="x", pady=(0, 6))

        self.notebook = ttk.Notebook(container)
        self.notebook.pack(fill="both", expand=True, pady=(0, 4))

        ranking_tab = ttk.Frame(self.notebook, padding=6)
        self.notebook.add(ranking_tab, text="Ranking")
        self.ranking_frame = RankingTableFrame(ranking_tab)
        self.ranking_frame.pack(fill="both", expand=True)

        latest_tab = ttk.Frame(self.notebook, padding=6)
        self.notebook.add(latest_tab, text="Last Session")
        self.latest_results_frame = LatestResultsFrame(latest_tab)
        self.latest_results_frame.pack(fill="both", expand=True)

        charts_tab = ttk.Frame(self.notebook, padding=6)
        self.notebook.add(charts_tab, text="Charts")
        self._chart_notebook = ttk.Notebook(charts_tab)
        self._chart_notebook.pack(fill="both", expand=True)

        self._chart_frames: dict[str, ttk.Frame] = {}
        for key, title in (
            ("ranking", "Placement Ranking"),
            ("router_map", "Router Compass Map"),
            ("upload", "Upload Throughput"),
            ("download", "Download Throughput"),
            ("rtt", "RTT Comparison"),
        ):
            frame = ttk.Frame(self._chart_notebook)
            self._chart_notebook.add(frame, text=title)
            self._chart_frames[key] = frame

        setup_tab = ttk.Frame(self.notebook, padding=6)
        self.notebook.add(setup_tab, text="Setup")
        self.config_frame = ConfigFrame(setup_tab, on_save=self._on_save_config)
        self.config_frame.pack(fill="x", pady=(0, 6))
        self.hotspot_frame = HotspotStatusFrame(
            setup_tab,
            on_refresh=self.refresh_hotspot_status,
            on_open_settings=self._on_open_hotspot_settings,
        )
        self.hotspot_frame.pack(fill="x", pady=(0, 6))
        data_frame = ttk.LabelFrame(setup_tab, text="Data", padding=8)
        data_frame.pack(fill="x")
        ttk.Button(
            data_frame, text="Load CSV & Re-Rank", command=lambda: self.reload_csv_and_rank(save_charts=True)
        ).pack(side="left", padx=3)
        ttk.Button(data_frame, text="Save Graphs", command=self._on_save_graphs).pack(side="left", padx=3)
        self.reset_btn = ttk.Button(data_frame, text="Archive & Start Fresh", command=self._on_reset_csv)
        self.reset_btn.pack(side="right", padx=3)

        log_tab = ttk.Frame(self.notebook, padding=6)
        self.notebook.add(log_tab, text="Activity Log")
        self.log_panel = LogPanel(log_tab)
        self.log_panel.pack(fill="both", expand=True)

    def _bind_mousewheel(self, canvas: tk.Canvas) -> None:
        """Scroll the main page on mouse wheel unless hovering a scrollable inner widget."""

        def _should_scroll_page(widget: Optional[tk.Misc]) -> bool:
            cur = widget
            while cur is not None:
                if isinstance(cur, (ttk.Treeview, tk.Text)):
                    return False
                cur = getattr(cur, "master", None)
            return True

        def _on_mousewheel(event: tk.Event) -> None:  # type: ignore[type-arg]
            if not _should_scroll_page(event.widget):
                return
            delta = -1 if getattr(event, "delta", 0) > 0 else 1
            canvas.yview_scroll(delta, "units")

        def _on_linux_scroll(direction: int, event: tk.Event) -> None:  # type: ignore[type-arg]
            if _should_scroll_page(event.widget):
                canvas.yview_scroll(direction, "units")

        self.root.bind_all("<MouseWheel>", _on_mousewheel, add="+")
        self.root.bind_all("<Button-4>", lambda e: _on_linux_scroll(-1, e), add="+")
        self.root.bind_all("<Button-5>", lambda e: _on_linux_scroll(1, e), add="+")

    def _populate_config_inputs(self) -> None:
        self.config_frame.set_values(
            server_ip=self.settings.iperf3.server_ip,
            port=self.settings.iperf3.port,
            duration_sec=self.settings.iperf3.duration_sec,
            repetitions=self.settings.iperf3.repetitions,
            ping_target=self.settings.ping.target,
        )

    def _apply_config_from_ui(self) -> bool:
        try:
            server_ip = self.config_frame.server_ip_var.get().strip()
            ping_target = self.config_frame.ping_target_var.get().strip() or server_ip
            port = int(self.config_frame.port_var.get().strip())
            duration = int(self.config_frame.duration_var.get().strip())
            reps = int(self.config_frame.repetitions_var.get().strip())
            if not server_ip:
                raise ValueError("iperf3 Server IP cannot be empty.")
            if not (1 <= port <= 65535):
                raise ValueError("Port must be between 1 and 65535.")
            if duration <= 0 or reps <= 0:
                raise ValueError("Duration and repetitions must be positive integers.")
        except ValueError as exc:
            messagebox.showerror("Invalid Configuration", str(exc))
            return False

        self.settings.iperf3.server_ip = server_ip
        self.settings.iperf3.port = port
        self.settings.iperf3.duration_sec = duration
        self.settings.iperf3.repetitions = reps
        self.settings.ping.target = ping_target
        return True

    def _on_save_config(self) -> None:
        if not self._apply_config_from_ui():
            return
        saved_path = save_settings(self.settings, self.config_path)
        self.log_panel.append_line(f"Saved configuration to {saved_path}")

    def refresh_hotspot_status(self) -> None:
        status = self.hotspot_manager.get_status()
        self.hotspot_frame.update_status(status)
        self.log_panel.append_line(f"Hotspot check: {status.state} — {status.summary}")

    def _on_open_hotspot_settings(self) -> None:
        opened, msg = self.hotspot_manager.open_settings()
        self.log_panel.append_line(msg)
        if not opened:
            messagebox.showinfo("Windows Hotspot Settings", msg)

    def _busy(self) -> bool:
        return self._worker_thread is not None and self._worker_thread.is_alive()

    def _set_running(self, running: bool) -> None:
        self._running = running
        self.control_frame.set_running(running)
        for btn in (self.reset_btn, self.new_file_btn, self.open_file_btn):
            btn.config(state="disabled" if running else "normal")
        if not running:
            self._measuring = False

    def _start_worker(self, target: Any, *args: Any) -> None:
        def run() -> None:
            try:
                target(*args)
            except Exception as exc:  # pragma: no cover - defensive UI worker guard
                logger.exception("Background task failed")
                self._event_queue.put(("error", str(exc)))

        self._worker_thread = threading.Thread(target=run, daemon=True)
        self._worker_thread.start()

    def _on_check_connection(self) -> None:
        if self._busy() or not self._apply_config_from_ui():
            return
        target = f"{self.settings.iperf3.server_ip}:{self.settings.iperf3.port}"
        self.control_frame.check_var.set(f"Checking {target}...")
        self.control_frame.update_progress(0, 1, f"Checking connection to {target}...")
        self._set_running(True)
        self._start_worker(lambda: self._event_queue.put(("check", (run_precheck(self.settings), False))))

    def _on_start_measurement(self) -> None:
        if self._busy():
            return
        if not self._apply_config_from_ui():
            return

        position = self.control_frame.position_var.get().strip()
        if not position:
            messagebox.showwarning("Missing Position", "Select or enter a candidate position.")
            return

        if not self._save_current_position_geometry(position):
            return

        self._cancel_event.clear()
        self.latest_results_frame.clear_rows()
        self.latest_results_frame.summary_var.set(
            f"Running measurement at {self._names.get(position, position)} "
            f"(target {self.settings.iperf3.server_ip}:{self.settings.iperf3.port})..."
        )
        self._set_running(True)
        self.control_frame.update_progress(0, 1, f"Checking connection before measuring {position}...")
        self.log_panel.append_line(f"Started experiment for candidate position {position}.")
        self._start_worker(self._measurement_worker, position)

    def _on_cancel_measurement(self) -> None:
        self._cancel_event.set()
        self.control_frame.status_var.set("Cancelling after current step...")
        self.log_panel.append_line("Cancellation requested by user.")

    def _on_mark_disconnected(self) -> None:
        position = self.control_frame.position_var.get().strip()
        if not position:
            return
        confirm = messagebox.askyesno(
            "Mark Position Unavailable",
            f"Record candidate position '{position}' as disconnected / unavailable in CSV?",
        )
        if not confirm:
            return
        record = RawMeasurementRecord(
            candidate_position=position,
            test_direction="ping",
            test_status="disconnected",
            repetition=1,
            rtt_ms=None,
            packet_loss_pct=100.0,
            server_ip=self.settings.iperf3.server_ip,
            ping_target=self.settings.ping.target,
            error_message="Marked disconnected/unavailable by user.",
        )
        append_raw_measurement(self.settings.raw_csv_path, record)
        self.log_panel.append_line(f"Recorded {position} as disconnected in CSV.")
        self.reload_csv_and_rank(save_charts=True)

    def _show_data_file(self) -> None:
        path = self.settings.raw_csv_path
        rows = 0
        if path.exists():
            with path.open("rb") as handle:
                rows = max(0, sum(1 for _ in handle) - 1)  # minus the header line
        self.data_file_var.set(f"{path}  ({rows} rows)" if rows else f"{path}  (empty: ready for new sessions)")

    def _switch_data_file(self, path: Path) -> None:
        self.settings.set_raw_csv_path(path)
        save_settings(self.settings, self.config_path)
        self._latest_report = None
        self.latest_results_frame.reset()
        self.ranking_frame.clear()
        self._clear_embedded_charts()
        self._update_result_card(None)
        self._show_data_file()
        self.log_panel.append_line(f"Now recording to {self.settings.raw_csv_path}")
        self.reload_csv_and_rank(save_charts=False)

    def _on_new_data_file(self) -> None:
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        chosen = filedialog.asksaveasfilename(
            title="New session file (e.g. after moving or changing the router)",
            initialdir=str(self.settings.raw_data_path),
            initialfile=f"measurements_{stamp}.csv",
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")],
            confirmoverwrite=False,  # an existing file is never overwritten: we only append to it
        )
        if not chosen:
            return
        path = Path(chosen)
        if path.exists() and path.stat().st_size > 0:
            if not messagebox.askyesno(
                "File Already Has Data",
                f"{path.name} already contains measurements. New sessions will be added to it "
                "(nothing is deleted). Use it?",
            ):
                return
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(",".join(RAW_CSV_COLUMNS) + "\n", encoding="utf-8")
        self._switch_data_file(path)

    def _on_open_data_file(self) -> None:
        chosen = filedialog.askopenfilename(
            title="Open a measurement file (new sessions will be added to it)",
            initialdir=str(self.settings.raw_data_path),
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if chosen:
            self._switch_data_file(Path(chosen))

    def _on_reset_csv(self) -> None:
        raw_exists = self.settings.raw_csv_path.exists()
        summary_exists = self.settings.summary_csv_path.exists()
        if not raw_exists and not summary_exists:
            self.latest_results_frame.reset()
            self.ranking_frame.clear()
            self._clear_embedded_charts()
            self.control_frame.update_progress(0, 1, "Idle — ready to measure.")
            return

        confirm = messagebox.askyesno(
            "Archive & Start Fresh",
            "Move current raw/summary CSVs into data/archive/ and reset the dashboard for a new experiment?",
        )
        if not confirm:
            return

        archive_dir = self.settings.raw_data_path.parent / "archive"
        archive_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

        if raw_exists:
            shutil.move(
                str(self.settings.raw_csv_path),
                str(archive_dir / f"raw_measurements_{stamp}.csv"),
            )
        if summary_exists:
            shutil.move(
                str(self.settings.summary_csv_path),
                str(archive_dir / f"placement_summaries_{stamp}.csv"),
            )

        self._latest_report = None
        self.latest_results_frame.reset()
        self.ranking_frame.clear()
        self._clear_embedded_charts()
        self._update_result_card(None)
        self._show_data_file()
        self.control_frame.update_progress(0, 1, "Archived previous run — ready.")
        self.log_panel.append_line(f"Archived previous CSV files to {archive_dir}.")

    def _measurement_worker(self, position: str) -> None:
        problem = run_precheck(self.settings)
        self._event_queue.put(("check", (problem, True)))
        if problem:
            return

        def on_progress(step: int, total: int, message: str) -> None:
            self._event_queue.put(("progress", (step, total, message)))

        exp_result = run_position_experiment(
            candidate_position=position,
            settings=self.settings,
            progress_callback=on_progress,
            cancel_event=self._cancel_event,
        )
        self._event_queue.put(("completed", exp_result))

    def _poll_events(self) -> None:
        try:
            while True:
                event_type, payload = self._event_queue.get_nowait()
                if event_type == "progress":
                    step, total, message = payload
                    if step != self._step:
                        self._step, self._step_since = step, time.monotonic()
                    self._step_message = message
                    self.control_frame.update_progress(step, total, message)
                    self.log_panel.append_line(message)
                elif event_type == "check":
                    self._handle_check_result(*payload)
                elif event_type == "completed":
                    self._handle_experiment_completed(payload)
                elif event_type == "error":
                    self._set_running(False)
                    self.control_frame.update_progress(0, 1, "Stopped by an unexpected error.")
                    self.log_panel.append_line(f"ERROR: {payload}")
                    messagebox.showerror(
                        "Measurement Stopped",
                        f"The measurement stopped because of an unexpected error: {payload}\n\n"
                        "Runs finished before the error are saved. Check the connection, then start again.",
                    )
        except queue.Empty:
            pass
        if self._measuring and self._step >= 1:
            left = remaining_seconds(self.settings, self._step, time.monotonic() - self._step_since)
            self.control_frame.status_var.set(f"{self._step_message} About {format_duration(left)} left.")
        self.root.after(150, self._poll_events)

    def _handle_check_result(self, problem: Optional[str], measuring: bool) -> None:
        target = f"{self.settings.iperf3.server_ip}:{self.settings.iperf3.port}"
        if problem:
            self._set_running(False)
            self.control_frame.check_var.set(f"✗ {problem}")
            self.control_frame.update_progress(0, 1, "Connection problem: see step 1.")
            self.log_panel.append_line(f"Connection check failed: {problem}")
            messagebox.showerror("Connection Problem", problem)
            return
        self.control_frame.check_var.set(f"✓ iperf3 server reachable at {target}.")
        self.log_panel.append_line(f"Connection check passed ({target}).")
        if measuring:
            self._measuring, self._step = True, 0
        else:
            self._set_running(False)
            self.control_frame.update_progress(0, 1, "Connection OK — ready to measure.")

    def _handle_experiment_completed(self, result: PositionExperimentResult) -> None:
        self._set_running(False)
        self.latest_results_frame.clear_rows()

        for idx, up in enumerate(result.upload_results, start=1):
            self.latest_results_frame.add_row(
                idx, "Upload", up.throughput_mbps, None, None, up.status
            )
        for idx, down in enumerate(result.download_results, start=1):
            self.latest_results_frame.add_row(
                idx, "Download", down.throughput_mbps, None, None, down.status
            )
        if result.latency_result is not None and result.packet_loss_result is not None:
            lat = result.latency_result
            loss = result.packet_loss_result
            self.latest_results_frame.add_row(
                1,
                "Ping",
                None,
                lat.median_rtt_ms,
                loss.packet_loss_pct,
                lat.status,
            )
            rtt_text = f"{lat.median_rtt_ms:.2f} ms" if lat.median_rtt_ms is not None else "N/A"
            self.latest_results_frame.summary_var.set(
                f"{self._names.get(result.candidate_position, result.candidate_position)}: Median RTT = {rtt_text}, "
                f"Packet Loss = {loss.packet_loss_pct:.2f}% "
                f"({len(result.upload_results)} upload, {len(result.download_results)} download runs)."
            )

        if result.cancelled:
            self.control_frame.update_progress(0, 1, "Measurement cancelled.")
        else:
            self.control_frame.update_progress(1, 1, f"{result.candidate_position} complete.")
            self.root.bell()  # the user may have walked away during the ~2.5 min session

        self.reload_csv_and_rank(save_charts=True)

    def reload_csv_and_rank(self, save_charts: bool = False) -> None:
        self._show_data_file()
        try:
            records = load_raw_measurements(self.settings.raw_csv_path)
            layout = load_floorplan_layout()
        except Exception as exc:  # UI boundary: a plain sentence, not a traceback
            logger.exception("Could not load measurements")
            messagebox.showerror(
                "Could Not Load Data",
                f"Could not read the measurement or position files: {exc}\n\n"
                "Close any program that has them open (e.g. Excel), fix config/positions.json if you edited it, "
                "then click Setup > Load CSV & Re-Rank.",
            )
            return
        self._names = position_names(layout)
        if not records:
            self.log_panel.append_line(
                f"No raw measurements found yet at {self.settings.raw_csv_path}."
            )
            self._update_result_card(None)
            return

        report = rank_from_raw_records(
            records,
            tie_threshold_pct=self.settings.placement.tie_threshold_pct,
            required_repetitions=self.settings.iperf3.repetitions,
            layout=layout,
        )
        model = load_model(self.settings.model_path)
        if model is not None:
            apply_model(report, records, model)
        self._latest_report = report
        self.ranking_frame.update_report(report, self._names)
        self._update_result_card(report)
        append_processed_summary(self.settings.summary_csv_path, report.ranked_positions)
        self._render_embedded_charts(report)

        if save_charts and MATPLOTLIB_AVAILABLE:
            saved = save_all_charts(report, self.settings.graphs_path, layout=layout)
            self.log_panel.append_line(
                f"Updated ranking and saved {len(saved)} graph(s) to {self.settings.graphs_path}."
            )

    def _update_result_card(self, report: Optional[PlacementReport]) -> None:
        headline, details, guidance, suggestion = result_card_text(
            report, self._names, self.settings.placement.candidate_positions
        )
        full_text = label_positions(report.recommendation_text, self._names) if report is not None else ""
        self.result_card.update_card(headline, details, guidance, full_text)
        self.control_frame.suggestion_var.set(
            f"Suggested next: {self._names.get(suggestion, suggestion)}" if suggestion else ""
        )
        if suggestion and not self._running:
            self.control_frame.position_var.set(suggestion)
            self._sync_position_geometry(suggestion)

    def _on_save_graphs(self) -> None:
        if self._latest_report is None:
            messagebox.showinfo("No Data", "Run measurements or load a CSV before saving graphs.")
            return
        if not MATPLOTLIB_AVAILABLE:
            messagebox.showerror(
                "Matplotlib Unavailable",
                "matplotlib is not installed. Run: pip install matplotlib",
            )
            return
        saved = save_all_charts(
            self._latest_report, self.settings.graphs_path, layout=load_floorplan_layout()
        )
        msg = "Saved graphs:\n" + "\n".join(str(p) for p in saved.values())
        self.log_panel.append_line(f"Saved graphs to {self.settings.graphs_path}")
        messagebox.showinfo("Graphs Saved", msg)

    def _clear_embedded_charts(self) -> None:
        for frame in self._chart_frames.values():
            for child in frame.winfo_children():
                child.destroy()
        self._chart_canvases.clear()

    def _render_embedded_charts(self, report: PlacementReport) -> None:
        if not MATPLOTLIB_AVAILABLE or FigureCanvasTkAgg is None:
            return

        layout = load_floorplan_layout()
        names = position_names(layout)
        figures = {
            "ranking": build_ranking_figure(report, figsize=(7.5, 3.8), names=names),
            "router_map": build_router_map_figure(report, layout, figsize=(7.5, 3.8)),
            "upload": build_throughput_figure(report, direction="upload", figsize=(7.5, 3.8), names=names),
            "download": build_throughput_figure(report, direction="download", figsize=(7.5, 3.8), names=names),
            "rtt": build_rtt_figure(report, figsize=(7.5, 3.8), names=names),
        }

        self._clear_embedded_charts()
        for key, fig in figures.items():
            frame = self._chart_frames[key]
            canvas = FigureCanvasTkAgg(fig, master=frame)
            canvas.draw()
            canvas.get_tk_widget().pack(fill="both", expand=True)
            self._chart_canvases[key] = canvas

    def _sync_position_geometry(self, position_id: str) -> None:
        layout = load_floorplan_layout()
        geom = layout.positions.get(position_id)
        if geom is not None:
            self.control_frame.set_geometry_fields(
                geom.distance_to_router_m, geom.direction, geom.walls_to_router
            )

    def _save_current_position_geometry(self, position_id: str) -> bool:
        try:
            dist = float(self.control_frame.distance_var.get().strip())
            walls = int(self.control_frame.walls_var.get().strip())
            direction = self.control_frame.direction_var.get().strip() or "N"
            if dist <= 0:
                raise ValueError("Distance from router must be > 0 meters.")
            if walls < 0:
                raise ValueError("Walls count cannot be negative.")
        except ValueError as exc:
            messagebox.showerror("Invalid Position Geometry", str(exc))
            return False

        geom = save_position_geometry(
            position_id=position_id,
            distance_m=dist,
            direction=direction,
            walls_to_router=walls,
        )
        self.log_panel.append_line(
            f"Saved geometry for {position_id}: {geom.distance_to_router_m:.1f}m {geom.direction}, "
            f"{geom.walls_to_router} wall(s)."
        )
        return True


def launch_dashboard(
    settings: Optional[AppSettings] = None,
    config_path: Optional[Path] = None,
) -> None:
    """Create the Tk root window and start the Repeater Griffin event loop."""
    root = tk.Tk()
    RepeaterGriffinApp(root, settings=settings, config_path=config_path)
    root.mainloop()
