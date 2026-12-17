<script setup lang="ts">
import { computed, ref } from 'vue'
import { api } from '../lib/api'
import { EMOTION_OPTIONS, EVENT_CATEGORIES, MILESTONE_CATEGORIES } from '../lib/constants'
import { loadAll, state } from '../lib/store'
import type { AiDraft, AiDraftItem } from '../lib/types'
import AiSettings from './AiSettings.vue'

const emit = defineEmits<{ close: [] }>()

interface DraftForm {
  kind: 'event' | 'period'
  title: string
  category: string
  event_date: string
  end_date: string
  emotion: string
  place_name: string
  summary: string
  insight: string
  person_ids: number[]
}

const text = ref('')
const uploadOpen = ref(false)
const progress = ref(0)
const selectedFile = ref<File | null>(null)
const busy = ref(false)
const status = ref('')
const ready = ref(false)
const kind = ref<AiDraft['kind']>('event')
const items = ref<DraftForm[]>([])
const notes = ref<string[]>([])
const settingsOpen = ref(false)
const canEditSettings = computed(() => Boolean(state.me && state.me.is_admin && (state.me.roles || []).includes('admin')))

const persons = computed(() => state.persons || [])
const canSave = computed(
  () => items.value.length > 0 && items.value.every((item) => item.title.trim() && item.event_date)
)

const kindLabel = computed(() => {
  if (kind.value === 'period') return '这一段被理解成一段时间'
  if (kind.value === 'multiple') return `这句话里认出了 ${items.value.length} 件事`
  return '这句话被理解成一件事'
})

const milestoneCategories = MILESTONE_CATEGORIES
const MILESTONE_MAP: Record<string, string> = {
  birth: 'birth',
  kindergarten: 'kindergarten',
  school: 'school',
  university: 'university',
  work: 'work',
  marriage: 'family',
  child: 'family',
  family: 'family'
}

function milestoneCategory(value: string): string {
  return MILESTONE_MAP[value] || 'other'
}

function toForm(raw: AiDraftItem | Record<string, unknown>): DraftForm {
  const item = raw as Partial<AiDraftItem>
  return {
    kind: item.kind === 'period' ? 'period' : 'event',
    title: item.title || '',
    category: item.category || 'other',
    event_date: item.event_date || '',
    end_date: item.end_date || '',
    emotion: item.emotion || 'unspecified',
    place_name: item.place_name || '',
    summary: item.summary || '',
    insight: item.insight || '',
    person_ids: Array.isArray(item.person_ids) ? [...item.person_ids] : []
  }
}

const engineText: Record<AiDraft['engine'], string> = {
  ai: 'AI 整理完成',
  local: '本地解析完成',
  'local-fallback': 'AI 不可用，已改用本地解析',
  // Same words the server puts in `notes`; repeating them here would say it
  // twice, so the header stays short and the note carries the explanation.
  'local-quota': '今天的 AI 次数用完了，已改用本地解析'
}

function onFile(event: Event): void {
  const input = event.target as HTMLInputElement
  selectedFile.value = input.files?.[0] || null
}

function drawBagua(): void {
  const marks = document.querySelector('.bagua-spin g')
  if (!marks || marks.childElementCount) return
  ;['111','110','101','100','011','010','001','000'].forEach((code, index) => {
    const angle = index * Math.PI / 4
    const group = document.createElementNS('http://www.w3.org/2000/svg', 'g')
    code.split('').forEach((bit, line) => {
      const radius = 72 - line * 7
      const x = 110 + Math.cos(angle) * radius
      const y = 110 + Math.sin(angle) * radius
      const dx = Math.cos(angle + Math.PI / 2) * 8
      const dy = Math.sin(angle + Math.PI / 2) * 8
      const draw = (start: number, end: number) => {
        const path = document.createElementNS('http://www.w3.org/2000/svg', 'line')
        path.setAttribute('x1', String(x + dx * start)); path.setAttribute('y1', String(y + dy * start))
        path.setAttribute('x2', String(x + dx * end)); path.setAttribute('y2', String(y + dy * end))
        group.appendChild(path)
      }
      if (bit === '1') draw(-1, 1); else { draw(-1, -0.15); draw(0.15, 1) }
    })
    marks.appendChild(group)
  })
}

async function uploadDocument(): Promise<void> {
  if (!selectedFile.value || busy.value) return
  busy.value = true
  progress.value = 8
  const timer = window.setInterval(() => { progress.value = Math.min(92, progress.value + 4); drawBagua() }, 180)
  status.value = '正在分析文档…'
  try {
    const draft = await api.aiDocument(selectedFile.value)
    kind.value = draft.kind
    items.value = (draft.items || []).map(toForm)
    notes.value = draft.notes || []
    ready.value = true
    uploadOpen.value = false
    status.value = '文档已识别，确认后再保存。'
    progress.value = 100
  } catch (error) {
    status.value = '生成失败：' + (error as Error).message
  } finally {
    window.clearInterval(timer)
    busy.value = false
  }
}

