import type { Guide, Letter, Results, Snapshot } from '../types'
import { colour, people, plural } from '../ui'
import { ordinal } from './Guide'
import { SIGNAL_WORD, type Hold, type Lights } from './insights'
import type { Control } from './useSignals'

export default function Roads({ data, snap, lights, hold, names, control, order }: { data: Results; snap: Snapshot; lights: Lights; hold: Hold | null; names: Partial<Record<Letter, string>>; control: Control; order?: Guide['order'] }) {
  const signals = control.signals?.controlled ? control.signals : null
  const roads = Object.keys(names) as Letter[]
  const p = snap.pedestrians
  const walking = hold ? `${people(hold.count)} on ${hold.where}` : p.on_road ? `${people(p.on_road)} on the road` : roads.length ? 'Nobody on the road' : null
  return (
    <>
      {roads.length > 0 && <ul className="panel divide-y divide-(--line) !py-1">
        {roads.map(id => {
          const road = snap.approaches[id]!
          const state = lights[id]
          // The first phase that serves this road. Roads sharing a phase turn green together.
          const phase = signals?.phases.find(x => x.approaches.includes(id))
          const together = phase?.approaches.filter(a => a !== id).map(a => names[a]).join(' and ')
          const ambulance = signals?.state?.ambulance
          const next = signals?.state?.pending?.kind === 'go' && signals.state.pending.phase === phase?.id
          const rank = order?.find(r => r.approaches.includes(id))?.rank
          return (
            <li key={id} data-testid="road" className="flex items-center gap-3 py-2.5">
              <span aria-hidden className="h-9 w-1 shrink-0 rounded-full" style={{ background: colour(id), boxShadow: `0 0 12px ${colour(id)}` }} />
              <div className="min-w-0 flex-1">
                <h3 className="flex flex-wrap items-center gap-x-2 text-base font-bold">
                  <span className="max-w-full truncate">{names[id]}</span>
                  {rank && <span className="rank" data-testid="rank" data-first={rank === 1 || undefined} title="Order in which the roads should be released">{ordinal(rank)}</span>}
                </h3>
                {!control.offline && ambulance?.approaches.includes(id) && <p className="siren-mark">Ambulance</p>}
                <p className="text-sm muted">{road.queue ? `Longest wait ${Math.round(road.wait_s)} seconds` : road.vehicles ? 'Traffic is moving' : 'Empty'}</p>
              </div>
              <div className="text-center">
                <div className="text-3xl font-light tabular-nums leading-none">{road.queue}</div>
                <div className="text-xs muted">waiting</div>
              </div>
              {!signals && state && <span className={`lamp ${state} w-[72px] !py-1 !text-[13px]`}>{SIGNAL_WORD[state]}</span>}
              {signals && control.offline && <span className="lamp w-[104px] text-center" data-testid="light">UNKNOWN</span>}
              {signals && phase && state && <div className="flex w-[104px] flex-col items-stretch gap-1">
                <span className={`lamp ${state} text-center`} data-testid="light">{SIGNAL_WORD[state]}</span>
                <button className="give" aria-label={`Give green to ${names[id]}`} title={ambulance ? 'Locked during ambulance priority' : together ? `Also turns ${together} green` : signals.people ? 'Locked while people are in the way' : undefined}
                  disabled={!!signals.people || !!ambulance || state === 'go'} aria-pressed={next} onClick={() => control.send('go', phase.id)}>
                  {state === 'go' ? 'Is green' : next ? 'Coming next' : 'Give green'}
                </button>
              </div>}
            </li>
          )
        })}
      </ul>}
      <section className="panel">
        <div className="flex items-baseline justify-between gap-2">
          <h3 className="text-base font-bold">People</h3>
          <p className="text-sm muted">In view: {snap.total_pedestrians > 0 && `${people(snap.total_pedestrians)}, `}{plural(snap.vehicles, 'vehicle')}{data.setup.mode === 'auto' ? ' (not parked)' : ''}</p>
        </div>
        {walking && <p className={hold ? 'font-bold text-(--critical)' : ''}>{walking}</p>}
        {p.measured && <p>{p.waiting ? `${people(p.waiting)} waiting to cross, longest ${Math.round(p.longest_wait_s)} s` : 'Nobody waiting to cross'}</p>}
      </section>
    </>
  )
}
