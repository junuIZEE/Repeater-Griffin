"""Matplotlib visualization generators for Repeater Griffin."""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from placement.ranker import PlacementReport, PositionEvaluation
from utils.logger import get_logger
from utils.positions import position_names

if TYPE_CHECKING:
    from utils.positions import FloorplanLayout

logger = get_logger(__name__)

try:
    from matplotlib.figure import Figure
    from matplotlib.patches import Patch

    MATPLOTLIB_AVAILABLE = True
except ImportError:  # pragma: no cover - optional dependency fallback
    Figure = object  # type: ignore[misc,assignment]
    Patch = object  # type: ignore[misc,assignment]
    MATPLOTLIB_AVAILABLE = False


_NATURAL_POS_RE = re.compile(r"^([A-Za-z]*)(\d+)$")


def _natural_pos_key(pos: PositionEvaluation) -> tuple[int, str, int, str]:
    label = pos.candidate_position.strip()
    match = _NATURAL_POS_RE.match(label)
    if match:
        return (0, match.group(1).upper(), int(match.group(2)), label)
    return (1, label.upper(), 0, label)


def _ordered_for_charts(report: PlacementReport) -> list[PositionEvaluation]:
    """Order positions naturally (e.g. P1..P10) for comparison charts."""
    return sorted(report.ranked_positions, key=_natural_pos_key)


def _format_pos_label(
    pos: PositionEvaluation, prefix: str = "", names: Optional[dict[str, str]] = None
) -> str:
    head = f"{prefix}{(names or {}).get(pos.candidate_position, pos.candidate_position)}".strip()
    if pos.distance_from_router_m is not None and pos.direction_from_router:
        return f"{head}\n({pos.distance_from_router_m:.1f}m {pos.direction_from_router})"
    return head


def _apply_bar_xaxis(ax: object, labels: list[str]) -> None:
    """Configure x-axis tick labels to avoid horizontal overlap."""
    indices = list(range(len(labels)))
    ax.set_xticks(indices)
    if len(labels) > 6:
        ax.set_xticklabels(labels, rotation=25, ha="right", fontsize=8.5)
    else:
        ax.set_xticklabels(labels, rotation=0, ha="center", fontsize=9)


def build_throughput_figure(
    report: PlacementReport,
    direction: str = "upload",
    figsize: tuple[float, float] = (7.0, 4.2),
    names: Optional[dict[str, str]] = None,
) -> Figure:
    """Create a Matplotlib Figure comparing median upload or download throughput."""
    if not MATPLOTLIB_AVAILABLE:
        raise RuntimeError("matplotlib is not installed. Install it via 'pip install matplotlib'.")

    normalized = direction.strip().lower()
    if normalized not in ("upload", "download"):
        raise ValueError(f"Unsupported chart direction: {direction}")

    positions = _ordered_for_charts(report)
    labels = [_format_pos_label(p, names=names) for p in positions]
    values = [
        (p.median_upload_mbps if normalized == "upload" else p.median_download_mbps) or 0.0
        for p in positions
    ]
    available_flags = [
        p.is_available
        and (
            (p.median_upload_mbps if normalized == "upload" else p.median_download_mbps)
            is not None
        )
        for p in positions
    ]

    fig = Figure(figsize=figsize, dpi=100)
    ax = fig.add_subplot(111)

    primary_color = "#1f77b4" if normalized == "upload" else "#2ca02c"
    colors = [primary_color if ok else "#bdbdbd" for ok in available_flags]
    x_pos = list(range(len(labels)))
    bars = ax.bar(x_pos, values, color=colors, edgecolor="#333333", linewidth=0.8)
    _apply_bar_xaxis(ax, labels)

    for bar, ok, val in zip(bars, available_flags, values):
        if not ok:
            bar.set_hatch("//")
            ax.text(
                bar.get_x() + bar.get_width() / 2.0,
                0.5,
                "Unavailable",
                ha="center",
                va="bottom",
                fontsize=8,
                color="#444444",
                rotation=0,
            )
        else:
            ax.text(
                bar.get_x() + bar.get_width() / 2.0,
                val,
                f"{val:.1f}",
                ha="center",
                va="bottom",
                fontsize=9,
                fontweight="bold",
            )

    title_dir = "Upload" if normalized == "upload" else "Download"
    ax.set_title(
        f"Median {title_dir} Throughput by Candidate Position (hotspot link, repeater → client)",
        fontsize=11,
        pad=12,
    )
    ax.set_xlabel("Candidate Position", fontsize=10)
    ax.set_ylabel("Throughput (Mbps)", fontsize=10)
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    ax.set_axisbelow(True)

    max_val = max(values) if values else 10.0
    ax.set_ylim(0, max(max_val * 1.18, 5.0))

    legend_handles = [
        Patch(facecolor=primary_color, edgecolor="#333333", label=f"Median {title_dir} (Mbps)"),
        Patch(facecolor="#bdbdbd", edgecolor="#333333", hatch="//", label="Unavailable"),
    ]
    ax.legend(handles=legend_handles, loc="upper right", fontsize=8)
    fig.tight_layout()
    return fig


