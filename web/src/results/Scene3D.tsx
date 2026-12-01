import { useEffect, useRef, useState, type RefObject } from 'react'
import { api, ApiError } from '../api'
import { World, type Picked } from '../three/world'
import type { Letter, SceneData, Snapshot } from '../types'
import { colour, words } from '../ui'
import { SIGNAL_WORD, type Lights } from './insights'

interface Props {
  base: string; video: RefObject<HTMLVideoElement | null>; snap: Snapshot; lights: Lights; walking: boolean; ambulance: Letter[]
  names: Partial<Record<Letter, string>>; alerting: boolean; compact: boolean; onAgain: () => void
}

/** The junction in 3D, kept in step with the video. */
export default function Scene3D({ base, video, snap, lights, walking, ambulance, names, alerting, compact, onAgain }: Props) {
  const host = useRef<HTMLDivElement>(null)
  const [data, setData] = useState<SceneData | null>(null)
  const [world, setWorld] = useState<World | null>(null)
  const [problem, setProblem] = useState<'old' | 'graphics' | string | null>(null)
  const [view, setView] = useState('overview')
  // With no roads worked out, the camera's own picture is the only road there is to show.
  const [picture, setPicture] = useState(Object.keys(names).length === 0)
  const [picked, setPicked] = useState<Picked | null>(null)

  useEffect(() => {
    api<SceneData>(`${base.replace('/api', '')}/files/scene.json`).then(setData)
      .catch(e => setProblem(e instanceof ApiError && e.status === 404 ? 'old' : e.message))
  }, [base])

  useEffect(() => {
    if (!data || !host.current) return
    let made: World
    try { made = new World(host.current, data, () => video.current?.currentTime ?? 0) }
    catch { setProblem('graphics'); return }
    made.onPick = setPicked
    const watch = new ResizeObserver(() => made.resize())
    watch.observe(host.current)
    setWorld(made)
    return () => { watch.disconnect(); made.dispose(); setWorld(null) }
  }, [data, video])

  const roads = Object.keys(names) as Letter[]
  const key = JSON.stringify(lights)
  useEffect(() => { world?.setSignals(lights, walking) }, [world, key, walking])
  const priority = ambulance.join()
  useEffect(() => { world?.setPriority(ambulance) }, [world, priority])
  // Tell the 3D view how much of it the floating panels cover, so the junction sits in the open middle.
  useEffect(() => {
    const monitor = host.current?.closest<HTMLElement>('.monitor')
    if (!world || !monitor || !host.current) return
    const measure = () => {
      const card = monitor.querySelector('.order-card'), rail = monitor.querySelector('.rail'), bar = monitor.querySelector('.transport')
      const box = host.current!.getBoundingClientRect()
      if (compact || !card || !rail || !bar || getComputedStyle(monitor).display !== 'grid') return world.keepClear(0, 0, 0)
      const a = card.getBoundingClientRect()
      world.keepClear(a.right - box.left, box.right - rail.getBoundingClientRect().left, box.bottom - bar.getBoundingClientRect().top, a.bottom - box.top)
    }
    measure()
    const watch = new ResizeObserver(measure)
    watch.observe(host.current)
    // The card grows and shrinks with its messages, and is replaced when control changes hands.
    const timer = setInterval(measure, 500)
    return () => { watch.disconnect(); clearInterval(timer) }
  }, [world, compact])
  useEffect(() => { world?.showPicture(picture ? `${base}/files/ground.jpg` : null) }, [world, picture, base])

  const choose = (next: string) => { setView(next); world?.look(next) }

  if (problem) return (
    <div className="grid h-full place-items-center p-6 text-center">
      <div className="max-w-sm">
        <p className="text-xl font-bold">{problem === 'old' ? 'No 3D view for this analysis' : problem === 'graphics' ? 'This browser cannot draw 3D' : 'The 3D view did not load'}</p>
        <p className="mt-2 muted">{problem === 'old' ? 'It was made with an older version. Analyse the video again to get it.'
          : problem === 'graphics' ? 'Try a current Chrome or Edge with hardware acceleration switched on. The camera view still works.' : problem}</p>
        {problem === 'old' && <button className="btn primary mt-3" onClick={onAgain}>Analyse again</button>}
      </div>
    </div>
  )

  return (
    <div ref={host} className={compact ? 'scene compact-scene' : 'scene'} data-testid="scene" data-ready={world ? '1' : '0'}>
      {!world && <p className="absolute inset-0 grid place-items-center muted">Building the 3D view…</p>}
      {world && <>
        {roads.map(id => {
          const state = lights[id]
          const waiting = snap.approaches[id]?.queue ?? 0
          return (
            <div key={id} ref={e => { world.label(id, e, id) }} className={ambulance.includes(id) ? 'tag road ambulance' : 'tag road'} style={{ ['--road' as string]: colour(id) }}>
              <span className="font-bold">{names[id]}</span>
              {ambulance.includes(id) && <span className="siren-mark">Ambulance</span>}
              {!compact && <span className="wait tabular-nums">{waiting} waiting</span>}
              {state && <span className={`lamp ${state}`}>{SIGNAL_WORD[state]}</span>}
            </div>
          )
        })}
        {!compact && <div ref={e => { world.label('camera', e) }} className="tag small">Camera</div>}
        <div ref={e => { world.alertLabel(e) }} className="tag danger" hidden={!alerting}>Check this</div>
        <div ref={e => { world.pickLabel(e) }} className="tag info" hidden={!picked}>
          {picked && <>
            <b className="capitalize">{words(picked.kind)}</b>
            <span>{picked.alert ? 'Flagged: check this' : picked.parked ? 'Parked' : picked.waited >= 1 ? `Waiting ${Math.round(picked.waited)} s` : picked.kind === 'person' ? 'On foot' : picked.road ? `From ${names[picked.road]}` : 'In view'}</span>
          </>}
        </div>
        {!compact && <>
          <div className="scene-views" role="group" aria-label="3D viewpoint">
            {[['overview', 'Overview'], ['top', 'From above'], ['camera', 'Camera angle'], ...roads.map(id => [id, names[id]!])].map(([k, label]) =>
              <button key={k} aria-pressed={view === k} onClick={() => choose(k)}>{label}</button>)}
          </div>
          <div className="scene-tools">
            <button aria-pressed={picture} onClick={() => setPicture(!picture)}>Camera picture on ground</button>
            <button aria-label="Zoom in" onClick={() => world.zoom(0.8)}>+</button>
            <button aria-label="Zoom out" onClick={() => world.zoom(1.25)}>−</button>
          </div>
          <p className="scene-note">{data?.camera.basis === 'assumed' ? 'Positions are rough' : 'Positions are estimated'}{roads.length > 0 && '. Signals are simulated'}</p>
        </>}
      </>}
    </div>
  )
}
