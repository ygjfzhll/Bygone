export type TimeConfidence = 'exif' | 'inferred' | 'unknown'

export interface Profile {
  id?: number
  name: string | null
  birth_date: string | null
  birth_place: string | null
  birth_lat: number | null
  birth_lon: number | null
  death_date: string | null
}

export interface Milestone {
  id: number
  title: string
  category: string
  start_date: string
  end_date: string | null
  description: string | null
}

export interface Person {
  id: number
  name: string
  relation_type: string
  notes: string | null
}

export interface LifeEvent {
  id: number
  title: string
  category: string
  event_date: string
  end_date: string | null
  summary: string | null
  emotion: string
  insight: string | null
  place_name: string | null
  persons: Person[]
}

export interface Asset {
  path: string
  file_type: string
  shooting_time: string | null
  time_confidence: TimeConfidence
  latitude: number | null
  longitude: number | null
  source: string | null
  milestone_id: number | null
  milestone_title?: string | null
  persons?: Person[]
  object_key?: string | null
  node_key?: string | null
}

export interface MapData {
  profile: Profile | null
  assets: Asset[]
}

export interface Me {
  id: number
  username: string
  is_admin: boolean
}

export interface ShareRow {
  id: number
  token: string
  visibility: 'person' | 'public'
  username: string | null
  start_date: string | null
  end_date: string | null
}

export interface FriendRow {
  id: number
  username: string
  status: 'pending' | 'accepted'
  incoming: boolean
}

export interface UserRow {
  id: number
  username: string
  roles: string[]
}

export interface SearchRow {
  kind: string
  id: number | string
  title: string
  when?: string
  detail?: string
  node_key?: string
}

export interface NodeMedia {
  path: string
  file_type: string
  time_confidence: TimeConfidence
  when?: string
}

export interface ScanJob {
  job_id: string
  state: 'running' | 'done' | 'cancelled' | 'error'
  total: number
  done: number
  scanned: number
  errors: number
  message: string
  elapsed: number
}

export interface FsEntry {
  name: string
  path: string
  media: number
}

export interface FsListing {
  path: string
  parent: string
  dirs: FsEntry[]
  media_here: number
  shortcuts: { label: string; path: string }[]
}

export interface MilestoneSuggestion {
  title: string
  category: string
  start_date: string
  end_date: string | null
  description: string | null
}

/** One thing a sentence describes: a single moment or a span of years. */
export interface AiDraftItem {
  kind: 'event' | 'period'
  title: string
  category: string
  event_date: string | null
  end_date: string | null
  emotion: string
  place_name: string | null
  summary: string | null
  insight: string | null
  person_ids: number[]
  person_names: string[]
}

/** A draft produced from one sentence; the user edits it before saving. */
export interface AiDraft {
  kind: 'event' | 'period' | 'multiple'
  items: AiDraftItem[]
  notes: string[]
  engine: 'local' | 'ai' | 'local-fallback' | 'local-quota'
  /** Present when the caller is signed in: today's AI budget and what is left. */
  ai_quota?: QuotaBucket
}

/** Public ceilings the login page needs before anybody is signed in. */
export interface LimitsInfo {
  limits: {
    require_invite: boolean
    max_upload_mb: number
    upload_part_mb: number
    storage_quota_mb: number
    ai_daily_quota: number
  }
  /** False means an invite code is required; the first account never needs one. */
  registration_open: boolean
}

export interface QuotaBucket {
  quota: number
  used: number
  remaining: number
  reset_at?: string
}

export interface QuotaInfo {
  ai: QuotaBucket
  storage: { quota: number; used: number; free: number | null }
  oss_pending: number
}

/** An invite code as the admin panel sees it. */
export interface InviteRow {
  id: number
  code: string
  uses_allowed: number
  uses_taken: number
  uses_left: number
  active: boolean
  revoked: boolean
  expires_at: string | null
  created_at: string | null
  created_by_name: string | null
  used_by: string[]
}

export interface AiSettings {
  provider: string
  base_url: string
  model: string
  timeout: number
  /** Empty string means "temperature is not sent" (reasoning models). */
  temperature: number | ''
  has_key: boolean
  ready: boolean
  presets: Record<string, { base_url: string; model: string }>
}

export interface AiSettingsWrite {
  provider?: string
  base_url?: string
  model?: string
  api_key?: string
  timeout?: number
  temperature?: string
}

export interface AiProbe {
  ok: boolean
  latency_ms?: number
  reply?: string
  error?: string
}

export interface SharedPayload {
  owner_name: string
  start_date: string | null
  end_date: string | null
  profile: Profile | null
  milestones: Milestone[]
  events: LifeEvent[]
}

export type StarNodeType = 'birth' | 'death' | 'milestone' | 'event' | 'memory'

export interface StarConfidence {
  exif: number
  inferred: number
  unknown: number
  total: number
}

export interface StarDetail {
  summary: string
  emotion: string
  insight: string
  place: string
  people: Person[]
  range: string
  confidence?: StarConfidence
}

export interface StarNode {
  key: string
  date: Date
  type: StarNodeType
  title: string
  categoryLabel: string
  detail: StarDetail
}