def build_rtt_figure(
    report: PlacementReport,
    figsize: tuple[float, float] = (7.0, 4.2),
    names: Optional[dict[str, str]] = None,
) -> Figure:
    """Create a Matplotlib Figure comparing median RTT (ms) and packet loss."""
    if not MATPLOTLIB_AVAILABLE:
        raise RuntimeError("matplotlib is not installed. Install it via 'pip install matplotlib'.")

    positions = _ordered_for_charts(report)
    labels = [_format_pos_label(p, names=names) for p in positions]
    rtts = [p.median_rtt_ms if p.median_rtt_ms is not None else 0.0 for p in positions]
    has_rtt = [p.median_rtt_ms is not None for p in positions]

    fig = Figure(figsize=figsize, dpi=100)
    ax = fig.add_subplot(111)

    colors = ["#ff7f0e" if ok else "#bdbdbd" for ok in has_rtt]
    x_pos = list(range(len(labels)))
    bars = ax.bar(x_pos, rtts, color=colors, edgecolor="#333333", linewidth=0.8)
    _apply_bar_xaxis(ax, labels)

    for bar, ok, pos in zip(bars, has_rtt, positions):
        loss_note = (
            f"\n({pos.median_packet_loss_pct:.0f}% loss)"
            if pos.median_packet_loss_pct is not None and pos.median_packet_loss_pct > 0
            else ""
        )
        if not ok:
            bar.set_hatch("//")
            ax.text(
                bar.get_x() + bar.get_width() / 2.0,
                0.5,
                f"N/A{loss_note}",
                ha="center",
                va="bottom",
                fontsize=8,
                color="#444444",
            )
        else:
            ax.text(
                bar.get_x() + bar.get_width() / 2.0,
                bar.get_height(),
                f"{bar.get_height():.1f} ms{loss_note}",
                ha="center",
                va="bottom",
                fontsize=8.5,
                fontweight="bold",
            )

    ax.set_title("Median Round-Trip Time (RTT) by Candidate Position", fontsize=12, pad=12)
    ax.set_xlabel("Candidate Position", fontsize=10)
    ax.set_ylabel("Median RTT (ms) — Lower is Better", fontsize=10)
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    ax.set_axisbelow(True)

    max_rtt = max(rtts) if rtts else 20.0
    ax.set_ylim(0, max(max_rtt * 1.25, 10.0))

    legend_handles = [
        Patch(facecolor="#ff7f0e", edgecolor="#333333", label="Median RTT (ms)"),
        Patch(facecolor="#bdbdbd", edgecolor="#333333", hatch="//", label="RTT Unavailable"),
    ]
    ax.legend(handles=legend_handles, loc="upper right", fontsize=8)
    fig.tight_layout()
    return fig


