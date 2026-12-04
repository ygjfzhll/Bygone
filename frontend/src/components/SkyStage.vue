<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { api } from '../lib/api'
import { bus } from '../lib/bus'
import { CONFIDENCE_LABELS } from '../lib/constants'
import { formatLifeDate } from '../lib/date'
import { loadAll, state } from '../lib/store'
import { focusOnPerson } from '../lib/store'
import type { NodeMedia, StarNode } from '../lib/types'
import { StarField, type StarFieldData } from '../lib/starfield'
import NodeEditor from './NodeEditor.vue'
import WelcomeCard from './WelcomeCard.vue'

const canvas = ref<HTMLCanvasElement | null>(null)
const tooltip = ref<HTMLElement | null>(null)
const uploadInput = ref<HTMLInputElement | null>(null)
const readonly = computed(() => state.mode === 'share')

let field: StarField | null = null
let uploadKey = ''

const memory = reactive({
  visible: false,
  node: null as StarNode | null,
  title: '',
  text: '',
  media: [] as NodeMedia[]
})

const menu = reactive({
  visible: false,
  x: 0,
  y: 0,
  items: [] as { label: string; action: () => void }[]
})

const lineEditor = reactive({
  visible: false,
  x: 0,
  y: 0,
  id: null as number | null,
  title: '',
  date: '',
  summary: '',
  after: '',
  before: '',
  status: ''
})

const nodeEditor = reactive({
  visible: false,
  node: null as StarNode | null,
  x: 0,
  y: 0
})

const banner = computed(() => state.shareBanner)

// First-run guide: only after the archive has loaded, and only when it is still
// empty — someone with a trajectory should never be asked to import again.
const welcomeDismissed = ref(false)

function onWelcomeDone(): void {
  welcomeDismissed.value = true
  state.pendingImport = false
}

const menuStyle = computed(() => ({ left: menu.x + 'px', top: menu.y + 'px' }))
const editorStyle = computed(() => ({ left: lineEditor.x + 'px', top: lineEditor.y + 'px' }))

const skyData = computed<StarFieldData>(() => {
  if (state.mode === 'share') {
    return {
      profile: state.shared ? state.shared.profile : null,
      milestones: state.shared ? state.shared.milestones : [],
      events: state.shared ? state.shared.events : [],
      assets: [],
      layout: {}
    }
  }
  const focused = state.focusPerson
  return {
    profile: state.previewProfile || state.profile,
    milestones: state.milestones,
    events: focused
      ? state.events.filter((event) => (event.persons || []).some((person) => person.id === focused.id))
      : state.events,
    assets: state.assets,
    layout: state.starLayout
  }
})

function onNodeSaved(): void {
  nodeEditor.visible = false
  memory.visible = false
}

function placeNear(clientX: number, clientY: number): { x: number; y: number } {
  const width = 240
  const left = Math.min(clientX + 8, window.innerWidth - width - 12)
  const top = Math.min(clientY + 8, window.innerHeight - 220)
  return { x: Math.max(8, left), y: Math.max(8, top) }
}

function hidePopups(): void {
  menu.visible = false
  lineEditor.visible = false
}

function nodesInOrder(): StarNode[] {
  return field ? field.nodesInOrder() : []
}

function openLineEditor(options: {
  id: number | null
  title: string
  date: string
  summary: string
  after: string
  before: string
  clientX: number
  clientY: number
}): void {
  menu.visible = false
  const spot = placeNear(options.clientX, options.clientY)
  lineEditor.id = options.id
  lineEditor.title = options.title
  lineEditor.date = options.date
  lineEditor.summary = options.summary
  lineEditor.after = options.after
  lineEditor.before = options.before
  lineEditor.status = ''
  lineEditor.x = spot.x
  lineEditor.y = spot.y
  lineEditor.visible = true
}

async function showMemory(node: StarNode): Promise<void> {
  memory.node = node
  memory.title = node.title
  memory.visible = true
  memory.media = []
  const found = node.key.indexOf('event-') === 0 ? state.events.find((item) => item.id === Number(node.key.slice(6))) : undefined
  const when = node.date ? formatLifeDate(node.date) : ''
  memory.text = [when, found && found.summary, found && found.insight].filter(Boolean).join(' · ')
  try {
    memory.media = await api.nodeMedia(node.key)
  } catch {
    memory.media = []
  }
}

function mediaLabel(file: NodeMedia): string {
  const label = CONFIDENCE_LABELS[file.time_confidence] || file.time_confidence
  return label + (file.when ? ' ' + file.when : '')
}

/** Formats Pillow cannot read (HEIC without a plugin) fall back to the original. */
function onThumbError(event: Event, path: string): void {
  const image = event.target as HTMLImageElement
  if (image.dataset.fallback === '1') return
  image.dataset.fallback = '1'
  image.src = api.mediaUrl(path)
}

function editMemory(): void {
  if (memory.node) openNodeEditor(memory.node)
}

