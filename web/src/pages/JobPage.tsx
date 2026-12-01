import { useEffect, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { api } from '../api'
import Monitor from '../results/Monitor'
import Report from '../results/Report'
import type { Job, Results } from '../types'
import { Card, Message, setupText } from '../ui'
import Processing from './Processing'

const ACTIVE = ['queued', 'running', 'paused']

/** One page per analysis: progress while it runs, then the monitor and the report. */
export default function JobPage({ jobId }: { jobId: string }) {
  const [job, setJob] = useState<Job | null>(null)
  const [data, setData] = useState<Results | null>(null)
  const [view, setView] = useState<'monitor' | 'report'>('monitor')
  const [startAt, setStartAt] = useState(0)
  const [error, setError] = useState('')
  const tools = document.getElementById('page-tools')
  useEffect(() => {
    let socket: WebSocket | null = null, timer: number | undefined, stopped = false
    const apply = (next: Partial<Job>) => setJob(old => ({ ...(old as Job), ...next }))
    const fetchJob = () => api<Job>(`/jobs/${jobId}`).then(j => {
      if (stopped) return
      apply(j)
      if (ACTIVE.includes(j.state)) timer = window.setTimeout(connect, socket ? 2000 : 0)
    }).catch(e => setError(e.message))
    // WebSocket for live progress; poll once and reconnect if it drops.
    const connect = () => {
      if (stopped) return
      socket = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/api/jobs/${jobId}/ws`)
      socket.onmessage = e => apply(JSON.parse(e.data))
      socket.onclose = () => { if (!stopped) fetchJob() }
    }
    fetchJob()
    return () => { stopped = true; clearTimeout(timer); socket?.close() }
  }, [jobId])
  const done = job?.state === 'done'
  useEffect(() => { if (done) api<Results>(`/jobs/${jobId}/results`).then(setData).catch(e => setError(e.message)) }, [done, jobId])

  const pad = (inside: ReactNode) => <div className="px-4 py-5">{inside}</div>
  if (!job) return pad(<Card><p>Loading…</p><Message text={error} /></Card>)
  if (!done) return pad(<Processing job={job} onChange={setJob} />)
  if (!data) return pad(<Card><p>Opening the results…</p><Message text={error} /></Card>)
  if (!data.live) return pad(
    <Card title="Made with an older version" className="mx-auto max-w-xl">
      <p className="mb-3">Analyse this video again to see it in the monitor.</p>
      <button className="btn primary" onClick={() => api<Job>('/jobs', 'POST', { video_id: job.video_id }).then(j => location.replace(`#/job/${j.id}`)).catch(e => setError(e.message))}>Analyse again</button>
      <Message text={error} />
    </Card>
  )
  const update = (decisions: Results['decisions']) => setData({ ...data, decisions })
  return (
    <>
      {tools && createPortal(<>
        <div className="mr-auto min-w-0 border-l border-(--line) pl-5 leading-tight max-md:hidden">
          <h2 className="truncate text-sm font-bold">{data.job.video_name}</h2>
          <p className="truncate text-xs muted">{setupText(data)}</p>
        </div>
        <nav className="tabs" aria-label="View">
          <button aria-pressed={view === 'monitor'} onClick={() => setView('monitor')}>Live view</button>
          <button aria-pressed={view === 'report'} onClick={() => setView('report')}>Report</button>
        </nav>
      </>, tools)}
      {view === 'monitor' ? <Monitor data={data} jobId={jobId} startAt={startAt} onDecisions={update} />
        : pad(<Report data={data} jobId={jobId} onWatch={t => { setStartAt(Math.max(0, t - 1.5)); setView('monitor') }} />)}
    </>
  )
}