def build_ranking_figure(
    report: PlacementReport,
    figsize: tuple[float, float] = (7.0, 4.2),
    names: Optional[dict[str, str]] = None,
) -> Figure:
    """Create a Matplotlib Figure showing ranked bottleneck scores across tested positions."""
    if not MATPLOTLIB_AVAILABLE:
        raise RuntimeError("matplotlib is not installed. Install it via 'pip install matplotlib'.")

    ordered = list(report.ranked_positions)
    labels = [
        _format_pos_label(p, prefix=f"#{p.rank} " if p.rank is not None else "N/A ", names=names)
        for p in ordered
    ]
    scores = [p.score_mbps if (p.is_available and p.score_mbps is not None) else 0.0 for p in ordered]

    fig = Figure(figsize=figsize, dpi=100)
    ax = fig.add_subplot(111)

    best_name = report.best_position.candidate_position if report.best_position else None
    colors: list[str] = []
    for p in ordered:
        if not p.is_available:
            colors.append("#bdbdbd")
        elif p.candidate_position == best_name:
            colors.append("#2e7d32")
        else:
            colors.append("#4c78a8")

    x_pos = list(range(len(labels)))
    bars = ax.bar(x_pos, scores, color=colors, edgecolor="#333333", linewidth=0.8)
    _apply_bar_xaxis(ax, labels)

    for bar, pos in zip(bars, ordered):
        if not pos.is_available or pos.score_mbps is None:
            bar.set_hatch("//")
            ax.text(
                bar.get_x() + bar.get_width() / 2.0,
                0.5,
                "Unavailable",
                ha="center",
                va="bottom",
                fontsize=8,
                color="#444444",
            )
        else:
            rtt_label = f"\n({pos.median_rtt_ms:.1f}ms)" if pos.median_rtt_ms is not None else ""
            ax.text(
                bar.get_x() + bar.get_width() / 2.0,
                pos.score_mbps,
                f"{pos.score_mbps:.1f}{rtt_label}",
                ha="center",
                va="bottom",
                fontsize=8,
                fontweight="bold",
            )

    ax.set_title(
        "Placement Ranking Score: min(Median Upload, Median Download)",
        fontsize=11.5,
        pad=12,
    )
    ax.set_xlabel("Tested Candidate Position (Ranked Best to Worst)", fontsize=10)
    ax.set_ylabel("Bottleneck, hotspot link (Mbps)", fontsize=10)
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    ax.set_axisbelow(True)

    max_score = max(scores) if scores else 10.0
    ax.set_ylim(0, max(max_score * 1.25, 5.0))

    legend_handles = [
        Patch(facecolor="#2e7d32", edgecolor="#333333", label="Top-ranked Position"),
        Patch(facecolor="#4c78a8", edgecolor="#333333", label="Other Available Positions"),
        Patch(facecolor="#bdbdbd", edgecolor="#333333", hatch="//", label="Unavailable"),
    ]
    ax.legend(handles=legend_handles, loc="upper right", fontsize=8)
    fig.tight_layout()
    return fig


