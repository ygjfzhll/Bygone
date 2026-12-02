<script setup lang="ts">
import { ref } from 'vue'
import { openGate } from '../lib/store'

const hidden = ref(false)
</script>

<template>
  <div v-if="!hidden" class="guest-prompt">
    <span class="guest-text">这片星空是你自己的。注册后，照片和回忆只留在这台电脑上。</span>
    <button type="button" class="guest-primary" @click="openGate('register')">注册</button>
    <button type="button" @click="openGate('login')">我有账号</button>
    <button type="button" class="guest-dismiss" @click="hidden = true">继续浏览</button>
  </div>
</template>
