<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { api } from '../lib/api'
import { bus } from '../lib/bus'
import { CATEGORY_LABELS, EMOTION_LABELS, EMOTION_OPTIONS, EVENT_CATEGORIES } from '../lib/constants'
import { loadAll, state } from '../lib/store'
import type { LifeEvent } from '../lib/types'

const form = reactive({
  title: '',
  category: 'other',
  event_date: '',
  end_date: '',
  emotion: 'unspecified',
  place_name: '',
  summary: '',
  insight: ''
})

const personIds = ref<number[]>([])
const editingId = ref<number | null>(null)
const status = ref('')

// One sentence in, an editable draft out. Local rules by default; an optional
// configured model may refine it. The user still presses 保存.
const aiText = ref('')
const aiBusy = ref(false)
const aiStatus = ref('')

async function generateDraft(): Promise<void> {
  const text = aiText.value.trim()
  if (!text) {
    aiStatus.value = '先写一句话'
    return
  }
  aiBusy.value = true
  aiStatus.value = '正在整理…'
  try {
    const draft = await api.aiDraft(text)
    form.title = draft.title || form.title
    form.category = draft.category || 'other'
    form.event_date = (draft.event_date || '').slice(0, 10)
    form.end_date = (draft.end_date || '').slice(0, 10)
    form.emotion = draft.emotion || 'unspecified'
    form.place_name = draft.place_name || ''
    form.summary = draft.summary || text
    form.insight = draft.insight || ''
    personIds.value = draft.person_ids || []
    const engine = draft.engine === 'ai'
      ? 'AI 整理完成'
      : draft.engine === 'local-fallback' ? 'AI 不可用，已改用本地解析' : '本地解析完成'
    const notes = draft.notes && draft.notes.length ? '（' + draft.notes.join('；') + '）' : ''
    aiStatus.value = engine + '，已填入下方，确认后再点保存。' + notes
  } catch (error) {
    aiStatus.value = '生成失败：' + (error as Error).message
  } finally {
    aiBusy.value = false
  }
}

const submitLabel = computed(() => (editingId.value ? '保存修改' : '放到星空上'))

function resetForm(): void {
  form.title = ''
  form.category = 'other'
  form.event_date = ''
  form.end_date = ''
  form.emotion = 'unspecified'
  form.place_name = ''
  form.summary = ''
  form.insight = ''
  personIds.value = []
  editingId.value = null
}

function startEdit(event: LifeEvent): void {
  editingId.value = event.id
  form.title = event.title || ''
  form.category = event.category || 'other'
  form.event_date = (event.event_date || '').slice(0, 10)
  form.end_date = (event.end_date || '').slice(0, 10)
  form.emotion = event.emotion || 'unspecified'
  form.place_name = event.place_name || ''
  form.summary = event.summary || ''
  form.insight = event.insight || ''
  personIds.value = (event.persons || []).map((person) => person.id)
}

async function submit(): Promise<void> {
  if (!form.title.trim() || !form.event_date) {
    status.value = '请填写经历名称和日期'
    return
  }
  try {
    const body = {
      title: form.title.trim(),
      category: form.category,
      event_date: form.event_date,
      end_date: form.end_date || null,
      summary: form.summary.trim() || null,
      emotion: form.emotion,
      insight: form.insight.trim() || null,
      place_name: form.place_name.trim() || null,
      person_ids: personIds.value
    }
    const wasEditing = editingId.value
    const response = wasEditing
      ? await api.updateEvent(wasEditing, body)
      : await api.createEvent(body)
    status.value = wasEditing ? '已改好。' : '已放到星空上。'
    if (!wasEditing && response && typeof response.id === 'number') {
      state.selectedStarKey = 'event-' + response.id
    }
    resetForm()
    await loadAll()
  } catch (error) {
    status.value = '没有记下：' + (error as Error).message
  }
}

