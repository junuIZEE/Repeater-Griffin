# Repeater-Griffin

**Repeater Griffin: Network Range Extender with Performance-Guided Placement**

Repeater Griffin is a Computer Networks semester project targeting Windows 11. It evaluates candidate placements (e.g. `P1`–`P10` in `config/positions.json`) for a Windows laptop acting as a Wi-Fi range extender (via built-in Windows Mobile Hotspot) by measuring end-to-end network performance along the full path:

`Router → Repeater Laptop (Wi-Fi) → Windows Mobile Hotspot → Client`

Rather than relying on upstream RSSI alone, Repeater Griffin measures TCP upload/download throughput (`iperf3`), round-trip time (`ping`), and packet loss across repeated trials, persists raw experiment data to CSV, ranks tested candidate locations using bottleneck median throughput with RTT tie-breaking, predicts how likely each tested location is to be the true best placement (and the throughput to expect there) with a model trained on repeated sessions, and visualizes comparisons in a Tkinter + Matplotlib desktop dashboard.

---

## Repository Structure

```text
repeater-griffin/
├── README.md
├── requirements.txt
├── .gitignore
├── config/
│   ├── positions.json
│   └── settings.json
├── src/
│   ├── main.py
│   ├── hotspot/
│   │   ├── __init__.py
│   │   └── manager.py
│   ├── measurement/
│   │   ├── __init__.py
│   │   ├── throughput.py
│   │   ├── latency.py
│   │   ├── packet_loss.py
│   │   └── runner.py
│   ├── placement/
│   │   ├── __init__.py
│   │   ├── ranker.py
│   │   └── model.py
│   ├── storage/
│   │   ├── __init__.py
│   │   └── csv_handler.py
│   ├── dashboard/
│   │   ├── __init__.py
│   │   ├── app.py
│   │   ├── charts.py
│   │   └── components.py
│   └── utils/
│       ├── __init__.py
│       ├── config.py
│       ├── logger.py
│       └── positions.py
├── tests/
│   ├── conftest.py
│   ├── test_throughput.py
│   ├── test_latency.py
│   ├── test_ranker.py
│   └── test_model.py
├── data/
│   ├── raw/
│   └── processed/
├── results/
│   ├── graphs/
│   └── reports/
├── scripts/
│   ├── run_server.py
│   └── run_client.py
└── docs/
    ├── architecture.md
    └── experiment_setup.md
```

---

## Prerequisites (Windows 11)

1. **Python 3.10+** (with Tkinter enabled — included by default in the official Windows installer).
2. **iperf3** installed and available on `PATH` (or configure `iperf3.executable_path` in `config/settings.json`).
   - Windows builds are available from the official iperf3 distribution or `winget install iperf3`.
3. **Windows 11 Mobile Hotspot** on the repeater laptop (managed through Windows OS settings; no custom wireless driver is used).

---

## Installation

```powershell
git clone https://github.com/junuIZEE/Repeater-Griffin.git
cd Repeater-Griffin
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

---

## Configuration (`config/settings.json`)

Edit `config/settings.json` before starting experiments:

```json
{
  "app_name": "Repeater Griffin",
  "iperf3": {
    "server_ip": "192.168.137.1",
    "port": 5201,
    "duration_sec": 20,
    "repetitions": 3,
    "parallel_streams": 4,
    "omit_sec": 2,
    "executable_path": "iperf3",
    "timeout_buffer_sec": 15
  },
  "ping": {
    "target": "192.168.137.1",
    "packet_count": 10,
    "timeout_ms": 2000
  },
  "placement": {
    "candidate_positions": ["P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8", "P9", "P10"],
    "tie_threshold_pct": 10.0
  },
  "paths": {
    "raw_data_dir": "data/raw",
    "processed_data_dir": "data/processed",
    "graphs_dir": "results/graphs",
    "reports_dir": "results/reports",
    "raw_csv_filename": "raw_measurements.csv",
    "summary_csv_filename": "placement_summaries.csv"
  }
}
```

---

## Exact Commands to Run

### 1. Start the `iperf3` Server (Ethernet-Connected Machine)

Using the helper script:
```powershell
python scripts/run_server.py --port 5201
```
Or directly with `iperf3`:
```powershell
iperf3 -s -p 5201
```

### 2. Launch the Desktop Dashboard (Client Machine)

```powershell
python src/main.py
```

### 3. Optional CLI Runner (Headless Experiments / Offline Re-Ranking)

Run measurements for a single candidate position:
```powershell
python scripts/run_client.py --position P1 --server 192.168.1.100
```

Recompute placement rankings and regenerate graphs from existing CSV measurements:
```powershell
python scripts/run_client.py --rank-only
```

Retrain the placement model on the raw CSV (needs at least 10 repeat sessions, e.g. two full rounds of 10 positions; a model trained on the bundled sample data ships in `data/processed/placement_model.json`):
```powershell
python scripts/run_client.py --train
```

### 4. Run Unit Tests

```powershell
pytest -v tests/
```

---

## Placement Ranking Logic

For each tested candidate position:
1. Collect 3 upload and 3 download `iperf3` measurements (20s each by default).
2. Compute `median_upload` and `median_download` (in Mbps).
3. Compute `score = min(median_upload, median_download)`.
4. Rank available positions in descending order of `score`.
5. If positions are within `tie_threshold_pct` (`10.0%` in `config/settings.json`) of a tie-group leader's score, break ties using lower median RTT (`ms`).
6. Mark disconnected or incomplete positions as `unavailable` and preserve packet-loss percentages for reporting.
7. Limit recommendations strictly to the tested candidate positions (no claim of global optimality).

## Trained Placement Model (Prediction)

`--train` learns, from every measurement session in `data/raw/raw_measurements.csv`, how much a position's
session bottleneck `min(median upload, median download)` varies from one session to the next
(`session_sigma_log`, the standard deviation of ln Mbps). The ranking in both the CLI and the dashboard then adds:

- **P(best)**: probability that each tested position is truly the best placement (Monte Carlo over each
  position's score with standard error `sigma / sqrt(sessions)`).
- **Next 80% range**: bottleneck throughput a new session at that position should deliver.
- A recommendation sentence that flags positions too close to call (P(best) ≥ 5%) and asks for re-measurement.

Trained on the bundled sample data (198 sessions, 10 positions): `sigma = 0.246`, and the 80% range covers 79.8%
of held-out sessions. Prediction: **P1 (5.2 m South) is the best placement with ~100% probability; a new session
there should deliver 161–306 Mbps.** `--train` refuses fewer than 10 repeat sessions (sessions beyond the first at
each position), because a sigma learned from a handful of sessions makes P(best) overconfident.

Floorplan geometry (distance/direction) was evaluated as a predictor for *untested* spots and rejected: in
leave-one-position-out validation it was barely better than guessing the average (see `improvements.md`).

---

## Documentation

- [System Architecture](docs/architecture.md)
- [Experiment Setup & Protocol](docs/experiment_setup.md)
