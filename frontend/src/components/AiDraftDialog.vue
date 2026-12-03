<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { api } from '../lib/api'
import { EMOTION_OPTIONS, EVENT_CATEGORIES } from '../lib/constants'
import { loadAll, state } from '../lib/store'

const emit = defineEmits<{ (e: 'close'): void }>()

const text = ref('')
const busy = ref(false)
const status = ref('')
const ready = ref(false)
const personIds = ref<number[]>([])

const form = reactive({
  title: '',
  category: 'other',
  event_date: '',
  emotion: 'unspecified',
  place_name: '',
  summary: '',
  insight: ''
})

const canSave = computed(() => Boolean(form.title.trim() && form.event_date))

async function generate(): Promise<void> {
  const value = text.value.trim()
  if (!value) {
    status.value = '先写一句话'
    return
  }
  busy.value = true
  status.value = '正在整理…'
  try {
    const draft = await api.aiDraft(value)
    form.title = draft.title || ''
    form.category = draft.category || 'other'
    form.event_date = (draft.event_date || '').slice(0, 10)
    form.emotion = draft.emotion || 'unspecified'
    form.place_name = draft.place_name || ''
    form.summary = draft.summary || value
    form.insight = draft.insight || ''
    personIds.value = draft.person_ids || []
    ready.value = true
    const engine = draft.engine === 'ai'
      ? 'AI 整理完成'
      : draft.engine === 'local-fallback' ? 'AI 不可用，已改用本地解析' : '本地解析完成'
    const notes = draft.notes && draft.notes.length ? '（' + draft.notes.join('；') + '）' : ''
    status.value = engine + '，确认后再保存。' + notes
  } catch (error) {
    status.value = '生成失败：' + (error as Error).message
  } finally {
    busy.value = false
  }
}

async function save(): Promise<void> {
  if (!canSave.value) {
    status.value = '名字和日期都要有，才能放到星空上'
    return
  }
  busy.value = true
  try {
    const response = await api.createEvent({
      title: form.title.trim(),
      category: form.category,
      event_date: form.event_date,
      end_date: null,
      summary: form.summary.trim() || null,
      emotion: form.emotion,
      insight: form.insight.trim() || null,
      place_name: form.place_name.trim() || null,
      person_ids: personIds.value
    })
    if (response && typeof response.id === 'number') {
      state.selectedStarKey = 'event-' + response.id
    }
    await loadAll()
    emit('close')
  } catch (error) {
    status.value = '没有记下：' + (error as Error).message
    busy.value = false
  }
}
</script>

<template>
  <div class="folder-picker-backdrop" @click.self="emit('close')">
    <section class="ai-dialog">
      <div class="ai-dialog-head">
        <strong>智能轨迹生成</strong>
        <button type="button" @click="emit('close')">关闭</button>
      </div>
      <p class="ai-dialog-hint">写一句话，剩下的交给它。比如「2008 年夏天，我和陈默在学校后墙翻出去，被班主任罚站，那天特别开心」。只发送这句话，不发照片。</p>
      <textarea v-model="text" rows="3" placeholder="那天发生了什么？"></textarea>
      <div class="row-actions">
        <button type="button" :disabled="busy" @click="generate">{{ busy ? '整理中…' : '生成草稿' }}</button>
      </div>
      <div v-if="status" class="status-msg">{{ status }}</div>

      <template v-if="ready">
        <div class="form-grid">
          <input v-model="form.title" placeholder="这段经历的名字">
          <select v-model="form.category">
            <option v-for="item in EVENT_CATEGORIES" :key="item.value" :value="item.value">{{ item.label }}</option>
          </select>
          <input v-model="form.event_date" type="date" title="开始日期">
          <select v-model="form.emotion">
            <option v-for="item in EMOTION_OPTIONS" :key="item.value" :value="item.value">{{ item.label }}</option>
          </select>
          <input v-model="form.place_name" placeholder="地点（只有你确实知道时才填）">
          <textarea v-model="form.summary" rows="2" placeholder="发生了什么"></textarea>
          <textarea v-model="form.insight" rows="2" placeholder="当时怎么面对，留下什么感悟"></textarea>
        </div>

        <div v-if="state.persons.length" class="person-choices">
          <label v-for="person in state.persons" :key="person.id" class="check-pill">
            <input v-model="personIds" type="checkbox" :value="person.id">
            {{ person.name }}
          </label>
        </div>

        <div class="row-actions">
          <button type="button" :disabled="busy || !canSave" @click="save">放到星空上</button>
          <button type="button" class="ai-cancel" @click="emit('close')">取消</button>
        </div>
        <p v-if="!canSave" class="ai-dialog-hint">名字和时间是必填项，改好再保存。</p>
      </template>
    </section>
  </div>
</template>
