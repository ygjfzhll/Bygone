import { reactive } from 'vue'
import { api } from './api'
import type {
  Asset,
  FriendRow,
  LifeEvent,
  MapData,
  Me,
  Milestone,
  Person,
  Profile,
  SearchRow,
  ShareRow,
  SharedPayload,
  UserRow
} from './types'

export type Mode = 'loading' | 'gate' | 'guest' | 'app' | 'share'

export interface StarLayout {
  [key: string]: { x: number; y: number }
}

interface State {
  mode: Mode
  gateMessage: string
  me: Me | null
  profile: Profile | null
  previewProfile: Profile | null
  milestones: Milestone[]
  events: LifeEvent[]
  persons: Person[]
  assets: Asset[]
  mapData: MapData | null
  shares: ShareRow[]
  friends: FriendRow[]
  users: UserRow[]
  shared: SharedPayload | null
  shareBanner: string
  shareToken: string
  starLayout: StarLayout
  selectedStarKey: string | null
  /** Which surface the header switch is showing. */
  view: 'sky' | 'bio'
  /** When set, the sky only keeps the nodes this person appears in. */
  focusPerson: Person | null
  /** True once the first load finished, so the UI never flashes a prompt. */
  loaded: boolean
  /** Set right after a registration: offer the import dialog once. */
  pendingImport: boolean
  /** Account sheet opened from guest mode (not the blocking gate). */
  gateOpen: boolean
  gateMode: 'login' | 'register'
}

export const state = reactive<State>({
  mode: 'loading',
  gateMessage: '',
  me: null,
  profile: null,
  previewProfile: null,
  milestones: [],
  events: [],
  persons: [],
  assets: [],
  mapData: null,
  shares: [],
  friends: [],
  users: [],
  shared: null,
  shareBanner: '',
  shareToken: '',
  starLayout: {},
  selectedStarKey: null,
  view: 'sky',
  focusPerson: null,
  loaded: false,
  pendingImport: false,
  gateOpen: false,
  gateMode: 'register'
})

export function openGate(mode: 'login' | 'register'): void {
  state.gateMode = mode
  state.gateOpen = true
}

export function closeGate(): void {
  state.gateOpen = false
}

export function setView(view: 'sky' | 'bio'): void {
  state.view = view
}

export function focusOnPerson(person: Person | null): void {
  state.focusPerson = state.focusPerson && person && state.focusPerson.id === person.id ? null : person
  if (state.focusPerson) state.view = 'sky'
}

function asList<T>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : []
}

function emptyProfile(): Profile {
  return {
    name: '',
    birth_date: null,
    birth_place: '',
    birth_lat: null,
    birth_lon: null,
    death_date: null
  }
}

export function blankProfile(): Profile {
  return emptyProfile()
}

export async function bootstrap(): Promise<void> {
  const token = new URLSearchParams(location.search).get('share') || ''
  if (token) {
    state.shareToken = token
    try {
      const payload = await api.shared(token)
      state.shared = payload
      state.mode = 'share'
      const range =
        payload.start_date || payload.end_date
          ? (payload.start_date || '起始') + ' ~ ' + (payload.end_date || '现在')
          : '全部轨迹'
      state.shareBanner = '正在查看 ' + (payload.owner_name || '某人') + ' 分享的轨迹（' + range + '）。只能看，不能改。'
      return
    } catch (error) {
      const status = (error as { status?: number }).status
      if (status === 401) {
        state.mode = 'gate'
        state.gateMessage = (error as Error).message || '请用被分享的账号登录后再看'
        return
      }
      state.mode = 'share'
      state.shareBanner = (error as Error).message || '这份分享不存在或已取消'
      return
    }
  }

  try {
    const me = await api.me()
    if (!me) {
      // Anonymous visitors can look at the sky; the prompt invites them in.
      state.mode = 'guest'
      state.loaded = true
      return
    }
    state.me = me
    state.mode = 'app'
    await loadAll()
  } catch (error) {
    state.mode = 'gate'
    state.gateMessage = '读取这台机器上的档案失败：' + (error as Error).message
  }
}

export async function loadAll(): Promise<void> {
  const profile = await api.getProfile()
  state.profile = profile || emptyProfile()
  state.previewProfile = null

  state.milestones = asList<Milestone>(await api.listMilestones())
  state.persons = asList<Person>(await api.listPersons())
  state.events = asList<LifeEvent>(await api.listEvents())

  try {
    const saved = await api.getStars()
    if (saved && !Array.isArray(saved)) state.starLayout = saved
  } catch {
    /* a missing star layout is not an error: the sky falls back to defaults */
  }

  try {
    state.assets = asList<Asset>(await api.listAssets())
    state.mapData = await api.mapData()
  } catch {
    state.assets = []
    state.mapData = null
  }

  if (state.me && state.me.is_admin) {
    await loadUsers()
  }
  await Promise.all([loadShares(), loadFriends()])
  state.loaded = true
}

export async function loadUsers(): Promise<void> {
  try {
    state.users = asList<UserRow>(await api.listUsers())
  } catch {
    state.users = []
  }
}

export async function loadShares(): Promise<void> {
  try {
    state.shares = asList<ShareRow>(await api.listShares())
  } catch {
    state.shares = []
  }
}

export async function loadFriends(): Promise<void> {
  try {
    state.friends = asList<FriendRow>(await api.listFriends())
  } catch {
    state.friends = []
  }
}

export async function login(username: string, password: string): Promise<void> {
  await api.login(username, password)
  const me = await api.me()
  if (!me) throw new Error('登录后没有进入，请再试一次')
  state.me = me
  state.mode = 'app'
  state.gateMessage = ''
  await loadAll()
}

export async function register(username: string, password: string, invite?: string): Promise<void> {
  await api.register(username, password, invite)
  const me = await api.me()
  if (!me) throw new Error('注册后没有进入，请再试一次')
  state.me = me
  state.mode = 'app'
  state.gateMessage = ''
  await loadAll()
  // A brand-new archive: offer the import dialog once, cancellable.
  state.pendingImport = true
}

export async function logout(): Promise<void> {
  await api.logout().catch(() => undefined)
  location.reload()
}

export async function searchMemory(query: string): Promise<SearchRow[]> {
  return asList<SearchRow>(await api.search(query))
}

export function previewProfile(draft: Profile): void {
  state.previewProfile = draft
}

export function clearPreview(): void {
  state.previewProfile = null
}
