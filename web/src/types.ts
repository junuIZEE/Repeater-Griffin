// Mirrors the JSON from scripts/web_dashboard.py (dataclasses.asdict of the Python report/layout).
export interface Evaluation {
  candidate_position: string
  is_available: boolean
  rank: number | null
  median_upload_mbps: number | null
  median_download_mbps: number | null
  score_mbps: number | null
  median_rtt_ms: number | null
  median_packet_loss_pct: number | null
  upload_run_count: number
  download_run_count: number
  tie_broken_by_rtt: boolean
  status: string
  notes: string
  distance_from_router_m: number | null
  direction_from_router: string
  walls_to_router: number | null
  session_count: number
  p_best: number | null
  predicted_low_mbps: number | null
  predicted_high_mbps: number | null
}

export interface Report {
  ranked_positions: Evaluation[]
  best_position: Evaluation | null
  tested_positions: string[]
  tie_threshold_pct: number
  recommendation_text: string
}

export interface NodePoint { x_m: number; y_m: number; label: string }

export interface Geometry {
  position_id: string
  x_m: number
  y_m: number
  direction: string
  walls_to_router: number
  walls_to_client: number
  label: string
  distance_to_router_m: number
  distance_to_client_m: number
  name: string
}

export interface Payload {
  source: string
  record_count: number
  model: { sigma: number } | null
  report: Report | null
  layout: { router: NodePoint; client: NodePoint; positions: Geometry[] }
  error?: string
}
