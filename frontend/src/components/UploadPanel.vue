<script setup lang="ts">
/**
 * Upload a batch of local photos into the archive.
 *
 * This is the path a phone or a laptop that does not share the server's
 * filesystem uses. The folder scan in MediaPanel stays for the case where the
 * photos already sit on the machine running the archive — it is faster, but it
 * can only see paths the server itself can open.
 */
import { computed, ref } from 'vue'
import { loadAll } from '../lib/store'
import {
  makeItem,
  runQueue,
  totalsOf,
  type UploadItem,
  type UploadTotals
} from '../lib/uploader'

const props = defineProps<{ nodeKey?: string | null }>()
const emit = defineEmits<{ close: [] }>()

const input = ref<HTMLInputElement | null>(null)
const items = ref<UploadItem[]>([])
const running = ref(false)
const note = ref('')
const dropped = ref(false)
let controller: AbortController | null = null

const done = computed(() => items.value.filter((item) => item.phase === 'done').length)
const skipped = computed(() => items.value.filter((item) => item.phase === 'skipped').length)
const failed = computed(() => items.value.filter((item) => item.phase === 'failed').length)
const percent = computed(() => {
  const size = items.value.reduce((acc, item) => acc + item.size, 0)
  if (!size) return 0
  // Weighted by bytes, not by file count: a queue of one 2 GB video and 40
  // thumbnails should not read "97%" as soon as the thumbnails land.
  const sent = items.value.reduce((acc, item) => acc + Math.min(item.sent, item.size), 0)
  return Math.round((sent / size) * 100)
})

function formatBytes(value: number): string {
  if (!value) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  let index = 0
  let size = value
  while (size >= 1024 && index < units.length - 1) {
    size /= 1024
    index += 1
  }
  return size.toFixed(index === 0 ? 0 : 1) + ' ' + units[index]
}

function choose(): void {
  input.value?.click()
}

async function start(files: FileList | File[]): Promise<void> {
  const picked = Array.from(files).filter((file) => file.size > 0)
  if (!picked.length || running.value) return

  // A fresh queue, not an append: two selections in a row would otherwise mix
  // files the user already saw finish with ones they just picked.
  items.value = picked.map(makeItem)
  note.value = ''
  running.value = true
  controller = new AbortController()

  let totals: UploadTotals = totalsOf(items.value)
  try {
    totals = await runQueue(
      items.value,
      props.nodeKey || null,
      {
        onChange: () => {
          // One shallow copy per state change is what makes the list reactive;
          // mutating an item in place would leave Vue with nothing to compare.
          items.value = [...items.value]
        }
      },
      undefined,
      controller.signal
    )
    const bits: string[] = []
    if (totals.done) bits.push(`收下 ${totals.done} 个`)
    if (totals.skipped) bits.push(`${totals.skipped} 个之前已收过，直接接上`)
    if (totals.failed) bits.push(`${totals.failed} 个没有成功`)
    note.value = bits.join('，') + (totals.sent ? `，共 ${formatBytes(totals.sent)}。` : '。')
    // Where the files actually are. This install keeps everything on its own
    // disk unless an operator has configured a cloud bucket; saying so here is
    // what stops someone searching a bucket that was never going to receive
    // anything. Only mentioned once the server has told us, so a failed run
    // does not get a misleading "not copied to the cloud" tail.
    if (totals.done && totals.ossConfigured === false) {
      note.value += '文件保存在这台机器上，没有云端副本。'
    } else if (totals.ossQueued) {
      note.value += `其中 ${totals.ossQueued} 个已排队上传云端。`
    }
  } catch (error) {
    note.value = '上传中断：' + (error instanceof Error ? error.message : String(error))
  } finally {
    running.value = false
    controller = null
  }

  // Refresh whatever happened: the photos that did land should show up now,
  // and a partial run is still a run worth looking at.
  try {
    await loadAll()
  } catch (error) {
    console.error('Failed to refresh after upload', error)
  }
}

function onPick(event: Event): void {
  const element = event.target as HTMLInputElement
  const files = element.files
  element.value = ''
  if (files?.length) void start(files)
}

function onDrop(event: DragEvent): void {
  dropped.value = false
  const files = event.dataTransfer?.files
  if (files?.length) void start(files)
}

function cancel(): void {
  controller?.abort()
  note.value = '已停止；已经收下的部分不会丢。'
}

function close(): void {
  emit('close')
}
</script>

