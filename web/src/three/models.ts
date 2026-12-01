// Simple solid shapes for each kind of road user, in metres, facing +Z.
import * as THREE from 'three'
import { RoundedBoxGeometry } from 'three/examples/jsm/geometries/RoundedBoxGeometry.js'

export const ROAD_HEX: Record<string, string> = { A: '#4d9dff', B: '#e8639d', C: '#9b7bf0', D: '#1fa9c4' }
export const PERSON_HEX = '#ffb02e'
export const DANGER_HEX = '#ff4a5c'
export const NO_ROAD_HEX = '#d5deed'
export const PARKED_HEX = '#5a677f'

const geometries = new Map<string, THREE.BufferGeometry>()
const cached = (key: string, make: () => THREE.BufferGeometry) => {
  let g = geometries.get(key)
  if (!g) geometries.set(key, g = make())
  return g
}
const box = (x: number, y: number, z: number, round = 0.15) =>
  cached(`b${x},${y},${z},${round}`, () => new RoundedBoxGeometry(x, y, z, 2, Math.min(round, x / 2.1, y / 2.1, z / 2.1)))
const wheel = (radius: number, width: number) =>
  cached(`w${radius},${width}`, () => new THREE.CylinderGeometry(radius, radius, width, 14).rotateZ(Math.PI / 2))

const matte = (colour: string, rough = 0.55) => new THREE.MeshStandardMaterial({ color: colour, roughness: rough })
const GLASS = matte('#0a121f', 0.08)
const TYRE = matte('#141a20', 0.9)
const LAMP = new THREE.MeshBasicMaterial({ color: '#fffbe8' })
const TAIL = new THREE.MeshBasicMaterial({ color: '#ff3347' })

/** A soft pool of headlight on the road: bright by the bumper, fading ahead and to the sides. */
let beamMaterial: THREE.MeshBasicMaterial | null = null
function beam() {
  if (!beamMaterial) {
    const canvas = document.createElement('canvas')
    canvas.width = canvas.height = 128
    const paint = canvas.getContext('2d')!
    const fade = paint.createRadialGradient(64, 128, 4, 64, 128, 126)
    fade.addColorStop(0, 'rgba(255,238,200,.85)')
    fade.addColorStop(0.5, 'rgba(255,232,185,.22)')
    fade.addColorStop(1, 'rgba(255,232,185,0)')
    paint.fillStyle = fade
    paint.beginPath(); paint.moveTo(48, 128); paint.lineTo(2, 0); paint.lineTo(126, 0); paint.lineTo(80, 128); paint.fill()
    const map = new THREE.CanvasTexture(canvas)
    map.colorSpace = THREE.SRGBColorSpace
    beamMaterial = new THREE.MeshBasicMaterial({ map, transparent: true, opacity: 0.55, blending: THREE.AdditiveBlending, depthWrite: false })
  }
  return beamMaterial
}

export interface Model { group: THREE.Group; paint: THREE.MeshStandardMaterial }

