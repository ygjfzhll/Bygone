<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api, ApiError } from '../lib/api'
import { loadAll, state } from '../lib/store'
import FolderPicker from './FolderPicker.vue'
import MapView from './MapView.vue'
import TimelineList from './TimelineList.vue'
import UploadPanel from './UploadPanel.vue'

// Optional v-model:open for the parent; when unbound it simply tracks the
// details element locally. MapView needs this flag to initialise Leaflet only
// once the panel is actually visible.
const open = defineModel<boolean>('open', { default: false })

const folderPath = ref('')
const scanStatus = ref('')
const scanning = ref(false)
const uploading = ref(false)
const importFile = ref<HTMLInputElement | null>(null)
const jobId = ref('')
const pickerOpen = ref(false)
const suggesting = ref(false)
const uploadOpen = ref(false)
const quota = ref<{ used: number; quota: number | null; free: number | null } | null>(null)
let pollTimer = 0

/** Read the storage budget; a failure here must not break the panel. */
async function refreshQuota(): Promise<void> {
  try {
    const info = await api.quota()
    quota.value = info.storage
  } catch (error) {
    console.error('Failed to read quota', error)
  }
}

function formatMb(value: number): string {
  return value >= 1024 ? (value / 1024).toFixed(1) + ' GB' : Math.round(value) + ' MB'
}

const quotaText = computed(() => {
  if (!quota.value) return ''
  const used = formatMb(quota.value.used / (1024 * 1024))
  if (!quota.value.quota) return `已用 ${used}`
  return `已用 ${used} / ${formatMb(quota.value.quota / (1024 * 1024))}`
})

function openPicker(): void {
  pickerOpen.value = true
}

function onFolderChosen(path: string): void {
  pickerOpen.value = false
  folderPath.value = path
  // Picking a folder is already the intent to import: start right away.
  void scanFolder()
}

