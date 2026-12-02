<script setup lang="ts">
import { computed, reactive, watch } from 'vue'
import { api } from '../lib/api'
import { CONFIDENCE_LABELS } from '../lib/constants'
import { loadAll } from '../lib/store'
import type { Asset, Milestone, Person } from '../lib/types'

const props = defineProps<{
  assets: Asset[]
  persons: Person[]
  milestones: Milestone[]
}>()

interface TimelineGroup {
  key: string
  assets: Asset[]
}

/**
 * The legacy client grouped assets by the plain date part of shooting_time
 * (`YYYY-MM-DD` or `YYYY:MM:DD`) and sorted the group keys descending. The
 * Chinese fallback key "未知日期" therefore sorts to the top because the
 * default sort compares UTF-16 code units.
 */
const groups = computed<TimelineGroup[]>(() => {
  const grouped = new Map<string, Asset[]>()
  for (const asset of props.assets) {
    let dateKey = '未知日期'
    if (asset.shooting_time) {
      const parts = asset.shooting_time.split(' ')
      if (parts.length > 0) dateKey = parts[0].replace(/:/g, '-')
    }
    const bucket = grouped.get(dateKey)
    if (bucket) bucket.push(asset)
    else grouped.set(dateKey, [asset])
  }
  return Array.from(grouped.keys())
    .sort()
    .reverse()
    .map((key) => ({ key, assets: grouped.get(key) ?? [] }))
})

// The legacy timeline was rebuilt on every loadAll(), which also reset the
// per-card person selects. Keep the selections in local state and clear them
// whenever the asset list is replaced, so the behaviour matches.
const selectedPerson = reactive<Record<string, string>>({})

watch(
  () => props.assets,
  () => {
    for (const key of Object.keys(selectedPerson)) delete selectedPerson[key]
  }
)

function personsOf(asset: Asset): Person[] {
  return asset.persons ?? []
}

function groupLabel(group: TimelineGroup): string {
  const confidences = group.assets.map((item) => item.time_confidence)
  if (group.key === '未知日期' || confidences.every((item) => item === 'unknown')) {
    return '未知时间，不是确切的一天'
  }
  if (confidences.some((item) => item !== 'exif')) {
    return group.key + ' · 含推测或未知时间，不能当成事实'
  }
  return group.key
}

function confidenceLabel(asset: Asset): string {
  return CONFIDENCE_LABELS[asset.time_confidence] || asset.time_confidence
}

function timeLabel(asset: Asset): string {
  return asset.time_confidence === 'unknown' ? '未知，不是确切日期' : asset.shooting_time || '无'
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

// A failed reload must not be reported as a failed mutation: the legacy
// client refreshed asynchronously and swallowed load errors.
async function refresh(): Promise<void> {
  try {
    await loadAll()
  } catch (error) {
    console.error('Failed to refresh archive', error)
  }
}

function selectPerson(asset: Asset, event: Event): void {
  selectedPerson[asset.path] = (event.target as HTMLSelectElement).value
}

async function linkPerson(asset: Asset): Promise<void> {
  const raw = selectedPerson[asset.path]
  if (!raw) return
  try {
    await api.linkAssetPerson(asset.path, Number(raw))
  } catch (error) {
    alert('关联失败: ' + errorMessage(error))
    return
  }
  await refresh()
}

async function unlinkPerson(asset: Asset, personId: number): Promise<void> {
  try {
    await api.unlinkAssetPerson(asset.path, personId)
  } catch (error) {
    alert('去掉失败: ' + errorMessage(error))
    return
  }
  await refresh()
}

async function changeStage(asset: Asset, event: Event): Promise<void> {
  const select = event.target as HTMLSelectElement
  try {
    await api.setAssetMilestone(asset.path, select.value ? Number(select.value) : null)
  } catch (error) {
    alert('归入阶段失败: ' + errorMessage(error))
    return
  }
  await refresh()
}

async function removeAsset(asset: Asset): Promise<void> {
  if (!confirm('从记录里移除？原文件不会被删除。')) return
  try {
    await api.removeAsset(asset.path)
  } catch (error) {
    alert('移除失败: ' + errorMessage(error))
    return
  }
  await refresh()
}
</script>

<template>
  <p v-if="assets.length === 0" style="color: var(--text-secondary);">暂无媒体记忆记录。</p>
  <div v-for="group in groups" :key="group.key" class="timeline-day">
    <div class="timeline-date-header">{{ groupLabel(group) }}（{{ group.assets.length }} 个文件）</div>
    <div class="assets-grid">
      <div v-for="asset in group.assets" :key="asset.path" class="asset-card">
        <div class="asset-info">
          <div><strong>类型:</strong> {{ asset.file_type }}</div>
          <div><strong>时间:</strong> {{ timeLabel(asset) }}</div>
          <div><strong>阶段:</strong> {{ asset.milestone_title || '未归入' }}</div>
          <div><span class="badge" :class="'badge-' + asset.time_confidence">{{ confidenceLabel(asset) }}</span></div>
          <div style="margin-top: 4px;">
            <strong>关联人物:</strong>
            <template v-if="personsOf(asset).length > 0">
              <span v-for="person in personsOf(asset)" :key="person.id" class="tag-pill">
                {{ person.name }} ({{ person.relation_type }})
                <button
                  type="button"
                  :data-unlink-person="person.id"
                  :data-asset="encodeURIComponent(asset.path)"
                  @click="unlinkPerson(asset, person.id)"
                >去掉</button>
              </span>
            </template>
            <span v-else style="color: #999;">无</span>
          </div>
          <div style="margin-top: 6px; display: flex; gap: 4px;">
            <select
              :value="selectedPerson[asset.path] ?? ''"
              style="font-size: 11px; padding: 2px; background: #0f172a; color: white; border: 1px solid #334155; border-radius: 4px;"
              @change="selectPerson(asset, $event)"
            >
              <option value="">关联亲友...</option>
              <option v-for="person in persons" :key="person.id" :value="String(person.id)">{{ person.name }} ({{ person.relation_type }})</option>
            </select>
            <button
              type="button"
              :data-link-asset="encodeURIComponent(asset.path)"
              style="font-size: 11px; padding: 2px 8px;"
              @click="linkPerson(asset)"
            >关联</button>
          </div>
          <div class="row-actions">
            <select :value="asset.milestone_id ?? ''" :data-stage-for="encodeURIComponent(asset.path)" @change="changeStage(asset, $event)">
              <option value="">归入多年阶段</option>
              <option v-for="milestone in milestones" :key="milestone.id" :value="milestone.id">{{ milestone.title }}</option>
            </select>
            <button type="button" :data-remove-asset="encodeURIComponent(asset.path)" @click="removeAsset(asset)">从记录移除</button>
          </div>
          <div class="asset-path" :title="asset.path">{{ asset.path }}</div>
        </div>
      </div>
    </div>
  </div>
</template>
