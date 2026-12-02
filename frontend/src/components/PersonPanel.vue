<script setup lang="ts">
import { reactive, ref } from 'vue'
import { api } from '../lib/api'
import { RELATION_TYPES } from '../lib/constants'
import { loadAll, state } from '../lib/store'
import { focusOnPerson } from '../lib/store'
import type { Person } from '../lib/types'

const form = reactive({
  name: '',
  relation_type: '其他',
  notes: ''
})

const editingId = ref<number | null>(null)
const status = ref('')

function resetForm(): void {
  form.name = ''
  form.relation_type = '其他'
  form.notes = ''
  editingId.value = null
}

function startEdit(person: Person): void {
  editingId.value = person.id
  form.name = person.name || ''
  form.relation_type = person.relation_type || '其他'
  form.notes = person.notes || ''
}

async function submit(): Promise<void> {
  if (!form.name) {
    status.value = '请填写姓名'
    return
  }
  try {
    const body = {
      name: form.name,
      relation_type: form.relation_type,
      notes: form.notes || null
    }
    if (editingId.value) await api.updatePerson(editingId.value, body)
    else await api.createPerson(body)
    status.value = editingId.value ? '已改好。' : '已添加。'
    resetForm()
    await loadAll()
  } catch (error) {
    status.value = '添加人物失败: ' + (error as Error).message
  }
}

async function remove(person: Person): Promise<void> {
  if (!confirm('删除这位亲友？已经写下的经历还在，只是不再关联这个人。')) return
  try {
    await api.deletePerson(person.id)
    if (editingId.value === person.id) resetForm()
    await loadAll()
  } catch (error) {
    status.value = '删除失败：' + (error as Error).message
  }
}
</script>

<template>
  <p class="hint">这里只记录人生里的人，不等于可以登录的好友。</p>
  <div class="form-grid">
    <input v-model="form.name" placeholder="姓名">
    <select v-model="form.relation_type">
      <option v-for="relation in RELATION_TYPES" :key="relation" :value="relation">{{ relation }}</option>
    </select>
    <input v-model="form.notes" placeholder="备注">
    <button type="button" @click="submit">{{ editingId ? '保存修改' : '添加' }}</button>
  </div>
  <div class="status-msg">{{ status }}</div>

  <div class="editor-list">
    <span v-if="!state.persons.length" style="color: var(--text-secondary);">暂无关联的亲友和同行者。</span>
    <template v-else>
      <strong>同行的亲友网络：</strong>
      <div v-for="person in state.persons" :key="person.id" class="event-row">
        <div>
          <strong>{{ person.name }}</strong>
          <span class="tag-pill">{{ person.relation_type }}</span>
          <div class="event-meta">{{ person.notes || '' }}</div>
        </div>
        <div class="row-actions">
          <button type="button" @click="focusOnPerson(person)">看与他有关的</button>
          <button type="button" @click="startEdit(person)">修改</button>
          <button type="button" @click="remove(person)">删除</button>
        </div>
      </div>
    </template>
  </div>
</template>
