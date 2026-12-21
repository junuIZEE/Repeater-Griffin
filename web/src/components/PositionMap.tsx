import { useEffect, useMemo, useRef, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Switch } from '@/components/ui/switch'
import type { Evaluation, Payload } from '@/types'
import { fmt } from '@/lib/guidance'

const W = 800
const H = 560

/** Top-down map: router at the centre, north up. Drag to pan, wheel to zoom. */
export function PositionMap({ data }: { data: Payload }) {
  const [logScale, setLogScale] = useState(true)
  const [view, setView] = useState({ x: 0, y: 0, k: 1 })
  const [selected, setSelected] = useState<string | null>(null)
  const drag = useRef<{ x: number; y: number } | null>(null)

  const evals = useMemo(() => {
    const m = new Map<string, Evaluation>()
    data.report?.ranked_positions.forEach((e) => m.set(e.candidate_position, e))
    return m
  }, [data])
  const bestId = data.report?.best_position?.candidate_position

  const { router, client, positions } = data.layout
  // Distances in metres relative to the router; log mode keeps the bearing and compresses the radius.
  const project = (x: number, y: number) => {
    const dx = x - router.x_m
    const dy = y - router.y_m
    const r = Math.hypot(dx, dy)
    const rr = logScale ? Math.log1p(r) : r
    return r === 0 ? { x: 0, y: 0, r: rr } : { x: (dx / r) * rr, y: (dy / r) * rr, r: rr }
  }
  const pts = [...positions.map((p) => project(p.x_m, p.y_m)), project(client.x_m, client.y_m)]
  const maxR = Math.max(1, ...pts.map((p) => p.r))
  const scale = (Math.min(W, H) / 2 - 50) / maxR
  const toSvg = (x: number, y: number) => {
    const p = project(x, y)
    return { x: W / 2 + p.x * scale, y: H / 2 - p.y * scale }
  }

  // Range rings at round metre values (drawn in the current scale).
  const ringsM = logScale ? [1, 2, 5, 10, 20] : [2, 4, 6, 8, 10, 12, 14, 16, 18, 20]
  const maxMetres = logScale ? Math.expm1(maxR) : maxR
  const rings = ringsM.filter((m) => m <= maxMetres * 1.05)

  const svgRef = useRef<SVGSVGElement>(null)
  // Native non-passive listener so zooming the map doesn't also scroll the page.
  useEffect(() => {
    const el = svgRef.current
    if (!el) return
    const onWheel = (e: WheelEvent) => {
      e.preventDefault()
      setView((v) => ({ ...v, k: Math.min(8, Math.max(0.3, v.k * (e.deltaY < 0 ? 1.15 : 1 / 1.15))) }))
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [])
  const sel = positions.find((p) => p.position_id === selected)
  const selEval = selected ? evals.get(selected) : undefined
  const scores = [...evals.values()].map((e) => e.score_mbps ?? 0)
  const maxScore = Math.max(1, ...scores)

  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_280px]">
      <div className="relative overflow-hidden border-0 bg-[var(--paper)]">
        <div className="absolute left-3 top-3 z-10 flex items-center gap-2 bg-[var(--putty)] px-3 py-2 label">
          <Switch checked={logScale} onCheckedChange={setLogScale} id="log" />
          <label htmlFor="log">Log distance</label>
          <Button size="sm" variant="outline" onClick={() => setView({ x: 0, y: 0, k: 1 })}>Reset view</Button>
        </div>
        <div className="absolute bottom-3 left-3 z-10 bg-[var(--putty)] px-3 py-1 label text-muted-foreground">
          Drag to pan · scroll to zoom · click a position · N is up
        </div>
        <svg
          viewBox={`0 0 ${W} ${H}`}
          className="h-[560px] w-full cursor-grab touch-none select-none active:cursor-grabbing"
          ref={svgRef}
          onPointerDown={(e) => { drag.current = { x: e.clientX, y: e.clientY }; (e.target as Element).setPointerCapture?.(e.pointerId) }}
          onPointerMove={(e) => {
            if (!drag.current) return
            const rect = e.currentTarget.getBoundingClientRect()
            const f = W / rect.width
            setView((v) => ({ ...v, x: v.x + (e.clientX - drag.current!.x) * f, y: v.y + (e.clientY - drag.current!.y) * f }))
            drag.current = { x: e.clientX, y: e.clientY }
          }}
          onPointerUp={() => { drag.current = null }}
        >
          <g transform={`translate(${view.x + W / 2} ${view.y + H / 2}) scale(${view.k}) translate(${-W / 2} ${-H / 2})`}>
            {rings.map((m) => {
              const r = (logScale ? Math.log1p(m) : m) * scale
              return (
                <g key={m}>
                  <circle cx={W / 2} cy={H / 2} r={r} fill="none" className="stroke-border" strokeDasharray="4 4" />
                  <text x={W / 2 + r + 3} y={H / 2 - 3} fontSize={10} className="fill-muted-foreground">{m} m</text>
                </g>
              )
            })}
            <text x={W / 2} y={18} textAnchor="middle" fontSize={12} className="fill-muted-foreground">N</text>

            {/* Path to the client from the best spot: router → repeater → client */}
            {positions.map((p) => {
              const a = toSvg(router.x_m, router.y_m)
              const b = toSvg(p.x_m, p.y_m)
              const isBest = p.position_id === bestId
              return <line key={`l${p.position_id}`} x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke={isBest ? 'var(--ink)' : '#c8c8c1'} strokeWidth={isBest ? 3 : 1} />
            })}
            {bestId && (() => {
              const bp = positions.find((p) => p.position_id === bestId)
              if (!bp) return null
              const b = toSvg(bp.x_m, bp.y_m)
              const c = toSvg(client.x_m, client.y_m)
              return <line x1={b.x} y1={b.y} x2={c.x} y2={c.y} stroke="var(--ink)" strokeWidth={3} strokeDasharray="6 4" />
            })()}

            {positions.map((p) => {
              const { x, y } = toSvg(p.x_m, p.y_m)
              const e = evals.get(p.position_id)
              const tested = e?.score_mbps != null
              const isBest = p.position_id === bestId
              const r = tested ? 9 + 11 * ((e!.score_mbps ?? 0) / maxScore) : 8
              return (
                <g key={p.position_id} onClick={() => setSelected(p.position_id)} className="cursor-pointer" onPointerDown={(ev) => ev.stopPropagation()}>
                  <circle cx={x} cy={y} r={r}
                    fill={isBest ? 'var(--lemon)' : tested ? 'var(--ink)' : 'var(--paper)'} stroke="var(--ink)"
                    strokeWidth={selected === p.position_id ? 3 : 1.5} strokeDasharray={tested ? undefined : '3 2'} />
                  <text x={x} y={y + 4} textAnchor="middle" fontSize={10} fontWeight={600} fill={isBest || !tested ? 'var(--ink)' : 'var(--paper)'} fontFamily="var(--font-mono)" className="pointer-events-none">{p.position_id}</text>
                  {e?.rank != null && <text x={x} y={y - r - 4} textAnchor="middle" fontSize={10} className="pointer-events-none fill-foreground">#{e.rank}</text>}
                </g>
              )
            })}

            {(() => {
              const r = toSvg(router.x_m, router.y_m)
              const c = toSvg(client.x_m, client.y_m)
              return (
                <>
                  <rect x={r.x - 11} y={r.y - 11} width={22} height={22} fill="var(--paper)" stroke="var(--ink)" strokeWidth={3} />
                  <text x={r.x + 16} y={r.y + 4} textAnchor="start" fontSize={11} fontWeight={600} className="fill-foreground">Router</text>
                  <polygon points={`${c.x},${c.y - 12} ${c.x + 12},${c.y + 9} ${c.x - 12},${c.y + 9}`} fill="var(--paper)" stroke="var(--ink)" strokeWidth={3} />
                  <text x={c.x + 16} y={c.y + 4} textAnchor="start" fontSize={11} fontWeight={600} className="fill-foreground">Client</text>
                </>
              )
            })()}
          </g>
        </svg>
      </div>

      <div className="space-y-3 text-sm">
        <div className="bg-[var(--paper)] p-4">
          <div className="label mb-3">Legend</div>
          <div className="space-y-1 text-muted-foreground">
            <div><span className="mr-2 inline-block size-3 border-2 border-[var(--ink)]" />Router (origin)</div>
            <div><span className="mr-2 inline-block size-3 rounded-full border border-[var(--ink)] bg-[var(--lemon)]" />Recommended spot</div>
            <div><span className="mr-2 inline-block size-3 rounded-full bg-[var(--ink)]" />Tested spot (size = bottleneck)</div>
            <div><span className="mr-2 inline-block size-3 rounded-full border border-dashed border-muted-foreground" />Not tested</div>
            <div><span className="mr-2 inline-block size-3 bg-[var(--ink)] [clip-path:polygon(50%_0,100%_100%,0_100%)]" />Client laptop</div>
          </div>
        </div>
        <div className="bg-[var(--ink)] p-4 text-[var(--paper)]">
          {sel ? (
            <>
              <div className="heading mb-3 text-3xl">{sel.position_id}{sel.name ? ` (${sel.name})` : ''}</div>
              <dl className="grid grid-cols-2 gap-y-1 opacity-85">
                <dt>From router</dt><dd>{fmt(sel.distance_to_router_m)} m {sel.direction}</dd>
                <dt>To client</dt><dd>{fmt(sel.distance_to_client_m)} m</dd>
                <dt>Walls (R / C)</dt><dd>{sel.walls_to_router} / {sel.walls_to_client}</dd>
                <dt>Rank</dt><dd>{selEval?.rank ?? '–'}</dd>
                <dt>Bottleneck</dt><dd>{fmt(selEval?.score_mbps)} Mbps</dd>
                <dt>Up / Down</dt><dd>{fmt(selEval?.median_upload_mbps, 0)} / {fmt(selEval?.median_download_mbps, 0)}</dd>
                <dt>RTT</dt><dd>{fmt(selEval?.median_rtt_ms, 2)} ms</dd>
                <dt>P(best)</dt><dd>{selEval?.p_best != null ? `${Math.round(selEval.p_best * 100)}%` : '–'}</dd>
                <dt>Sessions</dt><dd>{selEval?.session_count ?? 0}</dd>
              </dl>
            </>
          ) : (
            <div className="opacity-75">Click a position on the map to see its numbers.</div>
          )}
        </div>
      </div>
    </div>
  )
}
