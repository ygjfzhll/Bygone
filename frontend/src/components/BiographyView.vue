<script setup lang="ts">
import { computed } from 'vue'
import { api } from '../lib/api'
import { CATEGORY_LABELS, EMOTION_LABELS } from '../lib/constants'
import { focusOnPerson, setView, state } from '../lib/store'
import type { Asset, LifeEvent, Milestone, Person } from '../lib/types'

interface YearEntry {
  year: number
  events: LifeEvent[]
  assets: Asset[]
  milestones: Milestone[]
}

function yearOf(value: string | null | undefined): number | null {
  const digits = String(value || '').slice(0, 4)
  return /^\d{4}$/.test(digits) ? Number(digits) : null
}

const focused = computed(() => (state.focusPerson ? state.focusPerson.id : 0))

function involves(people: Person[] | undefined): boolean {
  if (!focused.value) return true
  return (people || []).some((person) => person.id === focused.value)
}

const entries = computed<YearEntry[]>(() => {
  const years = new Map<number, YearEntry>()
  const ensure = (year: number): YearEntry => {
    const existing = years.get(year)
    if (existing) return existing
    const entry: YearEntry = { year, events: [], assets: [], milestones: [] }
    years.set(year, entry)
    return entry
  }

  for (const event of state.events) {
    const year = yearOf(event.event_date)
    if (year && involves(event.persons)) ensure(year).events.push(event)
  }
  for (const asset of state.assets) {
    const year = yearOf(asset.shooting_time)
    if (year && involves(asset.persons)) ensure(year).assets.push(asset)
  }
  for (const milestone of state.milestones) {
    const year = yearOf(milestone.start_date)
    if (year) ensure(year).milestones.push(milestone)
  }

  return Array.from(years.values()).sort((a, b) => b.year - a.year)
})

const spanText = computed(() => {
  const years = entries.value.map((entry) => entry.year)
  if (!years.length) return '还没有可以读的记录'
  const first = Math.min(...years)
  const last = Math.max(...years)
  const photos = state.assets.length
  const events = state.events.length
  return `${first}–${last} · ${last - first + 1} 年 · ${events} 段经历 · ${photos} 张照片`
})

function summaryOf(entry: YearEntry): string {
  const bits: string[] = []
  if (entry.events.length) bits.push(`${entry.events.length} 段经历`)
  if (entry.assets.length) bits.push(`${entry.assets.length} 张照片`)
  if (entry.milestones.length) bits.push(entry.milestones.map((item) => item.title).join('、'))
  return bits.join(' · ') || '这一年还没有记录'
}

function emotionOf(event: LifeEvent): string {
  return event.emotion && event.emotion !== 'unspecified' ? EMOTION_LABELS[event.emotion] || '' : ''
}

function peopleOf(event: LifeEvent): string {
  return (event.persons || []).map((person) => person.name).join('、')
}

function openPhoto(asset: Asset): void {
  window.open(api.mediaUrl(asset.path), '_blank')
}

function exportCard(): void {
  const width = 1200
  const height = 630
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext('2d')
  if (!ctx) return

  const sky = ctx.createLinearGradient(0, 0, 0, height)
  sky.addColorStop(0, '#05080f')
  sky.addColorStop(0.6, '#08111c')
  sky.addColorStop(1, '#0c1a24')
  ctx.fillStyle = sky
  ctx.fillRect(0, 0, width, height)

  const stars = 140
  for (let i = 0; i < stars; i += 1) {
    const x = ((Math.sin(i * 12.9898) * 43758.5453) % 1 + 1) % 1 * width
    const y = ((Math.cos(i * 78.233) * 24634.6345) % 1 + 1) % 1 * height
    const alpha = 0.15 + ((i * 37) % 60) / 200
    ctx.globalAlpha = alpha
    ctx.fillStyle = '#dfe8ff'
    ctx.beginPath()
    ctx.arc(x, y, i % 11 === 0 ? 1.3 : 0.7, 0, Math.PI * 2)
    ctx.fill()
  }
  ctx.globalAlpha = 1

  const nodes = entries.value
    .slice()
    .reverse()
    .map((entry) => ({ year: entry.year, label: String(entry.year) }))
  const left = 110
  const right = width - 110
  const baseY = 400

  ctx.strokeStyle = 'rgba(251, 191, 36, 0.85)'
  ctx.lineWidth = 2.4
  ctx.lineCap = 'round'
  ctx.beginPath()
  nodes.forEach((node, index) => {
    const ratio = nodes.length <= 1 ? 0.5 : index / (nodes.length - 1)
    const x = left + ratio * (right - left)
    const y = baseY - Math.sin(ratio * Math.PI * 2 + 0.6) * 46
    if (index === 0) ctx.moveTo(x, y)
    else ctx.lineTo(x, y)
  })
  ctx.stroke()

  nodes.forEach((node, index) => {
    const ratio = nodes.length <= 1 ? 0.5 : index / (nodes.length - 1)
    const x = left + ratio * (right - left)
    const y = baseY - Math.sin(ratio * Math.PI * 2 + 0.6) * 46
    ctx.fillStyle = '#fde68a'
    ctx.beginPath()
    ctx.arc(x, y, 4, 0, Math.PI * 2)
    ctx.fill()
    if (nodes.length <= 10 || index % Math.ceil(nodes.length / 10) === 0) {
      ctx.fillStyle = 'rgba(226, 232, 240, 0.65)'
      ctx.font = '18px sans-serif'
      ctx.textAlign = 'center'
      ctx.fillText(node.label, x, baseY + 60)
    }
  })

  const name = (state.profile && state.profile.name) || '我'
  ctx.fillStyle = '#f8fafc'
  ctx.font = '600 44px sans-serif'
  ctx.textAlign = 'left'
  ctx.fillText(name + ' 的一生', 80, 110)
  ctx.fillStyle = 'rgba(148, 163, 184, 0.9)'
  ctx.font = '22px sans-serif'
  ctx.fillText(spanText.value, 80, 152)

  ctx.fillStyle = 'rgba(148, 163, 184, 0.55)'
  ctx.font = '18px sans-serif'
  ctx.textAlign = 'right'
  ctx.fillText('Bygone · 昔我', width - 80, height - 60)

  const link = document.createElement('a')
  link.download = (name || 'bygone') + '-人生卡片.png'
  link.href = canvas.toDataURL('image/png')
  link.click()
}
</script>

