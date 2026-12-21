"""Web dashboard: serves the React UI (web/dist) and a JSON API built on the existing ranker/model.

Run:  python scripts/web_dashboard.py   (then open http://127.0.0.1:8765)
Works the same on Windows and Linux; needs only Python + the built web/dist folder.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import tempfile
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from placement.model import apply_model, load_model  # noqa: E402
from placement.ranker import rank_from_raw_records  # noqa: E402
from storage.csv_handler import load_raw_measurements  # noqa: E402
from utils.config import DEFAULT_SETTINGS_PATH, load_settings  # noqa: E402
from utils.positions import load_floorplan_layout  # noqa: E402

DIST = ROOT / "web" / "dist"
MAX_UPLOAD = 50 * 1024 * 1024


def build_payload(settings, csv_path: Path, source: str) -> dict:
    """Rank `csv_path` and return everything the UI needs as plain JSON."""
    layout = load_floorplan_layout()
    records = load_raw_measurements(csv_path)
    payload: dict = {
        "source": source,
        "record_count": len(records),
        "model": None,
        "report": None,
        "layout": {
            "router": dataclasses.asdict(layout.router),
            "client": dataclasses.asdict(layout.client),
            "positions": [dataclasses.asdict(g) for g in layout.positions.values()],
        },
    }
    if not records:
        return payload
    report = rank_from_raw_records(
        records,
        tie_threshold_pct=settings.placement.tie_threshold_pct,
        required_repetitions=settings.iperf3.repetitions,
        layout=layout,
    )
    model = load_model(settings.model_path)
    if model is not None:
        apply_model(report, records, model)
        payload["model"] = {"sigma": model.session_sigma_log}
    payload["report"] = dataclasses.asdict(report)
    return payload


def make_handler(settings):
    class Handler(SimpleHTTPRequestHandler):
        # Windows can map .js to text/plain via the registry, which browsers refuse for module scripts.
        extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript",
                          ".css": "text/css", ".woff2": "font/woff2", ".svg": "image/svg+xml"}

        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(DIST), **kwargs)

        def _json(self, data: dict, status: int = 200) -> None:
            body = json.dumps(data, default=str).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.startswith("/api/report"):
                path = settings.raw_csv_path
                return self._json(build_payload(settings, path, path.name))
            if not DIST.exists():
                return self._json({"error": "web/dist missing: run 'npm install && npm run build' in web/"}, 500)
            return super().do_GET()

        def do_POST(self):
            if not self.path.startswith("/api/upload"):
                return self._json({"error": "not found"}, 404)
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_UPLOAD:
                return self._json({"error": "CSV missing or larger than 50 MB"}, 400)
            data = self.rfile.read(length)
            name = self.headers.get("X-Filename", "uploaded.csv")
            # Ranking code reads from a path, so park the upload in a temp file; the real CSV is never touched.
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "upload.csv"
                path.write_bytes(data)
                try:
                    payload = build_payload(settings, path, name)
                except Exception as exc:  # bad/foreign CSV -> readable message instead of a dead request
                    return self._json({"error": f"Could not read {name}: {exc}"}, 400)
            return self._json(payload)

        def log_message(self, *args):
            pass

    return Handler


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Repeater Griffin web dashboard")
    parser.add_argument("--config", type=Path, default=DEFAULT_SETTINGS_PATH)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)

    settings = load_settings(args.config)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(settings))
    url = f"http://127.0.0.1:{args.port}"
    print(f"Repeater Griffin dashboard at {url}  (Ctrl+C to stop)")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
