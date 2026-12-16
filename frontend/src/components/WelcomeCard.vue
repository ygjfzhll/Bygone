<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { api } from '../lib/api'
import { loadAll, state } from '../lib/store'
import FolderPicker from './FolderPicker.vue'

const props = defineProps<{ dismissed: boolean; startStep?: 'profile' | 'photos' }>()
const emit = defineEmits<{ done: [] }>()

// Decide visibility here, not in the parent: saving the name makes the profile
// non-empty, which would otherwise unmount the card between step one and two.
const archiveEmpty =
  !(state.profile && (state.profile.name || state.profile.birth_date)) &&
  state.events.length === 0 &&
  state.assets.length === 0
const started = ref(false)
const visible = computed(() => !props.dismissed && (started.value || props.startStep === 'photos' || archiveEmpty))

const step = ref<'profile' | 'photos'>(props.startStep || 'profile')
const form = reactive({ name: '', birth_date: '', birth_place: '' })
const status = ref('')
const busy = ref(false)
const pickerOpen = ref(false)
const scanning = ref(false)
const progress = ref('')

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

async function saveProfile(): Promise<void> {
  if (!form.name.trim() && !form.birth_date) {
    status.value = '至少写下名字或出生日期'
    return
  }
  busy.value = true
  status.value = ''
  try {
    await api.saveProfile({
      name: form.name.trim(),
      birth_date: form.birth_date || null,
      birth_place: form.birth_place.trim(),
      birth_lat: null,
      birth_lon: null,
      death_date: null
    })
    await loadAll()
    step.value = 'photos'
    started.value = true
    status.value = '第一颗星已经点亮了。'
  } catch (error) {
    status.value = '保存失败：' + (error as Error).message
  } finally {
    busy.value = false
  }
}

async function onFolder(path: string): Promise<void> {
  pickerOpen.value = false
  scanning.value = true
  progress.value = '正在导入照片…'
  try {
    const job = await api.scanFolder(path)
    let current = job.job_id
    for (;;) {
      await sleep(600)
      const snapshot = await api.scanStatus(current)
      if (snapshot.state === 'running') {
        progress.value = snapshot.total
          ? `正在导入 ${snapshot.done}/${snapshot.total}（已收录 ${snapshot.scanned} 张）`
          : '正在整理照片…'
        continue
      }
      progress.value = snapshot.state === 'done'
        ? `已收录 ${snapshot.scanned} 张照片。`
        : snapshot.state === 'cancelled' ? '已停止导入。' : '导入失败：' + (snapshot.message || '未知错误')
      break
    }
    await loadAll()
  } catch (error) {
    progress.value = '导入失败：' + (error as Error).message
  } finally {
    scanning.value = false
  }
}

function skipPhotos(): void {
  emit('done')
}
</script>

<template>
  <section v-if="visible" class="welcome-card">
    <p class="welcome-step">{{ step === 'profile' ? '第一步 / 共两步' : '第二步 / 共两步' }}</p>

    <template v-if="step === 'profile'">
      <h2>从出生的那一天开始</h2>
      <p class="hint">写下名字和出生日期，第一颗星就会亮起。照片、地点和后来的经历可以慢慢补。</p>
      <input v-model="form.name" type="text" placeholder="你的名字" @keydown.enter.prevent="saveProfile">
      <div class="welcome-row">
        <input v-model="form.birth_date" type="date" title="出生日期">
        <input v-model="form.birth_place" type="text" placeholder="出生地点（可选）">
      </div>
      <div class="welcome-actions">
        <button type="button" :disabled="busy" @click="saveProfile">开始我的轨迹</button>
      </div>
    </template>

    <template v-else>
      <h2>把你的照片放进来</h2>
      <p class="hint">选一个文件夹，会在本机读取拍摄时间与地点。原图不会被移动或上传。</p>
      <p v-if="progress" class="welcome-progress">{{ progress }}</p>
      <div class="welcome-actions">
        <button type="button" :disabled="scanning" @click="pickerOpen = true">选择照片文件夹</button>
        <button type="button" class="welcome-skip" :disabled="scanning" @click="skipPhotos">以后再说</button>
      </div>
    </template>

    <p class="status-msg">{{ status }}</p>
    <p class="welcome-foot">已有档案？<button type="button" class="welcome-link" @click="emit('done')">直接进入</button></p>

    <FolderPicker v-if="pickerOpen" @close="pickerOpen = false" @select="onFolder" />
  </section>
</template>
