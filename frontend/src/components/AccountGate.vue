<script setup lang="ts">
import { ref } from 'vue'
import { login, register, state } from '../lib/store'

const props = defineProps<{ initialMode?: 'login' | 'register'; dismissible?: boolean }>()
const emit = defineEmits<{ close: []; done: [] }>()

const mode = ref<'login' | 'register'>(props.initialMode || 'login')
const username = ref('')
const password = ref('')
const message = ref(props.dismissible ? '' : state.gateMessage)
const busy = ref(false)

async function submit(kind: 'login' | 'register'): Promise<void> {
  if (busy.value) return
  busy.value = true
  message.value = ''
  try {
    if (kind === 'login') await login(username.value.trim(), password.value)
    else await register(username.value.trim(), password.value)
  } catch (error) {
    message.value = (error as Error).message || '没有进入'
    busy.value = false
    return
  }
  message.value = '正在进入…'
  busy.value = false
  emit('done')
}
</script>

<template>
  <div class="account-gate">
    <form class="account-card" @submit.prevent="submit(mode)">
      <h2>{{ mode === 'register' ? '留一份自己的档案' : '进入昔我' }}</h2>
      <p class="hint">
        <template v-if="mode === 'register'">注册后，照片和笔记只保存在这台电脑上。随时可以导入，也可以先看看。</template>
        <template v-else>每个人只看自己的记录。第一个注册的人会接上这台机器上已有的档案。</template>
      </p>
      <input v-model="username" type="text" placeholder="用户名" autocomplete="username">
      <input v-model="password" type="password" placeholder="密码" autocomplete="current-password">
      <div class="row-actions">
        <button type="submit" :disabled="busy">{{ mode === 'register' ? '注册' : '登录' }}</button>
        <button type="button" :disabled="busy" @click="mode = mode === 'register' ? 'login' : 'register'">
          {{ mode === 'register' ? '已有账号，去登录' : '没有账号，去注册' }}
        </button>
      </div>
      <button v-if="dismissible" type="button" class="account-cancel" @click="emit('close')">继续以匿名身份浏览</button>
      <div class="status-msg">{{ message }}</div>
    </form>
  </div>
</template>
