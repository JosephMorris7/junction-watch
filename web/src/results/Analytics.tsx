import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { Results } from '../types'
import { Card, clock, colour, roadNames } from '../ui'

export default function Analytics({ data }: { data: Results }) {
  const names = roadNames(data)
  const ids = Object.keys(names) as (keyof typeof names)[]
  const rows = data.timeline
  const dash: Record<string, string> = { A: '', B: '7 3', C: '2 3', D: '10 3 2 3' }
  const common = <>
    <CartesianGrid stroke="var(--line)" vertical={false} />
    <XAxis dataKey="start_s" tickFormatter={(v: number) => clock(v)} stroke="var(--muted)" fontSize={12} />
    <YAxis allowDecimals={false} stroke="var(--muted)" fontSize={12} width={32} />
    <Tooltip labelFormatter={v => `From ${clock(Number(v))}`} contentStyle={{ background: 'var(--raised)', border: '1px solid var(--line)' }} itemStyle={{ color: 'var(--ink)' }} cursor={{ fill: 'var(--raised)', stroke: 'var(--muted)' }} />
  </>
  const lines = (prefix: string, title: string) => (
    <Card title={title}>
      <ResponsiveContainer width="100%" height={230}>
        <LineChart data={rows}>{common}<Legend formatter={v => <span style={{ color: 'var(--ink)' }}>{v}</span>} />
          {ids.map(l => <Line key={l} name={names[l]} dataKey={`${prefix}_${l}`} stroke={colour(l)} strokeDasharray={dash[l]} strokeWidth={2} dot={false} isAnimationActive={false} />)}
        </LineChart>
      </ResponsiveContainer>
    </Card>
  )
  const bars = (key: string, name: string) => (
    <Card title={name}>
      <ResponsiveContainer width="100%" height={200}>
        <BarChart data={rows}>{common}<Bar name={name} dataKey={key} fill="var(--a)" radius={[4, 4, 0, 0]} maxBarSize={30} isAnimationActive={false} /></BarChart>
      </ResponsiveContainer>
    </Card>
  )
  const keys = rows[0] ? Object.keys(rows[0]) : []
  const heading = (k: string) => k.replace(/_([A-D])$/, (_, l: keyof typeof names) => `: ${names[l]}`).replace(/_/g, ' ')
  return (
    <>
      <div className="grid gap-4 lg:grid-cols-2">
        {ids.length > 0 && lines('queue', 'Longest queue in each 10 seconds')}
        {ids.length > 0 && lines('arrivals', 'New vehicles in each 10 seconds')}
        {bars('vehicles', 'Most vehicles in view')}
        {bars('pedestrians', 'Most people in view')}
      </div>
      <Card><details><summary className="cursor-pointer font-semibold">All chart values as a table</summary>
        <div className="mt-2 max-h-96 overflow-auto"><table><thead><tr>{keys.map(k => <th key={k}>{heading(k)}</th>)}</tr></thead>
          <tbody>{rows.map(r => <tr key={r.start_s}>{keys.map(k => <td key={k}>{r[k]}</td>)}</tr>)}</tbody></table></div>
      </details></Card>
    </>
  )
}
