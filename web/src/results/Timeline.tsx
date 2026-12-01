import { useState, type KeyboardEvent, type MouseEvent } from 'react'
import type { Letter, Results } from '../types'
import { clock, colour, roadNames, tone } from '../ui'
import { snapshotAt } from './insights'

/** The whole clip at a glance: queue on each road, people, and flagged events. Click to jump. */
export default function Timeline({ data, time, onSeek }: { data: Results; time: number; onSeek: (t: number) => void }) {
  const [hover, setHover] = useState<number | null>(null)
  const names = roadNames(data)
  const duration = Math.max(data.overview.duration_s, 1)
  const roads = Object.keys(names) as Letter[]
  const peakQueue = Math.max(4, ...data.live.flatMap(s => roads.map(l => s.approaches[l]?.queue ?? 0)))
  const lanes = [
    ...(roads.length
      ? roads.map(l => ({ key: l as string, name: names[l]!, unit: 'waiting', fill: colour(l), max: peakQueue, values: data.live.map(s => s.approaches[l]?.queue ?? 0) }))
      : [{ key: 'v', name: 'Vehicles', unit: 'in view', fill: 'var(--a)', max: Math.max(4, ...data.live.map(s => s.vehicles)), values: data.live.map(s => s.vehicles) }]),
    { key: 'p', name: 'People', unit: 'in view', fill: 'var(--muted)', max: Math.max(4, ...data.live.map(s => s.total_pedestrians)), values: data.live.map(s => s.total_pedestrians) },
  ]
  const position = (e: MouseEvent) => {
    const box = e.currentTarget.getBoundingClientRect()
    return Math.min(1, Math.max(0, (e.clientX - box.left) / box.width)) * duration
  }
  const key = (e: KeyboardEvent) => {
    const step = e.key === 'ArrowRight' ? 5 : e.key === 'ArrowLeft' ? -5 : 0
    if (step) { e.preventDefault(); onSeek(Math.min(duration, Math.max(0, time + step))) }
  }
  const shown = snapshotAt(data.live, hover ?? time)
  const index = Math.max(0, data.live.indexOf(shown))
  return (
    <div>
      <h3 className="font-bold">The whole video at a glance</h3>
      <p className="mb-2 text-sm muted">{hover === null ? 'Taller means more vehicles waiting. Click anywhere to jump there.' : `At ${clock(hover)}`}</p>
      <div className="grid grid-cols-[minmax(90px,150px)_minmax(0,1fr)] gap-x-3">
        <div className="flex flex-col gap-1 text-sm">
          <div className="flex h-5 items-center muted">Alerts</div>
          {lanes.map(l => <div key={l.key} className="flex h-9 items-center justify-between gap-2">
            <span className="flex min-w-0 items-center gap-2"><span aria-hidden className="size-2.5 shrink-0 rounded-sm" style={{ background: l.fill }} /><span className="truncate">{l.name}</span></span>
            <span className="tabular-nums" title={l.unit}>{l.values[index]}</span>
          </div>)}
        </div>
        <div className="relative cursor-pointer" role="slider" tabIndex={0} aria-label="Position in video" aria-valuemin={0} aria-valuemax={Math.round(duration)} aria-valuenow={Math.round(time)} aria-valuetext={clock(time)}
          onClick={e => onSeek(position(e))} onMouseMove={e => setHover(position(e))} onMouseLeave={() => setHover(null)} onKeyDown={key}>
          <div className="relative h-5">
            {data.events.map(e => <button key={e.id} title={`${clock(e.t)} ${e.level}: ${e.category}`} aria-label={`${clock(e.t)} ${e.category}`}
              className="absolute top-0.5 h-3.5 w-2 -translate-x-1/2 cursor-pointer rounded-sm" style={{ left: `${e.t / duration * 100}%`, background: tone(e.level) }}
              onClick={x => { x.stopPropagation(); onSeek(Math.max(0, e.t - 1.5)) }} />)}
          </div>
          <div className="flex flex-col gap-1">
            {lanes.map(l => <svg key={l.key} viewBox={`0 0 ${duration} 36`} preserveAspectRatio="none" className="block h-9 w-full rounded-sm bg-(--bg)" aria-hidden>
              <path fill={l.fill} d={`M0 36 ${data.live.map((s, i) => {
                const y = 36 - l.values[i] / l.max * 34, end = data.live[i + 1]?.t ?? duration
                return `L${s.t} ${y} L${end} ${y}`
              }).join(' ')} L${duration} 36 Z`} />
            </svg>)}
          </div>
          <div className="pointer-events-none absolute inset-y-0 w-[2px] bg-(--ink)" style={{ left: `${Math.min(100, time / duration * 100)}%` }} />
          {hover !== null && <div className="pointer-events-none absolute inset-y-0 w-px bg-(--muted)" style={{ left: `${hover / duration * 100}%` }} />}
        </div>
        <div />
        <div className="flex justify-between text-xs muted tabular-nums"><span>00:00</span><span>{clock(duration)}</span></div>
      </div>
    </div>
  )
}
