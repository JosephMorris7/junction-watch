import { useEffect, useMemo, useState, type MouseEvent } from 'react'
import { api } from '../api'
import { go } from '../App'
import type { Approach, Config, Direction, Job, Letter, Plan, Point, Results, Video, Zone } from '../types'
import { Card, Message, clock } from '../ui'

const LETTERS: Letter[] = ['A', 'B', 'C', 'D']
const PAIRS: [Letter, Letter][] = [['A', 'B'], ['A', 'C'], ['A', 'D'], ['B', 'C'], ['B', 'D'], ['C', 'D']]
type Layer = 'region' | 'queue' | 'stop_line' | 'entry' | 'exit'
const LAYERS: [Layer, string, string][] = [
  ['region', 'Detection region', '#50bee6'], ['queue', 'Queue region', '#ffa500'], ['stop_line', 'Stop line (2 points)', '#ff3030'],
  ['entry', 'Entry region', '#5ad25a'], ['exit', 'Exit region', '#c8e000']]
type Group = 'crossings' | 'waiting_zones' | 'conflict_zones'
const GROUPS: [Group, string, string, string][] = [
  ['crossings', 'Crossings', 'X', '#ffffff'], ['waiting_zones', 'Waiting zones', 'W', '#ffe600'], ['conflict_zones', 'Conflict zones', 'K', '#ff69b4']]
type Tool =
  | { kind: 'approach'; id: Letter; layer: Layer } | { kind: 'zone'; group: Group; id: string }
  | { kind: 'calibration' } | { kind: 'signal'; id: Letter }

const blank = (id: Letter): Approach => ({ id, name: '', direction: null, region: null, queue: null, stop_line: null, entry: null, exit: null })
const defaultPlan: Plan = {
  phases: [], compatible_pairs: [], min_green_s: 10, max_green_s: 60, amber_s: 4, all_red_s: 2, walk_s: 7,
  walking_speed_mps: 1, default_crossing_m: 15, ped_max_wait_s: 60, vehicle_max_red_s: 120, headway_s: 2,
}
const empty = (): Config => ({ approaches: LETTERS.map(blank), crossings: [], waiting_zones: [], conflict_zones: [], signals: [], calibration: null, plan: defaultPlan })
const TIMINGS: [keyof Plan, string][] = [
  ['min_green_s', 'Minimum green (s)'], ['max_green_s', 'Maximum green (s)'], ['amber_s', 'Amber (s)'], ['all_red_s', 'All-red (s)'],
  ['walk_s', 'Pedestrian walk (s)'], ['walking_speed_mps', 'Walking speed (m/s)'], ['default_crossing_m', 'Assumed crossing length (m)'],
  ['ped_max_wait_s', 'Pedestrian wait limit (s)'], ['vehicle_max_red_s', 'Vehicle red limit (s)'], ['headway_s', 'Seconds per queued vehicle']]

/** Fill in the four approach slots when loading a saved layout. */
const withAllApproaches = (c: Config): Config => ({ ...c, approaches: LETTERS.map(l => c.approaches.find(a => a.id === l) ?? blank(l)) })

