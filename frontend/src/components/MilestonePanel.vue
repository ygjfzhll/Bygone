<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { api } from '../lib/api'
import { bus } from '../lib/bus'
import { MILESTONE_CATEGORIES } from '../lib/constants'
import { loadAll, state } from '../lib/store'
import type { Milestone } from '../lib/types'

const form = reactive({
  title: '',
  category: 'other',
  start_date: '',
  end_date: '',
  description: ''
})

const editingId = ref<number | null>(null)
const status = ref('')
const submitLabel = computed(() => (editingId.value ? '保存修改' : '添加阶段'))

function resetForm(): void {
  form.title = ''
  form.category = 'other'
  form.start_date = ''
  form.end_date = ''
  form.description = ''
  editingId.value = null
}

function startEdit(milestone: Milestone): void {
  editingId.value = milestone.id
  form.title = milestone.title || ''
  form.category = milestone.category || 'other'
  form.start_date = (milestone.start_date || '').slice(0, 10)
  form.end_date = (milestone.end_date || '').slice(0, 10)
  form.description = milestone.description || ''
}

async function submit(): Promise<void> {
  if (!form.title || !form.start_date) {
    status.value = '请填写阶段名称和开始日期'
    return
  }
  try {
    const body = {
      title: form.title,
      category: form.category,
      start_date: form.start_date,
      end_date: form.end_date || null,
      description: form.description || null
    }
    if (editingId.value) await api.updateMilestone(editingId.value, body)
    else await api.createMilestone(body)
    status.value = editingId.value ? '已改好。' : '已添加。'
    resetForm()
    await loadAll()
  } catch (error) {
    status.value = '添加里程碑失败: ' + (error as Error).message
  }
}

async function remove(milestone: Milestone): Promise<void> {
  if (!confirm('删除这个多年阶段？照片还在，只是不再归入它。')) return
  try {
    await api.deleteMilestone(milestone.id)
    if (editingId.value === milestone.id) resetForm()
    await loadAll()
  } catch (error) {
    status.value = '删除失败：' + (error as Error).message
  }
}

watch(
  () => bus.editSeq,
  () => {
    const request = bus.editRequest
    if (!request || request.key.indexOf('milestone-') !== 0) return
    const id = Number(request.key.slice(10))
    const found = state.milestones.find((item) => item.id === id)
    if (found) startEdit(found)
  }
)
</script>

<template>
  <p class="hint">幼儿园、小学、一段工作，这种跨过多年的时期放在这里。</p>
  <div class="form-grid">
    <input v-model="form.title" placeholder="阶段名称">
    <select v-model="form.category">
      <option v-for="item in MILESTONE_CATEGORIES" :key="item.value" :value="item.value">{{ item.label }}</option>
    </select>
    <input v-model="form.start_date" type="date" title="开始日期">
    <input v-model="form.end_date" type="date" title="结束日期，可选">
    <input v-model="form.description" placeholder="阶段描述">
    <button type="button" @click="submit">{{ submitLabel }}</button>
  </div>
  <div class="status-msg">{{ status }}</div>

  <div class="editor-list">
    <span v-if="!state.milestones.length" style="color: var(--text-secondary);">暂无设定的人生成长阶段。</span>
    <template v-else>
      <strong>已设定的生命里程碑：</strong>
      <div v-for="milestone in state.milestones" :key="milestone.id" class="event-row">
        <div>
          <span class="tag-pill">{{ milestone.title }}</span>
          <div class="event-meta">
            {{ milestone.start_date }} ~ {{ milestone.end_date || '至今' }}<template v-if="milestone.description"> · {{ milestone.description }}</template>
          </div>
        </div>
        <div class="row-actions">
          <button type="button" @click="startEdit(milestone)">修改</button>
          <button type="button" @click="remove(milestone)">删除</button>
        </div>
      </div>
    </template>
  </div>
</template>
