<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { api } from '../lib/api'
import { bus, jumpToStar, openEditor } from '../lib/bus'
import { searchMemory, state } from '../lib/store'
import type { SearchRow } from '../lib/types'
import EditorDrawer from './EditorDrawer.vue'

const query = ref('')
const rows = ref<SearchRow[]>([])
const searched = ref(false)
const searching = ref(false)
const resultsOpen = ref(false)

const isShare = computed(() => state.mode === 'share')
const isGuest = computed(() => state.mode === 'guest')
const isAdmin = computed(() => Boolean(state.me && state.me.is_admin))

const chipName = computed(() => {
  const name = state.profile && state.profile.name ? String(state.profile.name).trim() : ''
  return name || '未填写'
})

const chipMark = computed(() => {
  const name = state.profile && state.profile.name ? String(state.profile.name).trim() : ''
  return name ? name.slice(0, 1) : '我'
})

const chipMeta = computed(() => {
  const profile = state.profile
  const name = profile && profile.name ? String(profile.name).trim() : ''
  if (!name) return '点编辑填写'
  const bits: string[] = []
  if (profile && profile.birth_date) bits.push(String(profile.birth_date).slice(0, 4) + ' 年生')
  if (profile && profile.birth_place) bits.push(profile.birth_place)
  return bits.join(' · ') || '个人信息已收起'
})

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
      <div class="user-chip">
        <span class="user-mark">{{ chipMark }}</span>
        <span class="user-chip-text">
          <strong>{{ chipName }}</strong>
          <small>{{ chipMeta }}</small>
        </span>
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
    </div>
  </header>
</template>
