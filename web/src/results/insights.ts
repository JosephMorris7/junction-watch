import type { Event, Letter, Results, Signals, Snapshot, Step } from '../types'
import { people } from '../ui'

export const snapshotAt = (live: Snapshot[], t: number) => {
  let found = live[0]
  for (const s of live) { if (s.t > t + 0.05) break; found = s }
  return found
}

export interface Hold { count: number; where: 'a crossing' | 'the road' }

/** People who make any green unsafe right now. Looks back 2 s so a missed detection does not release the hold. */
export function peopleInTheWay(data: Results, t: number): Hold | null {
  const recent = data.live.filter(s => s.t <= t + 0.05 && s.t >= t - 2)
  const crossing = Math.max(0, ...recent.map(s => s.pedestrians.on_crossing))
  if (crossing) return { count: crossing, where: 'a crossing' }
  // With no crossings marked, nobody on the road can be assumed safe.
  const road = data.config.crossings.length ? 0 : Math.max(0, ...recent.map(s => s.pedestrians.on_road))
  return road ? { count: road, where: 'the road' } : null
}

export type Light = 'go' | 'amber' | 'stop' | 'idle'
export interface Advice {
  light: Light; title: string; why: string; greens: Letter[]
  seconds: number | null; step: Step; next: string | null; held: boolean
}

const list = (items: string[]) => items.join(' and ')
const are = (n: number, what: string) => `${n} ${what}${n === 1 ? ' is' : 's are'}`

/** The suggestion at this moment, in everyday words. */
export function adviceAt(data: Results, t: number, names: Partial<Record<Letter, string>>): Advice | null {
  const plan = data.plan
  if (!plan.length) return null
  let at = 0
  for (let i = 0; i < plan.length; i++) if (plan[i].start_s <= t + 0.05) at = i
  const step = plan[at], later = plan[at + 1]
  const road = (ids: Letter[]) => list(ids.map(id => names[id] ?? id))
  const headline = (s: Step) => s.type === 'vehicle' ? `Let ${road(s.approaches)} go`
    : s.type === 'pedestrian' ? 'Stop vehicles and let people cross' : s.type === 'clearance' ? 'Stop all vehicles' : 'No change needed'
  const again = later?.type === 'vehicle' && step.type === 'vehicle' && later.phase === step.phase
  const next = !later ? null : again ? `${road(later.approaches)} gets another turn` : headline(later)
  const base = { step, held: false, greens: [] as Letter[], next }
  const elapsed = Math.max(0, t - step.start_s)
  const left = (end: number) => Math.max(1, Math.ceil(end - elapsed))
  const hold = peopleInTheWay(data, t)

  // A person seen in the way overrides any green, whatever the plan said when this step began.
  if (hold && (step.type === 'vehicle' || step.type === 'hold')) return {
    ...base, held: true, light: 'stop', title: 'Stop all vehicles', seconds: null,
    why: `${people(hold.count)} ${hold.count === 1 ? 'is' : 'are'} on ${hold.where}.`,
    next: step.type === 'vehicle' ? headline(step) : null,  // the planned turn, once the road is clear
  }
  if (step.type === 'vehicle') {
    const green = step.green_s!, amber = step.amber_s!
    const waiting = step.pedestrians.waiting
    if (elapsed >= green + amber) return { ...base, light: 'stop', title: 'Stop all vehicles', why: 'A short pause with every road stopped, before the next turn.', seconds: left(green + amber + step.all_red_s) }
    if (elapsed >= green) return { ...base, light: 'amber', greens: step.approaches, title: `Amber for ${road(step.approaches)}`, why: 'Its turn is ending.', seconds: left(green + amber) }
    const score = step.scores.find(s => s.phase === step.phase)
    const turn = step.reasons.some(r => r.includes('has not had green'))
    let why = turn ? `${road(step.approaches)} has waited longest for its turn.`
      : score?.queue ? `${are(score.queue, 'vehicle')} waiting there. It needs the turn most.`
      : score ? `${are(score.vehicles, 'vehicle')} on that road. It has the most traffic now.` : ''
    if (waiting) why += ` ${people(waiting)} waiting to cross, so keep this turn short.`
    return { ...base, light: 'go', greens: step.approaches, title: headline(step), why, seconds: left(green) }
  }
  if (step.type === 'pedestrian') {
    const walk = step.walk_s!, clear = step.clearance_s!
    if (elapsed < walk) return { ...base, light: 'stop', title: headline(step), why: `${people(step.pedestrians.waiting)} waiting to cross.`, seconds: left(walk) }
    return { ...base, light: 'stop', title: 'Keep vehicles stopped', why: 'Giving people time to finish crossing.', seconds: left(walk + clear + step.all_red_s) }
  }
  if (step.type === 'clearance') return {
    ...base, next: later?.type === 'clearance' ? null : next, light: 'stop', title: headline(step), seconds: left(step.end_s - step.start_s),
    why: step.pedestrians.on_crossing ? 'People were seen on a crossing.' : 'People were seen on the road.',
  }
  return { ...base, light: 'idle', title: headline(step), why: 'No vehicles or people are waiting.', seconds: null }
}

/** What a road's own sign shows under the current suggestion. */
export const roadSignal = (advice: Advice | null, id: Letter) =>
  !advice || advice.light === 'idle' ? null : advice.greens.includes(id) ? (advice.light === 'amber' ? 'amber' as const : 'go' as const) : 'stop' as const
export type Signal = 'go' | 'amber' | 'stop'
export type Lights = Partial<Record<Letter, Signal>>
export const SIGNAL_WORD = { go: 'GO', amber: 'AMBER', stop: 'STOP' } as const

/** What each road shows: the officer's simulated signal when in control, otherwise the suggestion. */
export function lightsFor(roads: Letter[], advice: Advice | null, signals: Signals | null): Lights {
  const own = signals?.controlled ? signals.state : null
  return Object.fromEntries(roads.map(id => [id, own ? (!own.approaches.includes(id) ? 'stop' : own.stage === 'amber' ? 'amber' : 'go') : roadSignal(advice, id) ?? undefined]))
}

const PLAIN: Record<string, string> = {
  'Pedestrian exposed to moving vehicle': 'A moving vehicle came close to a person',
  'Vehicle approaching occupied crossing': 'A vehicle drove towards a person on the crossing',
  'Pedestrian entering vehicle path': 'A person stepped into the path of a vehicle',
  'Pedestrian crossing between vehicles': 'A person walked between vehicles',
  'Collision-course conflict (TTC)': 'A vehicle and a person may have nearly collided',
  'Crossing paths with short gap (PET)': 'A person and a vehicle passed the same spot seconds apart',
  'Possible hard braking near pedestrian': 'A vehicle may have braked hard near a person',
  'Blocked pedestrian crossing': 'A vehicle stopped on the crossing',
  'Long pedestrian wait': 'Someone waited a long time to cross',
  'Crossing outside marked crossing': 'A person crossed away from the crossing',
}
export const plainEvent = (e: Event) => PLAIN[e.category] ?? e.category
export const SERIOUSNESS = { Low: 'Minor', Medium: 'Worth checking', High: 'Serious', Critical: 'Urgent' } as const

export const TRAFFIC: Record<string, string> = { Light: 'Light', Moderate: 'Busy', Heavy: 'Very busy', Severe: 'Jammed' }
