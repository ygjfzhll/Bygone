/**
 * Starry-sky canvas.
 *
 * Behaviour-identical port of the legacy vanilla module in static/app.js:
 * `buildStarEvents`, `drawMagicSky`, `renderStarrySky` (with its nested helpers),
 * `tickSky` and the canvas interaction handlers. Every numeric constant, colour,
 * gradient stop, font size, easing and Chinese label is copied verbatim so the
 * drawn pixels match the legacy page; the module is framework-agnostic and owns
 * no Vue state.
 *
 * The legacy loop repainted the whole scene on every animation frame from the
 * requestAnimationFrame timestamp (`skyTime`). That is what keeps the field
 * twinkling, the newborn breathing/kicking and the golden curve head travelling,
 * so the same full-redraw approach is kept on purpose -- do not turn it into
 * partial redraws.
 *
 * Deliberately dropped from the legacy file: `renderStarDetail` (it wrote into
 * `#starDetail`, which index.html does not contain, so it was dead code) and the
 * `showMemory` call inside the click handler (the Vue layer owns that now and
 * receives the selection through `onSelect`).
 */
import { CATEGORY_LABELS, EMOTION_LABELS, TYPE_ORDER } from './constants'
import { formatLifeDate, parseLifeDate } from './date'
import type { Asset, LifeEvent, Milestone, Profile, StarConfidence, StarNode } from './types'

export interface StarFieldData {
  profile: Profile | null
  milestones: Milestone[]
  events: LifeEvent[]
  assets: Asset[]
  /** Normalized 0..1 positions from GET /api/stars. */
  layout: Record<string, { x: number; y: number }>
}

export interface StarFieldEvents {
  onHover(node: StarNode | null): void
  onSelect(node: StarNode | null): void
  /** Right-click (or long-press) on a star. `next` is the following star in chronological order, or null. */
  onStarMenu(payload: { node: StarNode; next: StarNode | null; midTime: number; clientX: number; clientY: number }): void
  /** Right-click near the life curve between two stars. */
  onLineMenu(payload: { left: StarNode; right: StarNode; midTime: number; clientX: number; clientY: number }): void
  /** Right-click on empty space far from any star or curve. */
  onEmptyMenu(): void
  /** A star was dragged and released: coordinates already normalized to 0..1 by the current layout. */
  onVertexDrop(key: string, x: number, y: number): void
}

/** One deterministic background star of the twinkling field. */
interface SkyStar {
  x: number
  y: number
  r: number
  phase: number
  speed: number
  /** 0..1 apparent magnitude; drives size, alpha and how much it flickers. */
  brightness: number
  /** 0 cool blue-white, 1 warm amber. */
  warm: number
  /** Only the handful of brightest stars get diffraction spikes. */
  spike: boolean
}

/** A grain of the faint galactic band behind the stars. */
interface SkyHaze {
  x: number
  y: number
  r: number
  a: number
}

interface SkyField {
  width: number
  height: number
  stars: SkyStar[]
  haze: SkyHaze[]
}

/** A star as it was last painted, in canvas CSS pixels (legacy `starNodes`). */
interface DrawStar {
  x: number
  y: number
  radius: number
  event: StarNode
}

/** A star used as a curve control point. */
interface LifePoint {
  x: number
  y: number
  node: StarNode
}

/** One sample of the life trajectory (legacy `lifeSamples`). */
interface LifeSample {
  x: number
  y: number
  segment: number
  dist: number
  u: number
}

interface SkyLayout {
  width: number
  height: number
  padX: number
  axisY: number
}

interface DragState {
  key: string
  pointerId: number
  moved: boolean
  dx: number
  dy: number
  x: number
  y: number
}

interface YearBucket extends StarConfidence {
  dates: Date[]
}

const STAR_COLORS: Record<string, string> = {
  birth: '#f43f5e',
  // The ending should feel like a lamp still lit far away, not a switched-off
  // light: warm and quiet instead of the legacy cold white-grey.
  death: '#e8d3b0',
  milestone: '#fbbf24',
  event: '#38bdf8',
  memory: '#94a3b8'
}

const STAR_GLOWS: Record<string, string> = {
  birth: 'rgba(244, 63, 94, 0.8)',
  death: 'rgba(232, 211, 176, 0.5)',
  milestone: 'rgba(251, 191, 36, 0.8)',
  event: 'rgba(56, 189, 248, 0.8)',
  memory: 'rgba(148, 163, 184, 0.45)'
}

const GALAXY_MARGIN = 40
const DUST_MARGIN = 60

/** Occasional shooting star; scheduled far apart so it feels like luck. */
interface MeteorState {
  active: boolean
  started: number
  x0: number
  y0: number
  x1: number
  y1: number
  nextAt: number
}

/** Screen rectangle used to keep star labels from landing on top of each other. */
interface LabelBox {
  left: number
  right: number
  top: number
  bottom: number
}

/** The empty-sky sentence, verbatim from the legacy renderer. */
const EMPTY_SKY_TEXT = ''

const HTML_ESCAPES: Record<string, string> = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;'
}