/** One-click stages from the years that actually contain photos. */
async function suggestStages(): Promise<void> {
  suggesting.value = true
  try {
    const suggestions = await api.suggestMilestones()
    let created = 0
    for (const item of suggestions) {
      await api.createMilestone({
        title: item.title,
        category: item.category,
        start_date: item.start_date,
        end_date: item.end_date,
        description: item.description
      })
      created += 1
    }
    scanStatus.value = created ? '已按照片生成 ' + created + ' 个阶段，可以再改名。' : '还没有带时间的照片。'
    await refresh()
  } catch (error) {
    scanStatus.value = '生成阶段失败: ' + errorMessage(error)
  } finally {
    suggesting.value = false
  }
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

// The legacy client refreshed fire-and-forget after a mutation, so a failing
// reload never overwrote the success status of the action itself.
async function refresh(): Promise<void> {
  try {
    await loadAll()
  } catch (error) {
    console.error('Failed to refresh archive', error)
  }
}

function onToggle(event: Event): void {
  open.value = (event.target as HTMLDetailsElement).open
  if (open.value) void refreshQuota()
}

/** Storage moves when photos land, so the badge follows the panel opening. */
watch(open, (value) => {
  if (value) void refreshQuota()
})

onMounted(() => {
  if (open.value) void refreshQuota()
})

async function scanFolder(): Promise<void> {
  const folder = folderPath.value.trim()
  if (!folder) {
    alert('请输入文件夹路径')
    return
  }

  scanStatus.value = '正在扫描文件夹，提取EXIF与时空信息...'
  scanning.value = true
  try {
    const started = await api.scanFolder(folder)
    jobId.value = started.job_id
    pollScan()
  } catch (error) {
    scanStatus.value = `扫描失败: ${errorMessage(error) || '未知错误'}`
    scanning.value = false
  }
}

/** Scanning runs as a background job; poll it until it settles. */
function pollScan(): void {
  window.clearTimeout(pollTimer)
  pollTimer = window.setTimeout(async () => {
    if (!jobId.value) return
    try {
      const job = await api.scanStatus(jobId.value)
      if (job.state === 'running') {
        const total = job.total || 0
        const done = job.done || 0
        const percent = total ? Math.round((done / total) * 100) : 0
        scanStatus.value = total
          ? `正在扫描 ${done}/${total}（${percent}%）… 已收录 ${job.scanned} 个`
          : '正在枚举文件…'
        pollScan()
        return
      }
      jobId.value = ''
      scanning.value = false
      if (job.state === 'cancelled') {
        scanStatus.value = `已取消。已收录 ${job.scanned} 个（异常: ${job.errors}）。`
      } else if (job.state === 'error') {
        scanStatus.value = `扫描失败: ${job.message || '未知错误'}`
      } else {
        scanStatus.value = `扫描成功！收录媒体文件 ${job.scanned} 个（异常: ${job.errors}），用时 ${job.elapsed} 秒。`
      }
      await refresh()
    } catch (error) {
      scanStatus.value = `扫描状态读取失败: ${errorMessage(error)}`
      jobId.value = ''
      scanning.value = false
    }
  }, 600)
}

async function cancelScan(): Promise<void> {
  if (!jobId.value) return
  try {
    await api.cancelScan(jobId.value)
    scanStatus.value = '正在停止…'
  } catch (error) {
    scanStatus.value = `取消失败: ${errorMessage(error)}`
  }
}

onBeforeUnmount(() => {
  window.clearTimeout(pollTimer)
})

async function uploadToOss(): Promise<void> {
  scanStatus.value = '正在把已扫描的文件上传到 OSS，原文件仍留在本机…'
  uploading.value = true

  try {
    const result = await api.uploadOss()
    const missing = (result.missing || [])[0]
    scanStatus.value = `已排队 ${result.queued} 个，跳过 ${result.skipped} 个，还有 ${result.pending} 个在传。`
      + (missing ? ' 有文件找不到了：' + missing : '')
  } catch (error) {
    // The legacy client showed the server detail bare for a failed response.
    scanStatus.value = error instanceof ApiError ? error.message || '上传失败' : '上传失败：' + errorMessage(error)
  } finally {
    uploading.value = false
  }
}

async function exportBackup(): Promise<void> {
  try {
    const blob = await api.exportZip()
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = 'bygone-backup.zip'
    link.click()
    URL.revokeObjectURL(url)
    localStorage.setItem('bygone.lastBackup', String(Date.now()))
  } catch (error) {
    scanStatus.value = '导出失败：' + errorMessage(error)
  }
}

function chooseImport(): void {
  importFile.value?.click()
}

/** The upload panel is done; the storage badge and the timeline both moved. */
async function onUploadClosed(): Promise<void> {
  uploadOpen.value = false
  await refreshQuota()
}

async function onImportChange(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  if (!confirm('用这份备份覆盖当前记录？原照片不会被改动。')) return

  try {
    if (/\.zip$/i.test(file.name)) {
      await api.importZip(file)
    } else {
      await api.importJson(JSON.parse(await file.text()))
    }
  } catch (error) {
    alert(errorMessage(error) || '恢复失败')
    return
  }
  await refresh()
}
</script>

<template>
  <details class="card" id="mediaDetails" :open="open" @toggle="onToggle">
    <summary>媒体、足迹与时间线</summary>
    <div class="scan-form">
      <input id="folderPathInput" v-model="folderPath" type="text" placeholder="本地文件夹路径">
      <button id="browseBtn" type="button" @click="openPicker">浏览…</button>
      <button id="scanBtn" type="button" :disabled="scanning" @click="scanFolder">扫描</button>
      <button v-if="scanning" id="cancelScanBtn" type="button" @click="cancelScan">取消</button>
      <button id="uploadPhotosBtn" type="button" @click="uploadOpen = !uploadOpen">上传照片</button>
      <button id="uploadOssBtn" type="button" :disabled="uploading" @click="uploadToOss">上传到 OSS</button>
      <button id="exportBtn" type="button" @click="exportBackup">导出备份</button>
      <button id="importBtn" type="button" @click="chooseImport">从备份恢复</button>
      <button
        v-if="state.assets.length && !state.milestones.length"
        id="suggestStagesBtn"
        type="button"
        :disabled="suggesting"
        @click="suggestStages"
      >按照片自动分阶段</button>
      <span v-if="quotaText" id="storageQuota" class="quota-badge" :title="'这台机器上属于你的照片占用'">{{ quotaText }}</span>
      <input
        id="importFile"
        ref="importFile"
        type="file"
        accept="application/json,application/zip,.zip"
        hidden
        @change="onImportChange"
      >
    </div>
    <div id="scanStatus" class="status-msg">{{ scanStatus }}</div>
    <UploadPanel v-if="uploadOpen" @close="onUploadClosed" />
    <MapView :map-data="state.mapData" :active="open" />
    <div id="timelineContainer" class="editor-list">
      <TimelineList :assets="state.assets" :persons="state.persons" :milestones="state.milestones" />
    </div>

    <FolderPicker v-if="pickerOpen" :initial-path="folderPath" @close="pickerOpen = false" @select="onFolderChosen" />
  </details>
</template>

<style scoped>
.quota-badge {
  align-self: center;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  opacity: 0.7;
  white-space: nowrap;
}
</style>
