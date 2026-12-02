<script setup lang="ts">
import { computed } from 'vue'
import { closeGate, setView, state } from './lib/store'
import AccountGate from './components/AccountGate.vue'
import AppHeader from './components/AppHeader.vue'
import BiographyView from './components/BiographyView.vue'
import GuestPrompt from './components/GuestPrompt.vue'
import SkyStage from './components/SkyStage.vue'

const showGate = computed(() => state.mode === 'gate' || state.gateOpen)
const showShell = computed(() => state.mode === 'guest' || state.mode === 'app' || state.mode === 'share')
</script>

<template>
  <AccountGate
    v-if="showGate"
    :initial-mode="state.gateMode"
    :dismissible="state.mode !== 'gate'"
    @close="closeGate"
    @done="closeGate"
  />
  <template v-else-if="showShell">
    <AppHeader />
    <BiographyView v-if="state.view === 'bio' && state.mode === 'app'" />
    <SkyStage v-else />
    <div v-if="state.mode === 'app'" class="view-switch">
      <button type="button" :class="{ active: state.view === 'sky' }" @click="setView('sky')">星空</button>
      <button type="button" :class="{ active: state.view === 'bio' }" @click="setView('bio')">传记</button>
    </div>
    <GuestPrompt v-if="state.mode === 'guest'" />
  </template>
  <div v-else class="account-gate">
    <div class="account-card">正在读取这台机器上的档案…</div>
  </div>
</template>
