<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api } from '../lib/api'
import { login, register, state } from '../lib/store'

const props = defineProps<{ initialMode?: 'login' | 'register'; dismissible?: boolean }>()
const emit = defineEmits<{ close: []; done: [] }>()

const mode = ref<'login' | 'register'>(props.initialMode || 'login')
const username = ref('')
const password = ref('')
const invite = ref('')
const message = ref(props.dismissible ? '' : state.gateMessage)
const busy = ref(false)

// Whether registration needs a code. The server decides this (an empty library
// always lets the first account in, so the product can boot), and the field is
// hidden entirely when no code is wanted — showing an empty "邀请码" box to
// somebody who does not need one reads like a broken form.
const needInvite = ref(false)
const inviteHint = ref('')
const inviteOk = ref<boolean | null>(null)

async function submit(kind: 'login' | 'register'): Promise<void> {
  if (busy.value) return
  busy.value = true
  message.value = ''
  try {
    if (kind === 'login') await login(username.value.trim(), password.value)
    else await register(username.value.trim(), password.value, invite.value.trim())
  } catch (error) {
    message.value = (error as Error).message || '没有进入'
    busy.value = false
    return
  }
  message.value = '正在进入…'
  busy.value = false
  emit('done')
}

/** Validate the code before the password is even typed. */
async function checkInvite(): Promise<void> {
  const code = invite.value.trim()
  inviteOk.value = null
  inviteHint.value = ''
  if (!code) return
  try {
    const result = await api.checkInvite(code)
    inviteOk.value = result.ok
    inviteHint.value = result.ok
      ? `这个码可以用${result.uses_left && result.uses_left > 1 ? `（还能用 ${result.uses_left} 次）` : ''}`
      : result.reason || '这个码用不了'
  } catch (error) {
    inviteOk.value = false
    inviteHint.value = (error as Error).message || '没法验证'
  }
}

onMounted(async () => {
  // Readable without a session on purpose.
  try {
    const limits = await api.limits()
    needInvite.value = !limits.registration_open
    if (!needInvite.value) inviteHint.value = ''
  } catch {
    // If the ceiling read fails, ask for the code anyway: submitting without
    // one returns a clear server message, while submitting with one never does.
    needInvite.value = true
  }
})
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
      <template v-if="mode === 'register' && needInvite">
        <div class="invite-row">
          <input
            v-model="invite"
            id="inviteInput"
            type="text"
            placeholder="邀请码"
            autocomplete="off"
            spellcheck="false"
            maxlength="12"
            @blur="checkInvite"
          >
          <button id="checkInviteBtn" type="button" :disabled="busy || !invite.trim()" @click="checkInvite">验证</button>
        </div>
        <p class="hint" :class="{ 'invite-good': inviteOk === true, 'invite-bad': inviteOk === false }">
          {{ inviteHint || '注册是邀请制的，向档案的主人要一个码。' }}
        </p>
      </template>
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

<style scoped>
.invite-row {
  display: flex;
  gap: 8px;
  align-items: center;
}
.invite-row input {
  flex: 1;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  letter-spacing: 0.12em;
  text-transform: uppercase;
}
.invite-good {
  color: #4f9d69;
}
.invite-bad {
  color: #c2574f;
}
</style>
