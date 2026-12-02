<script setup lang="ts">
import { ref } from 'vue'
import { api, ApiError } from '../lib/api'
import { loadFriends, state } from '../lib/store'
import type { FriendRow } from '../lib/types'

const friendName = ref('')
const status = ref('')

// Mirrors the legacy `data.detail || '<fallback>'` wording for failed requests.
function messageOf(error: unknown, fallback: string): string {
  return error instanceof ApiError && error.message ? error.message : fallback
}

function friendLabel(row: FriendRow): string {
  return row.status === 'accepted' ? '已是好友' : row.incoming ? '对方申请加你，同意后成为好友' : '已申请，等待对方同意'
}

async function addFriend(): Promise<void> {
  try {
    await api.addFriend(friendName.value.trim())
    status.value = '已发出申请，等对方同意。'
    await loadFriends()
  } catch (error) {
    status.value = messageOf(error, '没有加上')
  }
}

async function acceptFriend(row: FriendRow): Promise<void> {
  try {
    await api.acceptFriend(row.id)
    status.value = '你们已经成为好友。'
  } catch (error) {
    status.value = messageOf(error, '没有同意成功')
  }
  // The legacy handler refreshes the list even when accepting failed.
  await loadFriends()
}
</script>

<template>
  <section class="card" id="friendPanel">
    <h2>好友</h2>
    <p class="hint">填写对方的登录用户名并申请。对方在这里点同意后，双方才成为好友。只有好友可以互相分享轨迹。</p>
    <div class="form-grid">
      <input id="friendName" v-model="friendName" type="text" placeholder="对方的登录用户名" />
      <button id="addFriendBtn" type="button" @click="addFriend">申请加好友</button>
    </div>
    <div id="friendStatus" class="status-msg">{{ status }}</div>
    <div id="friendList" class="editor-list">
      <span v-if="!state.friends.length" class="hint">还没有好友。</span>
      <div v-for="row in state.friends" :key="row.id" class="event-row">
        <div>
          <strong>{{ row.username }}</strong> <span class="tag-pill">{{ friendLabel(row) }}</span>
        </div>
        <button v-if="row.status === 'pending' && row.incoming" type="button" @click="acceptFriend(row)">同意</button>
      </div>
    </div>
  </section>
</template>
