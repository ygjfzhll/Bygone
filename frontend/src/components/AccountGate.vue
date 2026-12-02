<script setup lang="ts">
import { ref } from 'vue'
import { login, register, state } from '../lib/store'

const username = ref('')
const password = ref('')
const message = ref(state.gateMessage)
const busy = ref(false)

async function submit(mode: 'login' | 'register'): Promise<void> {
  if (busy.value) return
  busy.value = true
  message.value = ''
  try {
    if (mode === 'login') await login(username.value.trim(), password.value)
    else await register(username.value.trim(), password.value)
  } catch (error) {
    message.value = (error as Error).message || '没有进入'
    busy.value = false
    return
  }
  // On success the store switches to app mode and this component unmounts.
  message.value = '正在进入…'
  busy.value = false
}
</script>

<template>
  <div class="account-gate">
    <form class="account-card" @submit.prevent="submit('login')">
      <h2>进入昔我</h2>
      <p class="hint">每个人只看自己的记录。第一个注册的人会接上这台机器上已有的档案。</p>
      <input v-model="username" type="text" placeholder="用户名" autocomplete="username">
      <input v-model="password" type="password" placeholder="密码" autocomplete="current-password">
      <div class="row-actions">
        <button type="submit" :disabled="busy">登录</button>
        <button type="button" :disabled="busy" @click="submit('register')">注册</button>
      </div>
      <div class="status-msg">{{ message }}</div>
    </form>
  </div>
</template>
