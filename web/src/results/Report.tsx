import type { Results } from '../types'
import { Card, Stat, byType, clock, colour, people, plural, roadNames, show, tone } from '../ui'
import Alerts from './Alerts'
import Analytics from './Analytics'
import { TRAFFIC, plainEvent } from './insights'

export default function Report({ data, jobId, onWatch }: { data: Results; jobId: string; onWatch: (t: number) => void }) {
  const base = `/api/jobs/${jobId}`
  const o = data.overview, p = data.pedestrians
  const names = roadNames(data)
  const roads = data.approaches.filter(a => a.configured)
  const busiest = [...roads].sort((a, b) => b.average_queue - a.average_queue || b.vehicle_count - a.vehicle_count)[0]
  const agreed = data.decisions.filter(d => d.decision === 'approved').length

  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-4">
      <Card title="In short" aside={<a className="btn primary" href={`${base}/report.pdf`} download>Download PDF report</a>}>
        <p className="text-2xl leading-snug">
          In {clock(o.duration_s)} of video, {plural(o.vehicles, 'vehicle')} and {people(o.pedestrians)} were seen.
          {busiest && busiest.average_queue > 0 && ` ${busiest.name || busiest.id} had the most vehicles waiting.`}
          {data.events.length ? ` ${plural(data.events.length, 'moment')} ${data.events.length === 1 ? 'needs' : 'need'} checking.` : ' No dangerous moments were spotted.'}
        </p>
        <h3 className="mt-5 text-lg font-bold">What to do</h3>
        <ul className="mt-2 flex flex-col gap-3">{data.observations.map((x, i) => <li key={i} className="border-l-4 border-(--accent) pl-3"><div className="font-semibold">{x.intervention}</div><div className="text-sm muted">{x.finding}</div></li>)}</ul>
      </Card>

      {roads.length > 0 && <Card title="Each road">
        <div className="overflow-x-auto"><table>
          <thead><tr>{['Road', 'Traffic', 'Vehicles', 'Most waiting at once', 'Typical wait', 'Longest wait'].map(h => <th key={h}>{h}</th>)}</tr></thead>
          <tbody>{roads.map(a => <tr key={a.id}>
            <td><span className="flex items-center gap-2 font-semibold"><span aria-hidden className="size-3.5 rounded-sm" style={{ background: colour(a.id) }} />{names[a.id]}</span></td>
            <td>{TRAFFIC[a.condition] ?? a.condition}</td>
            <td>{a.vehicle_count}</td>
            <td>{a.peak_queue}</td>
            <td>{a.average_wait_s === null ? 'No waiting' : `${Math.round(a.average_wait_s)} s`}</td>
            <td>{a.longest_wait_s === null ? 'No waiting' : `${Math.round(a.longest_wait_s)} s`}</td>
          </tr>)}</tbody>
        </table></div>
      </Card>}

      <Card title="People">
        <div className="flex flex-wrap gap-x-12 gap-y-3">
          <Stat label="People seen" value={p.total} />
          <Stat label="Longest wait to cross" value={p.longest_wait_s === null ? null : `${Math.round(p.longest_wait_s)} s`} />
          <Stat label="Used a crossing" value={p.used_crossing} />
          <Stat label="Possible near misses" value={p.conflicts} note="Estimates" />
        </div>
      </Card>

      <Alerts data={data} base={base} names={names} />

      <Card><details>
        <summary className="text-lg font-bold">Full details: charts, tables and files</summary>
        <div className="mt-4 flex flex-col gap-6">
          <div className="flex flex-wrap items-center gap-2"><span>Spreadsheet files:</span>
            {[['approaches', 'Roads'], ['events', 'Alerts'], ['timeline', 'Timeline'], ['plan', 'Suggestions']].map(([k, l]) => <a key={k} className="btn" href={`${base}/export/${k}.csv`} download>{l} CSV</a>)}
          </div>
          {roads.length > 0 && <div className="overflow-x-auto"><h3 className="font-bold">Road measurements</h3><table>
            <thead><tr>{['Road', 'Vehicle types', 'Average waiting', 'Road occupied', 'Crossed stop line', 'Peak queue length'].map(h => <th key={h}>{h}</th>)}</tr></thead>
            <tbody>{roads.map(a => <tr key={a.id}><td>{names[a.id]}</td><td>{byType(a.by_type)}</td><td>{a.average_queue}</td><td>{Math.round(a.density * 100)}%</td><td>{show(a.throughput)}</td><td>{show(a.peak_queue_m, ' m')}</td></tr>)}</tbody>
          </table></div>}
          <div className="flex flex-wrap gap-x-12 gap-y-3">
            <Stat label="Walked outside crossings" value={p.outside_crossing} />
            <Stat label="Blocked crossing alerts" value={p.blocked_crossings} />
            <Stat label="Vehicle types" value={<span className="text-base">{byType(o.by_type) || 'None'}</span>} />
          </div>
          <Analytics data={data} />
          <div>
            <h3 className="font-bold">Where people spent time</h3>
            <div className="relative max-w-3xl">
              <img src={`${base}/files/heatmap.jpg`} alt="Camera view shaded where people spent time, with flagged moments" className="w-full" />
              {data.events.filter(e => e.category !== 'Long pedestrian wait').map(e => <span key={e.id} title={plainEvent(e)} className="absolute size-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white" style={{ left: `${e.point[0] * 100}%`, top: `${e.point[1] * 100}%`, background: tone(e.level) }} />)}
            </div>
            <p className="text-sm muted">Brighter means more time spent there, which is not the same as risk. Dots are flagged moments.</p>
          </div>
          {data.plan.length > 0 && <div>
            <h3 className="font-bold">All signal suggestions ({data.plan.length}){data.decisions.length > 0 && `, you agreed with ${agreed} of ${data.decisions.length} reviewed`}</h3>
            <p className="mb-2 text-sm muted">Each step uses what was seen when it began. Recorded traffic does not react to these suggestions.</p>
            <div className="max-h-96 overflow-auto"><table>
              <thead><tr><th>Time</th><th>Suggestion</th><th>Green</th><th>Why</th><th>Your view</th></tr></thead>
              <tbody>{data.plan.map(s => <tr key={s.index}><td><button className="btn" onClick={() => onWatch(s.start_s)}>{clock(s.start_s)}</button></td><td>{s.action}</td><td>{s.green_s ? `${s.green_s} s` : ''}</td><td className="min-w-64">{s.reasons.join('. ')}</td><td>{({ approved: 'Agreed', rejected: 'Disagreed' } as Record<string, string>)[data.decisions.find(d => d.step === s.index)?.decision ?? ''] ?? ''}</td></tr>)}</tbody>
            </table></div>
          </div>}
          <div>
            <h3 className="font-bold">What this video could not measure</h3>
            <ul className="list-disc pl-5">
              {data.dependencies.map(d => <li key={d}>{d}</li>)}
              {!data.meta.auto_rickshaw_supported && <li>The detection model has no auto-rickshaw class, so autos are missed or counted as another type.</li>}
              <li>Detection and tracking errors affect every number. Compare with a manual count before relying on them.</li>
            </ul>
            <p className="mt-2 muted">Roads or crossings wrong for this camera? Whoever installs the system can correct them once. <a className="underline" href={`#/configure/${data.job.video_id}/${jobId}`}>Adjust zones</a></p>
          </div>
        </div>
      </details></Card>
    </div>
  )
}
