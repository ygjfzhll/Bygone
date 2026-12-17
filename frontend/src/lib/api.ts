import type {
  AiDraft,
  AiProbe,
  AiSettings,
  AiSettingsWrite,
  Asset,
  FriendRow,
  FsListing,
  InviteRow,
  LifeEvent,
  LimitsInfo,
  MapData,
  Me,
  Milestone,
  MilestoneSuggestion,
  NodeMedia,
  Person,
  Profile,
  QuotaInfo,
  ScanJob,
  SearchRow,
  ShareRow,
  SharedPayload,
  UserRow
} from './types'

export class ApiError extends Error {
  status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

async function readDetail(response: Response): Promise<string> {
  const data = (await response.json().catch(() => null)) as { detail?: unknown } | null
  if (!data) return response.statusText || String(response.status)
  const detail = data.detail
  if (Array.isArray(detail)) {
    return detail
      .map((item) => (item && typeof item === 'object' && 'msg' in item ? String((item as { msg: unknown }).msg) : String(item)))
      .join(' ')
  }
  if (typeof detail === 'string') return detail
  if (detail == null) return response.statusText || String(response.status)
  return JSON.stringify(detail)
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init)
  if (!response.ok) throw new ApiError(await readDetail(response), response.status)
  if (response.status === 204) return undefined as T
  const text = await response.text()
  return (text ? JSON.parse(text) : null) as T
}

function send(method: string, body: unknown): RequestInit {
  return {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  }
}

