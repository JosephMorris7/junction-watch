import { useState, type FormEvent } from 'react'
import { api } from '../api'
import { Message } from '../ui'
import Logo from '../Logo'

export default function Login({ onDone }: { onDone: () => void }) {
  const [username, setUsername] = useState('officer')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const submit = (e: FormEvent) => {
    e.preventDefault()
    api('/login', 'POST', { username, password }).then(onDone).catch(x => setError(x.message))
  }
  return (
    <main className="relative grid min-h-dvh items-center gap-10 overflow-hidden px-6 py-10 lg:grid-cols-[minmax(0,1fr)_420px] lg:px-[7vw]">
      <div className="night-road" aria-hidden><div /></div>
      <section className="relative flex items-center gap-10 self-start lg:self-center">
        <div className="signal-head signal-cycle max-sm:hidden" aria-hidden><span /><span /><span /></div>
        <div>
          <Logo large />
          <p className="hero-title mt-8 max-w-xl">Every road, every person, one clear call</p>
          <p className="mt-5 max-w-md text-lg muted">Decision help from recorded CCTV, shown as a live 3D junction. It does not control any real signal.</p>
        </div>
      </section>
      <form onSubmit={submit} className="glass relative flex w-full max-w-md flex-col gap-5 justify-self-center rounded-[28px] p-8">
        <h1 className="text-2xl font-bold">Log in</h1>
        <label className="text-sm font-semibold muted">Username<input className="field mt-1.5 w-full text-(--ink)" value={username} onChange={e => setUsername(e.target.value)} autoComplete="username" /></label>
        <label className="text-sm font-semibold muted">Password<input className="field mt-1.5 w-full text-(--ink)" type="password" value={password} onChange={e => setPassword(e.target.value)} autoComplete="current-password" autoFocus /></label>
        <Message text={error} />
        <button className="btn primary !py-3 !text-base">Log in</button>
      </form>
    </main>
  )
}
