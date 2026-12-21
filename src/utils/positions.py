"""Position layout, compass bearings, and spatial geometry loader."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from utils.config import PROJECT_ROOT

DEFAULT_POSITIONS_PATH = PROJECT_ROOT / "config" / "positions.json"

COMPASS_BEARINGS_DEG: dict[str, float] = {
    "N": 0.0,
    "NE": 45.0,
    "E": 90.0,
    "SE": 135.0,
    "S": 180.0,
    "SW": 225.0,
    "W": 270.0,
    "NW": 315.0,
}

COMPASS_FULL_NAMES: dict[str, str] = {
    "N": "North",
    "NE": "North-East",
    "E": "East",
    "SE": "South-East",
    "S": "South",
    "SW": "South-West",
    "W": "West",
    "NW": "North-West",
}

COMPASS_OPTIONS: tuple[str, ...] = tuple(COMPASS_BEARINGS_DEG.keys())


@dataclass
class NodePoint:
    """2D coordinate of the router or client."""

    x_m: float
    y_m: float
    label: str = ""


@dataclass
class CandidateGeometry:
    """Physical geometry for a candidate repeater laptop position."""

    position_id: str
    x_m: float
    y_m: float
    direction: str = "N"
    bearing_deg: float = 0.0
    walls_to_router: int = 0
    walls_to_client: int = 1
    label: str = ""
    distance_to_router_m: float = 0.0
    distance_to_client_m: float = 0.0
    name: str = ""  # optional friendly name, e.g. "hallway shelf"


@dataclass
class FloorplanLayout:
    """Complete floorplan geometry loaded from config/positions.json."""

    router: NodePoint
    client: NodePoint
    positions: dict[str, CandidateGeometry] = field(default_factory=dict)


def euclidean_distance(x1: float, y1: float, x2: float, y2: float) -> float:
    return round(math.hypot(x2 - x1, y2 - y1), 3)


def normalize_direction(direction: str) -> str:
    """Normalize compass direction text (e.g. 'North-East' -> 'NE')."""
    token = (direction or "N").strip().upper().replace(" ", "").replace("-", "")
    aliases = {
        "N": "N",
        "NORTH": "N",
        "NE": "NE",
        "NORTHEAST": "NE",
        "E": "E",
        "EAST": "E",
        "SE": "SE",
        "SOUTHEAST": "SE",
        "S": "S",
        "SOUTH": "S",
        "SW": "SW",
        "SOUTHWEST": "SW",
        "W": "W",
        "WEST": "W",
        "NW": "NW",
        "NORTHWEST": "NW",
    }
    return aliases.get(token, "N")


def polar_to_cartesian(
    distance_m: float,
    direction: str,
    origin_x: float = 0.0,
    origin_y: float = 0.0,
) -> tuple[float, float, float, str]:
    """Convert (distance_m, compass direction) relative to origin into (x_m, y_m, bearing_deg, code)."""
    code = normalize_direction(direction)
    bearing_deg = COMPASS_BEARINGS_DEG[code]
    rad = math.radians(bearing_deg)
    x_m = round(origin_x + distance_m * math.sin(rad), 3)
    y_m = round(origin_y + distance_m * math.cos(rad), 3)
    return x_m, y_m, bearing_deg, code


def cartesian_to_compass(
    x_m: float,
    y_m: float,
    origin_x: float = 0.0,
    origin_y: float = 0.0,
) -> tuple[float, str, float]:
    """Convert (x_m, y_m) relative to router origin into (distance_m, compass_code, bearing_deg)."""
    dx = x_m - origin_x
    dy = y_m - origin_y
    dist = round(math.hypot(dx, dy), 3)
    angle = (math.degrees(math.atan2(dx, dy)) + 360.0) % 360.0
    nearest_code = min(
        COMPASS_BEARINGS_DEG.keys(),
        key=lambda c: min(
            abs(angle - COMPASS_BEARINGS_DEG[c]),
            360.0 - abs(angle - COMPASS_BEARINGS_DEG[c]),
        ),
    )
    return dist, nearest_code, round(angle, 1)


def load_floorplan_layout(path: Optional[Path] = None) -> FloorplanLayout:
    """Load router, client, and candidate position coordinates/compass geometry from JSON."""
    target = Path(path) if path else DEFAULT_POSITIONS_PATH
    if not target.exists():
        router = NodePoint(0.0, 0.0, "Wi-Fi Router (Origin)")
        client = NodePoint(0.0, 12.0, "Fixed Client")
        return FloorplanLayout(router=router, client=client)

    with target.open("r", encoding="utf-8") as handle:
        raw: dict[str, Any] = json.load(handle)

    r_raw = raw.get("router", {})
    c_raw = raw.get("client", {})
    router = NodePoint(
        x_m=float(r_raw.get("x_m", 0.0)),
        y_m=float(r_raw.get("y_m", 0.0)),
        label=str(r_raw.get("label", "Wi-Fi Router (Origin)")),
    )
    client = NodePoint(
        x_m=float(c_raw.get("x_m", 0.0)),
        y_m=float(c_raw.get("y_m", 12.0)),
        label=str(c_raw.get("label", "Fixed Client")),
    )

    positions: dict[str, CandidateGeometry] = {}
    for pos_id, p_raw in raw.get("positions", {}).items():
        if "distance_m" in p_raw and "direction" in p_raw:
            dist_r = max(0.2, float(p_raw["distance_m"]))
            x_m, y_m, bearing_deg, dir_code = polar_to_cartesian(
                dist_r, str(p_raw["direction"]), router.x_m, router.y_m
            )
        else:
            x_m = float(p_raw.get("x_m", 0.0))
            y_m = float(p_raw.get("y_m", 0.0))
            dist_r, dir_code, bearing_deg = cartesian_to_compass(
                x_m, y_m, router.x_m, router.y_m
            )

        positions[pos_id] = CandidateGeometry(
            position_id=pos_id,
            x_m=x_m,
            y_m=y_m,
            direction=dir_code,
            bearing_deg=bearing_deg,
            walls_to_router=int(p_raw.get("walls_to_router", 0)),
            walls_to_client=int(p_raw.get("walls_to_client", 1)),
            label=str(p_raw.get("label", f"{pos_id} ({dist_r:.1f}m {COMPASS_FULL_NAMES[dir_code]})")),
            distance_to_router_m=dist_r,
            distance_to_client_m=euclidean_distance(client.x_m, client.y_m, x_m, y_m),
            name=str(p_raw.get("name", "")).strip(),
        )

    return FloorplanLayout(router=router, client=client, positions=positions)


def position_names(layout: FloorplanLayout) -> dict[str, str]:
    """Display label per position ID: "P3 (hallway shelf)" when named. Unnamed IDs are left out."""
    return {pid: f"{pid} ({geom.name})" for pid, geom in layout.positions.items() if geom.name}


def label_positions(text: str, names: dict[str, str]) -> str:
    """Replace whole-word position IDs in text with their display labels (P1 never matches inside P10)."""
    if not names:
        return text
    pattern = "|".join(re.escape(pid) for pid in sorted(names, key=len, reverse=True))
    return re.sub(rf"(?<!\w)({pattern})(?!\w)", lambda m: names[m.group(1)], text)


def save_position_geometry(
    position_id: str,
    distance_m: float,
    direction: str,
    walls_to_router: int,
    walls_to_client: int = 1,
    path: Optional[Path] = None,
) -> CandidateGeometry:
    """Persist a candidate position's measured distance, compass direction, and wall count."""
    target = Path(path) if path else DEFAULT_POSITIONS_PATH
    target.parent.mkdir(parents=True, exist_ok=True)

    raw: dict[str, Any] = {}
    if target.exists():
        with target.open("r", encoding="utf-8") as handle:
            raw = json.load(handle)

    r_raw = raw.setdefault("router", {"x_m": 0.0, "y_m": 0.0, "label": "Wi-Fi Router (Origin)"})
    c_raw = raw.setdefault("client", {"x_m": 0.0, "y_m": 12.0, "label": "Fixed Client Position"})
    positions_dict = raw.setdefault("positions", {})

    code = normalize_direction(direction)
    clean_dist = round(max(0.2, float(distance_m)), 2)
    old_name = str(positions_dict.get(position_id, {}).get("name", "")).strip()
    positions_dict[position_id] = {
        "distance_m": clean_dist,
        "direction": code,
        "walls_to_router": max(0, int(walls_to_router)),
        "walls_to_client": max(0, int(walls_to_client)),
        "label": f"{position_id} ({clean_dist}m {COMPASS_FULL_NAMES[code]})",
    }
    if old_name:  # the friendly name is set by hand in positions.json; keep it
        positions_dict[position_id]["name"] = old_name

    with target.open("w", encoding="utf-8") as handle:
        json.dump(raw, handle, indent=2)
        handle.write("\n")

    x_m, y_m, bearing_deg, code = polar_to_cartesian(
        clean_dist, code, float(r_raw.get("x_m", 0.0)), float(r_raw.get("y_m", 0.0))
    )
    return CandidateGeometry(
        position_id=position_id,
        x_m=x_m,
        y_m=y_m,
        direction=code,
        bearing_deg=bearing_deg,
        walls_to_router=max(0, int(walls_to_router)),
        walls_to_client=max(0, int(walls_to_client)),
        label=f"{position_id} ({clean_dist}m {COMPASS_FULL_NAMES[code]})",
        distance_to_router_m=clean_dist,
        distance_to_client_m=euclidean_distance(
            float(c_raw.get("x_m", 0.0)), float(c_raw.get("y_m", 12.0)), x_m, y_m
        ),
        name=old_name,
    )
