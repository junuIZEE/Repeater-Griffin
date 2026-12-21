import type { Report } from '@/types'

const DONE = 0.95

/** Headline for the result card. Same rule as placement.model.next_step: only "best" at P(best) >= 95%. */
export function headline(report: Report): { title: string; pos: string | null; decided: boolean } {
  const ranked = report.ranked_positions.filter((e) => e.rank != null)
  if (!ranked.length) return { title: 'No usable measurements yet', pos: null, decided: false }
  const hasModel = ranked.some((e) => e.p_best != null)
  if (!hasModel) return { title: 'Top-ranked so far', pos: ranked[0].candidate_position, decided: false }
  const leader = [...ranked].sort((a, b) => (b.p_best ?? 0) - (a.p_best ?? 0))[0]
  const decided = (leader.p_best ?? 0) >= DONE
  return { title: decided ? 'Place the repeater at' : 'Not decided yet. Leading:', pos: leader.candidate_position, decided }
}

/** The "Done: …" / "Measure X next." sentence the Python model appends to the recommendation. */
export function nextStep(report: Report): string | null {
  const m = report.recommendation_text.match(/(Done: [^.]*\.|Measure [^.]*\.)\s*$/)
  return m ? m[1] : null
}

export const fmt = (v: number | null | undefined, d = 1) => (v == null ? '–' : v.toFixed(d))
