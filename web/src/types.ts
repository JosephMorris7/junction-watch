export type Point = [number, number]
export type Letter = 'A' | 'B' | 'C' | 'D'
export type Direction = 'N' | 'E' | 'S' | 'W'

export interface Approach {
  id: Letter; name: string; direction: Direction | null
  region: Point[] | null; queue: Point[] | null; stop_line: Point[] | null; entry: Point[] | null; exit: Point[] | null
}
export interface Zone { id: string; approach: Letter | null; polygon: Point[]; length_m: number | null }
export interface Phase { id: string; name: string; approaches: Letter[] }
export interface Plan {
  phases: Phase[]; compatible_pairs: [Letter, Letter][]
  min_green_s: number; max_green_s: number; amber_s: number; all_red_s: number; walk_s: number
  walking_speed_mps: number; default_crossing_m: number; ped_max_wait_s: number; vehicle_max_red_s: number; headway_s: number
}
export interface Config {
  approaches: Approach[]; crossings: Zone[]; waiting_zones: Zone[]; conflict_zones: Zone[]
  signals: { approach: Letter; point: Point }[]
  calibration: { points: Point[]; width_m: number; length_m: number } | null
  plan: Plan
}
export interface Video {
  id: string; name: string; created: number; size: number; state: 'preparing' | 'ready' | 'failed'; error: string | null
  info: { width: number; height: number; fps: number | null; duration_s: number | null }
}
export interface Job {
  id: string; video_id: string; video_name: string; created: number; state: string; progress: number
  stage: string | null; eta_s?: number | null; error: string | null; config?: Config
}
export type Level = 'Low' | 'Medium' | 'High' | 'Critical'
export interface Event {
  id: number; t: number; end_t: number; category: string; level: Level; kind: 'pedestrian' | 'vehicle'
  approach: string; objects: { id: number; type: string }[]; explanation: string; basis: 'observed' | 'estimated'
  point: Point; frame: string | null; clip: string | null
}
export interface ApproachResult {
  id: Letter; configured: boolean; name: string; direction: Direction | null; vehicle_count: number
  by_type: Record<string, number>; waiting_at_end: number; moving_average: number; average_queue: number
  peak_queue: number; peak_queue_m: number | null; average_wait_s: number | null; longest_wait_s: number | null
  density: number; peak_density: number; throughput: number | null; throughput_per_hour: number | null
  turns: Record<string, number> | null; condition: string; current_condition: string
}
export interface Step {
  index: number; start_s: number; end_s: number; type: 'vehicle' | 'pedestrian' | 'clearance' | 'hold'; action: string
  approaches: Letter[]; green_s: number | null; amber_s: number | null; all_red_s: number; walk_s: number | null
  clearance_s: number | null; reasons: string[]; constraints: string[]; signal_state: string
  scores: { phase: string; approaches: Letter[]; queue: number; longest_wait_s: number; density: number; vehicles: number; score: number; unserved_s: number }[]
  phase: string | null
  pedestrians: { measured: boolean; waiting: number; longest_wait_s: number; on_crossing: number; blocked_crossings: number }
}
export interface Decision { step: number; decision: 'approved' | 'rejected'; username: string; at: number }
export interface Snapshot {
  t: number; vehicles: number; total_pedestrians: number
  approaches: Partial<Record<Letter, { queue: number; vehicles: number; wait_s: number; density: number; condition: string }>>
  pedestrians: { measured: boolean; waiting: number; longest_wait_s: number; on_crossing: number; blocked_crossings: number; on_road: number }
}
export interface Results {
  live: Snapshot[]; config: Config; setup: { mode: 'manual' | 'known' | 'auto' | 'detection'; camera: string | null }
  overview: {
    duration_s: number; vehicles: number; pedestrians: number; by_type: Record<string, number>; congestion: string
    average_vehicle_wait_s: number | null; alerts: number; high_risk: number; by_level: Record<Level, number>
  }
  approaches: ApproachResult[]
  pedestrians: {
    total: number; peak_waiting: number | null; waiting_at_end: number | null; average_wait_s: number | null
    longest_wait_s: number | null; used_crossing: number | null; average_crossing_s: number | null
    outside_crossing: number | null; blocked_crossings: number | null; conflicts: number; hotspots: Record<string, number>
  }
  events: Event[]; timeline: Record<string, number>[]; plan: Step[]; dependencies: string[]
  /** Absent in analyses made before ambulance spotting existed. */
  ambulance_check?: 'ran' | 'unavailable'; ambulances?: Sighting[]
  observations: { finding: string; intervention: string }[]
  meta: { frame_size: [number, number]; analysis_fps: number; auto_rickshaw_supported: boolean; calibrated: boolean; processing_s: number; settings: { long_wait_s: number } }
  crossings: { id: number; zone: string; duration_s: number }[]
  decisions: Decision[]; job: Job
}

/** Ground positions for the 3D view. x is metres to the camera's right, z metres ahead of it. All estimates. */
export type Ground = [number, number]
export interface SceneObject {
  id: number; kind: string; parked: boolean; road: Letter | null
  frames: [frame: number, x: number, z: number, heading: number, flags: number][]
}
export interface SceneData {
  camera: { f: number; horizon: number; height_m: number; pitch: number; far_row: number; size: [number, number]; basis: 'estimated' | 'assumed' }
  times: number[]; objects: SceneObject[]
  roads: { id: Letter; name: string; area: Ground[]; label: Ground; stop_line: Ground[] | null }[]
  surface: { outline: Ground[]; holes: Ground[][] }[]; crossings: Ground[][][]; waiting_areas: Ground[][]
}

/** A vehicle that looks like an ambulance. An officer decides what to do about it. */
export interface Sighting { id: number; t: number; end_t: number; approach: Letter | null; score: number; image: string }

/** Officer control of the simulated signal. */
export type Command = 'take' | 'go' | 'walk' | 'stop' | 'release' | 'emergency' | 'passed'
/** The decision laid out to be checked and followed. Worked out by the server from the same rules. */
export interface GuideStep {
  text: string; status: 'done' | 'now' | 'next'; detail: string | null
  action: null | { command: Command; phase: string | null; label: string }
}
export interface Guide {
  decision: Step['type']; headline: string; why: string; checked_at_s: number; steps: GuideStep[]; rules: string[]
  checks: { id: string; question: string; level: 'act' | 'watch' | 'ok' | 'unknown'; answer: string; decides: boolean }[]
  order: { phase: string; approaches: Letter[]; rank: number | null; queue: number; vehicles: number; score: number; why: string; green_s: number | null }[]
}
export interface Signals {
  connected: false; controlled: boolean; guide: Guide | null
  state: null | {
    stage: 'green' | 'amber' | 'clearing' | 'red' | 'walk' | 'walk_clear'; phase: string | null; approaches: Letter[]
    seconds: number | null; note: string | null; pending: null | { kind: 'go' | 'walk' | 'stop' | 'release'; phase: string | null; when: string }
    ambulance: null | { phase: string; approaches: Letter[]; green: boolean; waiting_for: 'walk' | 'people' | 'signals' | null }
  }
  people: { count: number; where: string } | null
  phases: { id: string; approaches: Letter[] }[]
  log: { at: number; username: string; command: string; detail: string; video_t: number }[]
}
