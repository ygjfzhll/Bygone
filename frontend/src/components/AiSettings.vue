<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api } from '../lib/api'
import type { AiSettings } from '../lib/types'

const emit = defineEmits<{ close: []; saved: [settings: AiSettings] }>()

interface Preset {
  base_url: string
  model: string
}

const presets = ref<Record<string, Preset>>({
  deepseek: { base_url: 'https://api.deepseek.com/v1', model: 'deepseek-chat' },
  openai: { base_url: 'https://api.openai.com/v1', model: 'gpt-4o-mini' }
})
const provider = ref('deepseek')
const baseUrl = ref('')
const model = ref('')
const apiKey = ref('')
const timeout = ref(30)
const temperature = ref('')
const hasKey = ref(false)
const loading = ref(true)
const saving = ref(false)
const testing = ref(false)
const status = ref('')
const error = ref('')

const KNOWN = ['deepseek', 'openai']

function applyPreset(name: string): void {
  const preset = presets.value[name]
  if (!preset) return
  baseUrl.value = preset.base_url
  model.value = preset.model
}

function onProviderChange(): void {
  applyPreset(provider.value)
}

function load(settings: AiSettings): void {
  presets.value = settings.presets || presets.value
  provider.value = settings.provider || 'deepseek'
  baseUrl.value = settings.base_url || ''
  model.value = settings.model || ''
  timeout.value = settings.timeout || 30
  temperature.value = settings.temperature === '' ? '' : String(settings.temperature)
  hasKey.value = settings.has_key
  apiKey.value = ''
}

onMounted(async () => {
  try {
    load(await api.getAiSettings())
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
})

/** Only send the fields the user actually touched; the key stays put when blank. */
function payload() {
  return {
    provider: provider.value,
    base_url: baseUrl.value.trim(),
    model: model.value.trim(),
    timeout: Number(timeout.value) || 30,
    temperature: temperature.value.trim(),
    ...(apiKey.value.trim() ? { api_key: apiKey.value.trim() } : {})
  }
}

async function test(): Promise<void> {
  if (testing.value) return
  testing.value = true
  status.value = '正在连接…'
  error.value = ''
  try {
    const result = await api.testAi(payload())
    if (result.ok) {
      status.value = `已连通，往返 ${result.latency_ms ?? 0} ms，模型回了「${result.reply || '…'}」`
    } else {
      status.value = ''
      error.value = result.error || '连接失败'
    }
  } catch (err) {
    status.value = ''
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    testing.value = false
  }
}

async function save(): Promise<void> {
  if (saving.value) return
  saving.value = true
  error.value = ''
  try {
    const settings = await api.saveAiSettings(payload())
    emit('saved', settings)
    emit('close')
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    saving.value = false
  }
}

function clearKey(): void {
  apiKey.value = 'clear'
  hasKey.value = false
}
</script>

<template>
  <Teleport to="body">
    <div class="sheet-backdrop" @click.self="emit('close')">
      <section class="ai-dialog ai-settings" role="dialog" aria-label="模型设置">
        <div class="ai-dialog-head">
          <strong>模型设置</strong>
          <span class="ai-dialog-sub">只影响「智能轨迹生成」，密钥只存在这台电脑的 config/config.json</span>
          <button type="button" class="ai-close" aria-label="关闭" @click="emit('close')">×</button>
        </div>

        <p v-if="loading" class="ai-hint">正在读取配置…</p>

        <template v-else>
          <label class="ai-field">
            <span>服务商</span>
            <select v-model="provider" @change="onProviderChange">
              <option value="deepseek">DeepSeek（默认）</option>
              <option value="openai">OpenAI</option>
              <option value="off">关闭（只用本地规则）</option>
              <option value="custom" v-if="!KNOWN.includes(provider)">自定义</option>
            </select>
          </label>

          <div class="ai-pair">
            <label class="ai-field">
              <span>接口地址</span>
              <input v-model="baseUrl" placeholder="https://api.openai.com/v1" />
            </label>
            <label class="ai-field">
              <span>模型</span>
              <input v-model="model" placeholder="gpt-4o-mini" />
            </label>
          </div>

          <label class="ai-field">
            <span>密钥</span>
            <div class="ai-key-row">
              <input
                v-model="apiKey"
                type="password"
                autocomplete="off"
                :placeholder="hasKey ? '已保存，留空则不修改' : 'sk-…'"
              />
              <button v-if="hasKey" type="button" class="ai-mini" @click="clearKey">清除</button>
            </div>
          </label>

          <div class="ai-pair">
            <label class="ai-field">
              <span>超时（秒）</span>
              <input v-model.number="timeout" type="number" min="1" max="300" />
            </label>
            <label class="ai-field">
              <span>温度（留空=0.2，off=不发送）</span>
              <input v-model="temperature" placeholder="0.2" />
            </label>
          </div>

          <p class="ai-hint">
            o1 / o3 / gpt-5 这类推理模型不接受温度，把温度填 off 即可。
          </p>

          <p v-if="status" class="ai-status">{{ status }}</p>
          <p v-if="error" class="ai-error">{{ error }}</p>

          <div class="row-actions ai-settings-actions">
            <button type="button" class="ai-ghost ai-tonal" :disabled="testing" @click="test">
              {{ testing ? '连接中…' : '测试连接' }}
            </button>
            <button type="button" class="ai-primary" :disabled="saving" @click="save">
              {{ saving ? '保存中…' : '保存' }}
            </button>
            <button type="button" class="ai-cancel" @click="emit('close')">取消</button>
          </div>
        </template>
      </section>
    </div>
  </Teleport>
</template>