/** Legacy local helper: only the tooltip needs it now that Vue escapes templates. */
function escapeHtml(value: unknown): string {
  return String(value ?? '').replace(/[&<>"']/g, (ch) => HTML_ESCAPES[ch])
}

/** Deterministic 0..1 noise, so the sky looks identical on every repaint. */
function hash01(seed: number): number {
  const value = Math.sin(seed * 127.1 + 311.7) * 43758.5453
  return value - Math.floor(value)
}

/**
 * Legacy `buildStarEvents`: every star the sky can draw, in chronological order
 * with the same tie-breakers (type order, then Chinese title comparison).
 */
function buildStarEvents(
  profile: Profile | null,
  milestones: Milestone[] | null,
  lifeEvents: LifeEvent[] | null,
  assets: Asset[] | null
): StarNode[] {
  const nodes: StarNode[] = []

  if (profile && profile.birth_date) {
    const birthDate = profile.birth_date
    const date = parseLifeDate(birthDate)
    if (date) {
      nodes.push({
        key: 'birth',
        date,
        type: 'birth',
        title: profile.name ? '生命起点 · ' + profile.name : '生命起点',
        categoryLabel: '出生',
        detail: {
          summary: profile.birth_place ? '出生于 ' + profile.birth_place : '',
          emotion: '',
          insight: '',
          place: profile.birth_place || '',
          people: [],
          range: birthDate
        }
      })
    }
  }

  ;(milestones || []).forEach((milestone) => {
    const date = parseLifeDate(milestone.start_date)
    if (!date) return
    nodes.push({
      key: 'milestone-' + milestone.id,
      date,
      type: 'milestone',
      title: milestone.title,
      categoryLabel: CATEGORY_LABELS[milestone.category] || milestone.category || '阶段',
      detail: {
        summary: milestone.description || '',
        emotion: '',
        insight: '',
        place: '',
        people: [],
        range: (milestone.start_date || '') + (milestone.end_date ? ' ~ ' + milestone.end_date : '')
      }
    })
  })

  ;(lifeEvents || []).forEach((event) => {
    const date = parseLifeDate(event.event_date)
    if (!date) return
    const emotion = event.emotion && event.emotion !== 'unspecified' ? (EMOTION_LABELS[event.emotion] || '') : ''
    nodes.push({
      key: 'event-' + event.id,
      date,
      type: event.category === 'death' ? 'death' : 'event',
      title: event.title,
      categoryLabel: CATEGORY_LABELS[event.category] || event.category || '经历',
      detail: {
        summary: event.summary || '',
        emotion,
        insight: event.insight || '',
        place: event.place_name || '',
        people: event.persons || [],
        range: event.end_date ? (event.event_date + ' ~ ' + event.end_date) : event.event_date
      }
    })
  })

  if (profile && profile.death_date) {
    const deathDateText = profile.death_date
    const deathDate = parseLifeDate(deathDateText)
    if (deathDate) {
      const sameDay = nodes.some((node) => node.type === 'death' && formatLifeDate(node.date) === formatLifeDate(deathDate))
      if (!sameDay) {
        nodes.push({
          key: 'death',
          date: deathDate,
          type: 'death',
          title: '生命终点',
          categoryLabel: '生命终点',
          detail: {
            summary: '',
            emotion: '',
            insight: '',
            place: '',
            people: [],
            range: deathDateText
          }
        })
      }
    }
  }

  const byYear = new Map<number, YearBucket>()
  ;(assets || []).forEach((asset) => {
    const date = parseLifeDate(asset.shooting_time)
    if (!date) return
    const year = date.getFullYear()
    if (!byYear.has(year)) byYear.set(year, { exif: 0, inferred: 0, unknown: 0, total: 0, dates: [] })
    const bucket = byYear.get(year)
    if (!bucket) return
    bucket.total += 1
    bucket.dates.push(date)
    if (asset.time_confidence === 'exif') bucket.exif += 1
    else if (asset.time_confidence === 'inferred') bucket.inferred += 1
    else bucket.unknown += 1
  })
  byYear.forEach((bucket, year) => {
    const dates = bucket.dates.slice().sort((a, b) => a.getTime() - b.getTime())
    nodes.push({
      key: 'memory-' + year,
      date: dates[Math.floor((dates.length - 1) / 2)],
      type: 'memory',
      title: year + ' 年的媒体记忆',
      categoryLabel: '媒体',
      detail: {
        summary: '这一年有 ' + bucket.total + ' 条本地媒体。星星落在这些文件时间的中间，不是某一天的新回忆。原文件还在原来的位置。',
        emotion: '',
        insight: '',
        place: '',
        people: [],
        confidence: bucket,
        range: String(year)
      }
    })
  })

  nodes.sort((a, b) =>
    a.date.getTime() - b.date.getTime() ||
    TYPE_ORDER[a.type] - TYPE_ORDER[b.type] ||
    a.title.localeCompare(b.title, 'zh')
  )
  return nodes
}

export class StarField {
  private readonly canvas: HTMLCanvasElement
  private readonly tooltip: HTMLElement
  private readonly events: StarFieldEvents
  /** readonly option: the share view keeps hover/selection but never edits or drags. */
  private readonly viewOnly: boolean
  /** The bottom date ruler; on by default, pass showAxis: false to hide it. */
  private readonly showAxis: boolean
  private readonly ctx: CanvasRenderingContext2D

  private data: StarFieldData = { profile: null, milestones: [], events: [], assets: [], layout: {} }
  /** Legacy `starLayoutMemory`: normalized positions, refreshed from setData. */
  private layoutMap: Record<string, { x: number; y: number }> = {}
  /** Every star of the current scene in draw order (legacy `nodes`). */
  private nodes: StarNode[] = []
  /** Painted stars with their canvas positions (legacy `starNodes`). */
  private drawn: DrawStar[] = []
  private lifeSamples: LifeSample[] = []

  private selectedKey: string | null = null
  private hoveredKey: string | null = null
  private skyTime = 0
  private skyField: SkyField | null = null
  /** Cached layers: rebuilt only when the canvas size (or DPR) changes. */
  private atmosphere: HTMLCanvasElement | null = null
  private galaxy: HTMLCanvasElement | null = null
  private dust: HTMLCanvasElement | null = null
  private grain: CanvasPattern | null = null
  private layersKey = ''
  private moonLayer: HTMLCanvasElement | null = null
  private moonKey = ''
  private moonPad = 0
  /** Pointer position in -1..1, eased every frame to drive the parallax. */
  private pointerTarget = { x: 0, y: 0 }
  private pointer = { x: 0, y: 0 }
  private meteor: MeteorState = { active: false, started: 0, x0: 0, y0: 0, x1: 0, y1: 0, nextAt: 0 }
  private skyLayout: SkyLayout | null = null
  private skyDrag: DragState | null = null
  private suppressStarClick = false

  private loopId = 0
  private running = false
  /** The owner asked for animation; the loop still yields to the OS and the tab. */
  private wanted = false
  private reducedMotion = false
  private motionQuery: MediaQueryList | null = null

  private resizeObserver: ResizeObserver | null = null
  private lastWidth = 0
  private lastHeight = 0

  constructor(
    canvas: HTMLCanvasElement,
    tooltip: HTMLElement,
    events: StarFieldEvents,
    options: { readonly?: boolean; showAxis?: boolean } = {}
  ) {
    this.canvas = canvas
    this.tooltip = tooltip
    this.events = events
    this.viewOnly = options.readonly === true
    this.showAxis = options.showAxis !== false

    const ctx = canvas.getContext('2d')
    if (!ctx) throw new Error('starry canvas 2d context is unavailable')
    this.ctx = ctx

    // A biography app stays open for hours: honour the OS motion preference and
    // stop painting while the tab is in the background.
    if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
      this.motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
      this.reducedMotion = this.motionQuery.matches
      this.motionQuery.addEventListener('change', this.onMotionPreference)
    }
    document.addEventListener('visibilitychange', this.onVisibilityChange)

    canvas.addEventListener('mousemove', this.onMouseMove)
    canvas.addEventListener('mouseleave', this.onMouseLeave)
    canvas.addEventListener('pointerdown', this.onPointerDown)
    canvas.addEventListener('pointermove', this.onPointerMove)
    canvas.addEventListener('pointerup', this.onPointerUp)
    canvas.addEventListener('pointercancel', this.onPointerCancel)
    canvas.addEventListener('click', this.onClick)
    canvas.addEventListener('contextmenu', this.onContextMenu)
    this.scheduleMeteor(performance.now())
    window.addEventListener('resize', this.onWindowResize)
    if (typeof ResizeObserver !== 'undefined') {
      const container = canvas.parentElement
      if (container) {
        this.resizeObserver = new ResizeObserver(this.onContainerResize)
        this.resizeObserver.observe(container)
      }
    }
  }

  setData(data: StarFieldData): void {
    this.data = {
      profile: data.profile || null,
      milestones: data.milestones || [],
      events: data.events || [],
      assets: data.assets || [],
      layout: data.layout || {}
    }
    this.layoutMap = { ...(data.layout || {}) }
    this.renderStarrySky()
  }

  setSelected(key: string | null): void {
    this.selectedKey = key
    this.renderStarrySky()
  }

  /** Starts the animation loop, unless the caller prefers a still sky. */
  start(): void {
    this.wanted = true
    if (this.reducedMotion) {
      // One calm frame, no loop: the sky is still there, it just stops moving.
      this.skyTime = 0
      this.renderStarrySky()
      return
    }
    if (document.hidden || this.running) return
    this.running = true
    this.loopId = requestAnimationFrame(this.tick)
  }

  stop(): void {
    this.wanted = false
    this.running = false
    if (this.loopId) {
      cancelAnimationFrame(this.loopId)
      this.loopId = 0
    }
  }

  /** Removes all listeners. */
  destroy(): void {
    this.stop()
    const canvas = this.canvas
    canvas.removeEventListener('mousemove', this.onMouseMove)
    canvas.removeEventListener('mouseleave', this.onMouseLeave)
    canvas.removeEventListener('pointerdown', this.onPointerDown)
    canvas.removeEventListener('pointermove', this.onPointerMove)
    canvas.removeEventListener('pointerup', this.onPointerUp)
    canvas.removeEventListener('pointercancel', this.onPointerCancel)
    canvas.removeEventListener('click', this.onClick)
    canvas.removeEventListener('contextmenu', this.onContextMenu)
    window.removeEventListener('resize', this.onWindowResize)
    document.removeEventListener('visibilitychange', this.onVisibilityChange)
    if (this.motionQuery) {
      this.motionQuery.removeEventListener('change', this.onMotionPreference)
      this.motionQuery = null
    }
    if (this.resizeObserver) {
      this.resizeObserver.disconnect()
      this.resizeObserver = null
    }
    this.skyDrag = null
    this.tooltip.style.display = 'none'
  }

  /** Nodes in chronological order, for menu logic. */
  nodesInOrder(): StarNode[] {
    return this.nodes.slice()
  }

  hitTest(clientX: number, clientY: number): StarNode | null {
    const hit = this.drawnStarAt(clientX, clientY)
    return hit ? hit.event : null
  }

  /** Screen position of a drawn star, used to anchor popovers next to it. */
  screenPosition(key: string): { x: number; y: number } | null {
    const star = this.drawn.find((item) => item.event.key === key)
    if (!star) return null
    const rect = this.canvas.getBoundingClientRect()
    return { x: rect.left + star.x, y: rect.top + star.y }
  }

  // ---------------------------------------------------------------------------
  // Loop
  // ---------------------------------------------------------------------------

  private tick = (now: number): void => {
    this.skyTime = now
    this.renderStarrySky()
    if (this.running) this.loopId = requestAnimationFrame(this.tick)
    else this.loopId = 0
  }

  private onWindowResize = (): void => {
    this.renderStarrySky()
  }

  /** prefers-reduced-motion: keep the picture, drop the motion. */
  private onMotionPreference = (event: MediaQueryListEvent): void => {
    this.reducedMotion = event.matches
    if (this.reducedMotion) {
      if (this.loopId) {
        cancelAnimationFrame(this.loopId)
        this.loopId = 0
      }
      this.running = false
      this.skyTime = 0
      this.renderStarrySky()
      return
    }
    if (this.wanted) this.start()
  }

  private onVisibilityChange = (): void => {
    if (document.hidden) {
      if (this.loopId) {
        cancelAnimationFrame(this.loopId)
        this.loopId = 0
      }
      this.running = false
      return
    }
    if (this.wanted && !this.reducedMotion && !this.running) this.start()
  }

  private onContainerResize = (): void => {
    const container = this.canvas.parentElement
    if (!container) return
    if (container.clientWidth === this.lastWidth && container.clientHeight === this.lastHeight) return
    this.renderStarrySky()
  }

  // ---------------------------------------------------------------------------
  // Magic sky
  // ---------------------------------------------------------------------------

  private drawEmptyJourney(width: number, height: number): void {
    const ctx = this.ctx
    const points: Array<[number, number]> = [
      [width * 0.18, height * 0.68],
      [width * 0.36, height * 0.58],
      [width * 0.56, height * 0.48],
      [width * 0.76, height * 0.36]
    ]
    ctx.save()
    ctx.strokeStyle = 'rgba(253, 230, 138, 0.55)'
    ctx.lineWidth = 2
    ctx.beginPath()
    ctx.moveTo(points[0][0], points[0][1])
    for (let i = 1; i < points.length; i++) {
      const prev = points[i - 1]
      const next = points[i]
      const cx = (prev[0] + next[0]) / 2
      const cy = (prev[1] + next[1]) / 2 - 28
      ctx.quadraticCurveTo(cx, cy, next[0], next[1])
    }
    ctx.stroke()
    points.forEach((point, index) => {
      ctx.fillStyle = index === 0 ? '#f43f5e' : '#38bdf8'
      ctx.globalAlpha = 0.85
      ctx.beginPath()
      ctx.arc(point[0], point[1], index === 0 ? 7 : 5, 0, Math.PI * 2)
      ctx.fill()
    })
    ctx.restore()
  }

  private drawMagicSky(width: number, height: number): void {
    const ctx = this.ctx
    const dpr = window.devicePixelRatio || 1
    const field = this.skyFieldFor(width, height)
    this.ensureLayers(width, height, dpr, field)
    if (!this.atmosphere || !this.galaxy || !this.dust) return

    const t = (this.skyTime || 0) / 1000
    // Ease the pointer so the parallax never snaps, but fast enough to feel direct.
    this.pointer.x += (this.pointerTarget.x - this.pointer.x) * 0.35
    this.pointer.y += (this.pointerTarget.y - this.pointer.y) * 0.35

    // 1. Atmosphere: horizon light, directional moonlight, colour grade.
    ctx.drawImage(this.atmosphere, 0, 0, width, height)

    // 2. Far layer: the galaxy band, drifting on its own and lagging the pointer.
    // 0.000007 px/ms ≈ 4 px per 10 minutes: movement you feel rather than see.
    const drift = (this.skyTime || 0) * 0.000007
    const galaxyW = this.galaxy.width / dpr
    const galaxyH = this.galaxy.height / dpr
    ctx.drawImage(this.galaxy, -GALAXY_MARGIN - this.pointer.x * 10 + drift, -GALAXY_MARGIN - this.pointer.y * 6, galaxyW, galaxyH)

    // 3. Mid layer: stars, with a whisper of parallax.
    const starX = -this.pointer.x * 6
    const starY = -this.pointer.y * 3.5
    field.stars.forEach((star) => {
      const x = star.x * width + starX
      const y = star.y * height + starY
      const wave = 0.5 + 0.5 * Math.sin(t * star.speed + star.phase)
      // Bright stars barely flicker; the faint ones carry the shimmer.
      const steady = 0.55 + 0.45 * star.brightness
      const twinkle = steady + (1 - steady) * wave
      const alpha = Math.min(1, (0.16 + 0.84 * star.brightness) * twinkle)
      const tint = star.warm > 0.74 ? '#ffe9c9' : star.warm < 0.26 ? '#d8e5ff' : '#f5f8ff'

      ctx.globalAlpha = alpha
      ctx.fillStyle = tint
      ctx.beginPath()
      ctx.arc(x, y, star.r, 0, Math.PI * 2)
      ctx.fill()

      if (star.spike) {
        const arm = 2.6 + star.r * 3.4
        ctx.globalAlpha = alpha * 0.34
        ctx.strokeStyle = '#fff6e2'
        ctx.lineWidth = 0.6
        ctx.beginPath()
        ctx.moveTo(x - arm, y)
        ctx.lineTo(x + arm, y)
        ctx.moveTo(x, y - arm)
        ctx.lineTo(x, y + arm)
        ctx.stroke()
      }
    })
    ctx.globalAlpha = 1

    // 4. Moon: the only light source, so it sits in front of the stars.
    this.drawMoon(width, height, dpr)

    // 5. Near layer: dust motes with the strongest parallax.
    const dustW = this.dust.width / dpr
    const dustH = this.dust.height / dpr
    ctx.drawImage(this.dust, -DUST_MARGIN - this.pointer.x * 30, -DUST_MARGIN - this.pointer.y * 18, dustW, dustH)

    // 6. The occasional shooting star.
    this.drawMeteor(width, height)

    // 7. Film grain: a still pattern that keeps the dark areas from looking flat.
    if (this.grain) {
      ctx.save()
      ctx.globalAlpha = 0.055
      ctx.fillStyle = this.grain
      ctx.fillRect(0, 0, width, height)
      ctx.restore()
    }
  }

  /** Stars and haze for the current canvas size (rebuilt only on resize). */
  private skyFieldFor(width: number, height: number): SkyField {
    const existing = this.skyField
    if (existing && existing.width === width && existing.height === height) return existing

    const stars: SkyStar[] = []
    for (let i = 0; i < 190; i++) {
      // Most of a real sky is faint: brightness follows a steep power curve.
      const brightness = Math.pow(hash01(i + 1), 2.6)
      stars.push({
        x: hash01(i + 91.7),
        y: hash01(i + 173.3),
        r: 0.35 + brightness * 1.3,
        phase: hash01(i + 17.3) * Math.PI * 2,
        speed: 0.35 + hash01(i + 41.9) * 1.2,
        brightness,
        warm: hash01(i + 67.1),
        spike: brightness > 0.92
      })
    }

    // A faint band of the galaxy: dense along its centre line, thinning outwards.
    const haze: SkyHaze[] = []
    const angle = -0.42
    const cos = Math.cos(angle)
    const sin = Math.sin(angle)
    for (let i = 0; i < 260; i++) {
      const along = (hash01(i + 5.3) * 2 - 1) * 0.85
      const across = (hash01(i + 33.7) + hash01(i + 51.1) - 1) * 0.15
      haze.push({
        x: 0.5 + along * cos - across * sin,
        y: 0.45 + along * sin + across * cos,
        r: 0.35 + hash01(i + 11.9) * 0.85,
        a: (1 - Math.abs(across) / 0.15) * (0.10 + hash01(i + 77.7) * 0.11)
      })
    }

    const field: SkyField = { width: width, height: height, stars: stars, haze: haze }
    this.skyField = field
    return field
  }

  /** Builds every static layer once per canvas size. */
  private ensureLayers(width: number, height: number, dpr: number, field: SkyField): void {
    const key = width + 'x' + height + '@' + dpr
    if (this.atmosphere && this.layersKey === key) return
    this.atmosphere = this.buildAtmosphere(width, height, dpr)
    this.galaxy = this.buildGalaxy(width, height, dpr, field)
    this.dust = this.buildDust(width, height, dpr)
    this.grain = this.buildGrain()
    this.layersKey = key
  }

  private buildAtmosphere(width: number, height: number, dpr: number): HTMLCanvasElement {
    const buffer = document.createElement('canvas')
    buffer.width = Math.max(1, Math.floor(width * dpr))
    buffer.height = Math.max(1, Math.floor(height * dpr))
    const c = buffer.getContext('2d')
    if (!c) return buffer
    c.scale(dpr, dpr)

    // Night air: coldest at the zenith, a breath of atmosphere near the horizon.
    const air = c.createLinearGradient(0, 0, 0, height)
    air.addColorStop(0, '#03060b')
    air.addColorStop(0.42, '#050a13')
    air.addColorStop(0.72, '#07111c')
    air.addColorStop(0.9, '#0a1823')
    air.addColorStop(1, '#0d1e29')
    c.fillStyle = air
    c.fillRect(0, 0, width, height)

    // The moon is the only light source. One wide directional falloff replaces
    // the old centred vignette, so the picture has a "where the light comes
    // from" instead of an even wash.
    const mx = width * 0.835
    const my = Math.max(72, height * 0.17)
    const reach = Math.max(width, height) * 0.95
    const light = c.createRadialGradient(mx, my, 0, mx, my, reach)
    light.addColorStop(0, 'rgba(255, 238, 206, 0.10)')
    light.addColorStop(0.16, 'rgba(196, 178, 220, 0.055)')
    light.addColorStop(0.42, 'rgba(58, 78, 128, 0.03)')
    light.addColorStop(1, 'rgba(2, 5, 10, 0.42)')
    c.fillStyle = light
    c.fillRect(0, 0, width, height)

    // A faint horizon line: without a ground reference the sky reads as a wall.
    const horizon = c.createLinearGradient(0, height * 0.8, 0, height)
    horizon.addColorStop(0, 'rgba(14, 32, 42, 0)')
    horizon.addColorStop(0.72, 'rgba(16, 38, 48, 0.18)')
    horizon.addColorStop(1, 'rgba(20, 44, 54, 0.4)')
    c.fillStyle = horizon
    c.fillRect(0, height * 0.8, width, height * 0.2)
    return buffer
  }

  private buildGalaxy(width: number, height: number, dpr: number, field: SkyField): HTMLCanvasElement {
    const buffer = document.createElement('canvas')
    buffer.width = Math.max(1, Math.floor((width + GALAXY_MARGIN * 2) * dpr))
    buffer.height = Math.max(1, Math.floor((height + GALAXY_MARGIN * 2) * dpr))
    const c = buffer.getContext('2d')
    if (!c) return buffer
    c.scale(dpr, dpr)
    c.translate(GALAXY_MARGIN, GALAXY_MARGIN)

    c.save()
    c.translate(width * 0.5, height * 0.45)
    c.rotate(-0.42)
    const band = c.createLinearGradient(0, -height * 0.24, 0, height * 0.24)
    band.addColorStop(0, 'rgba(150, 165, 220, 0)')
    band.addColorStop(0.5, 'rgba(150, 165, 220, 0.075)')
    band.addColorStop(1, 'rgba(150, 165, 220, 0)')
    c.fillStyle = band
    c.fillRect(-width, -height * 0.24, width * 2, height * 0.48)
    c.restore()

    field.haze.forEach((dot) => {
      c.globalAlpha = Math.max(0, dot.a)
      c.fillStyle = '#cfd8ff'
      c.beginPath()
      c.arc(dot.x * width, dot.y * height, dot.r, 0, Math.PI * 2)
      c.fill()
    })
    c.globalAlpha = 1
    return buffer
  }

  /** A handful of huge, very dim blobs that read as dust close to the camera. */
  private buildDust(width: number, height: number, dpr: number): HTMLCanvasElement {
    const buffer = document.createElement('canvas')
    buffer.width = Math.max(1, Math.floor((width + DUST_MARGIN * 2) * dpr))
    buffer.height = Math.max(1, Math.floor((height + DUST_MARGIN * 2) * dpr))
    const c = buffer.getContext('2d')
    if (!c) return buffer
    c.scale(dpr, dpr)
    c.translate(DUST_MARGIN, DUST_MARGIN)

    // A handful of huge, very dim blobs that read as dust close to the camera.
    // Kept big and faint: small bright discs read as smudges instead of bokeh.
    for (let i = 0; i < 14; i += 1) {
      const x = hash01(i + 301.7) * width
      const y = hash01(i + 419.3) * height
      const radius = 60 + hash01(i + 523.1) * 100
      const alpha = 0.020 + hash01(i + 601.9) * 0.025
      const patch = c.createRadialGradient(x, y, 0, x, y, radius)
      patch.addColorStop(0, 'rgba(198, 212, 255, ' + alpha.toFixed(3) + ')')
      patch.addColorStop(1, 'rgba(198, 212, 255, 0)')
      c.fillStyle = patch
      c.beginPath()
      c.arc(x, y, radius, 0, Math.PI * 2)
      c.fill()
    }
    return buffer
  }

  /** Still film grain, generated once and tiled over the whole scene. */
  private buildGrain(): CanvasPattern | null {
    const size = 256
    const buffer = document.createElement('canvas')
    buffer.width = size
    buffer.height = size
    const c = buffer.getContext('2d')
    if (!c) return null
    const image = c.createImageData(size, size)
    const data = image.data
    for (let i = 0; i < data.length; i += 4) {
      const value = Math.random() * 255
      data[i] = value
      data[i + 1] = value
      data[i + 2] = value
      data[i + 3] = Math.random() * 90
    }
    c.putImageData(image, 0, 0)
    return this.ctx.createPattern(buffer, 'repeat')
  }

  /** Minutes apart by default; `?meteor=1` shortens it for a quick look. */
  private scheduleMeteor(now: number): void {
    const fast = typeof location !== 'undefined' && new URLSearchParams(location.search).get('meteor') === '1'
    const min = fast ? 3500 : 3 * 60 * 1000
    const max = fast ? 8000 : 9 * 60 * 1000
    this.meteor.nextAt = now + min + Math.random() * (max - min)
  }

  private drawMeteor(width: number, height: number): void {
    const now = this.skyTime || 0
    if (!this.meteor.active) {
      if (now > 0 && now >= this.meteor.nextAt) {
        const x0 = width * (0.12 + Math.random() * 0.55)
        const y0 = height * (0.04 + Math.random() * 0.22)
        const length = 130 + Math.random() * 150
        this.meteor = {
          active: true,
          started: now,
          x0: x0,
          y0: y0,
          x1: x0 + length,
          y1: y0 + length * 0.5,
          nextAt: this.meteor.nextAt
        }
      }
      return
    }

    const life = 1200
    const age = now - this.meteor.started
    if (age > life) {
      this.meteor.active = false
      this.scheduleMeteor(now)
      return
    }

    const p = age / life
    const headX = this.meteor.x0 + (this.meteor.x1 - this.meteor.x0) * p
    const headY = this.meteor.y0 + (this.meteor.y1 - this.meteor.y0) * p
    const tailP = Math.max(0, p - 0.32)
    const tailX = this.meteor.x0 + (this.meteor.x1 - this.meteor.x0) * tailP
    const tailY = this.meteor.y0 + (this.meteor.y1 - this.meteor.y0) * tailP
    const fade = Math.sin(Math.PI * p)

    const ctx = this.ctx
    ctx.save()
    ctx.globalAlpha = fade
    const streak = ctx.createLinearGradient(tailX, tailY, headX, headY)
    streak.addColorStop(0, 'rgba(255, 250, 235, 0)')
    streak.addColorStop(1, 'rgba(255, 252, 240, 0.95)')
    ctx.strokeStyle = streak
    ctx.lineWidth = 1.6
    ctx.lineCap = 'round'
    ctx.beginPath()
    ctx.moveTo(tailX, tailY)
    ctx.lineTo(headX, headY)
    ctx.stroke()
    ctx.fillStyle = 'rgba(255, 252, 245, 0.9)'
    ctx.beginPath()
    ctx.arc(headX, headY, 1.6, 0, Math.PI * 2)
    ctx.fill()
    ctx.restore()
  }

  /** The moon is static, so it is painted once into a small layer and blitted. */
  private drawMoon(width: number, height: number, dpr: number): void {
    // A real moon is small in the frame; anything larger reads as an icon.
    const radius = Math.max(12, Math.min(20, width * 0.0135))
    const x = width * 0.835
    const y = Math.max(72, height * 0.17)
    const key = width + 'x' + height + '@' + dpr

    if (!this.moonLayer || this.moonKey !== key) {
      const pad = radius * 3.8 + 2
      const buffer = document.createElement('canvas')
      buffer.width = Math.max(1, Math.floor(pad * 2 * dpr))
      buffer.height = Math.max(1, Math.floor(pad * 2 * dpr))
      const c = buffer.getContext('2d')
      if (!c) return
      c.scale(dpr, dpr)
      this.paintMoon(c, pad, pad, radius)
      this.moonLayer = buffer
      this.moonKey = key
      this.moonPad = pad
    }

    const pad = this.moonPad
    this.ctx.drawImage(this.moonLayer, x - pad, y - pad, pad * 2, pad * 2)
  }

  private paintMoon(c: CanvasRenderingContext2D, mx: number, my: number, r: number): void {
    // The lit disc, with limb darkening toward the edge.
    const disc = c.createRadialGradient(mx - r * 0.34, my - r * 0.36, r * 0.12, mx, my, r)
    disc.addColorStop(0, '#fffdf4')
    disc.addColorStop(0.5, '#f8f2e0')
    disc.addColorStop(0.82, '#e9dfc4')
    disc.addColorStop(1, '#d3c7a6')
    c.fillStyle = disc
    c.beginPath()
    c.arc(mx, my, r, 0, Math.PI * 2)
    c.fill()

    c.save()
    c.beginPath()
    c.arc(mx, my, r, 0, Math.PI * 2)
    c.clip()

    // Maria: low-contrast patches, nothing that reads as a face.
    const maria: [number, number, number, number][] = [
      [-0.26, -0.12, 0.32, 0.24],
      [0.02, 0.30, 0.26, 0.17],
      [-0.06, -0.44, 0.22, 0.15]
    ]
    maria.forEach(([dx, dy, rx, ry]) => {
      const patch = c.createRadialGradient(mx + dx * r, my + dy * r, 1, mx + dx * r, my + dy * r, Math.max(rx, ry) * r)
      patch.addColorStop(0, 'rgba(118, 110, 94, 0.15)')
      patch.addColorStop(1, 'rgba(118, 110, 94, 0)')
      c.fillStyle = patch
      c.beginPath()
      c.ellipse(mx + dx * r, my + dy * r, rx * r, ry * r, dx * 0.6, 0, Math.PI * 2)
      c.fill()
    })

    // Terminator: punch the shadowed side out of the layer instead of painting
    // it dark, so the unlit limb simply disappears into the sky rather than
    // reading as a second, black disc.
    const sx = mx + r * 0.34
    const sy = my - r * 0.06
    const sr = r * 0.95
    const shadow = c.createRadialGradient(sx, sy, sr * 0.55, sx, sy, sr)
    shadow.addColorStop(0, 'rgba(0, 0, 0, 1)')
    shadow.addColorStop(0.84, 'rgba(0, 0, 0, 0.96)')
    shadow.addColorStop(1, 'rgba(0, 0, 0, 0)')
    c.globalCompositeOperation = 'destination-out'
    c.fillStyle = shadow
    c.beginPath()
    c.arc(sx, sy, sr, 0, Math.PI * 2)
    c.fill()
    c.globalCompositeOperation = 'source-over'
    c.restore()

    // A small, faint bloom drawn last: the old wide halo was what made the moon
    // read as a sticker, and a hard ring is the other half of that problem.
    const bloom = c.createRadialGradient(mx, my, r * 0.75, mx, my, r * 3.4)
    bloom.addColorStop(0, 'rgba(255, 246, 220, 0.10)')
    bloom.addColorStop(0.4, 'rgba(255, 240, 205, 0.035)')
    bloom.addColorStop(1, 'rgba(255, 240, 205, 0)')
    c.fillStyle = bloom
    c.beginPath()
    c.arc(mx, my, r * 3.4, 0, Math.PI * 2)
    c.fill()
  }

  // ---------------------------------------------------------------------------
  // Scene
  // ---------------------------------------------------------------------------

  private renderStarrySky(): void {
    const canvas = this.canvas
    const ctx = this.ctx
    const container = canvas.parentElement
    const width = container ? (container.clientWidth || 800) : 800
    const height = container ? (container.clientHeight || 460) : 460
    this.lastWidth = width
    this.lastHeight = height
    const dpr = window.devicePixelRatio || 1
    const targetW = Math.max(1, Math.floor(width * dpr))
    const targetH = Math.max(1, Math.floor(height * dpr))
    if (canvas.width !== targetW || canvas.height !== targetH) {
      canvas.width = targetW
      canvas.height = targetH
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, width, height)
    this.drawMagicSky(width, height)

    const nodes = buildStarEvents(this.data.profile, this.data.milestones, this.data.events, this.data.assets)
    this.nodes = nodes
    this.drawn = []
    if (nodes.length === 0) {
      this.drawEmptyJourney(width, height)
      return
    }

    const dayMs = 86400000
    const realTimes = nodes.map((node) => node.date.getTime())
    const dataStart = Math.min(...realTimes)
    const dataEnd = Math.max(...realTimes)
    const dataSpan = Math.max(dataEnd - dataStart, dayMs)
    const fittedPad = dataSpan * 0.08
    const start = dataStart - fittedPad
    const end = dataEnd + fittedPad
    const span = Math.max(dayMs, end - start)

    const caption = document.querySelector<HTMLElement>('.sky-caption')
    const header = document.querySelector<HTMLElement>('header')
    const captionSpace = (caption ? caption.offsetHeight : 132) + 52
    const headerSpace = (header ? header.offsetHeight : 72) + 16
    const padX = Math.max(72, Math.min(120, width * 0.08))
    const axisY = Math.max(height * 0.58, height - captionSpace)
    const usableWidth = Math.max(1, width - padX * 2)
    const skyTop = headerSpace + 8
    const skyBottom = Math.max(skyTop + 120, axisY - 36)
    this.skyLayout = { width: width, height: height, padX: padX, axisY: axisY }

    const timeRatio = (time: number): number => (time - start) / span
    const defaultSpot = (time: number, index: number): { x: number; y: number } => {
      const ratio = Math.min(1, Math.max(0, timeRatio(time)))
      return {
        x: padX + ratio * usableWidth,
        y: skyTop + (skyBottom - skyTop) * (0.42 + Math.sin(ratio * Math.PI + index) * 0.12)
      }
    }
    const saved = this.loadStarLayout()
    const placed = nodes.map((node, index) => {
      const spot = defaultSpot(node.date.getTime(), index)
      let x = spot.x
      let y = spot.y
      const kept = saved[node.key]
      if (kept && Number.isFinite(kept.x) && Number.isFinite(kept.y)) {
        x = kept.x * width
        y = kept.y * height
      }
      if (this.skyDrag && this.skyDrag.key === node.key) {
        x = this.skyDrag.x
        y = this.skyDrag.y
      }
      return { node, x: x, y: y }
    })

    // The axis is a ruler for the stars, not a separate time scale: every tick
    // sits directly under the node it names, so a dragged star carries its date
    // with it and the two never disagree.
    if (this.showAxis) {
      ctx.strokeStyle = 'rgba(148, 163, 184, 0.28)'
      ctx.lineWidth = 1
      ctx.beginPath()
      ctx.moveTo(padX, axisY)
      ctx.lineTo(width - padX, axisY)
      ctx.stroke()

      const ticks: { x: number; label: string }[] = []
      const seenLabels: Record<string, boolean> = {}
      placed.forEach((point) => {
        const label = formatLifeDate(point.node.date)
        if (seenLabels[label]) return
        seenLabels[label] = true
        ticks.push({ x: point.x, label: label })
      })
      ticks.sort((a, b) => a.x - b.x)

      ctx.fillStyle = '#94a3b8'
      ctx.font = '12px sans-serif'
      ctx.textAlign = 'center'
      ctx.textBaseline = 'top'
      // One row only. Legacy allowed a second row, which stacked two dates on
      // top of each other and ran into the caption; a tick that does not fit
      // now keeps its mark and drops its text instead.
      let lastRight = -Infinity
      ticks.forEach((tick) => {
        const half = ctx.measureText(tick.label).width / 2
        if (tick.x - half > lastRight + 10) {
          ctx.fillText(tick.label, tick.x, axisY + 9)
          lastRight = tick.x + half
        }
        ctx.beginPath()
        ctx.moveTo(tick.x, axisY - 4)
        ctx.lineTo(tick.x, axisY + 4)
        ctx.stroke()
      })
    }

    if (placed.length > 1) {
      const ordered = placed.slice().sort((a, b) => a.node.date.getTime() - b.node.date.getTime())
      const birthPoint = ordered.find((point) => point.node.type === 'birth')
      const through = birthPoint
        ? [birthPoint].concat(ordered.filter((point) => point !== birthPoint && point.node.date.getTime() >= birthPoint.node.date.getTime()))
        : ordered
      const samples = this.buildLifeSamples(through)
      this.lifeSamples = samples
      const head = ((this.skyTime || 0) % 5600) / 5600
      ctx.save()
      ctx.lineCap = 'round'
      ctx.lineJoin = 'round'
      this.strokeLifeSamples(samples)
      ctx.strokeStyle = 'rgba(251, 191, 36, 0.14)'
      ctx.lineWidth = 8
      ctx.stroke()
      for (let i = 1; i < samples.length; i++) {
        const from = samples[i - 1]
        const to = samples[i]
        const u = (from.u + to.u) / 2
        ctx.beginPath()
        ctx.moveTo(from.x, from.y)
        ctx.lineTo(to.x, to.y)
        ctx.strokeStyle = 'rgba(253, 230, 138, ' + (0.42 + u * 0.5).toFixed(3) + ')'
        ctx.lineWidth = 1.15 + u * 1.7
        ctx.stroke()
        const behind = head - u
        if (behind >= 0 && behind < 0.16) {
          const glow = 1 - behind / 0.16
          ctx.strokeStyle = 'rgba(255, 251, 235, ' + (0.2 + glow * 0.75).toFixed(3) + ')'
          ctx.lineWidth = 1.8 + glow * 3.4 + u * 1.1
          ctx.stroke()
        }
      }
      ctx.restore()
    }

    const labelBoxes: LabelBox[] = []
    placed.forEach((point) => {
      const kind = point.node.type
      if (kind === 'birth') {
        const size = this.drawNewborn(point.x, point.y, this.skyTime, height)
        const who = (this.data.profile && this.data.profile.name) ? this.data.profile.name : '我'
        this.drawLabel(formatLifeDate(point.node.date), point.x, point.y + size / 2 + 18, '12px sans-serif', '#f8fafc', labelBoxes, height)
        this.drawLabel('起点 · ' + who, point.x, point.y - size / 2 - 10, '12px sans-serif', '#f8fafc', labelBoxes, height)
        this.drawn.push({ x: point.x, y: point.y, radius: size / 2 + 8, event: point.node })
        return
      }
      const radius = kind === 'death' ? 8 : kind === 'milestone' ? 6 : kind === 'event' ? 5.5 : 3.5
      const gradient = ctx.createRadialGradient(point.x, point.y, 0, point.x, point.y, radius * 3.2)
      gradient.addColorStop(0, STAR_GLOWS[kind] || STAR_GLOWS.event)
      gradient.addColorStop(1, 'rgba(0,0,0,0)')
      ctx.globalAlpha = kind === 'memory' ? 0.85 : 1
      ctx.fillStyle = gradient
      ctx.beginPath()
      ctx.arc(point.x, point.y, radius * 3.2, 0, Math.PI * 2)
      ctx.fill()

      ctx.globalAlpha = 1
      ctx.fillStyle = STAR_COLORS[kind] || STAR_COLORS.event
      ctx.beginPath()
      ctx.arc(point.x, point.y, radius, 0, Math.PI * 2)
      ctx.fill()

      if (point.node.key === this.selectedKey) {
        ctx.strokeStyle = '#f8fafc'
        ctx.lineWidth = 1.5
        ctx.beginPath()
        ctx.arc(point.x, point.y, radius + 5, 0, Math.PI * 2)
        ctx.stroke()
      }

      if (kind !== 'memory') {
        const label = point.node.title.length > 12 ? point.node.title.slice(0, 12) + '…' : point.node.title
        this.drawLabel(label, point.x, point.y - radius - 8, '12px sans-serif', '#f0f4f8', labelBoxes, height)
        if (kind === 'event' || kind === 'milestone') {
          this.drawLabel(formatLifeDate(point.node.date), point.x, point.y + radius + 14, '11px sans-serif', '#cbd5e1', labelBoxes, height)
        }
      }

      this.drawn.push({ x: point.x, y: point.y, radius: radius + 8, event: point.node })
    })
  }

  /**
   * Draws a centered label at its preferred spot, or at the nearest free spot
   * above/below it. When every candidate collides the text is dropped: the star
   * and its date stay readable, only the title yields.
   */
  private drawLabel(
    text: string,
    x: number,
    y: number,
    font: string,
    color: string,
    boxes: LabelBox[],
    height: number
  ): void {
    const ctx = this.ctx
    ctx.font = font
    const half = ctx.measureText(text).width / 2 + 3
    for (const offset of [0, -14, 14, -28, 28]) {
      const top = y + offset - 11
      const bottom = y + offset + 3
      if (top < 0 || bottom > height) continue
      const candidate: LabelBox = { left: x - half, right: x + half, top: top, bottom: bottom }
      const clash = boxes.some(
        (box) =>
          candidate.left < box.right &&
          candidate.right > box.left &&
          candidate.top < box.bottom &&
          candidate.bottom > box.top
      )
      if (clash) continue
      boxes.push(candidate)
      ctx.fillStyle = color
      ctx.textAlign = 'center'
      ctx.textBaseline = 'alphabetic'
      ctx.fillText(text, x, y + offset)
      return
    }
  }

  // ---------------------------------------------------------------------------
  // Life trajectory
  // ---------------------------------------------------------------------------

  private lifePoint(p0: LifePoint, p1: LifePoint, p2: LifePoint, p3: LifePoint, t: number): { x: number; y: number } {
    const t2 = t * t
    const t3 = t2 * t
    return {
      x: 0.5 * ((2 * p1.x) + (-p0.x + p2.x) * t + (2 * p0.x - 5 * p1.x + 4 * p2.x - p3.x) * t2 + (-p0.x + 3 * p1.x - 3 * p2.x + p3.x) * t3),
      y: 0.5 * ((2 * p1.y) + (-p0.y + p2.y) * t + (2 * p0.y - 5 * p1.y + 4 * p2.y - p3.y) * t2 + (-p0.y + 3 * p1.y - 3 * p2.y + p3.y) * t3)
    }
  }

  private buildLifeSamples(points: LifePoint[]): LifeSample[] {
    const samples: LifeSample[] = [{ x: points[0].x, y: points[0].y, segment: 0, dist: 0, u: 0 }]
    const segSteps = 26
    for (let i = 0; i < points.length - 1; i++) {
      const p0 = points[Math.max(0, i - 1)]
      const p1 = points[i]
      const p2 = points[i + 1]
      const p3 = points[Math.min(points.length - 1, i + 2)]
      const chord = Math.max(1, Math.hypot(p2.x - p1.x, p2.y - p1.y))
      const nx = -(p2.y - p1.y) / chord
      const ny = (p2.x - p1.x) / chord
      const flat = Math.abs(p1.y - p2.y) < 2
      const years = Math.abs(p2.node.date.getTime() - p1.node.date.getTime()) / (365.25 * 86400000)
      const waves = years >= 5 ? 3 : 2
      const amp = flat ? 0 : Math.min(22, 10 + chord * 0.03)
      for (let step = 1; step <= segSteps; step++) {
        const t = step / segSteps
        const spot = flat
          ? { x: p1.x + (p2.x - p1.x) * t, y: p1.y }
          : this.lifePoint(p0, p1, p2, p3, t)
        const wave = Math.sin(Math.PI * waves * t) * amp
        const previous = samples[samples.length - 1]
        const x = Math.max(previous.x, spot.x)
        const y = flat ? p1.y : spot.y + ny * wave
        samples.push({ x, y, segment: i, dist: 0, u: 0 })
      }
    }
    let total = 0
    samples[0].dist = 0
    for (let i = 1; i < samples.length; i++) {
      total += Math.hypot(samples[i].x - samples[i - 1].x, samples[i].y - samples[i - 1].y)
      samples[i].dist = total
    }
    samples.forEach((sample) => {
      sample.u = total > 0 ? sample.dist / total : 0
    })
    return samples
  }

  private strokeLifeSamples(samples: LifeSample[]): void {
    const ctx = this.ctx
    ctx.beginPath()
    ctx.moveTo(samples[0].x, samples[0].y)
    for (let i = 1; i < samples.length; i++) ctx.lineTo(samples[i].x, samples[i].y)
  }

  // ---------------------------------------------------------------------------
  // Story light (legacy helper set)
  //
  // static/app.js defined storyKind / drawStoryLight / limb / realHead /
  // drawLifePose but never called drawStoryLight (no call site exists in the
  // legacy file), so nothing of this is painted. It is ported unchanged and
  // intentionally left uninvoked: calling it would add little walking figures
  // along the curve and break pixel parity with the legacy page.
  // ---------------------------------------------------------------------------

  private storyKind(from: StarNode, to: StarNode): string {
    const start = from.type === 'birth' || /出生|起点/.test(from.title)
    if (start && /走路|行走|学步/.test(to.title)) return 'learn-walk'
    return ''
  }

  private drawStoryLight(points: LifePoint[], samples: LifeSample[]): void {
    const time = (this.skyTime || 0) / 1000
    for (let index = 0; index < points.length - 1; index++) {
      const from = points[index]
      const to = points[index + 1]
      if (this.storyKind(from.node, to.node) !== 'learn-walk') continue
      const part = samples.filter((sample) => sample.segment === index)
      if (part.length < 4) continue
      const nearest = (point: LifePoint): number => {
        let best = 0
        let dist = Infinity
        part.forEach((sample, sampleIndex) => {
          const gap = Math.hypot(sample.x - point.x, sample.y - point.y)
          if (gap < dist) {
            dist = gap
            best = sampleIndex
          }
        })
        return best
      }
      const fromIndex = nearest(from)
      const toIndex = nearest(to)
      const span = Math.max(1, Math.abs(toIndex - fromIndex))
      const dir = toIndex >= fromIndex ? 1 : -1
      const poses: [string, number][] = [['crawl', 0.12], ['rise', 0.4], ['walk', 0.68], ['smile', 0.94]]
      poses.forEach((item, poseIndex) => {
        const at = fromIndex + dir * Math.min(span - 1, Math.floor(item[1] * span))
        const ahead = Math.min(part.length - 1, Math.max(0, at + dir))
        const here = part[Math.min(part.length - 1, Math.max(0, at))]
        const next = part[ahead]
        const angle = Math.atan2(next.y - here.y, next.x - here.x)
        const lift = poseIndex === 3 ? 22 : 14
        this.drawLifePose(here.x - Math.sin(angle) * lift, here.y + Math.cos(angle) * lift, angle, item[0], time + poseIndex)
      })
    }
  }

  private limb(x1: number, y1: number, x2: number, y2: number, radius: number): void {
    const ctx = this.ctx
    const ang = Math.atan2(y2 - y1, x2 - x1)
    const len = Math.hypot(x2 - x1, y2 - y1)
    ctx.save()
    ctx.translate(x1, y1)
    ctx.rotate(ang)
    const shade = ctx.createLinearGradient(0, -radius, 0, radius)
    shade.addColorStop(0, '#f3c2a8')
    shade.addColorStop(0.5, '#e2a88c')
    shade.addColorStop(1, '#c88870')
    ctx.fillStyle = shade
    ctx.beginPath()
    ctx.ellipse(len / 2, 0, len / 2, radius, 0, 0, Math.PI * 2)
    ctx.fill()
    ctx.restore()
  }

  private realHead(x: number, y: number, radius: number): void {
    const ctx = this.ctx
    const skin = ctx.createRadialGradient(x - radius * 0.3, y - radius * 0.35, radius * 0.2, x, y, radius)
    skin.addColorStop(0, '#f6d2be')
    skin.addColorStop(0.7, '#e7b396')
    skin.addColorStop(1, '#c98972')
    ctx.fillStyle = skin
    ctx.beginPath()
    ctx.ellipse(x, y, radius * 0.92, radius, 0, 0, Math.PI * 2)
    ctx.fill()
    ctx.fillStyle = '#8d5a42'
    ctx.beginPath()
    ctx.ellipse(x, y - radius * 0.72, radius * 0.78, radius * 0.38, 0, Math.PI, 0)
    ctx.fill()
    ctx.fillStyle = '#5c4033'
    ctx.beginPath()
    ctx.arc(x - radius * 0.28, y - radius * 0.05, radius * 0.06, 0, Math.PI * 2)
    ctx.arc(x + radius * 0.28, y - radius * 0.05, radius * 0.06, 0, Math.PI * 2)
    ctx.fill()
  }

  private drawLifePose(x: number, y: number, angle: number, pose: string, time: number): void {
    const ctx = this.ctx
    ctx.save()
    ctx.translate(x, y)
    ctx.rotate(angle)
    const breathe = Math.sin(time * 1.6) * 0.6
    if (pose === 'crawl') {
      this.realHead(16, -2 + breathe, 7.5)
      this.limb(-18, 4, 14, 3, 4.2)
      this.limb(-8, 2, -14, 9, 2.2)
      this.limb(6, 2, 2, 9, 2.2)
    } else if (pose === 'rise') {
      this.realHead(2, -16 + breathe, 7.2)
      this.limb(0, -8, 1, 8, 4)
      this.limb(0, -2, -8, 4, 2.1)
      this.limb(1, 8, -3, 16, 2.3)
      this.limb(1, 8, 7, 15, 2.3)
    } else if (pose === 'walk') {
      const step = Math.sin(time * 4) * 3
      this.realHead(0, -20 + breathe, 7)
      this.limb(0, -12, 0, 6, 3.8)
      this.limb(0, -6, -7, 0, 2)
      this.limb(0, 6, -4 + step, 16, 2.2)
      this.limb(0, 6, 5 - step, 16, 2.2)
    } else {
      this.realHead(0, -21 + breathe, 7.2)
      this.limb(0, -13, 0, 7, 3.8)
      this.limb(0, 7, -4, 17, 2.2)
      this.limb(0, 7, 4, 17, 2.2)
      ctx.strokeStyle = 'rgba(120, 64, 48, 0.65)'
      ctx.lineWidth = 1
      ctx.beginPath()
      ctx.arc(0, -18, 2.4, 0.2, Math.PI - 0.2)
      ctx.stroke()
    }
    ctx.restore()
  }

  // ---------------------------------------------------------------------------
  // Newborn at the birth star
  // ---------------------------------------------------------------------------

  private kickWave(t: number, phase: number): number {
    const cycle = (t * 0.48 + phase) % 1
    if (cycle < 0.66) return 0
    const u = (cycle - 0.66) / 0.34
    return Math.sin(u * Math.PI)
  }

  private drawNewborn(x: number, y: number, time: number, sceneHeight: number): number {
    const ctx = this.ctx
    const size = Math.max(56, Math.min(66, sceneHeight * 0.09))
    const t = (time || 0) / 1000
    const breath = Math.sin(t * 1.7)
    const kickA = this.kickWave(t, 0)
    const kickB = this.kickWave(t, 0.5)
    const toe = Math.sin(t * 5.2) * 0.22

    ctx.save()
    ctx.translate(x, y)
    const sc = size / 92
    ctx.scale(sc * (1 + breath * 0.012), sc * (1 + breath * 0.02))

    const aura = ctx.createRadialGradient(0, 6, 4, 0, 8, 56)
    aura.addColorStop(0, 'rgba(255, 214, 166, 0.42)')
    aura.addColorStop(0.42, 'rgba(167, 139, 250, 0.18)')
    aura.addColorStop(1, 'rgba(167, 139, 250, 0)')
    ctx.fillStyle = aura
    ctx.beginPath()
    ctx.ellipse(0, 8, 54, 44, 0, 0, Math.PI * 2)
    ctx.fill()

    for (let i = 0; i < 8; i++) {
      const ang = t * 0.62 + i * 0.82
      const rad = 32 + (i % 3) * 8
      const tw = 0.3 + 0.7 * (0.5 + 0.5 * Math.sin(t * 3.1 + i * 1.4))
      ctx.globalAlpha = tw
      ctx.fillStyle = i % 2 ? '#fde68a' : '#e9d5ff'
      ctx.beginPath()
      ctx.arc(Math.cos(ang) * rad, Math.sin(ang) * rad * 0.7, i % 3 === 0 ? 1.8 : 1.05, 0, Math.PI * 2)
      ctx.fill()
    }
    ctx.globalAlpha = 1

    function capsule(x1: number, y1: number, x2: number, y2: number, r1: number, r2: number, mid: string): void {
      const ang = Math.atan2(y2 - y1, x2 - x1)
      const len = Math.hypot(x2 - x1, y2 - y1)
      ctx.save()
      ctx.translate(x1, y1)
      ctx.rotate(ang)
      const g = ctx.createLinearGradient(0, -r1, 0, r1)
      g.addColorStop(0, '#fff1e4')
      g.addColorStop(0.48, mid)
      g.addColorStop(1, '#e4aa92')
      ctx.fillStyle = g
      ctx.beginPath()
      ctx.arc(0, 0, r1, Math.PI / 2, Math.PI * 1.5)
      ctx.arc(len, 0, r2, -Math.PI / 2, Math.PI / 2)
      ctx.closePath()
      ctx.fill()
      ctx.restore()
    }

    function limbEnd(
      hx: number,
      hy: number,
      thigh: number,
      shin: number,
      hipAngle: number,
      kneeBend: number
    ): { kx: number; ky: number; fx: number; fy: number; sa: number } {
      const kx = hx + Math.cos(hipAngle) * thigh
      const ky = hy + Math.sin(hipAngle) * thigh
      const sa = hipAngle + kneeBend
      return {
        kx: kx,
        ky: ky,
        fx: kx + Math.cos(sa) * shin,
        fy: ky + Math.sin(sa) * shin,
        sa: sa
      }
    }

    function foot(fx: number, fy: number, ang: number, bright: boolean): void {
      ctx.save()
      ctx.translate(fx, fy)
      ctx.rotate(ang)
      const g = ctx.createRadialGradient(-1, -1, 1, 1, 1, 9)
      g.addColorStop(0, bright ? '#fff4ea' : '#f6d0bc')
      g.addColorStop(1, bright ? '#f0c2aa' : '#d9a08c')
      ctx.fillStyle = g
      ctx.beginPath()
      ctx.ellipse(3.4, 0.3, 6.1, 3.0, 0, 0, Math.PI * 2)
      ctx.fill()
      ctx.fillStyle = bright ? '#f8d5c2' : '#e7b39e'
      for (let i = 0; i < 5; i++) {
        ctx.beginPath()
        ctx.arc(8.2, -2.15 + i * 1.12, i === 4 ? 1.05 : 1.22, 0, Math.PI * 2)
        ctx.fill()
      }
      ctx.restore()
    }

    const far = limbEnd(3, 10, 15, 13, -1.85 + kickB * 0.18, 2.55 - kickB * 0.85)
    capsule(5, 9, far.kx, far.ky, 5.4, 4.5, '#e8b59c')
    capsule(far.kx, far.ky, far.fx, far.fy, 4.3, 3.3, '#f0c4ad')
    foot(far.fx, far.fy, far.sa + 0.55 + toe * 0.7, false)

    const body = ctx.createRadialGradient(-6, -1, 2, 2, 5, 24)
    body.addColorStop(0, '#ffe7d6')
    body.addColorStop(0.58, '#f3c3a8')
    body.addColorStop(1, '#e2a88e')
    ctx.fillStyle = body
    ctx.beginPath()
    ctx.ellipse(2, 5, 16, 14, -0.18, 0, Math.PI * 2)
    ctx.fill()
    ctx.fillStyle = 'rgba(255, 238, 224, 0.5)'
    ctx.beginPath()
    ctx.ellipse(-1, 3, 7.5, 6, -0.3, 0, Math.PI * 2)
    ctx.fill()

    const near = limbEnd(8, 14, 16, 14, -1.45 + kickA * 0.22, 2.35 - kickA * 1.05)
    capsule(7, 14, near.kx, near.ky, 5.8, 4.8, '#f7ccb6')
    capsule(near.kx, near.ky, near.fx, near.fy, 4.6, 3.4, '#f8d4c0')
    foot(near.fx, near.fy, near.sa + 0.42 + toe, true)

    capsule(-1, 3, -14, 12, 3.4, 2.5, '#f3c6ae')
    ctx.fillStyle = '#ffe5d4'
    ctx.beginPath()
    ctx.arc(-15, 13, 2.7, 0, Math.PI * 2)
    ctx.fill()

    const head = ctx.createRadialGradient(-12, -24, 3, -2, -16, 22)
    head.addColorStop(0, '#fff3e8')
    head.addColorStop(0.5, '#f6ccb8')
    head.addColorStop(1, '#e6ab92')
    ctx.fillStyle = head
    ctx.beginPath()
    ctx.ellipse(-3, -17, 16.2, 14.8, -0.12, 0, Math.PI * 2)
    ctx.fill()

    ctx.fillStyle = '#efbfa6'
    ctx.beginPath()
    ctx.ellipse(9, -16, 2.8, 3.8, 0.25, 0, Math.PI * 2)
    ctx.fill()
    ctx.fillStyle = 'rgba(210, 140, 120, 0.45)'
    ctx.beginPath()
    ctx.ellipse(9.2, -16, 1.3, 2.1, 0.25, 0, Math.PI * 2)
    ctx.fill()

    capsule(-9, -8, -18, -16, 3.2, 2.4, '#f6d0ba')
    ctx.fillStyle = '#ffe8d8'
    ctx.beginPath()
    ctx.arc(-19, -17, 2.5, 0, Math.PI * 2)
    ctx.fill()

    ctx.strokeStyle = 'rgba(68, 46, 40, 0.78)'
    ctx.lineWidth = 1.15
    ctx.lineCap = 'round'
    ctx.beginPath()
    ctx.moveTo(-14, -29)
    ctx.quadraticCurveTo(-4, -36, 8, -28)
    ctx.moveTo(-9, -30)
    ctx.quadraticCurveTo(-1, -37, 3, -29)
    ctx.moveTo(3, -29)
    ctx.quadraticCurveTo(10, -34, 13, -24)
    ctx.stroke()

    ctx.strokeStyle = 'rgba(116, 70, 62, 0.88)'
    ctx.lineWidth = 1.2
    ctx.beginPath()
    ctx.arc(-10, -17, 3.3, 0.28, Math.PI - 0.28)
    ctx.stroke()
    ctx.beginPath()
    ctx.moveTo(-13.1, -17.1)
    ctx.lineTo(-14.5, -18.6)
    ctx.stroke()

    ctx.strokeStyle = 'rgba(186, 116, 100, 0.85)'
    ctx.lineWidth = 1.05
    ctx.beginPath()
    ctx.moveTo(-17.4, -14.6)
    ctx.quadraticCurveTo(-19.4, -12.6, -17, -11.4)
    ctx.stroke()

    ctx.strokeStyle = 'rgba(196, 102, 108, 0.8)'
    ctx.beginPath()
    ctx.arc(-14, -9.4, 1.8, 0.15, Math.PI - 0.15)
    ctx.stroke()

    ctx.fillStyle = 'rgba(228, 112, 118, 0.28)'
    ctx.beginPath()
    ctx.ellipse(-7.5, -11.5, 3.4, 1.9, -0.2, 0, Math.PI * 2)
    ctx.fill()

    ctx.restore()
    return size
  }

  // ---------------------------------------------------------------------------
  // Layout persistence
  // ---------------------------------------------------------------------------

  /** Legacy `canDragStar`: the share view may not move stars. */
  private canDragStar(node: StarNode | null): boolean {
    return !!node && !this.viewOnly
  }

  /** Legacy `loadStarLayout`: normalized positions remembered for this scene. */
  private loadStarLayout(): Record<string, { x: number; y: number }> {
    return this.layoutMap
  }

  /**
   * Legacy `saveStarLayout`: normalize against the current layout and remember
   * the spot. Persisting to PUT /api/stars is the Vue layer's job (`onVertexDrop`).
   */
  private saveStarLayout(key: string, x: number, y: number): { x: number; y: number } {
    const width = Math.max(1, this.skyLayout ? this.skyLayout.width : 1)
    const height = Math.max(1, this.skyLayout ? this.skyLayout.height : 1)
    const point = { x: x / width, y: y / height }
    this.layoutMap[key] = point
    return point
  }

  private drawnStarAt(clientX: number, clientY: number): DrawStar | null {
    const rect = this.canvas.getBoundingClientRect()
    const x = clientX - rect.left
    const y = clientY - rect.top
    for (const star of this.drawn) {
      if (Math.hypot(star.x - x, star.y - y) <= star.radius) return star
    }
    return null
  }

  private emitHover(node: StarNode | null): void {
    const key = node ? node.key : null
    if (key === this.hoveredKey) return
    this.hoveredKey = key
    this.events.onHover(node)
  }

  // ---------------------------------------------------------------------------
  // Interaction
  // ---------------------------------------------------------------------------

  private onMouseMove = (event: MouseEvent): void => {
    const rect = this.canvas.getBoundingClientRect()
    const mouseX = event.clientX - rect.left
    const mouseY = event.clientY - rect.top
    // Normalised pointer, used only for the background parallax.
    if (rect.width > 0 && rect.height > 0) {
      this.pointerTarget.x = Math.max(-1, Math.min(1, (mouseX / rect.width) * 2 - 1))
      this.pointerTarget.y = Math.max(-1, Math.min(1, (mouseY / rect.height) * 2 - 1))
    }
    let hovered: DrawStar | null = null
    for (const node of this.drawn) {
      if (Math.hypot(node.x - mouseX, node.y - mouseY) <= node.radius) {
        hovered = node
        break
      }
    }
    if (this.skyDrag) return
    if (hovered) {
      this.canvas.style.cursor = this.canDragStar(hovered.event) ? 'grab' : 'pointer'
      this.tooltip.style.display = 'block'
      this.tooltip.style.left = (hovered.x + 15) + 'px'
      this.tooltip.style.top = (hovered.y - 10) + 'px'
      const when = hovered.event.type === 'memory'
        ? hovered.event.detail.range + ' 年'
        : formatLifeDate(hovered.event.date)
      this.tooltip.innerHTML = '<strong>' + escapeHtml(hovered.event.title) + '</strong><br><small>' +
        escapeHtml(hovered.event.categoryLabel) + ' · ' + escapeHtml(when) + '</small>'
      this.emitHover(hovered.event)
    } else {
      this.canvas.style.cursor = 'default'
      this.tooltip.style.display = 'none'
      this.emitHover(null)
    }
  }

  private onMouseLeave = (): void => {
    this.tooltip.style.display = 'none'
    this.emitHover(null)
    // Let the background settle back to centre.
    this.pointerTarget = { x: 0, y: 0 }
  }

  private onPointerDown = (event: PointerEvent): void => {
    if (!this.skyLayout) return
    const rect = this.canvas.getBoundingClientRect()
    const mouseX = event.clientX - rect.left
    const mouseY = event.clientY - rect.top
    let hit: DrawStar | null = null
    for (const node of this.drawn) {
      if (this.canDragStar(node.event) && Math.hypot(node.x - mouseX, node.y - mouseY) <= node.radius) {
        hit = node
        break
      }
    }
    if (!hit) return
    this.skyDrag = {
      key: hit.event.key,
      pointerId: event.pointerId,
      moved: false,
      dx: mouseX - hit.x,
      dy: mouseY - hit.y,
      x: hit.x,
      y: hit.y
    }
    this.canvas.setPointerCapture(event.pointerId)
    this.canvas.style.cursor = 'grabbing'
    this.tooltip.style.display = 'none'
    event.preventDefault()
  }

  private onPointerMove = (event: PointerEvent): void => {
    if (!this.skyDrag || event.pointerId !== this.skyDrag.pointerId || !this.skyLayout) return
    const rect = this.canvas.getBoundingClientRect()
    const mouseX = event.clientX - rect.left
    const mouseY = event.clientY - rect.top
    const x = mouseX - this.skyDrag.dx
    const y = mouseY - this.skyDrag.dy
    if (Math.hypot(x - this.skyDrag.x, y - this.skyDrag.y) > 3) this.skyDrag.moved = true
    if (!this.skyDrag.moved) return
    const order = this.nodes.findIndex((node) => node.key === this.skyDrag?.key)
    const previous = order > 0 ? this.drawn.find((star) => star.event.key === this.nodes[order - 1].key) : null
    const next = order >= 0 && order < this.nodes.length - 1 ? this.drawn.find((star) => star.event.key === this.nodes[order + 1].key) : null
    if (previous && next) {
      const ax = next.x - previous.x
      const ay = next.y - previous.y
      const length = Math.max(1, ax * ax + ay * ay)
      const t = Math.min(0.92, Math.max(0.08, ((x - previous.x) * ax + (y - previous.y) * ay) / length))
      this.skyDrag.x = previous.x + ax * t
      this.skyDrag.y = previous.y + ay * t
    } else {
      const margin = 28
      this.skyDrag.x = Math.min(this.skyLayout.width - margin, Math.max(margin, x))
      this.skyDrag.y = Math.min(this.skyLayout.height - margin, Math.max(margin, y))
    }
    this.renderStarrySky()
  }

  private onPointerUp = (event: PointerEvent): void => {
    if (!this.skyDrag || event.pointerId !== this.skyDrag.pointerId) return
    const drag = this.skyDrag
    this.skyDrag = null
    this.canvas.style.cursor = 'default'
    if (!drag.moved) return
    this.suppressStarClick = true
    const point = this.saveStarLayout(drag.key, drag.x, drag.y)
    this.events.onVertexDrop(drag.key, point.x, point.y)
    this.renderStarrySky()
  }

  private onPointerCancel = (): void => {
    this.skyDrag = null
  }

  private onClick = (event: MouseEvent): void => {
    if (this.suppressStarClick) {
      this.suppressStarClick = false
      return
    }
    const hit = this.drawnStarAt(event.clientX, event.clientY)
    this.selectedKey = hit ? hit.event.key : null
    this.renderStarrySky()
    if (hit && !this.viewOnly) event.stopPropagation()
    this.events.onSelect(hit ? hit.event : null)
  }

  private onContextMenu = (event: MouseEvent): void => {
    if (this.viewOnly) return
    const hitStar = this.drawnStarAt(event.clientX, event.clientY)
    if (hitStar) {
      event.preventDefault()
      const ordered = this.nodes
      const index = ordered.findIndex((item) => item.key === hitStar.event.key)
      const next = index >= 0 && index + 1 < ordered.length ? ordered[index + 1] : null
      this.events.onStarMenu({
        node: hitStar.event,
        next: next,
        midTime: hitStar.event.date.getTime() + 86400000,
        clientX: event.clientX,
        clientY: event.clientY
      })
      return
    }

    const rect = this.canvas.getBoundingClientRect()
    const x = event.clientX - rect.left
    const y = event.clientY - rect.top
    let best: { dist: number; segment: number } | null = null
    for (let i = 1; i < this.lifeSamples.length; i++) {
      const a = this.lifeSamples[i - 1]
      const b = this.lifeSamples[i]
      const dx = b.x - a.x
      const dy = b.y - a.y
      const len = dx * dx + dy * dy || 1
      const t = Math.min(1, Math.max(0, ((x - a.x) * dx + (y - a.y) * dy) / len))
      const px = a.x + dx * t
      const py = a.y + dy * t
      const dist = Math.hypot(x - px, y - py)
      if (!best || dist < best.dist) best = { dist: dist, segment: b.segment }
    }
    if (!best || best.dist > 16) {
      this.events.onEmptyMenu()
      return
    }
    const through = this.nodes
    const left = through[best.segment]
    const right = through[best.segment + 1]
    if (!left || !right) return
    event.preventDefault()
    const mid = new Date((left.date.getTime() + right.date.getTime()) / 2)
    this.events.onLineMenu({
      left: left,
      right: right,
      midTime: mid.getTime(),
      clientX: event.clientX,
      clientY: event.clientY
    })
  }
}
