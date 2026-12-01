import { useState, type RefObject } from 'react'
import type { Results } from '../types'
import { clock, tone } from '../ui'
import { plainEvent } from './insights'

/** One set of playback controls for the 3D view and the camera together. */
export default function Transport({ video, data, time, playing, onSeek }: { video: RefObject<HTMLVideoElement | null>; data: Results; time: number; playing: boolean; onSeek: (t: number) => void }) {
  const [speed, setSpeed] = useState(1)
  const length = data.overview.duration_s || 1
  const toggle = () => { const v = video.current; if (v) { if (v.paused) v.play().catch(() => {}); else v.pause() } }
  const faster = () => {
    const next = speed === 1 ? 2 : speed === 2 ? 4 : 1
    setSpeed(next)
    if (video.current) video.current.playbackRate = next
  }
  return (
    <div className="transport">
      <button className="play" onClick={toggle} aria-label={playing ? 'Pause' : 'Play'}>
        <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden fill="currentColor">{playing ? <path d="M6 5h4v14H6zm8 0h4v14h-4z" /> : <path d="M7 4.5v15L20 12z" />}</svg>
      </button>
      <div className="scrub">
        <input type="range" aria-label="Time in the video" min={0} max={length} step={0.1} value={Math.min(time, length)}
          style={{ backgroundSize: `${Math.min(100, time / length * 100)}% 100%` }}
          onChange={e => { const v = video.current; if (v) v.currentTime = Number(e.target.value) }} />
        {data.events.map(e => <button key={e.id} className="mark" style={{ left: `${e.t / length * 100}%`, background: tone(e.level) }}
          title={`${plainEvent(e)} at ${clock(e.t)}`} aria-label={`Go to ${clock(e.t)}: ${plainEvent(e)}`} onClick={() => onSeek(Math.max(0, e.t - 1.5))} />)}
      </div>
      <span className="whitespace-nowrap text-sm font-semibold tabular-nums">{clock(time)} / {clock(length)}</span>
      <button className="speed" onClick={faster} aria-label={`Playback speed ${speed} times. Change speed`}>{speed}×</button>
    </div>
  )
}
