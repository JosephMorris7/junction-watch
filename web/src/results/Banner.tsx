import { useState } from 'react'
import type { Letter, Sighting } from '../types'
import { people } from '../ui'
import { Deciding, Steps } from './Guide'
import type { Advice, Light } from './insights'
import type { Control } from './useSignals'

function SignalHead({ light }: { light: Light }) {
  return (
    <div aria-hidden className="signal-head self-start">
      {(['stop', 'amber', 'go'] as const).map(c => <span key={c} data-on={light === c} style={{ ['--lit' as string]: `var(--${c}-lamp)` }} />)}
    </div>
  )
}

/** The one thing to read: what to do now, why, and for how long. */
export default function Banner({ advice, control, names, analysis }: { advice: Advice | null; control: Control; names: Names; analysis: Opener }) {
  const light = advice?.light ?? 'idle'
  const [asking, setAsking] = useState(false)
  const guide = control.offline ? null : control.signals?.guide
  return (
    <section aria-label="What to do now" className="order-card" data-light={light}>
      <div className="order-top">
        <SignalHead light={light} />
        {advice && advice.seconds !== null && <Seconds value={advice.seconds} label="seconds" />}
      </div>
      <p className="order-mode">{advice ? 'Suggested now' : 'No signal advice for this video'}</p>
      <p className="order-title" data-testid="action">{advice?.title ?? 'Counting only'}</p>
      <p className="order-why">{advice?.why ?? 'There was too little moving traffic to work out the roads. Use at least one minute of video.'}</p>
      {guide ? <>
        <Deciding guide={guide} {...analysis} />
        <Steps guide={guide} control={control} />
      </> : advice?.next && <p className="order-next">{advice.held ? 'When clear' : 'After that'}: {advice.next}</p>}
      {advice && <div className="order-actions">
        {asking && control.signals && !control.offline
          ? <RoadPicker control={control} names={names} onDone={() => setAsking(false)} />
          : <>
            <button className="act main" onClick={() => control.send('take')} disabled={control.offline}>Take control</button>
            <button className="act halt" onClick={() => control.send('stop')} disabled={control.offline}>Stop all vehicles</button>
            <button className="act siren" onClick={() => setAsking(true)} disabled={control.offline || !control.signals}>Ambulance coming</button>
          </>}
        <Footnote control={control} />
      </div>}
    </section>
  )
}

type Names = Partial<Record<Letter, string>>
/** Opens or closes the full analysis. */
type Opener = { open: boolean; onOpen: () => void }

/** One tap per road: which one is the ambulance on? */
function RoadPicker({ control, names, onDone, onCancel = onDone }: { control: Control; names: Names; onDone: () => void; onCancel?: () => void }) {
  const phases = control.signals!.phases
  const current = control.signals!.state?.ambulance?.phase
  return (
    <div role="group" aria-label="Which road is the ambulance on?" className="picker">
      <p className="picker-ask">Which road is the ambulance on?</p>
      {(Object.keys(names) as Letter[]).map(id => {
        const phase = phases.find(p => p.approaches.includes(id))
        return phase && <button key={id} className="act" disabled={phase.id === current} onClick={() => { control.send('emergency', phase.id); onDone() }}>{names[id]}</button>
      })}
      <button className="act quiet" onClick={onCancel}>Cancel</button>
    </div>
  )
}

/** Shown when the video seems to contain an ambulance. Nothing changes unless the officer says so. */
export function SpottedCard({ found, picture, control, names, onHandled }: { found: Sighting; picture: string; control: Control; names: Names; onHandled: () => void }) {
  const [asking, setAsking] = useState(false)
  const signals = control.signals
  const phase = signals?.phases.find(p => found.approach && p.approaches.includes(found.approach))
  const name = found.approach ? names[found.approach] : undefined
  return (
    <section aria-label="Possible ambulance" className="order-card" data-light="idle" data-ambulance>
      <p className="order-mode !mt-0">Needs your check</p>
      <p className="order-title" data-testid="action">Possible ambulance{name ? ` on ${name}` : ''}</p>
      <img className="spotted" src={picture} alt="The vehicle that looks like an ambulance" />
      <p className="order-why">{signals ? 'Check the picture. Priority starts only if you ask for it.' : 'Check the picture. There are no signals to control on this video.'}</p>
      <div className="order-actions">
        {asking && signals ? <RoadPicker control={control} names={names} onDone={onHandled} onCancel={() => setAsking(false)} /> : <>
          {signals && phase && <button className="act main" onClick={() => { control.send('emergency', phase.id); onHandled() }}>Give priority to {name}</button>}
          {signals && <button className={phase ? 'act' : 'act main'} onClick={() => setAsking(true)}>{phase ? 'Another road' : 'Choose its road'}</button>}
          <button className={signals ? 'act' : 'act main'} onClick={onHandled}>Not an ambulance</button>
          {signals && <button className="act halt" onClick={() => control.send('stop')}>Stop all vehicles</button>}
        </>}
        {signals && <Footnote control={control} />}
      </div>
    </section>
  )
}

const Seconds = ({ value, label }: { value: number; label: string }) =>
  <p className="order-seconds"><b>{value}</b><span>{label}</span></p>

