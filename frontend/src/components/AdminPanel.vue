<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api, ApiError } from '../lib/api'
import { loadUsers, state } from '../lib/store'
import type { InviteRow, UserRow } from '../lib/types'

// The parent renders this panel only for an admin, so no permission check here.
const newUserName = ref('')
const newUserPassword = ref('')
const status = ref('')

// Invite codes. Registration is closed by default, so this panel is how a
// family gets in: the owner hands out codes instead of an open sign-up page.
const invites = ref<InviteRow[]>([])
const inviteStatus = ref('')
const inviteCount = ref(1)
const inviteUses = ref(1)
const inviteDays = ref(30)
const pending = ref(0)
const copying = ref('')

function isAdmin(user: UserRow): boolean {
  return (user.roles || []).indexOf('admin') >= 0
}

// Mirrors the legacy `data.detail || '<fallback>'` wording for failed requests.
function messageOf(error: unknown, fallback: string): string {
  return error instanceof ApiError && error.message ? error.message : fallback
}

async function loadInvites(): Promise<void> {
  try {
    const payload = await api.listInvites()
    invites.value = payload.invites || []
    pending.value = invites.value.filter((row) => row.active).length
  } catch (error) {
    inviteStatus.value = messageOf(error, '没有读到邀请码')
  }
}

async function createInvites(): Promise<void> {
  inviteStatus.value = ''
  try {
    const created = await api.createInvites(inviteCount.value, inviteUses.value, inviteDays.value)
    const codes = (created.invites || []).map((row) => row.code)
    inviteStatus.value = codes.length === 1
      ? `已生成：${codes[0]}`
      : `已生成 ${codes.length} 个：${codes.join('、')}`
    copying.value = codes.join('\n')
    await loadInvites()
  } catch (error) {
    inviteStatus.value = messageOf(error, '没有生成')
  }
}

async function copyInvites(): Promise<void> {
  const text = copying.value || invites.value.filter((row) => row.active).map((row) => row.code).join('\n')
  if (!text) return
  try {
    await navigator.clipboard.writeText(text)
    inviteStatus.value = '已复制到剪贴板。'
  } catch {
    // Clipboard needs a secure context; show the codes instead of failing.
    inviteStatus.value = '浏览器不让复制，请手抄：' + text.replace('\n', '、')
  }
}

async function revoke(row: InviteRow): Promise<void> {
  if (!confirm(`作废邀请码 ${row.code}？已经用它注册的人不受影响。`)) return
  try {
    await api.revokeInvite(row.id)
    inviteStatus.value = `已作废 ${row.code}。`
    await loadInvites()
  } catch (error) {
    inviteStatus.value = messageOf(error, '没有作废')
  }
}

function expiresLabel(row: InviteRow): string {
  if (!row.expires_at) return '不过期'
  const when = new Date(row.expires_at)
  if (Number.isNaN(when.getTime())) return String(row.expires_at)
  return when.toLocaleDateString('zh-CN') + ' 到期'
}

async function createUser(): Promise<void> {
  try {
    await api.createUser(newUserName.value.trim(), newUserPassword.value)
    status.value = '已新建用户。'
    newUserName.value = ''
    newUserPassword.value = ''
    await loadUsers()
  } catch (error) {
    status.value = messageOf(error, '没有建成')
  }
}

async function toggleRole(user: UserRow): Promise<void> {
  const admin = isAdmin(user)
  try {
    await api.setUserRole(user.id, admin ? 'member' : 'admin')
    status.value = '角色已更新。'
    await loadUsers()
  } catch (error) {
    status.value = messageOf(error, '没有改成')
  }
}

async function resetPassword(user: UserRow): Promise<void> {
  const password = prompt('输入新密码，至少 6 位')
  if (!password) return
  try {
    await api.resetUserPassword(user.id, password)
    status.value = '密码已重设。'
    // The legacy handler does not reload the list after a password reset.
  } catch (error) {
    status.value = messageOf(error, '没有改成')
  }
}

async function deleteUser(user: UserRow): Promise<void> {
  if (!confirm('删除这个用户及其全部记录？原照片文件不会被删除。')) return
  try {
    await api.deleteUser(user.id)
    status.value = '已删除。'
    await loadUsers()
    await loadInvites()
  } catch (error) {
    status.value = messageOf(error, '没有删掉')
  }
}

onMounted(() => {
  void loadInvites()
})
</script>

<template>
  <section class="card" id="adminPanel">
    <h2>用户管理</h2>
    <p class="hint">用户和角色都存在数据库里。管理员可以新建用户、调整角色、重设密码或删除用户。</p>
    <div class="form-grid">
      <input id="newUserName" v-model="newUserName" type="text" placeholder="新用户名" />
      <input id="newUserPassword" v-model="newUserPassword" type="password" placeholder="新用户密码" />
      <button id="createUserBtn" type="button" @click="createUser">新建用户</button>
    </div>
    <div id="adminStatus" class="status-msg">{{ status }}</div>
    <div id="userAdminList" class="editor-list">
      <div v-for="user in state.users" :key="user.id" class="event-row">
        <div>
          <strong>{{ user.username }}</strong> <span class="tag-pill">{{ isAdmin(user) ? '管理员' : '普通用户' }}</span>
        </div>
        <div class="row-actions">
          <button type="button" @click="toggleRole(user)">{{ isAdmin(user) ? '改为普通用户' : '设为管理员' }}</button>
          <button type="button" @click="resetPassword(user)">重设密码</button>
          <button type="button" @click="deleteUser(user)">删除</button>
        </div>
      </div>
    </div>

    <h2 id="inviteHeading">邀请码</h2>
    <p class="hint">
      注册默认关着，谁进来由你决定。把码发给家人，他们在注册页填上就能进来。
      当前还有 <strong>{{ pending }}</strong> 个码可用。
    </p>
    <div class="form-grid" id="inviteForm">
      <label class="field-label">
        生成几个
        <input id="inviteCount" v-model.number="inviteCount" type="number" min="1" max="50" />
      </label>
      <label class="field-label">
        每个能用几次
        <input id="inviteUses" v-model.number="inviteUses" type="number" min="1" max="100" />
      </label>
      <label class="field-label">
        几天内有效
        <input id="inviteDays" v-model.number="inviteDays" type="number" min="0" max="365" />
      </label>
      <button id="createInvitesBtn" type="button" @click="createInvites">生成邀请码</button>
      <button id="copyInvitesBtn" type="button" :disabled="!pending && !copying" @click="copyInvites">复制可用的码</button>
    </div>
    <div id="inviteStatus" class="status-msg">{{ inviteStatus }}</div>
    <div id="inviteList" class="editor-list">
      <div v-for="row in invites" :key="row.id" class="event-row" :class="{ 'row-dim': !row.active }">
        <div>
          <strong class="invite-code">{{ row.code }}</strong>
          <span class="tag-pill">{{ row.uses_taken }}/{{ row.uses_allowed }} 次</span>
          <span class="tag-pill">{{ expiresLabel(row) }}</span>
          <span v-if="!row.active" class="tag-pill">已失效</span>
          <span v-if="row.used_by.length" class="hint">用过的人：{{ row.used_by.join('、') }}</span>
        </div>
        <div class="row-actions">
          <button v-if="row.active" type="button" @click="revoke(row)">作废</button>
        </div>
      </div>
      <p v-if="!invites.length" class="hint">还没有生成过邀请码。</p>
    </div>
  </section>
</template>

<style scoped>
.invite-code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  letter-spacing: 0.12em;
}
.row-dim {
  opacity: 0.55;
}
.field-label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  opacity: 0.8;
}
</style>
