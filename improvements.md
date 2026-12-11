# Improvements

What the analysis of the sample data (1,407 rows, 201 sessions, 10 positions, 20 days) says should change next,
most important first. The core prediction logic (`src/placement/model.py`) is done; these items are outside it.
Figures below come from a one-off analysis of `data/raw/raw_measurements.csv`, not from app code.

## 1. The measurements may not cover the path the app claims to optimise

Every row in `data/raw/raw_measurements.csv` targets `192.168.137.1` for both iperf3 and ping. That is the
default address of the Windows Mobile Hotspot host, i.e. the repeater laptop itself. If that is where the iperf3
server ran, only the repeater → client hop was measured, not router → repeater → client as the README and
`docs/architecture.md` describe. Moving the repeater changes both hops, so the upstream hop is never tested.

- Run the iperf3 server on a wired machine on the router's LAN and point `iperf3.server_ip` and `ping.target` at it.
- Optionally keep a second test to `192.168.137.1` so the app can tell which hop is the bottleneck.
- Cheap guard: warn when `server_ip` is inside `192.168.137.0/24`.

## 2. Spend measurement time on more sessions, not repetitions inside one session

Runs inside one session share its radio conditions. Variance components of ln(throughput):

| | upload | download |
|---|---|---|
| run-to-run SD inside a session | 0.13 | 0.14 |
| session-to-session SD | 0.23 | 0.24 |
| variance of a position estimate: 1 session × 3 reps | 0.058 | 0.064 |
| 1 session × 1 rep | 0.068 | 0.077 |
| 3 sessions × 1 rep (same iperf3 time as 1 × 3) | 0.023 | 0.026 |

Three back-to-back repetitions (≈150 s per position) cut the variance by only ~15% compared with one run. The
same time spread over three separate rounds cuts it by ~60%. Suggested protocol: `repetitions` 1–2, then re-measure
in later rounds only the positions the model reports as "too close to call".

## 3. Reliability is not scored

Failed sessions (`connection_failed` / `unreachable`: P9 1 of 20, P10 2 of 22) are silently dropped: the position
stays `available` and is ranked by its successful runs only. A spot that connects 1 time in 10 would be ranked by
that one success. Fix: availability = successful sessions / sessions, smoothed toward the global rate
(sample: 198/201 = 98.5%), and rank by availability × bottleneck. The sample has too few failures to calibrate the
smoothing, so this needs more data.

## 4. Predicting untested spots needs different data

Floorplan geometry was tested as a predictor of ln(bottleneck) with leave-one-position-out validation (RMSE in ln Mbps):

| Model | RMSE |
|---|---|
| Global mean (baseline) | 0.76 |
| Inverse-distance weighting | 0.68 |
| Gaussian process (length scale 2–8 m) | 0.67–0.69 |
| Linear on x, y | 0.77 |
| Linear on ln(distance), bearing | 0.88 |

So geometry predicts barely better than the average (≈60% typical error), and the app does not predict
untested spots. Why:

- Only 10 points, 2.6–7.8 m apart, and the field is not monotone: P7 at 5.2 m N gives 27 Mbps while P8 at 7.8 m N
  gives 48. P1 at 5.2 m S gives 222 while P4 at 5.1 m SE gives 48.
- Walls are constant in `config/positions.json` (0 to router, 1 to client), so their effect cannot be learned.
- The client coordinate `(0, 12)` is the code's default and probably a placeholder. The data contradicts it:
  positions nearer that point are worse.

To enable it:

1. Record the real client location and the walls at each position.
2. Measure a denser grid (≈1–1.5 m spacing).
3. Log each hop's link quality (`netsh wlan show interfaces` on both laptops gives signal % and receive/transmit rate).
4. Fit a Gaussian process (kriging) map, and keep it only if leave-one-position-out validation clearly beats the baseline.

## 5. Quick ping-only survey: evaluated and rejected for now

Averaged over ~20 sessions, a position's median RTT tracks ln(bottleneck) closely (r = −0.88, leave-one-position-out
RMSE 0.40). But one 10-ping test is too noisy:

- Choosing the lowest-RTT spot finds the true best only 23% of the time, against 81% for one full iperf3 round.
- "Ping every spot, then fully test the top k" needs k = 5 (≈14 min) to reach 67%, against 82% for testing all 10 (≈25 min).

Worth revisiting with longer ping runs or short (5 s) iperf3 probes, but that needs new validation data.

## 6. Model refinements

- **Day effects.** Day-to-day swings of ±10–25% are counted inside sigma. That makes single-round P(best) slightly
  conservative: across resampled rounds the model's average P(best) for its pick is 0.76, and the pick is right 81%
  of the time. A round/day term would sharpen it.
- **Manual retraining.** Retraining only happens through `scripts/run_client.py --train`, and the dashboard has no
  train button. Retrain automatically once the raw CSV has enough repeated sessions.
- **Archiving.** "Archive & Start Fresh" archives the CSVs but keeps `placement_model.json`. That is intended (a fresh
  single-round campaign still gets calibrated P(best)), but retrain once the new setup has repeated sessions.

## 7. App and UX (out of scope for this pass)

- The dashboard shows the prediction only in the recommendation banner. The table could add P(best) and 80% range
  columns, and the charts could draw the ranges as error bars.
- `placement_summaries.csv` has a fixed append-only schema, so P(best) and the ranges are not persisted. Every
  dashboard reload, including at startup, also appends another full snapshot.
- Every CLI run also checks hotspot status through PowerShell. Skip it for `--rank-only`.
- There are no tests for the measurement runner, dashboard, or hotspot manager (Windows-only).