function Footnote({ control }: { control: Control }) {
  return <>
    {control.refused && <p role="alert" className="refusal">{control.refused}</p>}
    {control.offline && <p role="alert" className="refusal">No contact with the server. The signal buttons are off.</p>}
    <p className="order-sim">Simulated signal. Real traffic lights are not changed.</p>
  </>
}

/** Shown while the officer is in charge: what the simulated lights show, what is coming, and the buttons. */
export function ControlCard({ control, names, analysis }: { control: Control; names: Names; analysis: Opener }) {
  const [asking, setAsking] = useState(false)
  const signals = control.signals!, state = signals.state!, guide = signals.guide
  const road = (ids: Letter[]) => ids.map(id => names[id] ?? id).join(' and ')
  if (control.offline) return (
    <section aria-label="Your signal control" className="order-card" data-light="idle">
      <div className="order-top"><SignalHead light="idle" /></div>
      <p className="order-title mt-5" data-testid="action">Signal state unknown</p>
      <p className="order-why">Do not rely on any colour shown before.</p>
      <div className="order-actions"><Footnote control={control} /></div>
    </section>
  )
  const light: Light = state.stage === 'green' ? 'go' : state.stage === 'amber' ? 'amber' : 'stop'
  const [title, line] = {
    green: [`${road(state.approaches)} ${state.approaches.length > 1 ? 'are' : 'is'} green`, 'It turns red by itself when the time runs out.'],
    amber: [`Amber for ${road(state.approaches)}`, 'Changing to red.'],
    clearing: ['All roads red', 'A pause so the junction can empty.'],
    red: ['All roads red', 'Choose a road to turn green, or let people cross.'],
    walk: ['People are crossing', 'The walk signal is on and every vehicle is stopped.'],
    walk_clear: ['People finishing crossing', 'Vehicles stay stopped until they have had time to cross.'],
  }[state.stage]
  const p = state.pending
  const phase = signals.phases.find(x => x.id === p?.phase)
  const next = p && { go: `${road(phase?.approaches ?? [])} turns green ${p.when}.`, walk: `People cross ${p.when}.`, stop: `Stopping ${p.when}.`, release: `Handing back ${p.when}.` }[p.kind]
  const head = <div className="order-top">
    <SignalHead light={light} />
    {state.seconds !== null && <Seconds value={state.seconds} label={state.stage === 'green' ? 'seconds at most' : 'seconds'} />}
  </div>
  const ambulance = state.ambulance
  if (ambulance) {
    const target = road(ambulance.approaches)
    const progress = ambulance.green ? `${target} is green. Every other road is red.`
      : ambulance.waiting_for === 'people' && signals.people ? `Waiting: ${people(signals.people.count)} ${signals.people.count === 1 ? 'is' : 'are'} on ${signals.people.where}. Green follows when clear.`
      : ambulance.waiting_for === 'walk' ? 'People are finishing their crossing. Green follows.'
      : 'Changing the signals: amber, then all roads red, then green.'
    return (
      <section aria-label="Ambulance priority" className="order-card" data-light={light} data-ambulance>
        {head}
        <p className="order-mode">Ambulance priority</p>
        <p className="order-title" data-testid="action">{ambulance.green ? `Clear way on ${target}` : `Clearing the way for ${target}`}</p>
        <p className="order-why" data-testid="progress">{progress}</p>
        {state.note && <p className="order-flag">{state.note}</p>}
        {guide && <>
          <Deciding guide={guide} {...analysis} />
          <Steps guide={guide} control={control} />
        </>}
        <div className="order-actions">
          {asking ? <RoadPicker control={control} names={names} onDone={() => setAsking(false)} /> : <>
            <button className="act main" onClick={() => control.send('passed')}>Ambulance has passed</button>
            <button className="act siren" onClick={() => setAsking(true)}>It is on another road</button>
            <button className="act halt" onClick={() => control.send('stop')}>Stop all vehicles</button>
          </>}
          <Footnote control={control} />
        </div>
      </section>
    )
  }
  return (
    <section aria-label="Your signal control" className="order-card" data-light={light} data-control>
      {head}
      <p className="order-mode">You are in control</p>
      <p className="order-title" data-testid="action">{title}</p>
      {(state.note || !guide) && <p className="order-why">{state.note ?? line}</p>}
      {next && <p className="order-pending" data-testid="pending">Next: {next}</p>}
      {signals.people && guide?.decision !== 'clearance' && <p className="order-flag">Green is locked: {people(signals.people.count)} {signals.people.count === 1 ? 'is' : 'are'} on {signals.people.where}.</p>}
      {guide && <div className="advice">
        <p className="advice-title" data-testid="advice">{guide.headline}</p>
        <p className="advice-why">{guide.why}</p>
        <Deciding guide={guide} {...analysis} />
        <Steps guide={guide} control={control} act />
      </div>}
      <div className="order-actions">
        {asking ? <RoadPicker control={control} names={names} onDone={() => setAsking(false)} /> : <>
          <button className="act halt" onClick={() => control.send('stop')}>Stop all vehicles</button>
          <button className="act siren" onClick={() => setAsking(true)}>Ambulance coming</button>
          <button className="act" onClick={() => control.send('walk')} aria-pressed={p?.kind === 'walk' || state.stage === 'walk'}>Let people cross</button>
          <button className="act" onClick={() => control.send('release')} aria-pressed={p?.kind === 'release'}>Hand back</button>
        </>}
        <Footnote control={control} />
      </div>
    </section>
  )
}