/** A compact editor pinned beside the star, instead of the right-hand drawer. */
function openNodeEditor(node: StarNode): void {
  const spot = field ? field.screenPosition(node.key) : null
  nodeEditor.node = node
  nodeEditor.x = spot ? spot.x : window.innerWidth / 2
  nodeEditor.y = spot ? spot.y : window.innerHeight / 2
  nodeEditor.visible = true
  hidePopups()
}

function onStarMenu(payload: {
  node: StarNode
  next: StarNode | null
  midTime: number
  clientX: number
  clientY: number
}): void {
  if (readonly.value) return
  const node = payload.node
  const items: { label: string; action: () => void }[] = [
    {
      label: '新增轨迹',
      action: () =>
        openLineEditor({
          id: null,
          title: '',
          date: formatLifeDate(new Date(payload.midTime)),
          summary: '',
          after: formatLifeDate(node.date),
          before: payload.next ? formatLifeDate(payload.next.date) : '',
          clientX: payload.clientX,
          clientY: payload.clientY
        })
    },
    {
      label: '上传图片或视频',
      action: () => {
        uploadKey = node.key
        hidePopups()
        uploadInput.value?.click()
      }
    }
  ]
  if (node.type === 'event' || node.type === 'milestone') {
    items.push({
      label: '删除轨迹',
      action: () => {
        hidePopups()
        void removeNode(node)
      }
    })
  }
  const spot = placeNear(payload.clientX, payload.clientY)
  menu.items = items
  menu.x = spot.x
  menu.y = spot.y
  menu.visible = true
  lineEditor.visible = false
}

function onLineMenu(payload: {
  left: StarNode
  right: StarNode
  midTime: number
  clientX: number
  clientY: number
}): void {
  if (readonly.value) return
  const items: { label: string; action: () => void }[] = [
    {
      label: '新增轨迹',
      action: () =>
        openLineEditor({
          id: null,
          title: '',
          date: formatLifeDate(new Date(payload.midTime)),
          summary: '',
          after: formatLifeDate(payload.left.date),
          before: formatLifeDate(payload.right.date),
          clientX: payload.clientX,
          clientY: payload.clientY
        })
    }
  ]
  const editItem = (side: 'left' | 'right'): void => {
    openNodeEditor(side === 'left' ? payload.left : payload.right)
  }
  if (payload.left.type !== 'memory') items.push({ label: '编辑「' + payload.left.title + '」', action: () => editItem('left') })
  if (payload.right.type !== 'memory') items.push({ label: '编辑「' + payload.right.title + '」', action: () => editItem('right') })
  const spot = placeNear(payload.clientX, payload.clientY)
  menu.items = items
  menu.x = spot.x
  menu.y = spot.y
  menu.visible = true
  lineEditor.visible = false
}

async function removeNode(node: StarNode): Promise<void> {
  if (!confirm('删除「' + node.title + '」？前后的星星会自动连上。')) return
  try {
    if (node.type === 'milestone') await api.deleteMilestone(Number(node.key.slice(10)))
    else await api.deleteEvent(Number(node.key.slice(6)))
    await loadAll()
  } catch {
    alert('没有删掉')
  }
}

async function submitLine(): Promise<void> {
  const day = lineEditor.date
  if (!lineEditor.id && lineEditor.after && day <= lineEditor.after) {
    lineEditor.status = '日期必须晚于前一段 ' + lineEditor.after
    return
  }
  if (!lineEditor.id && lineEditor.before && day >= lineEditor.before) {
    lineEditor.status = '日期必须早于后一段 ' + lineEditor.before
    return
  }
  try {
    const body = {
      title: lineEditor.title.trim(),
      category: 'other',
      event_date: lineEditor.date,
      summary: lineEditor.summary.trim() || null,
      emotion: 'unspecified',
      person_ids: [] as number[]
    }
    const response = lineEditor.id ? await api.updateEvent(lineEditor.id, body) : await api.createEvent(body)
    if (!lineEditor.id && response && typeof response.id === 'number') {
      state.selectedStarKey = 'event-' + response.id
    }
    hidePopups()
    await loadAll()
  } catch (error) {
    lineEditor.status = (error as Error).message || '没有保存'
  }
}

async function uploadMedia(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  if (!input.files || !input.files.length) return
  try {
    const result = await api.uploadNodeMedia(uploadKey, input.files)
    const problem = result.errors && result.errors.length ? ' ' + result.errors[0] : ''
    const dupes = result.deduped ? `（${result.deduped} 份之前已收过，直接接上）` : ''
    alert('已记下 ' + result.saved + ' 个图片或视频。' + dupes + problem)
    await loadAll()
  } catch (error) {
    alert((error as Error).message || '没有上传')
  } finally {
    input.value = ''
  }
}

function onDocumentMouseDown(event: MouseEvent): void {
  const target = event.target as HTMLElement | null
  if (!target) return
  if (target.closest('#lineMenu') || target.closest('#lineEditor')) return
  hidePopups()
}