async function generate(): Promise<void> {
  const value = text.value.trim()
  if (!value || busy.value) return
  busy.value = true
  status.value = '正在整理这句话…'
  try {
    const draft = await api.aiDraft(value)
    kind.value = draft.kind
    items.value = (draft.items || []).map(toForm)
    notes.value = draft.notes || []
    ready.value = true
    const noteText = notes.value.length ? '（' + notes.value.join('；') + '）' : ''
    status.value = `${engineText[draft.engine] || '整理完成'}，确认后再保存。${noteText}`
  } catch (error) {
    status.value = '生成失败：' + (error as Error).message
  } finally {
    busy.value = false
  }
}

function togglePerson(item: DraftForm, id: number): void {
  const index = item.person_ids.indexOf(id)
  if (index >= 0) item.person_ids.splice(index, 1)
  else item.person_ids.push(id)
}

function removeItem(index: number): void {
  items.value.splice(index, 1)
  if (items.value.length === 1) kind.value = items.value[0].kind
  if (!items.value.length) ready.value = false
}

function onSettingsSaved(): void {
  settingsOpen.value = false
  status.value = '模型设置已保存，下一句话会用它整理。'
}

async function save(): Promise<void> {
  if (!canSave.value) {
    status.value = '每一件事都要有名字和日期，才能放到星空上'
    return
  }
  busy.value = true
  try {
    let lastEventId: number | null = null
    for (const item of items.value) {
      if (item.kind === 'period') {
        await api.createMilestone({
          title: item.title.trim(),
          category: milestoneCategory(item.category),
          start_date: item.event_date,
          end_date: item.end_date || null,
          description: [item.summary, item.insight].filter(Boolean).join('　') || null
        })
      } else {
        const response = await api.createEvent({
          title: item.title.trim(),
          category: item.category,
          event_date: item.event_date,
          end_date: item.end_date || null,
          summary: item.summary.trim() || null,
          emotion: item.emotion,
          insight: item.insight.trim() || null,
          place_name: item.place_name.trim() || null,
          person_ids: item.person_ids
        })
        if (response && typeof response.id === 'number') lastEventId = response.id
      }
    }
    if (lastEventId !== null) state.selectedStarKey = 'event-' + lastEventId
    await loadAll()
    emit('close')
  } catch (error) {
    status.value = '没有记下：' + (error as Error).message
    busy.value = false
  }
}
</script>

<template>
  <Teleport to="body">
    <div class="sheet-backdrop" @click.self="emit('close')">
      <section class="ai-dialog">
        <div class="ai-dialog-head">
          <div>
            <strong>智能轨迹生成</strong>
            <span class="ai-dialog-sub">写一句话，或导入一份文档</span>
          </div>
          <button type="button" class="ai-title-action" @click="uploadOpen = true">导入文档生成轨迹</button>
          <div class="ai-head-tools">
            <button v-if="canEditSettings" type="button" class="ai-link" @click="settingsOpen = true">模型设置</button>
            <button type="button" class="ai-close" @click="emit('close')" aria-label="关闭">×</button>
          </div>
        </div>

        <label class="ai-field">
          <span>那天发生了什么</span>
          <textarea v-model="text" rows="3" placeholder="比如「2010 年到 2014 年在南京读大学」"></textarea>
        </label>
        <button type="button" class="ai-primary ai-generate" :disabled="busy || !text.trim()" @click="generate">
          {{ busy ? '正在整理…' : '生成草稿' }}
        </button>
        <div v-if="busy" class="bagua-modal" aria-label="正在分析"><svg viewBox="0 0 220 220"><g class="bagua-slow"><circle cx="110" cy="110" r="78" fill="#e2e8f0"></circle><path d="M110 32a78 78 0 0 1 0 156 39 39 0 0 1 0-78 39 39 0 0 0 0-78z" fill="#0f172a"></path><circle cx="110" cy="71" r="10" fill="#0f172a"></circle><circle cx="110" cy="149" r="10" fill="#e2e8f0"></circle></g></svg></div>
