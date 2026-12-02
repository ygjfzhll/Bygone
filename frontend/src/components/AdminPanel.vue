<script setup lang="ts">
import { ref } from 'vue'
import { api, ApiError } from '../lib/api'
import { loadUsers, state } from '../lib/store'
import type { UserRow } from '../lib/types'

// The parent renders this panel only for an admin, so no permission check here.
const newUserName = ref('')
const newUserPassword = ref('')
const status = ref('')

function isAdmin(user: UserRow): boolean {
  return (user.roles || []).indexOf('admin') >= 0
}

// Mirrors the legacy `data.detail || '<fallback>'` wording for failed requests.
function messageOf(error: unknown, fallback: string): string {
  return error instanceof ApiError && error.message ? error.message : fallback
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
  } catch (error) {
    status.value = messageOf(error, '没有删掉')
  }
}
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
  </section>
</template>