async function remove(event: LifeEvent): Promise<void> {
  if (!confirm('撤回这段经历？它会从星空上消失，照片和视频原文件不会被改动。')) return
  try {
    await api.deleteEvent(event.id)
    if (state.selectedStarKey === 'event-' + event.id) state.selectedStarKey = null
    if (editingId.value === event.id) resetForm()
    await loadAll()
  } catch (error) {
    status.value = '撤回失败：' + (error as Error).message
  }
}

function emotionLabel(event: LifeEvent): string {
  return event.emotion && event.emotion !== 'unspecified' ? EMOTION_LABELS[event.emotion] || '未记录' : '未记录'
}

function peopleLabel(event: LifeEvent): string {
  return (event.persons || []).map((person) => person.name).join('、')
}

watch(
  () => bus.editSeq,
  () => {
    const request = bus.editRequest
    if (!request || request.key.indexOf('event-') !== 0) return
    const id = Number(request.key.slice(6))
    const found = state.events.find((item) => item.id === id)
    if (found) startEdit(found)
  }
)
</script>

<template>
  <details class="ai-draft">
    <summary>用一句话生成</summary>
    <p class="hint">比如「2008 年夏天，我和陈默在学校后墙翻出去，被班主任罚站，那天特别开心」。只发送你写的这句话，不发照片。</p>
    <textarea v-model="aiText" rows="3" placeholder="写一段经历，自动整理成字段"></textarea>
    <div class="row-actions">
      <button type="button" :disabled="aiBusy" @click="generateDraft">{{ aiBusy ? '整理中…' : '生成草稿' }}</button>
    </div>
    <div class="status-msg">{{ aiStatus }}</div>
  </details>

  <p class="hint">上学、交友、工作、结婚、生子，以及当时的心情。只保存你写下的文字。</p>
  <div class="form-grid">
    <input v-model="form.title" placeholder="这段经历的名字">
    <select v-model="form.category">
      <option v-for="item in EVENT_CATEGORIES" :key="item.value" :value="item.value">{{ item.label }}</option>
    </select>
    <input v-model="form.event_date" type="date" title="开始日期">
    <input v-model="form.end_date" type="date" title="结束日期，可留空">
    <select v-model="form.emotion">
      <option v-for="item in EMOTION_OPTIONS" :key="item.value" :value="item.value">{{ item.label }}</option>
    </select>
    <input v-model="form.place_name" placeholder="地点（只有你确实知道时才填）">
    <input v-model="form.summary" placeholder="发生了什么">
    <input v-model="form.insight" placeholder="当时怎么面对，留下什么感悟">
    <button type="button" @click="submit">{{ submitLabel }}</button>
  </div>

  <div class="person-choices">
    <template v-if="state.persons.length">
      <label v-for="person in state.persons" :key="person.id" class="check-pill">
        <input v-model="personIds" type="checkbox" :value="person.id">
        {{ person.name }}（{{ person.relation_type }}）
      </label>
    </template>
    <span v-else class="hint">还没有亲友。下面加上之后，就可以把他们写进某一段经历。</span>
  </div>

  <div class="status-msg">{{ status }}</div>

  <div class="events-list">
    <span v-if="!state.events.length" class="hint">还没有记下的经历。从出生、上学、交友、工作、结婚或生子开始都可以。</span>
    <div v-for="event in state.events" :key="event.id" class="event-row">
      <div>
        <strong>{{ event.title }}</strong>
        <span class="tag-pill">{{ CATEGORY_LABELS[event.category] || event.category }}</span>
        <div class="event-meta">
          {{ event.event_date }}<template v-if="event.end_date"> ~ {{ event.end_date }}</template>
          · 心情{{ emotionLabel(event) === '未记录' ? '未记录' : '：' + emotionLabel(event) }}<template v-if="peopleLabel(event)"> · {{ peopleLabel(event) }}</template>
        </div>
      </div>
      <div class="row-actions">
        <button type="button" @click="startEdit(event)">修改</button>
        <button type="button" @click="remove(event)">撤回</button>
      </div>
    </div>
  </div>
</template>
