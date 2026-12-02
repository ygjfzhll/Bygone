<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { api } from '../lib/api'
import { EMOTION_OPTIONS, EVENT_CATEGORIES, MILESTONE_CATEGORIES } from '../lib/constants'
import { formatLifeDate } from '../lib/date'
import { loadAll, state } from '../lib/store'
import type { StarNode } from '../lib/types'

const props = defineProps<{ node: StarNode; x: number; y: number }>()
const emit = defineEmits<{ close: []; saved: [] }>()

const kind = computed(() => props.node.type)

const eventId = computed(() => (props.node.key.indexOf('event-') === 0 ? Number(props.node.key.slice(6)) : 0))
const milestoneId = computed(() => (props.node.key.indexOf('milestone-') === 0 ? Number(props.node.key.slice(10)) : 0))

const foundEvent = computed(() => state.events.find((item) => item.id === eventId.value))
const foundMilestone = computed(() => state.milestones.find((item) => item.id === milestoneId.value))
const profile = computed(() => state.profile)

const form = reactive({
  title: '',
  category: 'other',
  event_date: '',
  end_date: '',
  emotion: 'unspecified',
  place_name: '',
  summary: '',
  insight: '',
  start_date: '',
  description: '',
  name: '',
  birth_date: '',
  birth_place: '',
  death_date: ''
})

function fill(): void {
  if (kind.value === 'event' && foundEvent.value) {
    const event = foundEvent.value
    form.title = event.title || ''
    form.category = event.category || 'other'
    form.event_date = (event.event_date || '').slice(0, 10)
    form.end_date = (event.end_date || '').slice(0, 10)
    form.emotion = event.emotion || 'unspecified'
    form.place_name = event.place_name || ''
    form.summary = event.summary || ''
    form.insight = event.insight || ''
  } else if (kind.value === 'milestone' && foundMilestone.value) {
    const milestone = foundMilestone.value
    form.title = milestone.title || ''
    form.category = milestone.category || 'other'
    form.start_date = (milestone.start_date || '').slice(0, 10)
    form.end_date = (milestone.end_date || '').slice(0, 10)
    form.description = milestone.description || ''
  } else if (profile.value) {
    form.name = profile.value.name || ''
    form.birth_date = (profile.value.birth_date || '').slice(0, 10)
    form.birth_place = profile.value.birth_place || ''
    form.death_date = (profile.value.death_date || '').slice(0, 10)
  }
}

fill()

const heading = computed(() => {
  if (kind.value === 'event') return '改这一段'
  if (kind.value === 'milestone') return '改这个阶段'
  if (kind.value === 'death') return '生命终点'
  if (kind.value === 'birth') return '生命起点'
  return props.node.title
})

const range = computed(() => formatLifeDate(props.node.date))
const status = ref('')
const busy = ref(false)
const deletable = computed(() => kind.value === 'event' || kind.value === 'milestone')

// Keep the popover beside the star, but never off screen.
const style = computed(() => {
  const width = 340
  const height = 420
  const left = Math.max(12, Math.min(props.x + 22, window.innerWidth - width - 12))
  const top = Math.max(76, Math.min(props.y - 60, window.innerHeight - height - 12))
  return { left: left + 'px', top: top + 'px' }
})

async function save(): Promise<void> {
  if (busy.value) return
  busy.value = true
  status.value = ''
  try {
    if (kind.value === 'event' && foundEvent.value) {
      await api.updateEvent(foundEvent.value.id, {
        title: form.title.trim(),
        category: form.category,
        event_date: form.event_date,
        end_date: form.end_date || null,
        summary: form.summary.trim() || null,
        emotion: form.emotion,
        insight: form.insight.trim() || null,
        place_name: form.place_name.trim() || null,
        person_ids: (foundEvent.value.persons || []).map((person) => person.id)
      })
    } else if (kind.value === 'milestone' && foundMilestone.value) {
      await api.updateMilestone(foundMilestone.value.id, {
        title: form.title,
        category: form.category,
        start_date: form.start_date,
        end_date: form.end_date || null,
        description: form.description || null
      })
    } else {
      await api.saveProfile({
        name: form.name.trim(),
        birth_date: form.birth_date || null,
        birth_place: form.birth_place.trim(),
        birth_lat: profile.value ? profile.value.birth_lat : null,
        birth_lon: profile.value ? profile.value.birth_lon : null,
        death_date: form.death_date || null
      })
    }
    await loadAll()
    emit('saved')
  } catch (error) {
    status.value = '没有保存：' + (error as Error).message
  } finally {
    busy.value = false
  }
}

async function remove(): Promise<void> {
  const question =
    kind.value === 'event' ? '撤回这段经历？它会从星空上消失，照片和视频原文件不会被改动。' : '删除这个多年阶段？照片还在，只是不再归入它。'
  if (!confirm(question)) return
  busy.value = true
  try {
    if (kind.value === 'event') await api.deleteEvent(eventId.value)
    else await api.deleteMilestone(milestoneId.value)
    if (state.selectedStarKey === props.node.key) state.selectedStarKey = null
    await loadAll()
    emit('saved')
  } catch (error) {
    status.value = '没有删掉：' + (error as Error).message
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="node-editor" :style="style">
    <div class="node-editor-head">
      <strong>{{ heading }}</strong>
      <button type="button" @click="emit('close')">关闭</button>
    </div>
    <div class="node-editor-hint">{{ range }}</div>

    <template v-if="kind === 'event'">
      <input v-model="form.title" placeholder="这段经历的名字">
      <select v-model="form.category">
        <option v-for="item in EVENT_CATEGORIES" :key="item.value" :value="item.value">{{ item.label }}</option>
      </select>
      <div class="node-editor-row">
        <input v-model="form.event_date" type="date" title="开始日期">
        <input v-model="form.end_date" type="date" title="结束日期，可留空">
      </div>
      <select v-model="form.emotion">
        <option v-for="item in EMOTION_OPTIONS" :key="item.value" :value="item.value">{{ item.label }}</option>
      </select>
      <input v-model="form.place_name" placeholder="地点">
      <input v-model="form.summary" placeholder="发生了什么">
      <input v-model="form.insight" placeholder="当时怎么面对，留下什么感悟">
    </template>

    <template v-else-if="kind === 'milestone'">
      <input v-model="form.title" placeholder="阶段名称">
      <select v-model="form.category">
        <option v-for="item in MILESTONE_CATEGORIES" :key="item.value" :value="item.value">{{ item.label }}</option>
      </select>
      <div class="node-editor-row">
        <input v-model="form.start_date" type="date" title="开始日期">
        <input v-model="form.end_date" type="date" title="结束日期，可选">
      </div>
      <input v-model="form.description" placeholder="阶段描述">
    </template>

    <template v-else>
      <input v-model="form.name" placeholder="姓名">
      <input v-model="form.birth_date" type="date" title="出生年月日">
      <input v-model="form.birth_place" placeholder="出生地点">
      <input v-model="form.death_date" type="date" title="生命终点，还没发生就留空">
    </template>

    <div class="row-actions">
      <button type="button" :disabled="busy" @click="save">保存</button>
      <button v-if="deletable" type="button" :disabled="busy" @click="remove">删除</button>
      <button type="button" @click="emit('close')">取消</button>
    </div>
    <div class="status-msg">{{ status }}</div>
  </div>
</template>