onMounted(async () => {
  await nextTick()
  if (!canvas.value || !tooltip.value) return
  field = new StarField(canvas.value, tooltip.value, {
    onHover: () => undefined,
    onSelect: (node) => {
      state.selectedStarKey = node ? node.key : null
      if (node && !readonly.value) void showMemory(node)
    },
    onStarMenu,
    onLineMenu,
    onEmptyMenu: hidePopups,
    onVertexDrop: (key, x, y) => {
      state.starLayout[key] = { x, y }
      void api.saveStar(key, x, y).catch(() => undefined)
    }
  }, { readonly: readonly.value })
  field.setData(skyData.value)
  field.setSelected(state.selectedStarKey)
  field.start()
  document.addEventListener('mousedown', onDocumentMouseDown)
})

onBeforeUnmount(() => {
  document.removeEventListener('mousedown', onDocumentMouseDown)
  if (field) {
    field.destroy()
    field = null
  }
})

watch(
  skyData,
  (data) => {
    if (!field) return
    field.setData(data)
    field.setSelected(state.selectedStarKey)
  },
  { deep: true }
)

watch(
  () => state.selectedStarKey,
  (key) => {
    if (field) field.setSelected(key)
  }
)

// The header search box posts a star key through the bus; resolving it here
// keeps hit-testing and node order inside the canvas module.
watch(
  () => bus.jumpSeq,
  () => {
    const key = bus.jumpKey
    if (!key) return
    const node = nodesInOrder().find((item) => item.key === key)
    if (!node) return
    state.selectedStarKey = node.key
    if (!readonly.value) void showMemory(node)
  }
)

watch(
  () => bus.memorySeq,
  () => {
    const node = bus.memoryRequest
    if (node && !readonly.value) void showMemory(node)
  }
)
</script>

<template>
  <main id="skyStage">
    <WelcomeCard
      v-if="state.mode === 'app' && state.loaded"
      :dismissed="welcomeDismissed"
      :start-step="state.pendingImport ? 'photos' : 'profile'"
      @done="onWelcomeDone"
    />
    <div id="starrySkyContainer">
      <canvas id="starryCanvas" ref="canvas"></canvas>
      <div id="starTooltip" class="star-tooltip" ref="tooltip"></div>

      <section v-if="memory.visible" id="memorySheet" class="memory-sheet">
        <div class="memory-head">
          <strong>{{ memory.title }}</strong>
          <button v-if="memory.node && memory.node.type !== 'memory'" type="button" @click="editMemory">修改</button>
          <button type="button" @click="memory.visible = false">关闭</button>
        </div>
        <p>{{ memory.text }}</p>
        <div class="memory-media">
          <template v-if="memory.media.length">
            <template v-for="file in memory.media" :key="file.path">
              <video v-if="file.file_type === 'video'" :src="api.mediaUrl(file.path)" controls :title="mediaLabel(file)" />
              <img v-else :src="api.thumbUrl(file.path, 480)" :title="mediaLabel(file)" alt="" @error="onThumbError($event, file.path)">
            </template>
          </template>
          <span v-else class="hint">这段还没有照片或视频。</span>
        </div>
      </section>

      <div v-if="menu.visible" id="lineMenu" class="line-menu" :style="menuStyle">
        <button v-for="(item, index) in menu.items" :key="index" type="button" @click="item.action()">{{ item.label }}</button>
      </div>

      <form v-if="lineEditor.visible" id="lineEditor" class="line-editor" :style="editorStyle" @submit.prevent="submitLine">
        <strong>{{ lineEditor.id ? '编辑这段' : '新增一段' }}</strong>
        <input v-model="lineEditor.title" type="text" placeholder="这段的名字" required>
        <input v-model="lineEditor.date" type="date" required>
        <input v-model="lineEditor.summary" type="text" placeholder="发生了什么">
        <div class="row-actions">
          <button type="submit">保存</button>
          <button type="button" @click="lineEditor.visible = false">取消</button>
        </div>
        <div class="status-msg">{{ lineEditor.status }}</div>
      </form>

      <input ref="uploadInput" type="file" accept="image/*,video/*" multiple hidden @change="uploadMedia">

      <NodeEditor
        v-if="nodeEditor.visible && nodeEditor.node"
        :key="nodeEditor.node.key"
        :node="nodeEditor.node"
        :x="nodeEditor.x"
        :y="nodeEditor.y"
        @close="nodeEditor.visible = false"
        @saved="onNodeSaved"
      />
    </div>

    <div class="sky-caption">
      <div v-if="banner" class="star-detail">{{ banner }}</div>
    </div>
    <div v-if="state.focusPerson && !readonly" class="focus-chip">
      <span>只看：{{ state.focusPerson.name }}</span>
      <button type="button" @click="focusOnPerson(null)">取消</button>
    </div>
    <div v-if="state.mode === 'share' && state.shared" class="share-cta">
      <span>{{ state.shared.owner_name || '某人' }} 的一生轨迹</span>
      <a href="/">我也来记录</a>
    </div>
  </main>
</template>