export function makeModel(kind: string, colour: string, lightsOn = false): Model {
  const group = new THREE.Group()
  // A little of its own colour keeps each vehicle readable at night.
  const paint = new THREE.MeshStandardMaterial({ color: colour, roughness: 0.3, metalness: 0.15, emissive: colour, emissiveIntensity: 0.12 })
  if (lightsOn && kind !== 'person' && kind !== 'bicycle') {
    const long = kind === 'bus' ? 5.5 : kind === 'truck' ? 3.5 : kind === 'car' ? 2.2 : 1.2
    const reach = kind === 'motorcycle' ? 4.5 : 7
    const pool = new THREE.Mesh(cached(`beam${reach}`, () => new THREE.PlaneGeometry(reach * 0.62, reach).rotateX(Math.PI / 2).rotateY(0)), beam())
    pool.position.set(0, 0.09, long + reach / 2)
    pool.renderOrder = 2
    group.add(pool)
  }
  const add = (geometry: THREE.BufferGeometry, material: THREE.Material, x: number, y: number, z: number, shadow = true) => {
    const mesh = new THREE.Mesh(geometry, material)
    mesh.position.set(x, y, z)
    mesh.castShadow = shadow
    group.add(mesh)
    return mesh
  }
  const wheels = (halfWidth: number, radius: number, ...at: number[]) =>
    at.forEach(z => [-halfWidth, halfWidth].forEach(x => add(wheel(radius, 0.28), TYRE, x, radius, z, false)))
  const lamps = (halfWidth: number, y: number, front: number) => [-halfWidth, halfWidth].forEach(x => {
    add(box(0.3, 0.16, 0.06, 0.02), LAMP, x, y, front, false)
    add(box(0.3, 0.14, 0.06, 0.02), TAIL, x, y, -front, false)
  })

  if (kind === 'person') {
    // Drawn larger than life so people can still be seen from above.
    add(cached('torso', () => new THREE.CapsuleGeometry(0.32, 0.8, 4, 12)), paint, 0, 1.15, 0)
    add(cached('head', () => new THREE.SphereGeometry(0.28, 14, 12)), paint, 0, 2.12, 0)
    add(box(0.18, 0.55, 0.2, 0.06), TYRE, -0.15, 0.28, 0, false)
    add(box(0.18, 0.55, 0.2, 0.06), TYRE, 0.15, 0.28, 0, false)
  } else if (kind === 'bus') {
    add(box(2.6, 2.5, 11, 0.35), paint, 0, 1.75, 0)
    add(box(2.64, 0.85, 9.6, 0.1), GLASS, 0, 2.25, -0.2, false)
    add(box(2.3, 1.2, 0.1, 0.05), GLASS, 0, 2.15, 5.47, false)
    wheels(1.2, 0.52, 3.8, -3.6)
    lamps(0.9, 0.9, 5.5)
  } else if (kind === 'truck') {
    add(box(2.4, 2.1, 1.9, 0.35), paint, 0, 1.55, 2.5)
    add(box(2.2, 0.75, 0.1, 0.05), GLASS, 0, 2.0, 3.47, false)
    add(box(2.5, 2.3, 4.7, 0.12), matte('#aab6ca'), 0, 1.85, -1.05)
    add(box(2.56, 0.45, 4.76, 0.08), paint, 0, 0.9, -1.05, false)
    wheels(1.15, 0.5, 2.5, -0.9, -2.6)
    lamps(0.85, 0.9, 3.48)
  } else if (kind === 'motorcycle' || kind === 'bicycle') {
    const thin = kind === 'bicycle'
    wheels(0, 0.36, 0.72, -0.72)
    add(box(thin ? 0.12 : 0.42, thin ? 0.12 : 0.42, 1.35, 0.1), paint, 0, 0.62, 0)
    add(cached('rider', () => new THREE.CapsuleGeometry(0.25, 0.55, 4, 10)), paint, 0, 1.22, -0.12).rotation.x = 0.3
    add(cached('helmet', () => new THREE.SphereGeometry(0.23, 12, 10)), GLASS, 0, 1.86, 0.08)
  } else if (kind === 'auto_rickshaw') {
    add(box(1.35, 0.8, 2.6, 0.3), paint, 0, 0.72, 0)
    add(box(1.38, 0.62, 1.7, 0.12), GLASS, 0, 1.35, -0.25, false)
    add(box(1.42, 0.22, 2.0, 0.1), matte('#f2c200'), 0, 1.75, -0.22)
    add(wheel(0.3, 0.2), TYRE, 0, 0.3, 1.05, false)
    wheels(0.66, 0.3, -0.85)
  } else {  // car
    add(box(1.85, 0.7, 4.4, 0.32), paint, 0, 0.7, 0)
    add(box(1.7, 0.62, 2.35, 0.28), GLASS, 0, 1.28, -0.28)
    add(box(1.6, 0.14, 1.65, 0.07), paint, 0, 1.62, -0.36)
    wheels(0.86, 0.36, 1.4, -1.4)
    lamps(0.6, 0.78, 2.2)
  }
  return { group, paint }
}
