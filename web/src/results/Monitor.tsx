import { Suspense, lazy, useEffect, useRef, useState } from 'react'
import { api } from '../api'
import type { Decision, Job, Letter, Results } from '../types'
import { Card, Message, clock, roadNames } from '../ui'
import Banner, { ControlCard, SpottedCard } from './Banner'
import { Analysis } from './Guide'
import Moments from './Moments'
import Roads from './Roads'
import Timeline from './Timeline'
import Transport from './Transport'
import Why from './Why'
import { adviceAt, lightsFor, peopleInTheWay, snapshotAt } from './insights'
import { useSignals } from './useSignals'

const Scene3D = lazy(() => import('./Scene3D'))  // the 3D library loads only when a result is opened

export default function Monitor({ data, jobId, startAt, onDecisions }: { data: Results; jobId: string; startAt: number; onDecisions: (d: Decision[]) => void }) {
  const video = useRef<HTMLVideoElement>(null)
  const original = useRef<HTMLVideoElement>(null)
  const [time, setTime] = useState(startAt)
  const [main, setMain] = useState<'3d' | 'camera'>('3d')
  const [playing, setPlaying] = useState(false)
  const [more, setMore] = useState(false)
  const [compare, setCompare] = useState(false)
  const [error, setError] = useState('')
  const base = `/api/jobs/${jobId}`
  const names = roadNames(data)
  const snap = snapshotAt(data.live, time)
  const advice = adviceAt(data, time, names)
  const shown = compare && more
  const [width, height] = data.meta.frame_size
  const control = useSignals(jobId, video, data.plan.length > 0)
  const owned = !!control.signals?.controlled
  const unknown = owned && control.offline  // without the server, the officer's signal state is not known
  const lights = unknown ? {} : lightsFor(Object.keys(names) as Letter[], advice, control.signals)
  const walking = owned && !unknown && control.signals!.state!.stage.startsWith('walk')
  const ambulance = owned && !unknown ? control.signals!.state!.ambulance?.approaches ?? [] : []
  const [handled, setHandled] = useState<number[]>([])  // sightings the officer has answered
  // Offered from the moment it was recognised until shortly after it leaves, unless a priority is already running.
  const spotted = unknown || ambulance.length ? undefined : data.ambulances?.find(a => time >= a.t && time <= a.end_t + 6 && !handled.includes(a.id))
  const guide = control.offline ? null : control.signals?.guide ?? null
  const [analysing, setAnalysing] = useState(false)
  const analysis = { open: analysing, onOpen: () => setAnalysing(a => !a) }
  const alerting = data.events.some(e => e.level !== 'Low' && time >= e.t - 0.5 && time <= e.end_t + 0.5)

  const seek = (t: number) => {
    const v = video.current
    if (!v) return
    v.currentTime = t; setTime(t)
    v.play().catch(() => {})
    if (window.scrollY > 200) window.scrollTo({ top: 0 })
  }
  // The marked-up video keeps the time; the 3D view and the original follow it.
  const follow = () => {
    const a = original.current, b = video.current
    if (!b) return
    setTime(b.currentTime); setPlaying(!b.paused)
    if (a) {
      if (Math.abs(a.currentTime - b.currentTime) > 0.3) a.currentTime = b.currentTime
      if (b.paused) a.pause(); else a.play().catch(() => {})
    }
  }
  useEffect(() => { if (shown) follow() }, [shown])
  const again = () => api<Job>('/jobs', 'POST', { video_id: data.job.video_id }).then(j => location.replace(`#/job/${j.id}`)).catch(e => setError(e.message))
  const swap = (to: '3d' | 'camera') => <button className="swap" onClick={() => setMain(to)}>{to === '3d' ? 'Show 3D large' : 'Show camera large'}</button>

  return (
    <div className="flex flex-col gap-4">
      <div className="monitor" data-main={main}>
        {spotted ? <SpottedCard key={spotted.id} found={spotted} picture={`${base}/files/${spotted.image}`} control={control} names={names} onHandled={() => setHandled(h => [...h, spotted.id])} />
          : owned ? <ControlCard control={control} names={names} analysis={analysis} /> : <Banner advice={advice} control={control} names={names} analysis={analysis} />}
        {analysing && guide && <Analysis guide={guide} names={names} onClose={() => setAnalysing(false)} />}
        <section className="view view-3d" aria-label="3D view">
          <Suspense fallback={<p className="grid h-full place-items-center muted">Building the 3D view…</p>}>
            <Scene3D base={base} video={video} snap={snap} lights={lights} walking={walking} ambulance={ambulance} names={names} alerting={alerting} compact={main !== '3d'} onAgain={again} />
          </Suspense>
          {main !== '3d' && swap('3d')}
        </section>
        <section className="view view-cam" aria-label="Camera video">
          <video ref={video} data-testid="processed" autoPlay muted playsInline src={`${base}/files/processed.mp4`} style={{ aspectRatio: `${width} / ${height}` }}
            onClick={e => e.currentTarget.paused ? e.currentTarget.play() : e.currentTarget.pause()}
            onLoadedMetadata={e => { if (startAt) e.currentTarget.currentTime = startAt }} onTimeUpdate={follow} onSeeked={follow} onPlay={follow} onPause={follow} />
          <span className="view-name">Camera</span>
          {main !== 'camera' && swap('camera')}
        </section>
        <Transport video={video} data={data} time={time} playing={playing} onSeek={seek} />
        <aside className="rail">
          <Roads data={data} snap={snap} lights={lights} hold={peopleInTheWay(data, time)} names={names} control={control} order={guide?.order} />
          <Moments data={data} base={base} time={time} names={names} onSeek={seek} />
        </aside>
      </div>
      <div className="mx-auto flex w-full max-w-[1400px] flex-col gap-4 px-4 pb-10">
      <Message text={error} />
      <ul aria-label="What the colours mean" className="flex flex-wrap gap-x-6 gap-y-1 text-sm">
        {([['#ffb02e', 'Person'], ['#ff4a5c', 'Check this'], ['#ffffff', 'White ring: vehicle waiting'], ['#6c7a93', 'Dim: parked']] as const).map(([c, label]) =>
          <li key={label} className="flex items-center gap-2"><span className="size-3 rounded-full" style={{ background: c }} />{label}</li>)}
        {data.plan.length > 0 && <li>Other vehicle colours match the road cards</li>}
        <li className="muted">3D: drag to turn, scroll to zoom, right-drag to move, click anything for details</li>
      </ul>
      <Card>
        <details onToggle={e => setMore(e.currentTarget.open)}>
          <summary className="text-lg font-bold">More details</summary>
          {more && <div className="mt-3 flex flex-col gap-4">
            <div>
              <button className="btn" aria-pressed={compare} onClick={() => setCompare(!compare)}>Show original video</button>
              {compare && <figure className="mt-2 max-w-3xl"><video ref={original} muted playsInline preload="auto" className="w-full" src={`/api/videos/${data.job.video_id}/preview.mp4`} onLoadedMetadata={follow} /><figcaption className="text-sm muted">Original, faces not blurred. It plays along with the video above.</figcaption></figure>}
            </div>
            <Timeline data={data} time={time} onSeek={seek} />
            {advice && <Why data={data} jobId={jobId} advice={advice} onDecisions={onDecisions} />}
            {!!control.signals?.log.length && <div>
              <h3 className="text-lg font-bold">Signal commands (latest first)</h3>
              <div className="overflow-x-auto"><table>
                <thead><tr><th>Time</th><th>At video</th><th>By</th><th>What happened</th></tr></thead>
                <tbody>{control.signals.log.map((l, i) => <tr key={i}><td>{new Date(l.at * 1000).toLocaleTimeString()}</td><td>{clock(l.video_t)}</td><td>{l.username}</td><td>{l.detail}</td></tr>)}</tbody>
              </table></div>
            </div>}
          </div>}
        </details>
      </Card>
      <p className="text-sm muted">Advice worked out from a recorded video. It can be wrong. The signal buttons drive a simulation only: nothing is connected to real lights, and the real signal colour is not known. The 3D view shows only what this one camera saw, with estimated positions.
        {data.ambulance_check === 'unavailable' && ' Ambulances are not spotted automatically in this analysis, because the ambulance model was not available.'}
        {data.ambulance_check === 'ran' && ' Ambulance spotting can miss ambulances or mistake other vehicles for one.'}
        {data.setup.mode === 'auto' && ' On this camera the roads were guessed from traffic movement, and crossings are not recognised.'}</p>
      </div>
    </div>
  )
}
