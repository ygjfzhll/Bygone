<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api } from '../lib/api'
import type { FsListing } from '../lib/types'

const props = defineProps<{ initialPath?: string }>()
const emit = defineEmits<{ close: []; select: [path: string] }>()

const listing = ref<FsListing | null>(null)
const loading = ref(false)
const error = ref('')
const typed = ref('')

async function open(path: string): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    listing.value = await api.fsList(path)
    typed.value = listing.value.path
  } catch (issue) {
    error.value = (issue as Error).message || '打不开这个目录'
  } finally {
    loading.value = false
  }
}

function enter(path: string): void {
  void open(path)
}

function choose(): void {
  if (!listing.value) return
  emit('select', listing.value.path)
}

function goTyped(): void {
  const path = typed.value.trim()
  if (path) void open(path)
}

onMounted(() => {
  void open(props.initialPath || '')
})
</script>

<template>
  <div class="folder-picker-backdrop" @click.self="emit('close')">
    <section class="folder-picker">
      <header class="folder-picker-head">
        <strong>选择照片文件夹</strong>
        <button type="button" @click="emit('close')">关闭</button>
      </header>

      <div class="folder-picker-path">
        <button type="button" class="folder-up" :disabled="!listing || listing.path === listing.parent" @click="listing && enter(listing.parent)">上一级</button>
        <input v-model="typed" type="text" @keydown.enter.prevent="goTyped">
        <button type="button" @click="goTyped">前往</button>
      </div>

      <div v-if="listing" class="folder-shortcuts">
        <button v-for="item in listing.shortcuts" :key="item.path" type="button" @click="enter(item.path)">{{ item.label }}</button>
      </div>

      <p v-if="error" class="status-msg">{{ error }}</p>

      <div class="folder-list">
        <p v-if="loading" class="hint">正在读取…</p>
        <template v-else-if="listing">
          <button
            v-for="entry in listing.dirs"
            :key="entry.path"
            type="button"
            class="folder-row"
            @click="enter(entry.path)"
          >
            <span class="folder-name">{{ entry.name }}</span>
            <span class="folder-count">{{ entry.media }}</span>
          </button>
          <p v-if="!listing.dirs.length" class="hint">这个目录下面没有子文件夹。</p>
        </template>
      </div>

      <footer class="folder-picker-foot">
        <span class="hint">此目录直接有 {{ listing ? listing.media_here : 0 }} 个照片/视频</span>
        <button type="button" class="folder-choose" :disabled="!listing" @click="choose">选择这个文件夹</button>
      </footer>
    </section>
  </div>
</template>
