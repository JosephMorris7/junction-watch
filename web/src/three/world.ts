// The 3D junction: road, vehicles and people at the estimated positions, moved in step with the video.
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js'
import type { Ground, Letter, SceneData, SceneObject } from '../types'
import { DANGER_HEX, NO_ROAD_HEX, PARKED_HEX, PERSON_HEX, ROAD_HEX, makeModel, type Model } from './models'

export type Signal = 'go' | 'amber' | 'stop'
export interface Picked { id: number; kind: string; road: Letter | null; parked: boolean; waited: number; alert: boolean }
export const WAITING = 1
export const ALERT = 2

const SIGNAL_HEX = { go: '#2bd98f', amber: '#ffbc3d', stop: '#ff4a5c' }
const LAMPS = [['stop', '#ff4a5c'], ['amber', '#ffc54a'], ['go', '#34f0a0']] as const  // top to bottom
const UNLIT = '#1d2636'
const FOV = 40

/** Ground (x right, z ahead) to the 3D world, where "ahead" is -z. */
const place = (x: number, z: number, y = 0) => new THREE.Vector3(x, y, -z)

function flat(outline: Ground[], y: number, material: THREE.Material, holes: Ground[][] = []) {
  const path = (points: Ground[]) => points.map(([x, z]) => new THREE.Vector2(x, z))
  const shape = new THREE.Shape(path(outline))
  holes.forEach(h => shape.holes.push(new THREE.Path(path(h))))
  const mesh = new THREE.Mesh(new THREE.ShapeGeometry(shape).rotateX(-Math.PI / 2), material)
  mesh.position.y = y
  mesh.receiveShadow = true
  return mesh
}

function line(points: Ground[], y: number, colour: string, opacity = 1, closed = true) {
  const all = closed ? [...points, points[0]] : points
  const geometry = new THREE.BufferGeometry().setFromPoints(all.map(([x, z]) => place(x, z, y)))
  return new THREE.Line(geometry, new THREE.LineBasicMaterial({ color: colour, transparent: opacity < 1, opacity }))
}

/** The halo around a lit lamp. */
function glow() {
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = 128
  const paint = canvas.getContext('2d')!
  const fade = paint.createRadialGradient(64, 64, 6, 64, 64, 64)
  fade.addColorStop(0, 'rgba(255,255,255,.9)')
  fade.addColorStop(0.3, 'rgba(255,255,255,.32)')
  fade.addColorStop(1, 'rgba(255,255,255,0)')
  paint.fillStyle = fade
  paint.fillRect(0, 0, 128, 128)
  return new THREE.CanvasTexture(canvas)
}

/** A signal post. The head always faces the viewer, so the lamps can be read from any angle. */
function signalPost(at: Ground) {
  const metal = new THREE.MeshStandardMaterial({ color: '#05080f', roughness: 0.45, metalness: 0.3 })
  const steel = new THREE.MeshStandardMaterial({ color: '#8399c2', roughness: 0.4, metalness: 0.3, emissive: '#2b3d63' })
  const halo = glow()
  const group = new THREE.Group(), head = new THREE.Group()
  group.position.copy(place(at[0], at[1]))
  const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.22, 3.6, 12), steel)
  pole.position.y = 1.8
  pole.castShadow = true
  const housing = new THREE.BoxGeometry(1.5, 3.7, 0.3)
  head.add(new THREE.Mesh(housing, metal))
  head.add(new THREE.LineSegments(new THREE.EdgesGeometry(housing), new THREE.LineBasicMaterial({ color: '#93abd6' })))
  const disc = new THREE.CircleGeometry(0.5, 28)
  const lamps = LAMPS.map((_, i) => {
    const lamp = new THREE.Mesh(disc, new THREE.MeshBasicMaterial({ color: UNLIT, fog: false }))
    lamp.position.set(0, 1.15 - i * 1.15, 0.17)
    const shine = new THREE.Sprite(new THREE.SpriteMaterial({ map: halo, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, fog: false }))
    shine.position.set(0, 1.15 - i * 1.15, 0.3)
    shine.scale.setScalar(4.2)
    shine.visible = false
    head.add(lamp, shine)
    return { lens: lamp.material, shine }
  })
  group.add(pole, head)
  group.visible = false
  return { group, head, lamps }
}