def build_router_map_figure(
    report: PlacementReport,
    layout: "FloorplanLayout",
    figsize: tuple[float, float] = (7.0, 4.2),
) -> Figure:
    """Plot tested candidate positions around the Router (0, 0) using compass geometry."""
    if not MATPLOTLIB_AVAILABLE:
        raise RuntimeError("matplotlib is not installed. Install it via 'pip install matplotlib'.")

    fig = Figure(figsize=figsize, dpi=100)
    ax = fig.add_subplot(111)

    rx, ry = layout.router.x_m, layout.router.y_m
    ax.scatter([rx], [ry], marker="s", s=160, c="#d32f2f", zorder=5, label="Wi-Fi Router (0, 0)")

    best_name = report.best_position.candidate_position if report.best_position else None
    names = position_names(layout)
    xs: list[float] = [rx]
    ys: list[float] = [ry]

    for ev in report.ranked_positions:
        geom = layout.positions.get(ev.candidate_position)
        if geom is None:
            continue
        xs.append(geom.x_m)
        ys.append(geom.y_m)

        if not ev.is_available or ev.score_mbps is None:
            ax.scatter(
                [geom.x_m], [geom.y_m], marker="x", s=110, c="#757575", zorder=4
            )
            tag = f"{names.get(ev.candidate_position, ev.candidate_position)} (Unavailable)"
        elif ev.candidate_position == best_name:
            ax.scatter(
                [geom.x_m],
                [geom.y_m],
                marker="*",
                s=280,
                c="#ffd600",
                edgecolors="#000000",
                linewidths=1.0,
                zorder=6,
                label=f"Top-ranked ({names.get(ev.candidate_position, ev.candidate_position)}: {ev.score_mbps:.1f} Mbps)",
            )
            tag = (
                f"#{ev.rank} {names.get(ev.candidate_position, ev.candidate_position)}\n"
                f"{geom.distance_to_router_m:.1f}m {geom.direction} ({ev.score_mbps:.1f} Mbps)"
            )
        else:
            ax.scatter(
                [geom.x_m],
                [geom.y_m],
                marker="o",
                s=110,
                c="#4c78a8",
                edgecolors="#222222",
                zorder=4,
            )
            tag = (
                f"#{ev.rank} {names.get(ev.candidate_position, ev.candidate_position)}\n"
                f"{geom.distance_to_router_m:.1f}m {geom.direction} ({ev.score_mbps:.1f} Mbps)"
            )

        ax.plot([rx, geom.x_m], [ry, geom.y_m], linestyle=":", color="#999999", linewidth=1.0, zorder=2)
        ax.text(geom.x_m, geom.y_m + 0.35, tag, fontsize=8, ha="center", va="bottom")

    span = max(
        5.0,
        max((abs(x - rx) for x in xs), default=5.0) + 2.5,
        max((abs(y - ry) for y in ys), default=5.0) + 4.0,
    )
    ax.set_xlim(rx - span, rx + span)
    ax.set_ylim(ry - span, ry + span)
    for cname, cx, cy in (
        ("N", rx, ry + span - 0.6),
        ("S", rx, ry - span + 0.6),
        ("E", rx + span - 0.6, ry),
        ("W", rx - span + 0.6, ry),
    ):
        ax.text(cx, cy, cname, fontsize=9.5, fontweight="bold", color="#666666", ha="center", va="center")

    ax.set_title("Tested Candidate Positions Relative to Router", fontsize=11.5, pad=12)
    ax.set_xlabel("East / West from Router (m)", fontsize=9.5)
    ax.set_ylabel("North / South from Router (m)", fontsize=9.5)
    ax.grid(True, linestyle="--", alpha=0.35)
    ax.legend(loc="upper right", fontsize=8)
    fig.tight_layout()
    return fig


def save_all_charts(
    report: PlacementReport,
    output_dir: Path,
    prefix: Optional[str] = None,
    layout: Optional["FloorplanLayout"] = None,
) -> dict[str, Path]:
    """Generate and save all placement comparison charts into `output_dir`."""
    if not MATPLOTLIB_AVAILABLE:
        raise RuntimeError("matplotlib is not installed. Cannot save charts.")

    dest_dir = Path(output_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    name_prefix = f"{prefix}_" if prefix else ""
    names = position_names(layout) if layout is not None else None

    chart_specs = {
        "upload": (
            f"{name_prefix}upload_throughput_comparison.png",
            build_throughput_figure(report, direction="upload", figsize=(10.5, 4.8), names=names),
        ),
        "download": (
            f"{name_prefix}download_throughput_comparison.png",
            build_throughput_figure(report, direction="download", figsize=(10.5, 4.8), names=names),
        ),
        "rtt": (
            f"{name_prefix}rtt_comparison.png",
            build_rtt_figure(report, figsize=(10.5, 4.8), names=names),
        ),
        "ranking": (
            f"{name_prefix}placement_ranking.png",
            build_ranking_figure(report, figsize=(10.5, 4.8), names=names),
        ),
    }
    if layout is not None:
        chart_specs["router_map"] = (
            f"{name_prefix}router_placement_map.png",
            build_router_map_figure(report, layout, figsize=(8.2, 5.2)),
        )

    saved: dict[str, Path] = {}
    for key, (filename, fig) in chart_specs.items():
        out_path = dest_dir / filename
        fig.savefig(out_path, dpi=150)
        saved[key] = out_path
        logger.info("Saved %s chart to %s", key, out_path)

    return saved

