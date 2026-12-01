import { useEffect, useState } from 'react'
import { api } from '../api'
import { go } from '../App'
import type { Job, Video } from '../types'
import { Card, Message } from '../ui'

/** Waits for an uploaded video to be converted, then moves on to its analysis. */
export default function Preparing({ videoId }: { videoId: string }) {
  const [video, setVideo] = useState<Video | null>(null)
  const [idle, setIdle] = useState(0)
  const [error, setError] = useState('')
  useEffect(() => {
    let stopped = false, timer: number | undefined
    const check = async () => {
      try {
        const [v, jobs] = await Promise.all([api<Video>(`/videos/${videoId}`), api<Job[]>('/jobs')])
        if (stopped) return
        const job = jobs.find(j => j.video_id === videoId)
        if (job) return location.replace(`#/job/${job.id}`)
        setVideo(v)
        if (v.state === 'ready') setIdle(n => n + 1)
        if (v.state !== 'failed') timer = window.setTimeout(check, 1200)
      } catch (e) { setError((e as Error).message) }
    }
    check()
    return () => { stopped = true; clearTimeout(timer) }
  }, [videoId])
  const start = () => api<Job>('/jobs', 'POST', { video_id: videoId }).then(j => go(`/job/${j.id}`)).catch(e => setError(e.message))
  return (
    <Card title={video?.name ?? 'Your video'} className="mx-auto max-w-2xl">
      {video?.state === 'failed' ? <><Message text={video.error ?? 'The video could not be read.'} /><a className="btn primary" href="#/">Try another video</a></>
        : idle > 2 ? <><p className="mb-3">This video has not been analysed.</p><button className="btn primary" onClick={start}>Analyse it</button></>
        : <><p className="mb-3">Preparing the video. This starts the analysis by itself. Long recordings take a few minutes.</p><progress className="w-full" aria-label="Preparing" /></>}
      <Message text={error} />
    </Card>
  )
}
