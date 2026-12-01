import { useEffect, useState } from 'react'
import Logo from './Logo'
import { api } from './api'
import Configure from './pages/Configure'
import Home from './pages/Home'
import JobPage from './pages/JobPage'
import Login from './pages/Login'
import Preparing from './pages/Preparing'

export interface Me { user: string; auth: boolean; max_upload_mb: number }
export const go = (path: string) => { window.location.hash = path }

export default function App() {
  const [me, setMe] = useState<Me | null | undefined>(undefined)
  const [route, setRoute] = useState(window.location.hash.slice(1))
  const load = () => api<Me>('/me').then(setMe).catch(() => setMe(null))
  useEffect(() => {
    load()
    const change = () => { setRoute(window.location.hash.slice(1)); window.scrollTo(0, 0) }
    const out = () => setMe(null)
    window.addEventListener('hashchange', change)
    window.addEventListener('logout', out)
    return () => { window.removeEventListener('hashchange', change); window.removeEventListener('logout', out) }
  }, [])
  if (me === undefined) return <p className="p-8">Loading…</p>
  if (me === null) return <Login onDone={load} />
  const [page, id, extra] = route.split('/').filter(Boolean)
  return (
    <>
      <header className="app-head">
        <a href="#/" aria-label="Junction Watch home"><h1><Logo /></h1></a>
        <div id="page-tools" className="flex min-w-0 flex-1 items-center justify-end gap-3" />
        <div className="flex shrink-0 items-center gap-1">
          {page && <a className="btn" href="#/">New video</a>}
          {me.auth && <button className="btn quiet" onClick={() => api('/logout', 'POST').finally(() => setMe(null))}>Log out</button>}
        </div>
      </header>
      <main className={page === 'job' || page === 'results' ? 'mx-auto max-w-[1920px]' : 'mx-auto max-w-[1920px] px-4 py-5'}>
        {page === 'configure' && id ? <Configure key={id + extra} videoId={id} jobId={extra} />
          : page === 'video' && id ? <Preparing key={id} videoId={id} />
          : (page === 'job' || page === 'results') && id ? <JobPage key={id} jobId={id} />
          : <Home me={me} />}
      </main>
    </>
  )
}
