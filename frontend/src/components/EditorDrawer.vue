<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { api } from '../lib/api'
import { bus } from '../lib/bus'
import AdminPanel from './AdminPanel.vue'
import EventPanel from './EventPanel.vue'
import FriendPanel from './FriendPanel.vue'
import MediaPanel from './MediaPanel.vue'
import MilestonePanel from './MilestonePanel.vue'
import PersonPanel from './PersonPanel.vue'
import ProfilePanel from './ProfilePanel.vue'
import SharePanel from './SharePanel.vue'

defineProps<{ isAdmin: boolean }>()

const open = reactive({ events: false, milestones: false, persons: false })

watch(
  () => bus.editSeq,
  () => {
    const request = bus.editRequest
    if (!request) return
    if (request.key.indexOf('event-') === 0) open.events = true
    else if (request.key.indexOf('milestone-') === 0) open.milestones = true
  }
)

function onToggle(section: keyof typeof open, event: Event): void {
  open[section] = (event.target as HTMLDetailsElement).open
}

// Backup hygiene: a local-first app dies with the disk, so the drawer remembers
// when the last export happened and nudges when it is more than a week old.
const backupStatus = ref('')
const exporting = ref(false)
const lastBackup = ref(localStorage.getItem('bygone.lastBackup') || '')

const lastBackupText = computed(() => {
  if (!lastBackup.value) return '还没有备份过'
  const days = Math.floor((Date.now() - Number(lastBackup.value)) / 86400000)
  if (days <= 0) return '今天备份过'
  return days + ' 天前（建议每周一次）'
})

async function backupNow(): Promise<void> {
  exporting.value = true
  backupStatus.value = '正在打包…'
  try {
    const blob = await api.exportZip()
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = 'bygone-backup.zip'
    link.click()
    URL.revokeObjectURL(url)
    localStorage.setItem('bygone.lastBackup', String(Date.now()))
    lastBackup.value = String(Date.now())
    backupStatus.value = '已导出。请把它放到另一个磁盘或网盘。'
  } catch (error) {
    backupStatus.value = '导出失败：' + (error as Error).message
  } finally {
    exporting.value = false
  }
}
</script>

<template>
  <div class="editor-drawer">
    <AdminPanel v-if="isAdmin" />
    <SharePanel />
    <ProfilePanel />

    <details class="card" :open="open.events" @toggle="onToggle('events', $event)">
      <summary>记下一段人生</summary>
      <EventPanel />
    </details>

    <details class="card" :open="open.milestones" @toggle="onToggle('milestones', $event)">
      <summary>多年阶段</summary>
      <MilestonePanel />
    </details>

    <FriendPanel />

    <details class="card" :open="open.persons" @toggle="onToggle('persons', $event)">
      <summary>亲友</summary>
      <PersonPanel />
    </details>

    <MediaPanel />

    <section class="card" id="privacyPanel">
      <h2>数据与隐私</h2>
      <p class="hint">照片和档案都保存在这台电脑上，原图只读，数据库只记录路径与时间。上传到 OSS 是可选操作，不点就不会离开本机。</p>
      <p class="hint">最近一次备份：{{ lastBackupText }}</p>
      <div class="row-actions">
        <button type="button" :disabled="exporting" @click="backupNow">现在导出备份</button>
      </div>
      <div class="status-msg">{{ backupStatus }}</div>
    </section>
  </div>
</template>
