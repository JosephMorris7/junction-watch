import type { Guide, Letter } from '../types'
import { clock } from '../ui'
import type { Control } from './useSignals'

/** What happens, or what to press, one step at a time. The current step is the highlighted one. */
export function Steps({ guide, control, act }: { guide: Guide; control: Control; act?: boolean }) {
  return (
    <ol aria-label="Steps to follow" className="steps">
      {guide.steps.map((s, i) => (
        <li key={i} data-testid="step" data-status={s.status} aria-current={s.status === 'now' ? 'step' : undefined}>
          <span aria-hidden className="step-mark">{s.status === 'done' ? '✓' : i + 1}</span>
          <div className="min-w-0 flex-1">
            <p className="step-text">{s.text}{s.status === 'done' && <span className="sr-only">, done</span>}</p>
            {s.detail && <p className="step-detail">{s.detail}</p>}
            {act && s.action && <button className="step-do" onClick={() => control.send(s.action!.command, s.action!.phase ?? undefined)}>{s.action.label}</button>}
          </div>
        </li>
      ))}
    </ol>
  )
}

/** The check that settled it, and the way into the full analysis. */
export function Deciding({ guide, onOpen, open }: { guide: Guide; onOpen: () => void; open: boolean }) {
  const found = guide.checks.find(c => c.decides)
  return (
    <button className="deciding" onClick={onOpen} aria-expanded={open}>
      <span className="min-w-0 flex-1">{found && <>Decided by: <b>{found.question}</b></>}</span>
      <span className="deciding-more">{open ? 'Hide analysis' : 'Full analysis'}</span>
    </button>
  )
}

const LEVEL = { act: 'Yes, act', watch: 'Keep watch', ok: 'Clear', unknown: 'Unknown' } as const

/** Every question asked, the order roads should be released in, and the rules that were never broken. */
export function Analysis({ guide, names, onClose }: { guide: Guide; names: Partial<Record<Letter, string>>; onClose: () => void }) {
  const road = (ids: Letter[]) => ids.map(id => names[id] ?? id).join(' and ')
  return (
    <section aria-label="Analysis" className="analysis">
      <header className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold">{guide.headline}</h2>
          <p className="text-sm muted">{guide.why}. Checked at {clock(guide.checked_at_s)} of the video.</p>
        </div>
        <button className="btn" onClick={onClose}>Close</button>
      </header>

      <h3>Checks, most important first</h3>
      <ol className="checks">
        {guide.checks.map((c, i) => (
          <li key={c.id} data-testid="check" data-level={c.level} data-decides={c.decides || undefined}>
            <span aria-hidden className="step-mark">{i + 1}</span>
            <div className="min-w-0 flex-1">
              <p className="font-bold">{c.question}</p>
              <p className="check-answer">{c.answer}</p>
            </div>
            <span className="check-level">{c.decides ? 'Decided it' : c.level === 'act' ? 'Also yes' : LEVEL[c.level]}</span>
          </li>
        ))}
      </ol>

      <h3>Which road is released first</h3>
      <div className="overflow-x-auto"><table>
        <thead><tr><th>Order</th><th>Road</th><th>Waiting</th><th>Reason</th><th>Green</th></tr></thead>
        <tbody>{guide.order.map(r => <tr key={r.phase} data-testid="order">
          <td className="font-bold">{r.rank ?? 'No turn'}</td><td>{road(r.approaches)}</td><td>{r.queue}</td><td>{r.why}</td><td className="whitespace-nowrap">{r.green_s ? `${r.green_s} s` : '–'}</td>
        </tr>)}</tbody>
      </table></div>
      <p className="mt-2 text-sm muted">An overdue road goes first. After that the order follows demand: vehicles waiting, how long they have waited, how full the road is and how many vehicles are on it. The order is worked out again after every turn.</p>

      <h3>Safety rules always applied</h3>
      <ul className="list-disc pl-5 text-sm">{guide.rules.map(r => <li key={r}>{r}</li>)}</ul>
      <p className="mt-3 text-sm muted">Counts come from the recorded video. Drivers in a recording do not react to the signals on this screen.</p>
    </section>
  )
}

export const ordinal = (n: number) => `${n}${['th', 'st', 'nd', 'rd'][n % 100 > 10 && n % 100 < 14 ? 0 : n % 10 < 4 ? n % 10 : 0]}`