<div v-if="uploadOpen" class="sheet-backdrop" @click.self="uploadOpen = false">
          <section class="ai-dialog upload-dialog">
            <div class="ai-dialog-head"><strong>导入文档生成轨迹</strong><button type="button" class="ai-close" @click="uploadOpen = false">×</button></div>
            <label class="ai-field"><span>选择文档</span><input type="file" accept=".txt,.md,.pdf,.docx" @change="onFile"></label>
            <div v-if="false" class="bagua-modal">
              <svg viewBox="0 0 220 220">
                <circle cx="110" cy="110" r="96" fill="none" stroke="rgba(148,163,184,.25)" stroke-width="8"></circle>
                <circle class="bagua-progress" cx="110" cy="110" r="96" fill="none" stroke="#7dd3fc" stroke-width="8" stroke-linecap="round"></circle>
                <g class="bagua-spin"><g ref="baguaMarks"></g></g>
                <g class="bagua-slow"><circle cx="110" cy="110" r="42" fill="#e2e8f0"></circle><path d="M110 68a42 42 0 0 1 0 84 21 21 0 0 1 0-42 21 21 0 0 0 0-42z" fill="#0f172a"></path><circle cx="110" cy="89" r="6" fill="#0f172a"></circle><circle cx="110" cy="131" r="6" fill="#e2e8f0"></circle></g>
              </svg>
              <strong>{{ progress }}%</strong>
            </div>
            <button v-else type="button" class="ai-primary" :disabled="!selectedFile" @click="uploadDocument">上传并生成轨迹</button>
          </section>
        </div>
        <p v-if="status" class="ai-status">{{ status }}</p>

        <template v-if="ready && items.length">
          <div class="ai-divider"><span>草稿</span><em>{{ kindLabel }}</em></div>

          <article v-for="(item, index) in items" :key="index" class="ai-item">
            <div class="ai-item-head">
              <span class="ai-item-index">{{ index + 1 }}</span>
              <span class="ai-item-kind">{{ item.kind === 'period' ? '一段时期' : '一件事' }}</span>
              <button v-if="items.length > 1" type="button" class="ai-item-remove" @click="removeItem(index)">移除</button>
              <span v-else class="ai-item-kind">{{ item.kind === 'period' ? '会建成一个阶段' : '会变成一颗星' }}</span>
            </div>

            <div class="ai-fields">
              <label class="ai-field wide">
                <span>名字</span>
                <input v-model="item.title" placeholder="这段经历的名字">
              </label>
              <label class="ai-field">
                <span>{{ item.kind === 'period' ? '开始' : '日期' }}</span>
                <input v-model="item.event_date" type="date">
              </label>
              <label v-if="item.kind === 'period'" class="ai-field">
                <span>结束</span>
                <input v-model="item.end_date" type="date">
              </label>
              <label v-else class="ai-field">
                <span>地点</span>
                <input v-model="item.place_name" placeholder="只有确定时才填">
              </label>
              <label class="ai-field" :class="{ wide: item.kind === 'period' }">
                <span>类别</span>
                <select v-model="item.category">
                  <option v-for="option in (item.kind === 'period' ? milestoneCategories : EVENT_CATEGORIES)" :key="option.value" :value="option.value">
                    {{ option.label }}
                  </option>
                </select>
              </label>
              <label v-if="item.kind === 'event'" class="ai-field">
                <span>心情</span>
                <select v-model="item.emotion">
                  <option v-for="option in EMOTION_OPTIONS" :key="option.value" :value="option.value">{{ option.label }}</option>
                </select>
              </label>
              <label v-if="item.kind === 'period'" class="ai-field wide">
                <span>地点</span>
                <input v-model="item.place_name" placeholder="只有确定时才填">
              </label>
              <label class="ai-field wide">
                <span>发生了什么</span>
                <textarea v-model="item.summary" rows="2" placeholder="用一两句话记下来"></textarea>
              </label>
              <label v-if="items.length === 1" class="ai-field wide">
                <span>留下的感悟</span>
                <textarea v-model="item.insight" rows="2" placeholder="当时怎么面对，留下什么"></textarea>
              </label>
            </div>

            <div v-if="item.kind === 'event' && persons.length" class="ai-people">
              <span class="ai-people-label">同行的人</span>
              <button
                v-for="person in persons"
                :key="person.id"
                type="button"
                class="ai-chip"
                :class="{ on: item.person_ids.includes(person.id) }"
                @click="togglePerson(item, person.id)"
              >{{ person.name }}</button>
            </div>
          </article>

          <div class="ai-actions">
            <button type="button" class="ai-primary" :disabled="busy || !canSave" @click="save">
              {{ items.length > 1 ? `放到星空上（${items.length}）` : '放到星空上' }}
            </button>
            <button type="button" class="ai-ghost" @click="emit('close')">取消</button>
          </div>
          <p v-if="!canSave" class="ai-hint">每一件事都要有名字和日期。</p>
        </template>
      </section>
    </div>
    <AiSettings v-if="settingsOpen" @close="settingsOpen = false" @saved="onSettingsSaved" />
  </Teleport>
</template>