export default function Configure({ videoId, jobId }: { videoId: string; jobId?: string }) {
  const [video, setVideo] = useState<Video | null>(null)
  const [config, setConfig] = useState<Config>(empty)
  const [tool, setTool] = useState<Tool>({ kind: 'approach', id: 'A', layer: 'region' })
  const [calibration, setCalibration] = useState<{ points: Point[]; width_m: string; length_m: string }>({ points: [], width_m: '', length_m: '' })
  const [time, setTime] = useState(0)
  const [frameTime, setFrameTime] = useState(0)
  const [saved, setSaved] = useState<{ id: string; name: string; data: Config }[]>([])
  const [name, setName] = useState('')
  const [settings, setSettings] = useState({ analysis_fps: 6, image_size: 640, confidence: 0.25, long_wait_s: 45 })
  const [error, setError] = useState('')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const loadSaved = () => api<typeof saved>('/configs').then(setSaved)
  useEffect(() => { api<Video>(`/videos/${videoId}`).then(setVideo).catch(e => setError(e.message)); loadSaved().catch(() => {}) }, [videoId])

  // Start from the zones the system used last time, so only the wrong ones need changing.
  useEffect(() => {
    if (!jobId) return
    api<Results>(`/jobs/${jobId}/results`).then(d => {
      setConfig(withAllApproaches(d.config))
      const c = d.config.calibration
      if (c) setCalibration({ points: c.points, width_m: String(c.width_m), length_m: String(c.length_m) })
      setNote('Loaded the zones used last time. Change what is wrong, then run again. This camera will be remembered.')
    }).catch(e => setError(e.message))
  }, [jobId])

  // The points the current tool edits.
  const points: Point[] = useMemo(() => {
    if (tool.kind === 'approach') return config.approaches.find(a => a.id === tool.id)![tool.layer] ?? []
    if (tool.kind === 'zone') return config[tool.group].find(z => z.id === tool.id)?.polygon ?? []
    if (tool.kind === 'calibration') return calibration.points
    const signal = config.signals.find(s => s.approach === tool.id)
    return signal ? [signal.point] : []
  }, [tool, config, calibration])

  const setPoints = (next: Point[]) => {
    if (tool.kind === 'calibration') return setCalibration({ ...calibration, points: next })
    setConfig(c => {
      if (tool.kind === 'approach') return { ...c, approaches: c.approaches.map(a => a.id === tool.id ? { ...a, [tool.layer]: next.length ? next : null } : a) }
      if (tool.kind === 'zone') return { ...c, [tool.group]: c[tool.group].map(z => z.id === tool.id ? { ...z, polygon: next } : z) }
      const others = c.signals.filter(s => s.approach !== tool.id)
      return { ...c, signals: next.length ? [...others, { approach: tool.id, point: next[next.length - 1] }] : others }
    })
  }
  const click = (e: MouseEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect()
    const clamp = (v: number) => Math.round(Math.min(1, Math.max(0, v)) * 10000) / 10000
    const p: Point = [clamp((e.clientX - box.left) / box.width), clamp((e.clientY - box.top) / box.height)]
    if (tool.kind === 'signal') return setPoints([p])
    const limit = tool.kind === 'calibration' ? 4 : tool.kind === 'approach' && tool.layer === 'stop_line' ? 2 : 60
    if (points.length < limit) setPoints([...points, p])
  }

  const addZone = (group: Group, prefix: string) => {
    let n = 1
    while (config[group].some(z => z.id === prefix + n)) n++
    const approach = tool.kind === 'approach' || tool.kind === 'signal' ? tool.id : null
    setConfig({ ...config, [group]: [...config[group], { id: prefix + n, approach, polygon: [], length_m: null }] })
    setTool({ kind: 'zone', group, id: prefix + n })
  }
  const editZone = (group: Group, id: string, change: Partial<Zone>) =>
    setConfig({ ...config, [group]: config[group].map(z => z.id === id ? { ...z, ...change } : z) })
  const removeZone = (group: Group, id: string) => {
    setConfig({ ...config, [group]: config[group].filter(z => z.id !== id) })
    setTool({ kind: 'approach', id: 'A', layer: 'region' })
  }

  const drawn = config.approaches.filter(a => a.region || a.queue).map(a => a.id)
  const compatible = (a: Letter, b: Letter) => config.plan.compatible_pairs.some(p => p.includes(a) && p.includes(b))
  const setPlan = (change: Partial<Plan>) => setConfig(c => ({ ...c, plan: { ...c.plan, ...change } }))
  const togglePhase = (index: number, letter: Letter) => setPlan({
    phases: config.plan.phases.map((p, i) => i !== index ? p : { ...p, approaches: p.approaches.includes(letter) ? p.approaches.filter(x => x !== letter) : [...p.approaches, letter].sort() }),
  })

  /** Returns the config to send, or throws with a plain message about what is unfinished. */
  const build = (): Config => {
    for (const a of config.approaches) for (const [layer, label] of LAYERS) {
      const p = a[layer], need = layer === 'stop_line' ? 2 : 3
      if (p && p.length < need) throw new Error(`Approach ${a.id} ${label.toLowerCase()} needs ${need} points, or clear it.`)
    }
    for (const [group, label] of GROUPS) for (const z of config[group])
      if (z.polygon.length < 3) throw new Error(`${label}: ${z.id} needs 3 points, or remove it.`)
    let cal: Config['calibration'] = null
    if (calibration.points.length) {
      if (calibration.points.length !== 4) throw new Error('Calibration needs 4 corners, or clear it.')
      const width_m = Number(calibration.width_m), length_m = Number(calibration.length_m)
      if (!(width_m > 0 && length_m > 0)) throw new Error('Enter the measured calibration width and length.')
      cal = { points: calibration.points, width_m, length_m }
    }
    return { ...config, calibration: cal, approaches: config.approaches.filter(a => a.region || a.queue || a.stop_line || a.entry || a.exit || a.direction) }
  }
  const attempt = async (action: () => Promise<void>) => {
    setError(''); setNote(''); setBusy(true)
    try { await action() } catch (e) { setError((e as Error).message) }
    setBusy(false)
  }
  const run = () => attempt(async () => {
    const job = await api<Job>('/jobs', 'POST', { video_id: videoId, config: build(), settings })
    go(`/job/${job.id}`)
  })
  const save = () => attempt(async () => {
    if (!name.trim()) throw new Error('Give the junction layout a name.')
    if (saved.some(s => s.name === name.trim()) && !confirm('Replace the saved layout with this name?')) return
    await api('/configs', 'POST', { name: name.trim(), config: build() })
    await loadSaved(); setNote('Layout saved.')
  })
  const load = (id: string) => {
    const item = saved.find(s => s.id === id)
    if (!item) return
    setConfig(withAllApproaches(item.data)); setName(item.name)
    const c = item.data.calibration
    setCalibration(c ? { points: c.points, width_m: String(c.width_m), length_m: String(c.length_m) } : { points: [], width_m: '', length_m: '' })
    setNote('Layout loaded. Check that every shape still matches this camera view.')
  }

  const info = video?.info as (Video['info'] & { preview_width?: number; preview_height?: number }) | undefined
  const w = info?.preview_width ?? info?.width ?? 16, h = info?.preview_height ?? info?.height ?? 9
  const shape = (pts: Point[] | null, colour: string, active: boolean, label: string, line = false, key = label) => {
    if (!pts?.length) return null
    const path = pts.map(([x, y]) => `${x * w},${y * h}`).join(' ')
    const Tag = line || pts.length < 3 ? 'polyline' : 'polygon'
    return (
      <g key={key} opacity={active ? 1 : 0.7}>
        <Tag points={path} fill={Tag === 'polygon' && active ? colour : 'none'} fillOpacity={0.18} stroke={colour} strokeWidth={(active ? 3 : 1.5) * w / 900} />
        {active && pts.map(([x, y], i) => <circle key={i} cx={x * w} cy={y * h} r={w / 180} fill={colour} stroke="#000" />)}
        <text x={pts[0][0] * w + 4} y={pts[0][1] * h + w / 60} fill={colour} stroke="#000" strokeWidth={w / 400} paintOrder="stroke" fontSize={w / 55}>{label}</text>
      </g>
    )
  }
  const isTool = (t: Tool) => JSON.stringify(t) === JSON.stringify(tool)
  const pick = (t: Tool, label: string, done?: boolean) => <button key={label} className="btn" aria-pressed={isTool(t)} onClick={() => setTool(t)}>{label}{done ? ' ✓' : ''}</button>
  const current = tool.kind === 'approach' || tool.kind === 'signal' ? tool.id : 'A'
  const approach = config.approaches.find(a => a.id === current)!

  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,3fr)_minmax(340px,2fr)]">
      <div className="flex min-w-0 flex-col gap-4">
        <Card title={`Draw the junction: ${video?.name ?? ''}`}>
          <p className="mb-2 text-sm text-(--muted)">Choose a tool, then click points on the frame. Draw each approach region over its <b>incoming</b> lanes.</p>
          <svg viewBox={`0 0 ${w} ${h}`} className="w-full cursor-crosshair rounded-lg" onClick={click} role="img" aria-label="Video frame for drawing zones" data-testid="canvas">
            <image href={`/api/videos/${videoId}/frame.jpg?t=${frameTime}`} width={w} height={h} />
            {config.approaches.map(a => LAYERS.map(([layer, , colour]) => shape(a[layer], colour, tool.kind === 'approach' && tool.id === a.id && tool.layer === layer, `${a.id} ${layer.replace('_', ' ')}`, layer === 'stop_line')))}
            {GROUPS.map(([group, , , colour]) => config[group].map(z => shape(z.polygon, colour, tool.kind === 'zone' && tool.group === group && tool.id === z.id, z.id)))}
            {shape(calibration.points, '#ff00d4', tool.kind === 'calibration', 'calibration')}
            {config.signals.map(s => <text key={s.approach} x={s.point[0] * w} y={s.point[1] * h} fontSize={w / 40} textAnchor="middle" fill="#fff" stroke="#000" strokeWidth={w / 300} paintOrder="stroke">🚦{s.approach}</text>)}
          </svg>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <button className="btn" disabled={!points.length} onClick={() => setPoints(points.slice(0, -1))}>Undo point</button>
            <button className="btn" disabled={!points.length} onClick={() => setPoints([])}>Clear shape</button>
            <label className="flex flex-1 items-center gap-2 text-sm">Frame {clock(time)}
              <input type="range" className="min-w-24 flex-1" min={0} max={Math.max(0, (info?.duration_s ?? 1) - 0.5)} step={0.5} value={time}
                onChange={e => setTime(Number(e.target.value))} onPointerUp={() => setFrameTime(time)} onKeyUp={() => setFrameTime(time)} />
            </label>
          </div>
        </Card>
        <Card title="Signal plan (used for simulation only)">
          <p className="mb-2 text-sm">Tick only movement pairs your authorised phase plan allows on green <b>together</b>, including their turns. Unticked pairs are treated as conflicting.</p>
          <div className="mb-3 flex flex-wrap gap-3 text-sm">
            {PAIRS.filter(([a, b]) => drawn.includes(a) && drawn.includes(b)).map(([a, b]) => (
              <label key={a + b}><input type="checkbox" checked={compatible(a, b)} onChange={e => setConfig(c => ({
                ...c, plan: { ...c.plan, compatible_pairs: e.target.checked ? [...c.plan.compatible_pairs, [a, b]] : c.plan.compatible_pairs.filter(p => !(p.includes(a) && p.includes(b))) },
              }))} /> {a} with {b}</label>
            ))}
          </div>
          {!config.plan.phases.length && <p className="mb-2 text-sm text-(--muted)">No phases listed: each approach gets its own phase.</p>}
          {config.plan.phases.map((p, i) => (
            <div key={p.id} className="mb-2 flex flex-wrap items-center gap-3 text-sm">
              <b>{p.id}</b>
              {LETTERS.map(l => <label key={l}><input type="checkbox" checked={p.approaches.includes(l)} onChange={() => togglePhase(i, l)} /> {l}</label>)}
              <button className="btn" onClick={() => setPlan({ phases: config.plan.phases.filter((_, k) => k !== i) })}>Remove</button>
            </div>
          ))}
          <button className="btn" onClick={() => { let n = 1; while (config.plan.phases.some(p => p.id === `P${n}`)) n++; setPlan({ phases: [...config.plan.phases, { id: `P${n}`, name: '', approaches: [] }] }) }}>Add vehicle phase</button>
          <p className="mt-2 text-xs text-(--muted)">A separate pedestrian phase with all vehicles red is always included.</p>
          <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3">
            {TIMINGS.map(([key, label]) => (
              <label key={key} className="text-xs">{label}<input className="field mt-1 w-full" type="number" step="any" value={config.plan[key] as number} onChange={e => setPlan({ [key]: Number(e.target.value) } as Partial<Plan>)} /></label>
            ))}
          </div>
        </Card>
      </div>

      <div className="flex min-w-0 flex-col gap-4">
        <Card title="Approaches">
          <div className="mb-3 flex gap-2">{LETTERS.map(l => <button key={l} className="btn flex-1" aria-pressed={(tool.kind === 'approach' || tool.kind === 'signal') && current === l} onClick={() => setTool({ kind: 'approach', id: l, layer: 'region' })}>{l}{drawn.includes(l) ? ' ✓' : ''}</button>)}</div>
          <label className="text-sm">Approach {current} comes from the
            <select className="field ml-2" value={approach.direction ?? ''} onChange={e => setConfig({ ...config, approaches: config.approaches.map(a => a.id === current ? { ...a, direction: (e.target.value || null) as Direction | null } : a) })}>
              <option value="">direction unknown</option><option value="N">North</option><option value="E">East</option><option value="S">South</option><option value="W">West</option>
            </select>
          </label>
          <div className="mt-3 flex flex-wrap gap-2">
            {LAYERS.map(([layer, label]) => pick({ kind: 'approach', id: current, layer }, label, !!approach[layer]))}
            {pick({ kind: 'signal', id: current }, 'Signal location', config.signals.some(s => s.approach === current))}
          </div>
        </Card>
        <Card title="Pedestrian and conflict zones">
          {GROUPS.map(([group, label, prefix]) => (
            <div key={group} className="mb-3">
              <div className="mb-1 flex items-center justify-between"><h3 className="text-sm font-semibold">{label}</h3><button className="btn" onClick={() => addZone(group, prefix)}>Add {label.toLowerCase().replace(/s$/, '')}</button></div>
              {config[group].map(z => (
                <div key={z.id} className="mb-1 flex flex-wrap items-center gap-2">
                  {pick({ kind: 'zone', group, id: z.id }, z.id, z.polygon.length >= 3)}
                  <select className="field" aria-label={`${z.id} approach`} value={z.approach ?? ''} onChange={e => editZone(group, z.id, { approach: (e.target.value || null) as Letter | null })}>
                    <option value="">no approach</option>{LETTERS.map(l => <option key={l} value={l}>approach {l}</option>)}
                  </select>
                  {group === 'crossings' && <input className="field w-28" type="number" min={1} placeholder="length (m)" aria-label={`${z.id} length in metres`} value={z.length_m ?? ''} onChange={e => editZone(group, z.id, { length_m: e.target.value ? Number(e.target.value) : null })} />}
                  <button className="btn" onClick={() => removeZone(group, z.id)}>Remove</button>
                </div>
              ))}
            </div>
          ))}
        </Card>
        <Card title="Camera calibration (optional)">
          <p className="mb-2 text-sm text-(--muted)">Click 4 corners of a flat road rectangle in order. The first edge is the width. Use <b>measured</b> values only. Needed for speed, TTC, braking and queue metres.</p>
          <div className="flex flex-wrap items-center gap-2">
            {pick({ kind: 'calibration' }, 'Calibration corners', calibration.points.length === 4)}
            <input className="field w-28" type="number" placeholder="width (m)" aria-label="Calibration width in metres" value={calibration.width_m} onChange={e => setCalibration({ ...calibration, width_m: e.target.value })} />
            <input className="field w-28" type="number" placeholder="length (m)" aria-label="Calibration length in metres" value={calibration.length_m} onChange={e => setCalibration({ ...calibration, length_m: e.target.value })} />
          </div>
        </Card>
        <Card title="Saved layouts">
          <div className="flex flex-wrap gap-2">
            <select className="field" aria-label="Load a saved layout" value="" onChange={e => load(e.target.value)}><option value="">Load a layout…</option>{saved.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select>
            <input className="field" placeholder="Layout name" value={name} onChange={e => setName(e.target.value)} />
            <button className="btn" disabled={busy} onClick={save}>Save</button>
          </div>
        </Card>
        <Card title="Processing settings and run">
          <div className="grid grid-cols-2 gap-2 text-xs">
            <label>Frames analysed per second<select className="field mt-1 w-full" value={settings.analysis_fps} onChange={e => setSettings({ ...settings, analysis_fps: Number(e.target.value) })}><option value={4}>4 (fastest)</option><option value={6}>6</option><option value={10}>10 (slower)</option><option value={15}>15 (slowest)</option></select></label>
            <label>Detection image size<select className="field mt-1 w-full" value={settings.image_size} onChange={e => setSettings({ ...settings, image_size: Number(e.target.value) })}><option value={640}>640 (faster)</option><option value={960}>960 (small objects)</option><option value={1280}>1280 (slowest)</option></select></label>
            <label>Detection confidence<input className="field mt-1 w-full" type="number" min={0.1} max={0.8} step={0.05} value={settings.confidence} onChange={e => setSettings({ ...settings, confidence: Number(e.target.value) })} /></label>
            <label>Long pedestrian wait (s)<input className="field mt-1 w-full" type="number" min={10} max={300} value={settings.long_wait_s} onChange={e => setSettings({ ...settings, long_wait_s: Number(e.target.value) })} /></label>
          </div>
          <Message text={error} />
          {note && <p className="my-2 text-sm">{note}</p>}
          <button className="btn primary mt-3 w-full" disabled={busy || !drawn.length} onClick={run}>Run analysis</button>
          {!drawn.length && <p className="mt-1 text-xs text-(--muted)">Draw at least one approach region first.</p>}
        </Card>
      </div>
    </div>
  )
}
