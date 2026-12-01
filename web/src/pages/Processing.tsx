import { useEffect, useState } from 'react'
import { api } from '../api'
import type { Job } from '../types'
import { Card, Message, counted } from '../ui'

const STEPS: [string, string[]][] = [
  ['Getting ready', ['Waiting', 'Checking', 'Loading']],
  ['Finding vehicles and people', ['Detecting']],
  ['Working out the roads', ['Working out']],
  ['Measuring queues and safety', ['Measuring']],
  ['Preparing evidence and report', ['Saving', 'Cutting', 'Complete']],
]
const ACTIVE = ['queued', 'running', 'paused']

export default function Processing({ job, onChange }: { job: Job; onChange: (j: Job) => void }) {
  const [frame, setFrame] = useState('')
  const [live, setLive] = useState<{ t: number; counts: Record<string, number> } | null>(null)
  const [error, setError] = useState('')
  const active = ACTIVE.includes(job.state)
  // Watch the detector work: the server refreshes a preview picture about twice a second of video.
  useEffect(() => {
    if (job.state !== 'running') return
    const refresh = () => {
      const url = `/api/jobs/${job.id}/files/live.jpg?v=${Date.now()}`
      const image = new Image()
      image.onload = () => setFrame(url)
      image.src = url
      api<{ t: number; counts: Record<string, number> }>(`/jobs/${job.id}/files/live.json?v=${Date.now()}`).then(setLive).catch(() => {})
    }
    refresh()
    const timer = setInterval(refresh, 1200)
    return () => clearInterval(timer)
  }, [job.id, job.state])
  const act = (action: string) => api<Job>(`/jobs/${job.id}/${action}`, 'POST').then(onChange).catch(e => setError(e.message))
  const step = Math.max(0, STEPS.findIndex(([, starts]) => starts.some(s => job.stage?.startsWith(s))))
  const counts = Object.entries(live?.counts ?? {})

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_360px]">
      <Card title={<span className="break-all">{job.video_name}</span>} aside={live && <span className="text-sm muted">at {Math.floor(live.t)} s of video</span>}>
        {frame ? <img src={frame} alt="Latest analysed frame with detected vehicles and people" className="w-full" />
          : <div className="grid aspect-video place-items-center rounded bg-(--bg) muted">{active ? 'The picture appears when detection starts' : 'No preview'}</div>}
        {counts.length > 0 && <p className="mt-2 text-sm">In view: {counts.map(([k, n]) => counted(k, n)).join(', ')}</p>}
      </Card>
      <Card title={job.state === 'failed' ? 'Analysis failed' : job.state === 'cancelled' ? 'Analysis cancelled' : job.state === 'paused' ? 'Paused' : 'Analysing'}>
        {active && <>
          <progress className="w-full" value={job.progress} max={1} aria-label="Analysis progress" />
          <p className="mt-1 text-sm muted">{Math.round(job.progress * 100)}% done{job.state === 'running' && job.eta_s ? `, about ${job.eta_s < 90 ? `${Math.ceil(job.eta_s / 10) * 10} seconds` : `${Math.ceil(job.eta_s / 60)} minutes`} left` : ''}</p>
          <ol className="my-4 flex flex-col gap-2">
            {STEPS.map(([name], i) => (
              <li key={name} className={`flex items-center gap-3 ${i > step ? 'muted' : ''} ${i === step ? 'font-semibold' : ''}`} aria-current={i === step ? 'step' : undefined}>
                <span aria-hidden className="grid size-6 place-items-center rounded-full text-xs" style={{ background: i < step ? 'var(--go)' : i === step ? 'var(--accent)' : 'var(--bg)', color: i <= step ? 'var(--bg)' : undefined }}>{i < step ? '✓' : i + 1}</span>{name}
              </li>
            ))}
          </ol>
          <p className="mb-3 text-sm muted">You can leave this open. The live view opens by itself when it is ready.</p>
        </>}
        <Message text={job.error ?? error} />
        <div className="flex flex-wrap gap-2">
          {active && job.state !== 'paused' && <button className="btn" onClick={() => act('pause')}>Pause</button>}
          {job.state === 'paused' && <button className="btn primary" onClick={() => act('resume')}>Resume</button>}
          {active && <button className="btn quiet" onClick={() => confirm('Cancel this analysis?') && act('cancel')}>Cancel</button>}
          {!active && <button className="btn primary" onClick={() => api<Job>('/jobs', 'POST', { video_id: job.video_id }).then(j => location.replace(`#/job/${j.id}`)).catch(e => setError(e.message))}>Analyse again</button>}
        </div>
      </Card>
    </div>
  )
}