export const api = {
  // Accounts
  register: (username: string, password: string, invite?: string) =>
    request<Me>('/api/register', send('POST', { username, password, invite: invite || null })),
  login: (username: string, password: string) =>
    request<Me>('/api/login', send('POST', { username, password })),
  logout: () => request<{ status: string }>('/api/logout', { method: 'POST' }),
  me: () => request<Me | null>('/api/me'),

  // Profile
  getProfile: () => request<Profile | null>('/api/profile'),
  saveProfile: (body: Profile) => request<{ status: string }>('/api/profile', send('POST', body)),

  // Milestones
  listMilestones: () => request<Milestone[]>('/api/milestones'),
  createMilestone: (body: Partial<Milestone>) => request<{ status: string }>('/api/milestones', send('POST', body)),
  updateMilestone: (id: number, body: Partial<Milestone>) =>
    request<{ status: string }>(`/api/milestones/${id}`, send('PUT', body)),
  deleteMilestone: (id: number) => request<{ status: string }>(`/api/milestones/${id}`, { method: 'DELETE' }),

  // Persons
  listPersons: () => request<Person[]>('/api/persons'),
  createPerson: (body: Partial<Person>) => request<{ status: string }>('/api/persons', send('POST', body)),
  updatePerson: (id: number, body: Partial<Person>) => request<{ status: string }>(`/api/persons/${id}`, send('PUT', body)),
  deletePerson: (id: number) => request<{ status: string }>(`/api/persons/${id}`, { method: 'DELETE' }),

  // Life events
  listEvents: () => request<LifeEvent[]>('/api/events'),
  createEvent: (body: unknown) => request<{ status: string; id?: number }>('/api/events', send('POST', body)),
  updateEvent: (id: number, body: unknown) => request<{ status: string; id?: number }>(`/api/events/${id}`, send('PUT', body)),
  deleteEvent: (id: number) => request<{ status: string }>(`/api/events/${id}`, { method: 'DELETE' }),

  // Assets and media
  listAssets: () => request<Asset[]>('/api/assets'),
  removeAsset: (path: string) => request<{ status: string }>('/api/assets', send('DELETE', { path })),
  setAssetMilestone: (path: string, milestoneId: number | null) =>
    request<{ status: string }>('/api/assets/milestone', send('PUT', { path, milestone_id: milestoneId })),
  linkAssetPerson: (assetPath: string, personId: number) =>
    request<{ status: string }>('/api/asset-person', send('POST', { asset_path: assetPath, person_id: personId })),
  unlinkAssetPerson: (assetPath: string, personId: number) =>
    request<{ status: string }>('/api/asset-person', send('DELETE', { asset_path: assetPath, person_id: personId })),
  scanFolder: (folderPath: string) =>
    request<{ status: string; job_id: string }>('/api/scan', send('POST', { folder_path: folderPath })),
  scanStatus: (jobId: string) => request<ScanJob>('/api/scan/' + encodeURIComponent(jobId)),
  cancelScan: (jobId: string) =>
    request<ScanJob>('/api/scan/' + encodeURIComponent(jobId) + '/cancel', { method: 'POST' }),
  uploadOss: () =>
    request<{ queued: number; skipped: number; missing?: string[]; pending: number }>('/api/upload-oss', { method: 'POST' }),
  mapData: () => request<MapData>('/api/map'),

  /**
   * Public ceilings. Readable without a session on purpose: the login page has
   * to know whether an invite code is required before anybody can sign in.
   */
  limits: () => request<LimitsInfo>('/api/limits'),
  quota: () => request<QuotaInfo>('/api/ai/quota'),

  // Invite codes (admin)
  listInvites: () => request<{ invites: InviteRow[] }>('/api/invites'),
  createInvites: (count = 1, uses = 1, days = 30) =>
    request<{ invites: InviteRow[] }>('/api/invites', send('POST', { count, uses, days })),
  revokeInvite: (id: number) => request<{ status: string }>(`/api/invites/${id}`, { method: 'DELETE' }),
  checkInvite: (code: string) =>
    request<{ ok: boolean; reason?: string; uses_left?: number }>('/api/invites/check', send('POST', { code })),

  // Star layout
  getStars: () => request<Record<string, { x: number; y: number }>>('/api/stars'),
  saveStar: (key: string, x: number, y: number) => request<{ status: string }>('/api/stars', send('PUT', { key, x, y })),

  // Node media
  nodeMedia: (nodeKey: string) => request<NodeMedia[]>(`/api/nodes/${encodeURIComponent(nodeKey)}/media`),
  uploadNodeMedia: (nodeKey: string, files: FileList | File[]) => {
    const body = new FormData()
    body.append('node_key', nodeKey)
    for (const file of Array.from(files)) body.append('files', file)
    return request<{ saved: number; deduped?: number; errors?: string[] }>('/api/nodes/media', { method: 'POST', body })
  },
  mediaUrl: (path: string) => '/api/media/file?path=' + encodeURIComponent(path),
  /** Cached server-side preview; falls back to the original when generation fails. */
  thumbUrl: (path: string, width = 480) =>
    '/api/media/thumb?path=' + encodeURIComponent(path) + '&w=' + width,

  // AI draft from one sentence (local rules by default, an optional model refines it)
  aiDraft: (text: string) => request<AiDraft>('/api/ai/draft', send('POST', { text })),
  aiDocument: (file: File) => {
    const body = new FormData()
    body.append('file', file)
    return request<AiDraft>('/api/ai/document', { method: 'POST', body })
  },
  getAiSettings: () => request<AiSettings>('/api/ai/config'),
  saveAiSettings: (body: AiSettingsWrite) => request<AiSettings>('/api/ai/config', send('PUT', body)),
  testAi: (body: AiSettingsWrite) => request<AiProbe>('/api/ai/test', send('POST', body)),

  // Filesystem browser (local app: the folder lives on this machine)
  fsList: (path = '') => request<FsListing>('/api/fs/list?path=' + encodeURIComponent(path)),
  suggestMilestones: () => request<MilestoneSuggestion[]>('/api/milestones/suggest'),

  // Search
  search: (query: string) => request<SearchRow[]>('/api/search?q=' + encodeURIComponent(query)),

  // Shares
  listShares: () => request<ShareRow[]>('/api/shares'),
  createShare: (body: { visibility: string; username: string | null; start_date: string | null; end_date: string | null }) =>
    request<{ status: string; token?: string }>('/api/shares', send('POST', body)),
  deleteShare: (id: number) => request<{ status: string }>(`/api/shares/${id}`, { method: 'DELETE' }),
  shared: (token: string) => request<SharedPayload>(`/api/shared/${encodeURIComponent(token)}`),

  // Friends
  listFriends: () => request<FriendRow[]>('/api/friends'),
  addFriend: (username: string) => request<{ status: string }>('/api/friends', send('POST', { username })),
  acceptFriend: (id: number) => request<{ status: string }>(`/api/friends/${id}/accept`, { method: 'POST' }),

  // Admin
  listUsers: () => request<UserRow[]>('/api/users'),
  createUser: (username: string, password: string) =>
    request<{ status: string }>('/api/users', send('POST', { username, password })),
  setUserRole: (id: number, role: string) => request<{ status: string }>(`/api/users/${id}/role`, send('PUT', { role })),
  resetUserPassword: (id: number, password: string) =>
    request<{ status: string }>(`/api/users/${id}/password`, send('PUT', { password })),
  deleteUser: (id: number) => request<{ status: string }>(`/api/users/${id}`, { method: 'DELETE' }),

  // Backup
  exportZip: async (): Promise<Blob> => {
    const response = await fetch('/api/backup.zip')
    if (!response.ok) throw new ApiError(await readDetail(response), response.status)
    return response.blob()
  },
  importZip: async (file: File): Promise<void> => {
    const body = new FormData()
    body.append('file', file)
    const response = await fetch('/api/backup.zip', { method: 'POST', body })
    if (!response.ok) throw new ApiError(await readDetail(response), response.status)
  },
  importJson: async (payload: unknown): Promise<void> => {
    const response = await fetch('/api/backup', send('POST', payload))
    if (!response.ok) throw new ApiError(await readDetail(response), response.status)
  }
}
