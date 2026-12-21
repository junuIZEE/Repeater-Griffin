import { useRef, useState } from 'react'
import { Bar, BarChart, CartesianGrid, Cell, ErrorBar, XAxis, YAxis } from 'recharts'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { ChartContainer, ChartLegend, ChartLegendContent, ChartTooltip, ChartTooltipContent, type ChartConfig } from '@/components/ui/chart'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { PositionMap } from '@/components/PositionMap'
import { fmt, headline, nextStep } from '@/lib/guidance'
import type { Payload } from '@/types'

const upDownConfig = {
  up: { label: 'Median upload', color: 'var(--chart-1)' },
  down: { label: 'Median download', color: 'var(--chart-2)' },
} satisfies ChartConfig
const scoreConfig = { score: { label: 'Bottleneck (Mbps)', color: 'var(--chart-1)' } } satisfies ChartConfig
const rttConfig = { rtt: { label: 'Median RTT (ms)', color: 'var(--chart-3)' } } satisfies ChartConfig

export default function App() {
  const [data, setData] = useState<Payload | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)

  const handle = async (res: Promise<Response>) => {
    setLoading(true)
    setError(null)
    try {
      const r = await res
      const json = (await r.json()) as Payload
      if (!r.ok || json.error) throw new Error(json.error ?? `HTTP ${r.status}`)
      setData(json)
      if (!json.report) setError(`No usable measurement rows in ${json.source}. Is it a Repeater Griffin raw CSV?`)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setLoading(false)
    }
  }
  const loadDefault = () => handle(fetch('/api/report'))
  const upload = (f: File) =>
    handle(fetch('/api/upload', { method: 'POST', body: f, headers: { 'X-Filename': f.name, 'Content-Type': 'text/csv' } }))

  const report = data?.report
  const ranked = report?.ranked_positions ?? []
  const tested = ranked.filter((e) => e.score_mbps != null)
  const h = report ? headline(report) : null
  const leader = h?.pos ? ranked.find((e) => e.candidate_position === h.pos) : undefined
  const step = report ? nextStep(report) : null

  const chartRows = tested.map((e) => ({
    pos: e.candidate_position,
    up: e.median_upload_mbps ?? 0,
    down: e.median_download_mbps ?? 0,
    score: e.score_mbps ?? 0,
    rtt: e.median_rtt_ms ?? 0,
    range: e.predicted_low_mbps != null && e.predicted_high_mbps != null
      ? [(e.score_mbps ?? 0) - e.predicted_low_mbps, e.predicted_high_mbps - (e.score_mbps ?? 0)]
      : [0, 0],
  }))

  return (
    <div className="mx-auto max-w-7xl space-y-6 p-6">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="label mb-2">Router → Relay → Client</p>
          <h1 className="heading text-6xl">Repeater Griffin</h1>
          <p className="label mt-3 text-muted-foreground">Performance-guided Wi-Fi repeater placement · hotspot link</p>
        </div>
        <div className="flex items-center gap-2">
          {data && (
            <span className="label text-muted-foreground">
              {data.source} · {data.record_count} rows{data.model ? ` · model σ = ${data.model.sigma}` : ' · no trained model'}
            </span>
          )}
          <input ref={fileRef} type="file" accept=".csv,text/csv" className="hidden"
            onChange={(e) => { const f = e.target.files?.[0]; if (f) upload(f); e.target.value = '' }} />
          <Button variant="outline" onClick={() => fileRef.current?.click()} disabled={loading}>Open CSV…</Button>
          <Button onClick={loadDefault} disabled={loading}>{loading ? 'Ranking…' : 'Load project data'}</Button>
        </div>
      </header>

      {error && <Card className="bg-[var(--ink)]"><CardContent className="pt-6 text-[var(--lemon)]">{error}</CardContent></Card>}

      {!data && !loading && (
        <Card>
          <CardHeader>
            <CardTitle className="heading text-4xl">No data loaded</CardTitle>
            <CardDescription className="text-base">
              Choose <b>Open CSV…</b> to rank a recorded measurement file, or <b>Load project data</b> for data/raw/raw_measurements.csv.
            </CardDescription>
          </CardHeader>
        </Card>
      )}

      {report && h && (
        <Card className={h.decided ? 'bg-[var(--lemon)]' : ''}>
          <CardHeader>
            <CardDescription className="label text-foreground">{h.title}</CardDescription>
            <CardTitle className="heading flex flex-wrap items-center gap-4 text-7xl">
              {h.pos ?? '–'}
              {h.decided && <Badge className="label rounded-none bg-[var(--ink)] text-[var(--paper)]">Decided</Badge>}
              {!h.decided && h.pos && <Badge className="label rounded-none border border-[var(--ink)] bg-transparent text-[var(--ink)]">Not decided</Badge>}
            </CardTitle>
          </CardHeader>
          <CardContent className="grid gap-4 sm:grid-cols-4">
            <Stat label="Bottleneck (median)" value={`${fmt(leader?.score_mbps)} Mbps`} />
            <Stat label="P(best)" value={leader?.p_best != null ? `${Math.round(leader.p_best * 100)}%` : '–'} />
            <Stat label="80% range, next session" value={leader?.predicted_low_mbps != null ? `${fmt(leader.predicted_low_mbps, 0)}–${fmt(leader.predicted_high_mbps, 0)} Mbps` : '–'} />
            <Stat label="Sessions measured" value={String(leader?.session_count ?? 0)} />
            {step && <p className="sm:col-span-4 heading text-xl">{step}</p>}
          </CardContent>
        </Card>
      )}

      {data && (
        <Tabs defaultValue="map">
          <TabsList>
            <TabsTrigger value="map">Map</TabsTrigger>
            <TabsTrigger value="ranking">Ranking</TabsTrigger>
            <TabsTrigger value="charts">Charts</TabsTrigger>
            <TabsTrigger value="details">Details</TabsTrigger>
          </TabsList>

          <TabsContent value="map"><PositionMap data={data} /></TabsContent>

          <TabsContent value="ranking">
            <Card>
              <CardContent className="pt-6">
                <Table>
                  <TableHeader>
                    <TableRow>
                      {['Rank', 'Position', 'Sessions', 'Med Up', 'Med Down', 'Bottleneck', 'P(best)', '80% range', 'RTT (ms)', 'Notes'].map((c) => <TableHead key={c}>{c}</TableHead>)}
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {ranked.map((e) => (
                      <TableRow key={e.candidate_position} className={e.candidate_position === h?.pos ? 'bg-[var(--lemon)] hover:bg-[var(--lemon)]' : ''}>
                        <TableCell>{e.rank ?? '–'}</TableCell>
                        <TableCell className="font-medium">{e.candidate_position}</TableCell>
                        <TableCell>{e.session_count}</TableCell>
                        <TableCell>{fmt(e.median_upload_mbps)}</TableCell>
                        <TableCell>{fmt(e.median_download_mbps)}</TableCell>
                        <TableCell className="font-medium">{fmt(e.score_mbps)}</TableCell>
                        <TableCell>{e.p_best != null ? `${Math.round(e.p_best * 100)}%` : '–'}</TableCell>
                        <TableCell>{e.predicted_low_mbps != null ? `${fmt(e.predicted_low_mbps, 0)}–${fmt(e.predicted_high_mbps, 0)}` : '–'}</TableCell>
                        <TableCell>{fmt(e.median_rtt_ms, 2)}</TableCell>
                        <TableCell className="max-w-64 whitespace-normal text-xs text-muted-foreground">
                          {[e.tie_broken_by_rtt ? 'Tie broken by RTT' : '', e.status !== 'available' ? e.status : '', e.notes].filter(Boolean).join(' · ')}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </CardContent>
            </Card>
          </TabsContent>

          <TabsContent value="charts" className="grid gap-4 lg:grid-cols-2">
            <ChartCard title="Bottleneck per position" desc="min(upload, download) median, whiskers = 80% range for the next session">
              <ChartContainer config={scoreConfig} className="h-72 w-full">
                <BarChart data={[...chartRows].sort((a, b) => b.score - a.score)}>
                  <CartesianGrid vertical={false} />
                  <XAxis dataKey="pos" tickLine={false} axisLine={false} />
                  <YAxis tickLine={false} axisLine={false} />
                  <ChartTooltip content={<ChartTooltipContent />} />
                  <Bar dataKey="score" fill="var(--color-score)" radius={4}>
                    {[...chartRows].sort((a, b) => b.score - a.score).map((r) => (
                      <Cell key={r.pos} fill={r.pos === h?.pos ? 'var(--lemon)' : 'var(--ink)'} stroke="var(--ink)" strokeWidth={2} />
                    ))}
                    <ErrorBar dataKey="range" width={6} strokeWidth={1.5} stroke="var(--ink)" />
                  </Bar>
                </BarChart>
              </ChartContainer>
            </ChartCard>
            <ChartCard title="Upload vs download" desc="Median Mbps on the hotspot link">
              <ChartContainer config={upDownConfig} className="h-72 w-full">
                <BarChart data={chartRows}>
                  <CartesianGrid vertical={false} />
                  <XAxis dataKey="pos" tickLine={false} axisLine={false} />
                  <YAxis tickLine={false} axisLine={false} />
                  <ChartTooltip content={<ChartTooltipContent />} />
                  <ChartLegend content={<ChartLegendContent />} />
                  <Bar dataKey="up" fill="var(--color-up)" radius={4} />
                  <Bar dataKey="down" fill="var(--color-down)" radius={4} />
                </BarChart>
              </ChartContainer>
            </ChartCard>
            <ChartCard title="Round-trip time" desc="Median ping RTT (lower is better; breaks ties within 10%)">
              <ChartContainer config={rttConfig} className="h-72 w-full">
                <BarChart data={chartRows}>
                  <CartesianGrid vertical={false} />
                  <XAxis dataKey="pos" tickLine={false} axisLine={false} />
                  <YAxis tickLine={false} axisLine={false} />
                  <ChartTooltip content={<ChartTooltipContent />} />
                  <Bar dataKey="rtt" fill="var(--color-rtt)" radius={4} />
                </BarChart>
              </ChartContainer>
            </ChartCard>
          </TabsContent>

          <TabsContent value="details">
            <Card>
              <CardHeader><CardTitle className="heading text-2xl">Full recommendation</CardTitle></CardHeader>
              <CardContent className="text-sm leading-relaxed text-muted-foreground">{report?.recommendation_text ?? 'No usable rows in this CSV.'}</CardContent>
            </Card>
          </TabsContent>
        </Tabs>
      )}
    </div>
  )
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="label opacity-75">{label}</div>
      <div className="mt-1 text-3xl font-bold tracking-tight">{value}</div>
    </div>
  )
}

function ChartCard({ title, desc, children }: { title: string; desc: string; children: React.ReactNode }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="heading text-2xl">{title}</CardTitle>
        <CardDescription className="label">{desc}</CardDescription>
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  )
}
