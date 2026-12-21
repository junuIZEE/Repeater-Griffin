# Repeater Griffin, explained

One laptop relays Wi-Fi from the router to another laptop. Repeater Griffin measures the real speed with the relay
at each candidate spot, then tells you which spot wins and how sure it is.

**Sections:** [The path](#the-relay-sits-between-two-wi-fi-hops) ·
[One session](#one-session-takes-about-2-min-40-s-per-spot) ·
[Deciding](#six-steps-turn-noisy-numbers-into-a-decision) · [Setup](#setup-once-per-laptop) ·
[Using it](#using-it-every-test-day) · [Troubleshooting](#when-something-goes-wrong) ·
[Files](#where-each-idea-lives)

---

## The measured spots (sample data)

The 10 candidate spots around the router, ranked. Bottleneck is the slower of upload and download. "Next session"
is where a new single session at that spot should land, 8 times in 10.

| Rank | Spot | From router | Upload | Download | Bottleneck | Ping (RTT) | Sessions | P(best) | Next session (80%) |
|---|---|---|---|---|---|---|---|---|---|
| #1 | P1 | 5.2 m south | 222 | 238 | **222** | 4.0 ms | 22 | about 100% | 161–306 |
| #2 | P2 | 2.6 m south | 145 | 163 | 145 | 3.5 ms | 19 | below 1% | 105–201 |
| #3 | P6 | 2.6 m north | 128 | 151 | 128 | 4.2 ms | 20 | below 1% | 93–177 |
| #4 | P3 | 3.3 m east | 99 | 78 | 78 | 4.3 ms | 20 | below 1% | 56–107 |
| #5 | P5 | 5.1 m north-east | 62 | 69 | 62 | 4.5 ms | 19 | below 1% | 45–86 |
| #6 | P10 | 3.3 m west | 56 | 109 | 56 | 5.5 ms | 20 | below 1% | 41–78 |
| #7 | P4 | 5.1 m south-east | 84 | 48 | 48 | 4.6 ms | 18 | below 1% | 34–66 |
| #8 | P8 | 7.8 m north | 48 | 91 | 48 | 4.8 ms | 19 | below 1% | 35–66 |
| #9 | P7 | 5.2 m north | 27 | 45 | 27 | 5.8 ms | 22 | below 1% | 20–37 |
| #10 | P9 | 5.1 m north-west | 24 | 71 | 24 | 5.8 ms | 19 | below 1% | 17–33 |

Speeds in Mbps. Numbers are the sample data that ships with the project: 201 sessions over 20 days. P4 sits above
P8 although its score is 0.1 Mbps lower: they are within 10% of each other, so the lower ping wins. The client
laptop's own position was never recorded.

---

## The relay sits between two Wi-Fi hops

Too close to the router and the relay is far from you; too far and it barely hears the router. The app finds the
spot where the whole chain is fastest, by trying spots instead of guessing from signal bars.

```
                      you move this between spots P1…P10
                                     │
 ┌────────┐   Wi-Fi             ┌────┴─────────┐   hotspot link    ┌───────────────┐
 │ Router │ ─ ─ ─ ─ ─ ─ ─ ─ ─ ▶ │ Relay laptop │ ◀═══════════════▶ │ Client laptop │
 └────────┘   NOT measured      └──────────────┘   MEASURED        └───────────────┘
  fixed, home Wi-Fi              Windows hotspot    iperf3 + ping   runs the app
                                 192.168.137.1                     Windows or Linux
                                 runs iperf3 -s
```

Today the speed-test server runs on the relay itself, so the app times only the relay → client hop. That is why
every number is labelled "hotspot link". Measuring the router → relay hop too would need a server on the router's
side; that choice is still open.

---

## One session takes about 2 min 40 s per spot

**iperf3** is the speed test: like pouring water through a pipe for 20 seconds and timing it, with 4 pipes at once
and the first 2 seconds ignored as warm-up. **Ping** is the echo test: 10 shouts, timing each echo (RTT) and
counting the ones that never come back (packet loss). Each result is written as a new line in the log file straight
away, so a cancelled session keeps what it finished.

| Step | About | Running total |
|---|---|---|
| Connection check | 4.5 s | 0:05 |
| Upload 1, 2, 3 | 24.5 s each | 1:18 |
| Download 1, 2, 3 | 24.5 s each | 2:32 |
| Ping × 10 | 10 s | 2:42, then a beep |

Each 24.5 s run is 20 s of test, 2 s of warm-up and about 2.5 s of connecting and pausing.

---

## Six steps turn noisy numbers into a decision

| Step | What happens | File |
|---|---|---|
| Middle value | Upload and download each use the median of their runs, so one odd run can't skew them. | `ranker.py` |
| Weakest link | A spot's score is the slower of the two. A chain is as strong as its weakest link. | `ranker.py` |
| Rank, ties by ping | Spots are sorted by score. Within 10% of each other, the lower ping wins. | `ranker.py` |
| Learn the wobble | Wi-Fi changes by the hour. From repeated sessions the model learns how much a spot's score wobbles (sigma = 0.25). | `model.py`, `--train` |
| Re-run the race | It replays the contest 4,000 times with random wobble. How often a spot wins is its P(best); the spread gives the 80% range. | `model.py` |
| Say what's next | Leader at 95% or more: "Done: place the repeater at P1". Otherwise: measure the close rival (5% or more) with the fewest sessions. | `model.py` |

**Why P1 wins every re-run.** Single sessions overlap: P2's good days (up to 201) beat P1's bad ones (down to 161).
But P1's average over 22 sessions is so far ahead that it wins all 4,000 replays. When two spots are close, say 53%
against 46%, the app says "Too close to call" and asks for more sessions instead of picking one.

---

## Setup: once per laptop

### Relay laptop (Windows 10 or 11)

Needs a Wi-Fi card that supports Mobile Hotspot, and iperf3. It does not need Python or the app.

1. Get a Windows build of iperf3: run `winget search iperf3` and install the listed package, or unzip a build from
   iperf.fr.
2. Copy `start_server.bat` from the repo. Put it in the same folder as `iperf3.exe` if iperf3 isn't on PATH.
3. Allow the test and the ping through Windows Firewall. Run in a terminal opened as administrator:
   ```bat
   netsh advfirewall firewall add rule name="iperf3 5201" dir=in action=allow protocol=TCP localport=5201
   netsh advfirewall firewall add rule name="Ping in" dir=in action=allow protocol=icmpv4:8,any
   ```
4. In Settings › Network & internet › Mobile hotspot, turn **Power saving** off so the hotspot doesn't switch itself
   off between tests.

### Client laptop on Windows

1. Install Python 3.10+ from python.org. Tick "Add python.exe to PATH" and keep "tcl/tk" ticked.
2. Install iperf3 the same way as on the relay. The client runs it too.
3. Get the app:
   ```powershell
   git clone https://github.com/junuIZEE/Repeater-Griffin.git
   cd Repeater-Griffin
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```

### Client laptop on Linux

1. Install Python's Tk support, iperf3 and git.
   - Fedora: `sudo dnf install python3-tkinter iperf3 git`
   - Ubuntu or Debian: `sudo apt install python3-venv python3-tk iperf3 git` (if asked, don't start iperf3 as a
     daemon)
2. Get the app:
   ```bash
   git clone https://github.com/junuIZEE/Repeater-Griffin.git
   cd Repeater-Griffin
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```

> **Relay on Linux instead?** The relay only shares Wi-Fi and runs `iperf3 -s`, so the app doesn't care. Two
> catches: the Wi-Fi card must join the router and host a hotspot at the same time (`iw list`, "valid interface
> combinations"), and NetworkManager's hotspot usually sits at 10.42.0.1, so change the server IP in the app's Setup
> tab. The hotspot status panel only reads Windows.

---

## Using it: every test day

### On the relay

1. Connect it to the router's Wi-Fi and plug it into power.
2. Turn on Mobile Hotspot, sharing the Wi-Fi connection. Note the hotspot name and password.
3. Double-click `start_server.bat` and leave the window open.
4. The hotspot is normally 192.168.137.1. If unsure, run `ipconfig` and read the IPv4 address of the
   "Local Area Connection\*" adapter.

### On the client

1. Join the relay's hotspot Wi-Fi. Turn off auto-connect for the router's network, so the laptop doesn't hop back
   mid-test.
2. Open the dashboard.
   - Windows: double-click `start_dashboard.bat`
   - Linux: `.venv/bin/python src/main.py`
3. If the relay's address isn't 192.168.137.1, enter it in the **Setup** tab and click Save Config.

### In the dashboard

1. **Check connection.** A ping plus a 2-second speed probe. A tick means the relay's server answered.
2. **Place the repeater.** Carry the relay to the suggested spot (untested spots come first). The first time at a
   spot, fill in its distance, direction and walls from the router.
3. **Start Measurement.** Walk away; the laptop beeps after about 2 min 40 s. Cancel stops after the current step.
4. Read the result card, then repeat with the next suggestion. For a spot where the relay can't stay connected, use
   **Mark Unavailable / Disconnected**.

### When are you done?

- One round is all 10 spots, about 30–40 minutes with walking.
- Then follow the card: "Measure P2 next" means another session there, ideally at another time of day. Sessions
  spread over time are worth more than repeats back to back.
- "Done: place the repeater at P1" means it won at least 95% of the re-runs.
- Keep 20 s × 3 repetitions: the model learned its wobble from that method.
- New router, new house or new setup: click **New Session File…** in the Data file bar at the top and give
  it a name (e.g. `router2.csv`). The bar always shows which file you're recording to; **Open Data File…**
  switches back. After two rounds in a new place you can retrain with `--train`.

### The same from a terminal

```bash
python scripts/run_client.py --round        # walks P1..P10: move the relay, press Enter (s skip, q quit)
python scripts/run_client.py --position P3  # one session at one spot
python scripts/run_client.py --rank-only    # re-rank saved data, no measuring
python scripts/run_client.py --train        # retrain the model (needs 10+ repeat sessions)
```

On Linux, use `.venv/bin/python` in place of `python`, or activate the venv first.

### Showing recorded data (web dashboard)

No relay or iperf3 needed, so this is the one to use for a presentation.

1. Run `python scripts/web_dashboard.py`, or double-click `start_web_dashboard.bat` (Windows) or run
   `./start_web_dashboard.sh` (Linux). The browser opens `http://127.0.0.1:8765` with nothing loaded.
2. Click **Open CSV…** and pick a raw CSV, or **Load project data** for `data/raw/raw_measurements.csv`.
3. Read the result card, then the tabs: **Map** (router, client and spots by direction; log/true distance;
   drag to pan, scroll to zoom, click a spot), **Ranking**, **Charts**, **Details**.

Two files to try: `data/raw/raw_measurements.csv` (real sessions: P1 is decided, 100%) and
`data/sample/poor_network_measurements.csv` (generated from the real one with speeds cut to roughly a tenth
and higher RTT; there P6, north of the router, wins with 100%). The dashboard only reads:
it never writes to either file.

---

## When something goes wrong

| What you see | What to do |
|---|---|
| iperf3 is not installed on this laptop | Install iperf3 on the client, or set `iperf3.executable_path` in `config/settings.json`. |
| Cannot reach 192.168.137.1 | The client isn't on the relay's hotspot, the relay uses another address (check `ipconfig`), or its firewall blocks ping (add the rule above). |
| No iperf3 server at 192.168.137.1:5201 | Start `start_server.bat` on the relay and add the firewall rule for port 5201. |
| The iperf3 server … is busy | Another test is running against it. Wait a minute. |
| Hotspot panel says "not hosting" | Normal on the client: it only describes the PC it runs on. |
| A .bat file opens as text | You're on Linux, where .bat files don't run. Use the terminal command. |
| No trained model note | The ranking still works. Run `--train` after two rounds to add P(best) and ranges. |

---

## Where each idea lives

| Term | Plain meaning | File |
|---|---|---|
| Settings | Server IP, test length, repeats, list of spots | `config/settings.json`, `src/utils/config.py` |
| Spots | Distance, direction, walls and optional name of P1…P10 | `config/positions.json`, `src/utils/positions.py` |
| iperf3 server | The bucket catcher on the relay | `start_server.bat`, `scripts/run_server.py` |
| Throughput | Speed test: `-R` download, `-P 4` four pipes, `-O 2` skip warm-up | `src/measurement/throughput.py` |
| Ping, RTT, loss | Echo time and lost echoes | `src/measurement/latency.py`, `packet_loss.py` |
| Pre-check | Is the server there before we start? | `src/measurement/precheck.py` |
| Session | One full measurement at one spot | `src/measurement/runner.py` |
| Raw log | Every measurement ever, only ever added to | `data/raw/raw_measurements.csv`, `src/storage/csv_handler.py` |
| Score and rank | Slower of median up and down, sorted, ping breaks ties | `src/placement/ranker.py` |
| Model | How much a spot's score wobbles | `data/processed/placement_model.json` |
| P(best), range, guidance | The 4,000 replays and "measure next" advice | `src/placement/model.py` |
| Time left | Countdown during a session | `src/utils/eta.py` |
| Dashboard | Result card, three steps, tabs | `src/main.py`, `src/dashboard/app.py`, `components.py` |
| Charts | Bar charts and the router map | `src/dashboard/charts.py` → `results/graphs/` |
| Terminal version | `--round`, `--position`, `--rank-only`, `--train` | `scripts/run_client.py` |
| Hotspot status | Whether this PC hosts a hotspot (Windows only) | `src/hotspot/manager.py` |
| Ranking snapshots | Saved copies of past rankings | `data/processed/placement_summaries.csv` |
| Tests | 36 automatic checks | `tests/` |

Figures: the bundled sample data (1,407 rows, 201 sessions, 10 spots) and the shipped model (sigma 0.2465 from 198
successful sessions). Session time uses the default settings: 3 × 20 s each way, 2 s warm-up, 10 pings.
