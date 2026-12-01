import { Suspense, lazy, useCallback, useEffect, useRef, useState, type DragEvent } from 'react'
import { api, upload } from '../api'
import { go, type Me } from '../App'
import type { Job, Video } from '../types'
import { Message, clock } from '../ui'

const Preview3D = lazy(() => import('../results/Preview3D'))
const ACTIVE = ['queued', 'running', 'paused']
const STEPS = [
  ['Add a recording', 'A clip from a fixed junction camera. At least a minute with moving traffic works best.'],
  ['It is analysed for you', 'Vehicles and people are found and followed, and the roads are worked out. Nothing to mark.'],
  ['Watch and decide', 'See the junction in 3D, what to do next, and the moments worth a second look.'],
]

export default function Home({ me }: { me: Me }) {
  const [videos, setVideos] = useState<Video[] | null>(null)
  const [jobs, setJobs] = useState<Job[]>([])
  const [sent, setSent] = useState<number | null>(null)
  const [over, setOver] = useState(false)
  const [error, setError] = useState('')
  const [without3d, setWithout3d] = useState<string[]>([])
  const input = useRef<HTMLInputElement>(null)
  const load = useCallback(() => Promise.all([api<Video[]>('/videos'), api<Job[]>('/jobs')])
    .then(([v, j]) => { setVideos(v); setJobs(j) }).catch(e => setError(e.message)), [])
  useEffect(() => { load(); const timer = setInterval(load, 3000); return () => clearInterval(timer) }, [load])

  // Choosing a file is the only step: upload, set up and analysis follow on their own.
  const send = (file?: File) => {
    if (!file || sent !== null) return
    if (!/\.(mp4|avi|mov)$/i.test(file.name)) return setError('That file type is not supported. Choose an MP4, AVI or MOV video.')
    if (file.size > me.max_upload_mb * 1048576) return setError(`That file is larger than ${me.max_upload_mb} MB. Choose a shorter clip.`)
    setError(''); setSent(0)
    upload<Video>(file, setSent).then(v => go(`/video/${v.id}`)).catch(e => { setError(e.message); setSent(null) })
  }
  const drop = (e: DragEvent) => { e.preventDefault(); setOver(false); send(e.dataTransfer.files[0]) }
  const remove = (v: Video) => {
    if (confirm(`Delete "${v.name}" and its analysis? This cannot be undone.`)) api(`/videos/${v.id}`, 'DELETE').then(load).catch(e => setError(e.message))
  }
  const latest = jobs.filter(j => j.state === 'done' && !without3d.includes(j.id)).sort((a, b) => b.created - a.created)[0]

  return (
    <div className="mx-auto flex max-w-[1440px] flex-col gap-14 pb-12">
      <section className="grid items-stretch gap-10 pt-4 lg:min-h-[min(640px,calc(100dvh-150px))] lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
        <div className="flex flex-col justify-center">
          <h2 className="hero-title">See the whole junction, and what to do next</h2>
          <p className="mt-5 max-w-lg text-lg muted">Add a CCTV recording. Junction Watch rebuilds the traffic in 3D, counts who is waiting, flags close calls and suggests which road should move.</p>
          <div className="drop mt-9 max-w-xl" data-over={over} onDragOver={e => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)} onDrop={drop}>
            <div className="flex flex-wrap items-center gap-x-6 gap-y-3 p-6">
              {sent === null ? <>
                <button className="btn primary !px-8 !py-3.5 !text-base" onClick={() => input.current?.click()}>Choose video</button>
                <p className="min-w-[200px] flex-1"><b className="block">or drop a CCTV video here</b><span className="text-sm muted">MP4, AVI or MOV, up to {me.max_upload_mb} MB. It stays on this computer or server.</span></p>
              </> : <div className="w-full">
                <p className="mb-3 text-xl font-bold">Uploading {Math.round(sent * 100)}%</p>
                <progress className="w-full" value={sent} aria-label="Upload progress" />
              </div>}
              <input ref={input} type="file" accept=".mp4,.avi,.mov" aria-label="Video file" className="sr-only" tabIndex={-1} onChange={e => { send(e.target.files?.[0]); e.target.value = '' }} />
              {error && <div className="w-full"><Message text={error} /></div>}
            </div>
          </div>
        </div>
        {latest ? <figure className="stage min-h-[400px]">
          <Suspense fallback={null}><Preview3D jobId={latest.id} onMissing={() => setWithout3d(x => [...x, latest.id])} /></Suspense>
          <figcaption className="glass absolute inset-x-4 bottom-4 flex flex-wrap items-center justify-between gap-3 rounded-2xl px-5 py-3">
            <span className="min-w-0"><b className="block break-all">{latest.video_name}</b><span className="text-sm muted">Your latest analysis, replaying. Positions are estimated.</span></span>
            <button className="btn primary" onClick={() => go(`/job/${latest.id}`)}>Open</button>
          </figcaption>
        </figure> : <ol className="stage flex flex-col justify-center gap-3 p-6 sm:p-10">
          {STEPS.map(([title, text], i) => <li key={title} className="glass flex gap-5 rounded-2xl p-5">
            <span aria-hidden className="grid size-11 shrink-0 place-items-center rounded-full border border-(--edge) text-lg font-light">{i + 1}</span>
            <span><b className="block text-lg">{title}</b><span className="muted">{text}</span></span>
          </li>)}
        </ol>}
      </section>

      {videos && videos.length > 0 && <section>
        <h2 className="mb-4 text-2xl font-bold">Your videos</h2>
        <ul className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {videos.map(v => {
            const job = jobs.find(j => j.video_id === v.id)
            const open = () => go(job ? `/job/${job.id}` : `/video/${v.id}`)
            const state = !job ? (v.state === 'preparing' ? 'Preparing' : v.state === 'failed' ? 'Could not be read' : 'Not analysed')
              : job.state === 'done' ? 'Ready to watch' : job.state === 'running' ? `Analysing, ${Math.round(job.progress * 100)}%`
              : ({ queued: 'Waiting its turn', paused: 'Paused', failed: 'Analysis failed', cancelled: 'Cancelled' } as Record<string, string>)[job.state]
            return (
              <li key={v.id} className="surface tile flex min-w-0 flex-col overflow-hidden">
                <button className="aspect-video w-full cursor-pointer overflow-hidden bg-[#03060b]" onClick={open} aria-label={`Open ${v.name}`}>
                  {v.state === 'ready' && <img className="h-full w-full !rounded-none object-cover" loading="lazy" alt="" src={`/api/videos/${v.id}/frame.jpg?t=1`} />}
                </button>
                <div className="flex flex-1 flex-col gap-2 p-4">
                  <div className="break-all text-lg font-bold leading-snug">{v.name}</div>
                  <div className="text-sm muted">{new Date(v.created * 1000).toLocaleString()}{v.info.duration_s ? `, ${clock(v.info.duration_s)} long` : ''}</div>
                  <div className="mt-auto flex items-center gap-2">
                    <span className="mr-auto font-semibold">{state}</span>
                    <button className="btn quiet" disabled={v.state === 'preparing' || !!job && ACTIVE.includes(job.state)} onClick={() => remove(v)}>Delete</button>
                    <button className="btn primary" onClick={open}>{job?.state === 'done' ? 'Watch' : 'Open'}</button>
                  </div>
                </div>
              </li>
            )
          })}
        </ul>
      </section>}
    </div>
  )
}
