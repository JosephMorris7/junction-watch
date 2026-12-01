import type { Letter, Results } from '../types'
import { clock, tone } from '../ui'
import { SERIOUSNESS, plainEvent } from './insights'

/** Flagged moments beside the view. Picking one replays it in 3D and on camera. */
export default function Moments({ data, base, time, names, onSeek }: { data: Results; base: string; time: number; names: Partial<Record<Letter, string>>; onSeek: (t: number) => void }) {
  return (
    <section className="panel moments">
      <h3 className="text-base font-bold">Moments to check{data.events.length > 0 && ` (${data.events.length})`}</h3>
      {!data.events.length && <p className="text-sm">No dangerous moments were spotted. That does not prove the junction is safe.</p>}
      <ul className="mt-1 flex flex-col gap-1.5">
        {data.events.map(e => {
          const now = time >= e.t - 0.5 && time <= e.end_t + 3
          return <li key={e.id}>
            <button className="moment" data-now={now} onClick={() => onSeek(Math.max(0, e.t - 1.5))}>
              {e.frame && <img src={`${base}/files/${e.frame}`} alt="" loading="lazy" />}
              <span className="min-w-0">
                <span className="block font-semibold leading-snug">{plainEvent(e)}</span>
                <span className="block text-sm"><b style={{ color: tone(e.level) }}>{SERIOUSNESS[e.level]}</b> at {clock(e.t)}{names[e.approach as Letter] ? `, ${names[e.approach as Letter]}` : ''}{e.basis === 'estimated' ? ' (estimate)' : ''}</span>
              </span>
            </button>
          </li>
        })}
      </ul>
    </section>
  )
}
