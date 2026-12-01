import { useState } from 'react'
import type { Event, Letter, Results } from '../types'
import { Card, clock, tone } from '../ui'
import { SERIOUSNESS, plainEvent } from './insights'

/** Every flagged moment, in plain words, each with its clip. */
export default function Alerts({ data, base, time, names }: { data: Results; base: string; time?: number; names: Partial<Record<Letter, string>> }) {
  const [open, setOpen] = useState<Event | null>(null)
  return (
    <Card title={data.events.length ? `Moments to check (${data.events.length})` : 'Moments to check'}>
      {!data.events.length && <p>No dangerous moments were spotted. That does not prove the junction is safe.</p>}
      {open && <div className="mb-4 rounded-lg bg-(--raised) p-3">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2"><b>{plainEvent(open)}</b><button className="btn" onClick={() => setOpen(null)}>Close</button></div>
        {open.clip ? <video key={open.id} controls autoPlay muted playsInline className="max-h-96" src={`${base}/files/${open.clip}`} />
          : open.frame ? <img src={`${base}/files/${open.frame}`} alt="The moment that was flagged" className="max-h-96" /> : <p>No picture was saved.</p>}
        <p className="mt-2 text-sm muted">{open.explanation}</p>
      </div>}
      <ul className="grid max-h-[30rem] gap-2 overflow-auto sm:grid-cols-2 xl:grid-cols-3">
        {data.events.map(e => {
          const now = time !== undefined && time >= e.t - 0.5 && time <= e.end_t + 3
          return <li key={e.id}>
            <button onClick={() => setOpen(e)} className={`flex w-full cursor-pointer gap-3 rounded-lg border-2 bg-(--raised) p-2 text-left ${now ? 'border-(--stop)' : 'border-transparent'}`}>
              {e.frame && <img src={`${base}/files/${e.frame}`} alt="" className="h-16 w-24 shrink-0 object-cover" />}
              <span className="min-w-0 text-sm">
                <span className="block text-base font-semibold leading-snug">{plainEvent(e)}</span>
                <span className="block"><b style={{ color: tone(e.level) }}>{SERIOUSNESS[e.level]}</b> at {clock(e.t)}{names[e.approach as Letter] ? `, ${names[e.approach as Letter]}` : ''}</span>
                <span className="muted">{e.basis === 'estimated' ? 'Estimate: watch the clip to confirm' : 'Watch the clip'}</span>
              </span>
            </button>
          </li>
        })}
      </ul>
    </Card>
  )
}