<template>
  <div class="upload-panel">
    <div class="upload-head">
      <h2>{{ nodeKey ? '给这一刻添照片' : '把照片放进来' }}</h2>
      <button type="button" class="upload-close" @click="close">关闭</button>
    </div>

    <div
      class="dropzone"
      :class="{ 'dropzone-hot': dropped }"
      @dragover.prevent="dropped = true"
      @dragleave.prevent="dropped = false"
      @drop.prevent="onDrop"
    >
      <p class="drop-title">拖进来，或者</p>
      <button id="uploadPickBtn" type="button" :disabled="running" @click="choose">选择照片和视频</button>
      <p class="hint">
        大文件会切成小片上传，断了可以接着传；收过的文件不会重复占空间。
        拍摄时间从照片里读，读不到就按文件时间。
      </p>
      <input
        id="uploadFileInput"
        ref="input"
        type="file"
        multiple
        accept="image/*,video/*,.heic,.heif,.tif,.tiff,.mkv,.m4v"
        hidden
        @change="onPick"
      >
    </div>

    <div v-if="items.length" class="upload-progress">
      <div class="progress-line">
        <div class="bar"><div class="bar-fill" :style="{ width: percent + '%' }" /></div>
        <span class="progress-text">{{ done }}/{{ items.length }}（{{ percent }}%）</span>
        <span v-if="skipped" class="progress-skipped">{{ skipped }} 个已收过</span>
        <span v-if="failed" class="progress-failed">{{ failed }} 个失败</span>
        <button v-if="running" id="uploadCancelBtn" type="button" @click="cancel">停止</button>
      </div>
      <ul class="upload-list">
        <li v-for="item in items" :key="item.id" class="upload-row" :class="'upload-' + item.phase">
          <span class="upload-name" :title="item.name">{{ item.name }}</span>
          <span class="upload-size">{{ formatBytes(item.sent) }} / {{ formatBytes(item.size) }}</span>
          <span class="upload-msg" :title="item.message">{{ item.message }}</span>
        </li>
      </ul>
    </div>

    <p class="status-msg">{{ note }}</p>
  </div>
</template>

<style scoped>
.upload-panel {
  position: fixed;
  inset: auto 0 0 0;
  z-index: 60;
  max-height: 70vh;
  overflow: auto;
  padding: 16px 20px 24px;
  background: var(--panel-bg, #fbf8f2);
  border-top: 1px solid var(--line, #ddd4c4);
  box-shadow: 0 -8px 30px rgb(0 0 0 / 12%);
}
.upload-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.upload-head h2 {
  margin: 0;
  font-size: 18px;
}
.upload-close {
  background: none;
  border: 1px solid var(--line, #ddd4c4);
  border-radius: 6px;
  padding: 4px 10px;
  cursor: pointer;
}
.dropzone {
  margin-top: 12px;
  padding: 22px 16px;
  border: 1px dashed var(--line-strong, #c9bda6);
  border-radius: 10px;
  text-align: center;
  transition: background 120ms ease, border-color 120ms ease;
}
.dropzone-hot {
  background: rgb(214 186 130 / 14%);
  border-color: #b08d4f;
}
.drop-title {
  margin: 0 0 8px;
}
.upload-progress {
  margin-top: 14px;
}
.progress-line {
  display: flex;
  align-items: center;
  gap: 10px;
}
.bar {
  flex: 1;
  height: 8px;
  border-radius: 4px;
  background: rgb(0 0 0 / 8%);
  overflow: hidden;
}
.bar-fill {
  height: 100%;
  background: #8a6d3b;
  transition: width 160ms ease;
}
.progress-text {
  font-variant-numeric: tabular-nums;
  font-size: 13px;
  white-space: nowrap;
}
.progress-skipped {
  font-size: 13px;
  color: #4f7a52;
  white-space: nowrap;
}
.progress-failed {
  font-size: 13px;
  color: #b3453c;
  white-space: nowrap;
}
.upload-list {
  margin: 10px 0 0;
  padding: 0;
  list-style: none;
  max-height: 26vh;
  overflow: auto;
}
.upload-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 76px minmax(0, 1fr);
  gap: 8px;
  padding: 4px 0;
  font-size: 13px;
  border-bottom: 1px solid rgb(0 0 0 / 5%);
}
.upload-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.upload-size {
  text-align: right;
  font-variant-numeric: tabular-nums;
  opacity: 0.7;
}
.upload-msg {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  opacity: 0.85;
}
.upload-failed .upload-msg {
  color: #b3453c;
}
.upload-done .upload-msg,
.upload-skipped .upload-msg {
  color: #4f7a52;
}
.upload-queued .upload-msg,
.upload-hashing .upload-msg {
  opacity: 0.6;
}
@media (max-width: 640px) {
  .upload-panel {
    padding: 12px 12px 20px;
  }
  .upload-row {
    grid-template-columns: minmax(0, 1fr) 70px;
  }
  .upload-msg {
    grid-column: 1 / -1;
  }
}
</style>
