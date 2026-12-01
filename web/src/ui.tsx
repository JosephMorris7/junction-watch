import type { ReactNode } from 'react'
import type { Letter, Level, Results } from './types'

export function Card({ title, aside, children, className = '' }: { title?: ReactNode; aside?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`surface min-w-0 p-5 ${className}`}>
      {(title || aside) && <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-xl font-bold">{title}</h2>{aside}
      </div>}
      {children}
    </section>
  )
}

export function Stat({ label, value, note }: { label: string; value: ReactNode; note?: string }) {
  const missing = value === null || value === undefined
  return (
    <div>
      <div className="text-sm muted">{label}</div>
      <div className={missing ? 'mt-1 text-sm' : 'text-3xl font-light tabular-nums'}>{missing ? 'Not measured' : value}</div>
      {note && <div className="text-xs muted">{note}</div>}
    </div>
  )
}

const icons: Record<string, string> = { Low: '●', Medium: '▲', High: '◆', Critical: '✖', Light: '●', Moderate: '▲', Heavy: '◆', Severe: '✖' }
export const tone = (word: string) => `var(--${({ Light: 'low', Moderate: 'medium', Heavy: 'high', Severe: 'critical' } as Record<string, string>)[word] ?? word.toLowerCase()})`

/** Status is always icon + word, never colour alone. */
export function Badge({ value }: { value: Level | string }) {
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap rounded bg-(--bg) px-2 py-0.5 text-xs">
      <span style={{ color: tone(value) }} aria-hidden>{icons[value] ?? '○'}</span>{value}
    </span>
  )
}

export const clock = (s: number) => `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(Math.floor(s % 60)).padStart(2, '0')}`
export const show = (v: number | string | null | undefined, unit = '') => (v === null || v === undefined ? 'Not measured' : `${v}${unit}`)
export const words = (s: string) => s.replace(/_/g, ' ')
export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`
export const people = (n: number) => plural(n, 'person', 'people')
export const counted = (kind: string, n: number) => kind === 'person' ? people(n) : plural(n, words(kind), kind === 'bus' ? 'buses' : undefined)
export const byType = (types: Record<string, number>) => Object.entries(types).filter(([, n]) => n).map(([k, n]) => counted(k, n)).join(', ')
export const objectNames = (objects: { id: number; type: string }[]) => objects.map(o => `${words(o.type)} ${o.id % 10_000_000}`).join(', ')
export const Message = ({ text }: { text: string }) => (text ? <p role="alert" className="my-2 text-sm font-semibold text-(--critical)">{text}</p> : null)

export const colour = (l: string) => `var(--${l.toLowerCase()})`
export const roadNames = (data: Results): Partial<Record<Letter, string>> =>
  Object.fromEntries(data.approaches.filter(a => a.configured).map(a => [a.id, a.name || `Approach ${a.id}`]))
export const setupText = (data: Results) => {
  const s = data.setup
  if (!s) return ''
  if (s.mode === 'known') return `Known camera: ${s.camera}`
  if (s.mode === 'auto') return 'New camera: roads were guessed from how vehicles moved'
  if (s.mode === 'detection') return 'Counting only: too little movement to work out the roads'
  return 'Using the zones marked for this camera.'
}