/** Where a road's signal stands: past the roadside end of its stop line, or else at the nearest road edge. */
function postPlace(road: SceneData['roads'][number], middle: THREE.Vector3): Ground {
  if (road.stop_line) {
    const away = ([x, z]: Ground) => Math.hypot(x - middle.x, z + middle.z)
    const [a, b] = road.stop_line
    const [end, other] = away(a) > away(b) ? [a, b] : [b, a]
    const length = Math.hypot(end[0] - other[0], end[1] - other[1]) || 1
    return [end[0] + (end[0] - other[0]) / length * 1.4, end[1] + (end[1] - other[1]) / length * 1.4]
  }
  const [x, z] = road.label
  const edge = road.area.reduce((best, p) => Math.hypot(p[0] - x, p[1] - z) < Math.hypot(best[0] - x, best[1] - z) ? p : best, road.area[0] ?? road.label)
  return edge
}

/** A raised paved strip along a road edge, as one shape so it is cheap to draw. */
function edging(ring: Ground[], width: number, material: THREE.Material) {
  const pieces = ring.map(([x, z], i) => {
    const [x2, z2] = ring[(i + 1) % ring.length]
    const a = place(x, z), b = place(x2, z2), middle = a.clone().add(b).multiplyScalar(0.5)
    return new THREE.BoxGeometry(a.distanceTo(b) + width * 0.5, 0.08, width * 0.5)
      .rotateY(-Math.atan2(b.z - a.z, b.x - a.x)).translate(middle.x, -0.005, middle.z)
  })
  const mesh = new THREE.Mesh(mergeGeometries(pieces), material)
  pieces.forEach(p => p.dispose())
  mesh.receiveShadow = true
  return mesh
}

const percentile = (values: number[], p: number) => values[Math.min(values.length - 1, Math.max(0, Math.round(p * (values.length - 1))))]

interface Actor extends Model {
  data: SceneObject; rows: Map<number, number>; ring: THREE.Mesh; base: string; shown: boolean; flags: number
}

export class World {
  private renderer: THREE.WebGLRenderer
  private scene = new THREE.Scene()
  private camera = new THREE.PerspectiveCamera(FOV, 1.5, 0.5, 1200)
  private controls: OrbitControls
  private actors: Actor[] = []
  private roads = new Map<Letter, { tint: THREE.MeshBasicMaterial; edge: THREE.LineBasicMaterial; stop: THREE.MeshBasicMaterial | null; post: ReturnType<typeof signalPost> }>()
  private walkMarks = new THREE.Group()
  private priority = new Map<Letter, THREE.Object3D>()  // flashing outline on the road cleared for an ambulance
  private roadMarks = new THREE.Group()
  private picture: THREE.Mesh | null = null
  private middle = new THREE.Vector3()
  private extent = { x: 0, z: 0, width: 40, depth: 60 }
  private radius = 40
  private view = 'overview'
  private cover = { left: 0, right: 0, bottom: 0, card: 0 }
  private flight: { from: [THREE.Vector3, THREE.Vector3, number]; to: [THREE.Vector3, THREE.Vector3, number]; start: number } | null = null
  private frame = 0
  private down: [number, number] = [0, 0]
  private picked: number | null = null
  private labels = new Map<string, { element: HTMLElement; at: () => THREE.Vector3 | null; foot?: THREE.Vector3 }>()
  onPick: (p: Picked | null) => void = () => {}

