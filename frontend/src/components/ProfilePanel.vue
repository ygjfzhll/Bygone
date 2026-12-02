<script setup lang="ts">
import { reactive, ref, watch } from 'vue'
import { api } from '../lib/api'
import { bus } from '../lib/bus'
import { clearPreview, loadAll, previewProfile, state } from '../lib/store'
import type { Profile } from '../lib/types'

const form = reactive({
  name: '',
  birth_date: '',
  birth_place: '',
  birth_lat: '',
  birth_lon: '',
  death_date: ''
})

const message = ref('')
const nameInput = ref<HTMLInputElement | null>(null)

function fill(profile: Profile | null): void {
  form.name = (profile && profile.name) || ''
  form.birth_date = (profile && profile.birth_date) || ''
  form.birth_place = (profile && profile.birth_place) || ''
  form.birth_lat = profile && profile.birth_lat != null ? String(profile.birth_lat) : ''
  form.birth_lon = profile && profile.birth_lon != null ? String(profile.birth_lon) : ''
  form.death_date = (profile && profile.death_date) || ''
}

watch(() => state.profile, fill, { immediate: true })

/** Editing the birth date redraws the sky immediately, before it is saved. */
function onBirthDateChange(): void {
  previewProfile({
    name: form.name.trim() || null,
    birth_date: form.birth_date || null,
    birth_place: form.birth_place.trim() || null,
    birth_lat: form.birth_lat ? Number.parseFloat(form.birth_lat) : null,
    birth_lon: form.birth_lon ? Number.parseFloat(form.birth_lon) : null,
    death_date: form.death_date || null
  })
}

async function save(): Promise<void> {
  try {
    await api.saveProfile({
      name: form.name.trim(),
      birth_date: form.birth_date || null,
      birth_place: form.birth_place.trim(),
      birth_lat: form.birth_lat ? Number.parseFloat(form.birth_lat) : null,
      birth_lon: form.birth_lon ? Number.parseFloat(form.birth_lon) : null,
      death_date: form.death_date || null
    })
    clearPreview()
    message.value = '个人档案与生命起点保存成功！'
    await loadAll()
  } catch (error) {
    message.value = '保存失败: ' + (error as Error).message
  }
}

watch(
  () => bus.editSeq,
  () => {
    const request = bus.editRequest
    if (!request) return
    if (request.type === 'birth' || request.type === 'death') {
      nameInput.value?.focus()
    }
  }
)
</script>

<template>
  <section class="card">
    <h2>个人信息</h2>
    <p class="hint">平时只在右上角露出名字。这里才能修改。生命终点可以留空。</p>
    <div class="form-grid">
      <input ref="nameInput" v-model="form.name" placeholder="姓名">
      <input v-model="form.birth_date" type="date" title="出生年月日" @change="onBirthDateChange">
      <input v-model="form.death_date" type="date" title="生命终点，还没发生就留空" @change="onBirthDateChange">
      <input v-model="form.birth_place" placeholder="出生地点">
      <input v-model="form.birth_lat" type="number" step="any" placeholder="出生纬度，可选">
      <input v-model="form.birth_lon" type="number" step="any" placeholder="出生经度，可选">
      <button type="button" @click="save">保存个人信息</button>
    </div>
    <div class="status-msg">{{ message }}</div>
  </section>
</template>