<template>
  <main id="bioStage">
    <div class="bio-head">
      <div>
        <h1>{{ (state.profile && state.profile.name) || '我' }} 的一生</h1>
        <p>{{ spanText }}</p>
      </div>
      <div class="bio-actions">
        <button type="button" @click="exportCard">导出人生卡片</button>
        <button type="button" @click="setView('sky')">回到星空</button>
      </div>
    </div>

    <div v-if="state.persons.length" class="bio-persons">
      <button
        v-for="person in state.persons"
        :key="person.id"
        type="button"
        :class="['bio-person', { active: focused === person.id }]"
        @click="focusOnPerson(person)"
      >{{ person.name }}</button>
    </div>

    <p v-if="!entries.length" class="hint">还没有记录。回到星空写下一段，这里就会长出一页。</p>

    <article v-for="entry in entries" :key="entry.year" class="bio-year">
      <div class="bio-year-head">
        <h2>{{ entry.year }}</h2>
        <span class="bio-year-meta">{{ summaryOf(entry) }}</span>
      </div>

      <div v-for="milestone in entry.milestones" :key="'m' + milestone.id" class="bio-milestone">
        <span class="tag-pill">{{ CATEGORY_LABELS[milestone.category] || '阶段' }}</span>
        <strong>{{ milestone.title }}</strong>
        <span class="bio-year-meta">{{ milestone.start_date }}<template v-if="milestone.end_date"> ~ {{ milestone.end_date }}</template></span>
        <p v-if="milestone.description">{{ milestone.description }}</p>
      </div>

      <div v-for="event in entry.events" :key="'e' + event.id" class="bio-event">
        <div class="bio-event-head">
          <strong>{{ event.title }}</strong>
          <span class="tag-pill">{{ CATEGORY_LABELS[event.category] || event.category }}</span>
          <span v-if="emotionOf(event)" class="bio-emotion">{{ emotionOf(event) }}</span>
          <span class="bio-year-meta">{{ event.event_date }}<template v-if="event.end_date"> ~ {{ event.end_date }}</template></span>
        </div>
        <p v-if="event.summary">{{ event.summary }}</p>
        <p v-if="event.insight" class="bio-insight">当时的应对与感悟：{{ event.insight }}</p>
        <p v-if="peopleOf(event)" class="bio-year-meta">同行的人：{{ peopleOf(event) }}</p>
      </div>

      <div v-if="entry.assets.length" class="bio-photos">
        <button
          v-for="asset in entry.assets.slice(0, 8)"
          :key="asset.path"
          type="button"
          class="bio-photo"
          @click="openPhoto(asset)"
        >
          <img :src="api.thumbUrl(asset.path, 240)" :alt="asset.path" loading="lazy" decoding="async">
          <span v-if="asset.time_confidence !== 'exif'" class="bio-photo-tag">{{ asset.time_confidence === 'inferred' ? '推测时间' : '未知时间' }}</span>
        </button>
        <span v-if="entry.assets.length > 8" class="bio-year-meta">还有 {{ entry.assets.length - 8 }} 张</span>
      </div>
    </article>
  </main>
</template>