  /** preview: a hands-off picture that sways gently, for the front page. */
  constructor(private host: HTMLElement, private data: SceneData, private time: () => number, private preview = false) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'default' })
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
    this.renderer.shadowMap.enabled = true
    this.renderer.shadowMap.type = THREE.PCFShadowMap
    this.renderer.domElement.setAttribute('aria-label', '3D view of the junction. Drag to turn it, scroll to zoom.')
    this.renderer.domElement.setAttribute('role', 'img')
    host.prepend(this.renderer.domElement)
    this.controls = new OrbitControls(this.camera, this.renderer.domElement)
    this.controls.enableDamping = true
    this.controls.maxPolarAngle = Math.PI * 0.47
    this.controls.minDistance = 8
    this.controls.maxDistance = 320
    this.controls.screenSpacePanning = false
    this.controls.addEventListener('start', () => { this.flight = null; this.view = 'free' })
    this.measure()
    this.build()
    this.resize()
    this.look('overview', false)
    if (preview) {
      this.controls.enabled = false
      this.renderer.domElement.style.touchAction = 'auto'
    }
    this.renderer.domElement.addEventListener('pointerdown', this.pointerDown)
    this.renderer.domElement.addEventListener('pointerup', this.pointerUp)
    this.tick()
  }

  /** Where the action is: the middle and size of everything that moved, ignoring stragglers. */
  private measure() {
    const xs: number[] = [], zs: number[] = []
    for (const o of this.data.objects) if (!o.parked) for (let i = 0; i < o.frames.length; i += 4) { xs.push(o.frames[i][1]); zs.push(o.frames[i][2]) }
    for (const r of this.data.roads) { xs.push(r.label[0]); zs.push(r.label[1]) }
    if (!xs.length) { xs.push(-15, 15); zs.push(10, 50) }
    xs.sort((a, b) => a - b); zs.sort((a, b) => a - b)
    const x0 = percentile(xs, 0.05), x1 = percentile(xs, 0.95), z0 = percentile(zs, 0.03), z1 = percentile(zs, 0.82)
    this.middle.copy(place((x0 + x1) / 2, (z0 + z1) / 2))
    this.radius = Math.min(70, Math.max(18, Math.hypot(x1 - x0, z1 - z0) / 2))
    // For the view from above: all of the near junction, and as far as most traffic goes.
    const near = [...this.data.crossings.flat(2), ...this.data.roads.map(r => r.label), [x0, z0] as Ground, [x1, z1] as Ground]
    const left = Math.min(...near.map(p => p[0])), right = Math.max(...near.map(p => p[0]))
    const front = Math.min(...near.map(p => p[1])), back = Math.max(z1, ...near.map(p => p[1]))
    this.extent = { x: (left + right) / 2, z: (front + back) / 2, width: right - left + 8, depth: back - front + 10 }
  }

  private build() {
    const { scene, data } = this
    // Night: cool moonlight from one side, and a darkness the ground fades into.
    scene.fog = new THREE.Fog('#0a111f', 110, 330)
    scene.add(new THREE.HemisphereLight('#a9c4f5', '#0b1224', 1.55))
    const sun = new THREE.DirectionalLight('#d3e0ff', 1.7)
    sun.position.copy(this.middle).add(new THREE.Vector3(35, 70, 25))
    sun.target.position.copy(this.middle)
    sun.castShadow = true
    sun.shadow.mapSize.set(2048, 2048)
    const reach = this.radius * 1.8
    Object.assign(sun.shadow.camera, { left: -reach, right: reach, top: reach, bottom: -reach, far: 250 })
    sun.shadow.bias = -0.0005
    scene.add(sun, sun.target)

    const ground = new THREE.Mesh(new THREE.PlaneGeometry(1400, 1400).rotateX(-Math.PI / 2), new THREE.MeshStandardMaterial({ color: '#0b1322', roughness: 1 }))
    ground.position.y = -0.06
    ground.receiveShadow = true
    scene.add(ground)
    const grid = new THREE.GridHelper(400, 64, '#1c2c49', '#17253f')
    grid.position.y = -0.04
    scene.add(grid)

    // The road: where vehicles drove, plus every marked or learned road area.
    const asphalt = new THREE.MeshStandardMaterial({ color: '#27334a', roughness: 0.75, metalness: 0.1 })
    const kerb = new THREE.MeshStandardMaterial({ color: '#4a6191', emissive: '#223a66', emissiveIntensity: 0.55, roughness: 0.8 })
    for (const s of data.surface) {
      this.roadMarks.add(flat(s.outline, 0, asphalt, s.holes))
      for (const ring of [s.outline, ...s.holes]) this.roadMarks.add(edging(ring, 0.8, kerb))
    }
    for (const road of data.roads) {
      this.roadMarks.add(flat(road.area, 0.005, asphalt))
      const tint = new THREE.MeshBasicMaterial({ color: ROAD_HEX[road.id], transparent: true, opacity: 0.1, depthWrite: false })
      scene.add(flat(road.area, 0.03, tint))
      const edge = line(road.area, 0.09, ROAD_HEX[road.id], 0.55)
      scene.add(edge)
      let stop: THREE.MeshBasicMaterial | null = null
      if (road.stop_line) {
        const [a, b] = road.stop_line.map(([x, z]) => place(x, z))
        stop = new THREE.MeshBasicMaterial({ color: '#c9d4e8' })
        const bar = new THREE.Mesh(new THREE.BoxGeometry(a.distanceTo(b), 0.14, 1.1), stop)
        bar.position.addVectors(a, b).multiplyScalar(0.5).setY(0.1)
        bar.rotation.y = -Math.atan2(b.z - a.z, b.x - a.x)
        scene.add(bar)
      }
      const post = signalPost(postPlace(road, this.middle))
      scene.add(post.group)
      this.roads.set(road.id, { tint, edge: edge.material as THREE.LineBasicMaterial, stop, post })
    }
    const white = new THREE.MeshStandardMaterial({ color: '#b9c6de', emissive: '#4b5872', emissiveIntensity: 0.5, roughness: 0.8 })
    for (const crossing of data.crossings) for (const stripe of crossing) this.roadMarks.add(flat(stripe, 0.06, white))
    const paving = new THREE.MeshStandardMaterial({ color: '#2b2f45', roughness: 1 })
    for (const area of data.waiting_areas) { this.roadMarks.add(flat(area, 0.02, paving)); this.roadMarks.add(line(area, 0.08, '#6d6f96')) }
    scene.add(this.roadMarks)
    // Crossings turn green while the walk signal is on. Kept apart so they also show over the camera picture.
    const walk = new THREE.MeshBasicMaterial({ color: '#3ee985' })
    for (const crossing of data.crossings) for (const stripe of crossing) this.walkMarks.add(flat(stripe, 0.075, walk))
    this.walkMarks.visible = false
    scene.add(this.walkMarks)

    // The camera itself, so the viewer knows where the video is taken from.
    const metal = new THREE.MeshStandardMaterial({ color: '#7e93ba', roughness: 0.5 })
    const height = data.camera.height_m
    const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.1, 0.14, height, 10), metal)
    pole.position.set(0, height / 2, 0.6)
    const head = new THREE.Mesh(new THREE.BoxGeometry(0.8, 0.55, 1.1), metal)
    head.position.set(0, height, 0.2)
    head.rotation.x = -data.camera.pitch
    pole.castShadow = head.castShadow = true
    scene.add(pole, head)

    const ringGeometry = new THREE.RingGeometry(0.82, 1, 40).rotateX(-Math.PI / 2)
    for (const o of data.objects) {
      const base = o.kind === 'person' ? PERSON_HEX : o.parked ? PARKED_HEX : o.road ? ROAD_HEX[o.road] : NO_ROAD_HEX
      const model = makeModel(o.kind, base, !o.parked)
      const ring = new THREE.Mesh(ringGeometry, new THREE.MeshBasicMaterial({ transparent: true, opacity: 0.9, depthWrite: false }))
      ring.visible = false
      model.group.visible = false
      model.group.userData.id = o.id
      scene.add(model.group, ring)
      this.actors.push({ ...model, data: o, rows: new Map(o.frames.map((f, i) => [f[0], i])), ring, base, shown: false, flags: 0 })
    }
  }

  /** Lay the camera's own picture of the empty junction on the ground. */
  showPicture(url: string | null) {
    this.roadMarks.visible = !url
    if (this.picture) this.picture.visible = !!url
    if (!url || this.picture) return
    const { f, pitch, height_m: h, far_row: far, size: [w, ht] } = this.data.camera
    const columns = 60, rows = 90, c = Math.cos(pitch), s = Math.sin(pitch)
    const positions: number[] = [], uvs: number[] = [], colours: number[] = [], index: number[] = []
    for (let j = 0; j <= rows; j++) {
      const v = far + 1 + (ht - far - 1) * (j / rows) ** 1.7
      for (let i = 0; i <= columns; i++) {
        const u = (i / columns) * w, dx = (u - w / 2) / f, dy = (v - ht / 2) / f, k = h / (dy * c + s)
        positions.push(k * dx, 0.012, -k * (c - dy * s))
        uvs.push(u / w, 1 - v / ht)
        colours.push(1, 1, 1, Math.min(1, (v - far) / (ht * 0.07), 1))
      }
    }
    for (let j = 0; j < rows; j++) for (let i = 0; i < columns; i++) {
      const a = j * (columns + 1) + i, b = a + columns + 1
      index.push(a, b, a + 1, a + 1, b, b + 1)
    }
    const geometry = new THREE.BufferGeometry()
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3))
    geometry.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2))
    geometry.setAttribute('color', new THREE.Float32BufferAttribute(colours, 4))
    geometry.setIndex(index)
    const texture = new THREE.TextureLoader().load(url)
    texture.colorSpace = THREE.SRGBColorSpace
    texture.anisotropy = this.renderer.capabilities.getMaxAnisotropy()
    this.picture = new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({ map: texture, transparent: true, vertexColors: true, side: THREE.DoubleSide, depthWrite: false }))
    this.scene.add(this.picture)
  }

  setSignals(signals: Partial<Record<Letter, Signal>>, walking = false) {
    this.walkMarks.visible = walking
    for (const [id, road] of this.roads) {
      const signal = signals[id]
      road.post.group.visible = true
      LAMPS.forEach(([name, lit], i) => {
        const { lens, shine } = road.post.lamps[i]
        lens.color.set(signal === name ? lit : UNLIT)
        shine.material.color.set(lit)
        shine.visible = signal === name
      })
      const lit = signal === 'go' || signal === 'amber'
      road.tint.color.set(lit ? SIGNAL_HEX[signal] : ROAD_HEX[id])
      road.tint.opacity = lit ? 0.34 : this.data.roads.length > 2 ? 0.06 : 0.1
      road.edge.color.set(lit ? SIGNAL_HEX[signal] : ROAD_HEX[id])
      road.edge.opacity = lit ? 1 : 0.55
      road.stop?.color.set(signal ? SIGNAL_HEX[signal] : '#c9d4e8')
    }
  }

  /** Flash the edge of a road being cleared. The ambulance itself is not drawn: its position is not known. */
  setPriority(roads: Letter[]) {
    for (const mark of this.priority.values()) mark.visible = false
    for (const id of roads) {
      let mark = this.priority.get(id)
      const found = this.data.roads.find(r => r.id === id)
      if (!mark && found) {
        mark = edging(found.area, 0.9, new THREE.MeshBasicMaterial({ color: '#ff4a5c' }))
        mark.position.y = 0.16
        this.priority.set(id, mark)
        this.scene.add(mark)
      }
      if (mark) mark.visible = true
    }
  }

  /** An HTML label that stays attached to a place in the scene. */
  label(key: string, element: HTMLElement | null, road?: Letter) {
    if (!element) { this.labels.delete(key); return }
    const found = this.data.roads.find(r => r.id === road)
    const post = found && this.roads.get(found.id)?.post
    const fixed = place(0, 0.4, this.data.camera.height_m + 1.4)
    // A road's name sits on top of its own signal, so the two cannot be confused.
    this.labels.set(key, { element, foot: post?.group.position, at: !found || !post ? () => fixed
      : post.group.visible ? () => post.group.position.clone().setY(post.head.position.y + 2.2 * post.head.scale.y)
      : () => place(found.label[0], found.label[1], 6) })
  }

  alertLabel(element: HTMLElement | null) {
    if (!element) { this.labels.delete('alert'); return }
    this.labels.set('alert', { element, at: () => {
      const a = this.actors.find(x => x.shown && x.flags & ALERT && x.data.kind !== 'person') ?? this.actors.find(x => x.shown && x.flags & ALERT)
      return a ? a.group.position.clone().setY(4) : null
    } })
  }

  pickLabel(element: HTMLElement | null) {
    if (!element) { this.labels.delete('picked'); return }
    this.labels.set('picked', { element, at: () => {
      const a = this.actors.find(x => x.shown && x.data.id === this.picked)
      return a ? a.group.position.clone().setY(3.2) : null
    } })
  }

  /** How much of the view the floating panels cover on each side, in pixels. */
  keepClear(left: number, right: number, bottom: number, card = 0) {
    const c = this.cover
    if (card !== c.card) c.card = card  // only moves labels
    if (left === c.left && right === c.right && bottom === c.bottom) return
    this.cover = { left, right, bottom, card }
    if (this.view !== 'free') this.look(this.view, false)
    else this.frameView()
  }

  /** Centre the picture in the open space. The real-camera view stays exactly where the camera is. */
  private frameView() {
    const w = this.host.clientWidth, h = this.host.clientHeight, { left, right, bottom } = this.cover
    if (this.preview) this.camera.setViewOffset(w, h, 0, h * 0.07, w, h)  // room for the caption below
    else if ((left || right) && this.view !== 'camera') this.camera.setViewOffset(w, h, (right - left) / 2, bottom * 0.3, w, h)
    else this.camera.clearViewOffset()
  }

  look(view: string, animate = true) {
    this.view = view
    this.frameView()
    const { camera: cam } = this.data
    const aspect = this.camera.aspect
    const open = Math.max(0.5, (this.host.clientWidth - this.cover.left - this.cover.right) / (this.host.clientHeight || 1)) || aspect
    const free = this.cover.left || this.cover.right ? open : aspect
    let position: THREE.Vector3, target = this.middle.clone(), fov = FOV
    const half = Math.tan(THREE.MathUtils.degToRad(FOV / 2))
    // Far enough back that a circle of the junction's size fits the narrower side of the view.
    const fit = this.radius / Math.min(half, half * free)
    if (view === 'camera') {
      position = new THREE.Vector3(0, cam.height_m, 0)
      const ahead = Math.min(60, cam.height_m / Math.max(0.12, Math.tan(cam.pitch)))
      target = position.clone().add(new THREE.Vector3(0, -Math.sin(cam.pitch), -Math.cos(cam.pitch)).multiplyScalar(ahead / Math.cos(cam.pitch)))
      const [w, h] = cam.size
      fov = THREE.MathUtils.radToDeg(2 * Math.atan(Math.max(h, w / aspect) / 2 / cam.f))
    } else if (view === 'top') {
      const e = this.extent
      target = place(e.x, e.z)
      position = target.clone().add(new THREE.Vector3(0, Math.max(e.depth * (this.cover.bottom ? 1.15 : 1), e.width / free) / 2 / half * 1.08, 0.5))
    } else if (view === 'overview') {
      position = target.clone().add(new THREE.Vector3(0.55, 0.62, 0.56).normalize().multiplyScalar(fit * (this.cover.left || this.cover.right ? 1 : 0.9)))
    } else {
      const road = this.data.roads.find(r => r.id === view)
      if (!road) return
      const from = place(road.label[0], road.label[1])
      const away = from.clone().sub(this.middle).setY(0)
      if (away.lengthSq() < 1) away.set(0, 0, 1)
      position = from.clone().add(away.normalize().multiplyScalar(22)).setY(14)
      target = this.middle.clone().lerp(from, 0.35)
    }
    if (!animate || window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      this.camera.position.copy(position); this.controls.target.copy(target); this.camera.fov = fov
      this.camera.updateProjectionMatrix(); this.controls.update(); this.flight = null
    } else {
      this.flight = { from: [this.camera.position.clone(), this.controls.target.clone(), this.camera.fov], to: [position, target, fov], start: performance.now() }
    }
  }

  zoom(factor: number) {
    this.flight = null
    this.camera.position.sub(this.controls.target).multiplyScalar(factor).add(this.controls.target)
  }

  resize() {
    const { clientWidth: w, clientHeight: h } = this.host
    if (!w || !h) return
    this.renderer.setSize(w, h, false)
    this.camera.aspect = w / h
    this.camera.updateProjectionMatrix()
    this.frameView()
    if (this.view !== 'free') this.look(this.view, false)
  }

  private move(t: number) {
    const times = this.data.times
    let low = 0, high = times.length - 1
    while (low < high) { const mid = (low + high + 1) >> 1; if (times[mid] <= t + 1e-3) low = mid; else high = mid - 1 }
    const step = low + 1 < times.length ? Math.min(1, Math.max(0, (t - times[low]) / (times[low + 1] - times[low]))) : 0
    const pulse = 1 + 0.18 * Math.sin(performance.now() / 160)
    for (const a of this.actors) {
      const here = a.rows.get(low)
      a.shown = here !== undefined
      a.group.visible = a.shown
      if (here === undefined) { a.ring.visible = false; continue }
      const now = a.data.frames[here]
      const next = a.data.frames[here + 1]
      const k = next && next[0] === low + 1 ? step : 0
      const x = now[1] + (k ? (next[1] - now[1]) * k : 0), z = now[2] + (k ? (next[2] - now[2]) * k : 0)
      let heading = now[3]
      if (k) heading += Math.atan2(Math.sin(next[3] - now[3]), Math.cos(next[3] - now[3])) * k
      a.group.position.set(x, 0, -z)
      a.group.rotation.y = Math.PI - heading
      a.flags = now[4]
      const alert = !!(a.flags & ALERT), waiting = !!(a.flags & WAITING), chosen = this.picked === a.data.id
      a.paint.color.set(alert ? DANGER_HEX : a.base)
      const person = a.data.kind === 'person'
      a.ring.visible = alert || chosen || waiting || person
      if (a.ring.visible) {
        const size = (person ? 1.1 : a.data.kind === 'bus' ? 6.6 : a.data.kind === 'truck' ? 4.8 : 3.2) * (alert ? pulse * 1.15 : 1)
        a.ring.scale.setScalar(size)
        a.ring.position.set(x, alert || chosen ? 0.16 : 0.12, -z)
        const material = a.ring.material as THREE.MeshBasicMaterial
        material.color.set(alert ? DANGER_HEX : chosen ? '#8ab8ff' : waiting ? '#ffffff' : PERSON_HEX)
      }
    }
  }

  private place2d() {
    const w = this.host.clientWidth, h = this.host.clientHeight
    for (const { element, at, foot } of this.labels.values()) {
      const point = at()?.clone().project(this.camera)
      // A road's name is kept in sight even when its signal is a little off the edge, as on a narrow screen.
      const reach = element.classList.contains('road') ? 1.5 : 1.05
      const visible = !!point && point.z < 1 && Math.abs(point.x) < reach && Math.abs(point.y) < reach
      element.style.visibility = visible ? 'visible' : 'hidden'
      if (!visible) continue
      // Labels stay in the open space between the panels, below the buttons along the top.
      const halfWidth = element.offsetWidth / 2 + 6
      const { left, right, bottom, card } = this.cover
      const clamp = (v: number, low: number, high: number) => Math.min(high, Math.max(low, v))
      const top = element.offsetHeight + (left || right ? 84 : 6)
      const lowest = h - bottom - 52 * Number(!!bottom) - 8
      let y = clamp((1 - point!.y) / 2 * h, top, lowest)
      const wanted = (point!.x + 1) / 2 * w
      // A name that would slip under the instruction card hangs below its signal instead.
      if (foot && left && wanted - halfWidth < left && y - element.offsetHeight < card)
        y = clamp(Math.max(card, (1 - foot.clone().project(this.camera).y) / 2 * h) + element.offsetHeight + 4, top, lowest)
      const beside = y - element.offsetHeight < card ? left : 0  // below the card there is room on the left
      const x = clamp(wanted, beside + halfWidth, w - right - halfWidth)
      element.style.transform = `translate(${x}px, ${y}px) translate(-50%, -100%)`
    }
  }

  private pointerDown = (e: PointerEvent) => { this.down = [e.clientX, e.clientY] }
  private pointerUp = (e: PointerEvent) => {
    if (Math.hypot(e.clientX - this.down[0], e.clientY - this.down[1]) > 5) return  // that was a drag
    const box = this.renderer.domElement.getBoundingClientRect()
    // Nearest thing on screen: easier to hit than the exact shape, especially people and distant cars.
    let best: Actor | null = null, nearest = 28
    for (const a of this.actors) {
      if (!a.shown) continue
      const p = a.group.position.clone().setY(1).project(this.camera)
      if (p.z > 1) continue
      const d = Math.hypot((p.x + 1) / 2 * box.width + box.left - e.clientX, (1 - p.y) / 2 * box.height + box.top - e.clientY)
      if (d < nearest) { nearest = d; best = a }
    }
    this.picked = best?.data.id ?? null
    this.report()
  }

  private reported = ''
  private report() {
    const a = this.actors.find(x => x.data.id === this.picked && x.shown)
    let info: Picked | null = null
    if (a) {
      let i = a.rows.get(this.current())!
      const end = a.data.frames[i]
      let start = end
      while (end[4] & WAITING && i > 0 && a.data.frames[i - 1][4] & WAITING) start = a.data.frames[--i]
      info = { id: a.data.id, kind: a.data.kind, road: a.data.road, parked: a.data.parked, alert: !!(end[4] & ALERT),
        waited: end[4] & WAITING ? this.data.times[end[0]] - this.data.times[start[0]] : 0 }
    } else this.picked = null
    const key = JSON.stringify(info && { ...info, waited: Math.round(info.waited) })
    if (key !== this.reported) { this.reported = key; this.onPick(info) }
  }

  private current() {
    const times = this.data.times, t = this.time()
    let low = 0, high = times.length - 1
    while (low < high) { const mid = (low + high + 1) >> 1; if (times[mid] <= t + 1e-3) low = mid; else high = mid - 1 }
    return low
  }

  private drawn = 0
  private stillness = window.matchMedia('(prefers-reduced-motion: reduce)')
  private tick = () => {
    this.frame = requestAnimationFrame(this.tick)
    const now = performance.now()
    if (now - this.drawn < 30) return  // about 30 pictures a second is smooth and easy on ordinary laptops
    this.drawn = now
    const box = this.host.getBoundingClientRect()
    if (!box.width || box.bottom < 0 || box.top > window.innerHeight) return  // scrolled out of sight
    if (this.flight) {
      const { from, to, start } = this.flight
      const k = Math.min(1, (performance.now() - start) / 700), e = k * k * (3 - 2 * k)
      this.camera.position.lerpVectors(from[0], to[0], e)
      this.controls.target.lerpVectors(from[1], to[1], e)
      this.camera.fov = from[2] + (to[2] - from[2]) * e
      this.camera.updateProjectionMatrix()
      if (k === 1) this.flight = null
    }
    if (this.preview && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      this.look('overview', false)
      this.camera.position.sub(this.middle).applyAxisAngle(this.camera.up, 0.5 * Math.sin(performance.now() / 9000) - 0.2).add(this.middle)
    }
    // The real-camera view must not be nudged by the orbit limits.
    if (this.view === 'camera' && !this.flight) this.camera.lookAt(this.controls.target)
    else this.controls.update()
    this.move(this.time())
    if (this.priority.size) {
      // Red and blue in turn, slowly enough to be comfortable to look at; steady for people who ask for less motion.
      const blue = !this.stillness.matches && Math.floor(now / 600) % 2 === 1
      for (const mark of this.priority.values()) ((mark as THREE.Mesh).material as THREE.MeshBasicMaterial).color.set(blue ? '#4d8dff' : '#ff4a5c')
    }
    for (const { post } of this.roads.values()) {
      // Larger when seen from far away, so the lamps stay readable.
      const size = THREE.MathUtils.clamp(post.group.position.distanceTo(this.camera.position) / 70, 0.45, 1.9)
      post.head.scale.setScalar(size)
      post.head.position.y = 3.6 + 1.75 * size
      post.head.quaternion.copy(this.camera.quaternion)
    }
    if (this.picked !== null) this.report()
    this.renderer.render(this.scene, this.camera)
    this.place2d()
  }

  dispose() {
    cancelAnimationFrame(this.frame)
    this.controls.dispose()
    this.scene.traverse(o => {
      const mesh = o as THREE.Mesh
      mesh.geometry?.dispose()
      for (const m of [mesh.material].flat()) { (m as THREE.MeshBasicMaterial | undefined)?.map?.dispose(); m?.dispose() }
    })
    this.renderer.dispose()
    this.renderer.forceContextLoss()
    this.renderer.domElement.remove()
  }
}
