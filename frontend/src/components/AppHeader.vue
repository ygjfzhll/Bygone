<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { api } from '../lib/api'
import { bus, jumpToStar, openEditor } from '../lib/bus'
import { loadAll, searchMemory, state } from '../lib/store'
import type { SearchRow } from '../lib/types'
import AiDraftDialog from './AiDraftDialog.vue'
import EditorDrawer from './EditorDrawer.vue'

const query = ref('')
const rows = ref<SearchRow[]>([])
const searched = ref(false)
const searching = ref(false)
const resultsOpen = ref(false)
const aiOpen = ref(false)

const isShare = computed(() => state.mode === 'share')
const isGuest = computed(() => state.mode === 'guest')
const isAdmin = computed(() => Boolean(state.me && state.me.is_admin))

const kindLabels: Record<string, string> = {
  milestone: '多年阶段',
  event: '一段经历',
  person: '亲友',
  asset: '媒体'
}

function nodeKeyFor(row: SearchRow): string {
  if (row.node_key) return row.node_key
  if (row.kind === 'event') return 'event-' + row.id
  if (row.kind === 'milestone') return 'milestone-' + row.id
  if (row.kind === 'profile') return 'birth'
  return ''
}

async function submitSearch(): Promise<void> {
  const text = query.value.trim()
  if (!text || searching.value) return
  searching.value = true
  try {
    rows.value = await searchMemory(text)
    searched.value = true
    resultsOpen.value = true
  } finally {
    searching.value = false
  }
}

function jump(row: SearchRow): void {
  const key = nodeKeyFor(row)
  resultsOpen.value = false
  if (key) jumpToStar(key)
}

function closeResults(): void {
  resultsOpen.value = false
}

async function beautify(): Promise<void> {
  const points = [
    { key: 'birth', date: state.profile?.birth_date || '' },
    ...state.milestones.map((item) => ({ key: 'milestone-' + item.id, date: item.start_date || '' })),
    ...state.events.map((item) => ({ key: 'event-' + item.id, date: item.event_date || '' }))
  ].map((item) => ({ ...item, date: String(item.date || '').slice(0, 10) })).sort((a, b) => a.date.localeCompare(b.date))
  const dates = [...new Set(points.map((item) => item.date))]
  const span = Math.max(1, dates.length - 1)
  await Promise.all(points.map((item, index) => {
    const level = dates.indexOf(item.date)
    const same = points.filter((point) => point.date === item.date)
    const place = same.findIndex((point) => point.key === item.key)
    const x = 0.12 + (index / Math.max(1, points.length - 1)) * 0.76
    const y = Math.round((0.78 - (level / span) * 0.5) * 10000) / 10000
    state.starLayout[item.key] = { x, y: y + (place - (same.length - 1) / 2) * 0 }
    return api.saveStar(item.key, x, y)
  }))
  await loadAll()
}

async function signOut(): Promise<void> {
  await api.logout().catch(() => undefined)
  location.reload()
}

function onDocumentClick(event: MouseEvent): void {
  const target = event.target as HTMLElement | null
  if (!target) return
  if (!bus.editorOpen) return
  if (target.closest('.user-corner')) return
  openEditor(false)
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape') {
    openEditor(false)
    resultsOpen.value = false
    aiOpen.value = false
  }
}

onMounted(() => {
  document.addEventListener('mousedown', onDocumentClick)
  document.addEventListener('keydown', onKeydown)
})

onBeforeUnmount(() => {
  document.removeEventListener('mousedown', onDocumentClick)
  document.removeEventListener('keydown', onKeydown)
})
</script>

<template>
  <header>
    <div class="brand">
      <h1>Bygone</h1>
      <p>昔我</p>
    </div>

    <form v-if="!isShare && !isGuest" id="searchForm" class="search-form" @submit.prevent="submitSearch">
      <input id="searchInput" v-model="query" type="search" placeholder="寻找一段记忆">
      <button type="submit" aria-label="查找">寻</button>
    </form>

    <div v-if="resultsOpen && !isShare && !isGuest" id="searchResults" class="search-results">
      <template v-if="rows.length">
        <button
          v-for="row in rows"
          :key="row.kind + '-' + row.id"
          type="button"
          class="event-row"
          @click="jump(row)"
        >
          <span class="tag-pill">{{ kindLabels[row.kind] || row.kind }}</span>
          <strong>{{ row.title }}</strong>
          <div class="event-meta">{{ row.when || '' }} {{ row.detail || '' }}</div>
        </button>
      </template>
      <p v-else-if="searched" class="hint">没有找到。未知时间的照片不会被猜成某一天。</p>
      <button type="button" @click="closeResults">关闭</button>
    </div>

    <div v-if="!isGuest" class="user-corner">
      <button
        v-if="!isShare"
        type="button"
        class="edit-toggle ai-entry"
        @click="aiOpen = true"
      >智能轨迹生成</button>
      <button v-if="!isShare" type="button" class="edit-toggle" @click="beautify">一键美化轨迹</button>
      <!-- The corner shows nothing identifying: no name, no birth details. -->
      <div class="user-chip">
        <span class="user-mark">我</span>
      </div>
      <button
        v-if="!isShare"
        type="button"
        class="edit-toggle"
        @click="signOut"
      >退出</button>
      <button
        v-if="!isShare"
        type="button"
        class="edit-toggle"
        :aria-expanded="bus.editorOpen ? 'true' : 'false'"
        @click="openEditor()"
      >{{ bus.editorOpen ? '收起' : '编辑' }}</button>
      <EditorDrawer v-if="bus.editorOpen && !isShare" :is-admin="isAdmin" />
      <AiDraftDialog v-if="aiOpen" @close="aiOpen = false" />
    </div>
  </header>
</template>
