import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { World } from '../three/world'
import type { SceneData } from '../types'

/** A real earlier analysis replaying in 3D on the front page. */
export default function Preview3D({ jobId, onMissing }: { jobId: string; onMissing: () => void }) {
  const host = useRef<HTMLDivElement>(null)
  const [data, setData] = useState<SceneData | null>(null)
  useEffect(() => { setData(null); api<SceneData>(`/jobs/${jobId}/files/scene.json`).then(setData).catch(onMissing) }, [jobId])
  useEffect(() => {
    if (!data || !host.current) return
    const length = data.times[data.times.length - 1] || 1
    // Start a third of the way in, when the clip is usually busy.
    const started = performance.now() - length * 333
    let world: World
    try { world = new World(host.current, data, () => ((performance.now() - started) / 1000) % length, true) }
    catch { onMissing(); return }
    const watch = new ResizeObserver(() => world.resize())
    watch.observe(host.current)
    return () => { watch.disconnect(); world.dispose() }
  }, [data])
  return <div ref={host} className="scene preview" data-testid="preview" />
}
