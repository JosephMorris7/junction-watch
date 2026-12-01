import { useState } from 'react'
import { api } from '../api'
import type { Decision, Results } from '../types'
import { Message, roadNames } from '../ui'
import type { Advice } from './insights'

/** The reasoning behind the banner, for anyone who wants to question it. */
export default function Why({ data, jobId, advice, onDecisions }: { data: Results; jobId: string; advice: Advice; onDecisions: (d: Decision[]) => void }) {
  const [error, setError] = useState('')
  const step = advice.step
  const decision = data.decisions.find(d => d.step === step.index)
  const names = roadNames(data)
  const decide = (value: string) => api<Decision[]>(`/jobs/${jobId}/decisions/${step.index}`, 'POST', { decision: value }).then(onDecisions).catch(e => setError(e.message))
  return (
    <div>
      <h3 className="font-bold">Why this suggestion</h3>
      <p>Planned step: {step.action}{step.green_s ? ` for ${step.green_s} s, then ${step.amber_s} s amber and ${step.all_red_s} s all red` : ''}.</p>
      <ul className="list-disc pl-5">{step.reasons.map(r => <li key={r}>{r}</li>)}</ul>
      <div className="mt-2 overflow-x-auto"><table>
        <thead><tr><th>Road</th><th>Vehicles</th><th>Waiting</th><th>Longest wait</th><th>Demand score</th></tr></thead>
        <tbody>{step.scores.map(s => <tr key={s.phase}><td>{s.approaches.map(a => names[a]).join(' and ')}</td><td>{s.vehicles}</td><td>{s.queue}</td><td>{s.longest_wait_s} s</td><td>{s.score}</td></tr>)}</tbody>
      </table></div>
      <h3 className="mt-3 font-bold">Safety rules followed</h3>
      <ul className="list-disc pl-5">{step.constraints.map(c => <li key={c}>{c}</li>)}</ul>
      {!advice.held && <div className="mt-3 flex flex-wrap items-center gap-2">
        <span>Do you agree with this step?</span>
        <button className="btn" aria-pressed={decision?.decision === 'approved'} onClick={() => decide('approved')}>Agree</button>
        <button className="btn" aria-pressed={decision?.decision === 'rejected'} onClick={() => decide('rejected')}>Disagree</button>
        {decision && <span className="muted">Saved in the report.</span>}
      </div>}
      <Message text={error} />
    </div>
  )
}
