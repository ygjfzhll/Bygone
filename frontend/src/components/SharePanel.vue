<script setup lang="ts">
import { computed, ref } from 'vue'
import { api, ApiError } from '../lib/api'
import { loadShares, state } from '../lib/store'
import type { ShareRow } from '../lib/types'

const visibility = ref<'person' | 'public'>('person')
const username = ref('')
const startDate = ref('')
const endDate = ref('')
const status = ref('')

// The friend picker only offers accepted friends, like the legacy select.
const acceptedFriends = computed(() => state.friends.filter((friend) => friend.status === 'accepted'))

// Mirrors the legacy `data.detail || '<fallback>'` wording for failed requests.
function messageOf(error: unknown, fallback: string): string {
  return error instanceof ApiError && error.message ? error.message : fallback
}

function whoText(row: ShareRow): string {
  return row.visibility === 'public' ? '公开' : '只给 ' + (row.username || '指定用户')
}

function rangeText(row: ShareRow): string {
  return row.start_date || row.end_date
    ? (row.start_date || '起始') + ' ~ ' + (row.end_date || '现在')
    : '全部轨迹'
}

function shareLink(token: string): string {
  return location.origin + '/?share=' + encodeURIComponent(token)
}

async function createShare(): Promise<void> {
  try {
    await api.createShare({
      visibility: visibility.value,
      username: username.value || null,
      start_date: startDate.value || null,
      end_date: endDate.value || null
    })
    status.value = '已生成。把链接发给对方即可。'
    await loadShares()
  } catch (error) {
    status.value = messageOf(error, '没有分享出去')
  }
}

async function cancelShare(row: ShareRow): Promise<void> {
  try {
    await api.deleteShare(row.id)
  } catch {
    // The legacy handler ignores a failed cancel and simply refreshes the list.
  }
  await loadShares()
}
</script>

<template>
  <section class="card" id="sharePanel">
    <h2>分享轨迹</h2>
    <p class="hint">只能分享给已经互相确认的好友，或者公开分享。不是好友不能选。整段日期留空就是全部轨迹。不含原图和精确坐标。</p>
    <div class="form-grid">
      <select id="shareVisibility" v-model="visibility">
        <option value="person">只分享给好友</option>
        <option value="public">公开分享</option>
      </select>
      <select id="shareUsername" v-model="username">
        <option value="">选择好友</option>
        <option v-for="friend in acceptedFriends" :key="friend.id" :value="friend.username">{{ friend.username }}</option>
      </select>
      <input id="shareStart" v-model="startDate" type="date" title="开始日期，可留空" />
      <input id="shareEnd" v-model="endDate" type="date" title="结束日期，可留空" />
      <button id="createShareBtn" type="button" @click="createShare">生成分享</button>
    </div>
    <div id="shareStatus" class="status-msg">{{ status }}</div>
    <div id="shareList" class="editor-list">
      <div v-for="row in state.shares" :key="row.id" class="event-row">
        <div>
          <strong>{{ whoText(row) }}</strong>
          <div class="event-meta">{{ rangeText(row) }}<br />{{ shareLink(row.token) }}</div>
        </div>
        <button type="button" @click="cancelShare(row)">取消</button>
      </div>
    </div>
  </section>
</template>
