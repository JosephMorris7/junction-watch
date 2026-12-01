import { useCallback, useEffect, useRef, useState, type RefObject } from 'react'
import { ApiError, api } from '../api'
import type { Command, Signals } from '../types'

/** The simulated signal as the server holds it. The server applies the safety rules; this only asks and shows. */
export function useSignals(jobId: string, video: RefObject<HTMLVideoElement | null>, enabled: boolean) {
  const [signals, setSignals] = useState<Signals | null>(null)
  const [refused, setRefused] = useState('')
  const [offline, setOffline] = useState(false)
  const asked = useRef(0), shown = useRef(0), heard = useRef(Date.now())
  // The moment of video on screen: the server checks it for people in the way.
  const moment = () => Math.max(0, Math.round((video.current?.currentTime ?? 0) * 10) / 10)

  // Replies can overtake each other; an older one must never replace a newer one.
  const show = (n: number, next: Signals) => { if (n > shown.current) { shown.current = n; heard.current = Date.now(); setSignals(next); setOffline(false) } }
  const read = useCallback(() => {
    const n = ++asked.current
    api<Signals>(`/jobs/${jobId}/signals?t=${moment()}`).then(s => show(n, s)).catch(() => { if (n > shown.current) setOffline(true) })
  }, [jobId])

  useEffect(() => {
    if (!enabled) return
    heard.current = Date.now()
    read()
    const timer = setInterval(() => {
      if (document.hidden) return  // a tab nobody is looking at must not influence the lights
      if (Date.now() - heard.current > 3000) setOffline(true)  // a server that stops answering, without an error
      read()
    }, 500)
    return () => clearInterval(timer)
  }, [enabled, read])

  useEffect(() => {
    if (!refused) return
    const timer = setTimeout(() => setRefused(''), 8000)
    return () => clearTimeout(timer)
  }, [refused])

  const send = (command: Command, phase?: string) => {
    const n = ++asked.current
    setRefused('')
    api<Signals>(`/jobs/${jobId}/signals`, 'POST', { command, phase, t: moment() }).then(s => show(n, s)).catch(e => {
      setRefused(e instanceof ApiError ? e.message : 'The request did not reach the server. Nothing was changed.')
      read()
    })
  }
  return { signals, refused, offline, send }
}
export type Control = ReturnType<typeof useSignals>
