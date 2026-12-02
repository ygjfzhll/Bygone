<script setup lang="ts">
import { state, setView } from './lib/store'
import AccountGate from './components/AccountGate.vue'
import AppHeader from './components/AppHeader.vue'
import BiographyView from './components/BiographyView.vue'
import SkyStage from './components/SkyStage.vue'
</script>

<template>
  <AccountGate v-if="state.mode === 'gate'" />
  <template v-else-if="state.mode === 'app' || state.mode === 'share'">
    <AppHeader />
    <BiographyView v-if="state.view === 'bio' && state.mode === 'app'" />
    <SkyStage v-else />
    <div v-if="state.mode === 'app'" class="view-switch">
      <button type="button" :class="{ active: state.view === 'sky' }" @click="setView('sky')">星空</button>
      <button type="button" :class="{ active: state.view === 'bio' }" @click="setView('bio')">传记</button>
    </div>
  </template>
  <div v-else class="account-gate">
    <div class="account-card">正在读取这台机器上的档案…</div>
  </div>
</template>
