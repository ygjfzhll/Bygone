/**
 * Chunked upload client.
 *
 * Why chunked rather than one POST: a phone video can be 200 MB, and a single
 * request that dies at 99% forces the whole file again. Here a failure costs
 * one 4 MB part.
 *
 * The digest is what makes repeat uploads free: the same photo picked twice —
 * or once before and once after a restore — comes back as `status: "instant"`
 * instead of travelling the network again. Computing it costs one read of the
 * file, which is cheap next to uploading it. Files above HASH_LIMIT_MB skip the
 * client-side digest (the server still hashes them at merge time and still
 * dedupes), because hashing a 2 GB video in the browser means holding it in
 * memory or doing many passes, and the win is not worth that.
 */

export type UploadPhase = 'queued' | 'hashing' | 'uploading' | 'finishing' | 'done' | 'skipped' | 'failed'

export interface UploadItem {
  /** Local id, unique per selection. */
  id: string
  file: File
  name: string
  size: number
  phase: UploadPhase
  /** Bytes of all parts the server has accepted. */
  sent: number
  /** 0..1, or null while the size is unknown. */
  progress: number | null
  message: string
  /** Server session id; kept so a retry can resume instead of restarting. */
  uploadId: string
  /** Server-side path once done; used to show a thumbnail right away. */
  assetPath: string
  sha256: string
  /** Set from the server's reply: did this file go to a cloud bucket? */
  ossQueued?: boolean
  ossConfigured?: boolean
}

export interface UploadTotals {
  total: number
  done: number
  skipped: number
  failed: number
  bytes: number
  sent: number
  /** Files the server actually handed to its cloud uploader. */
  ossQueued: number
  /**
   * Whether this install has a cloud bucket configured at all, or `null` before
   * the server has said. Kept separate from `ossQueued` because "nothing went to
   * the cloud" has two very different causes — no bucket configured, or a bucket
   * that rejected every file — and only the first is normal.
   */
  ossConfigured: boolean | null
}

export interface UploadHooks {
  /** Called after every state change of an item. */
  onChange?: (item: UploadItem) => void
  /** Called when the whole queue settles. */
  onSettled?: (totals: UploadTotals) => void
}

const PART_CONCURRENCY = 3
const HASH_LIMIT_MB = 256
const MAX_RETRY = 3
const RESUME_KEY = 'bygone.uploads'

export function formatBytes(value: number): string {
  if (!value || value < 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let index = 0
  let size = value
  while (size >= 1024 && index < units.length - 1) {
    size /= 1024
    index += 1
  }
  return (index === 0 ? String(Math.round(size)) : size.toFixed(size >= 10 ? 0 : 1)) + ' ' + units[index]
}

function makeId(): string {
  return 'u' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8)
}

/**
 * Streamed SHA-256. SubtleCrypto has no incremental API, so the file is read in
 * 8 MB slices and fed to a rolling hash — except that is not available either,
 * so for files up to HASH_LIMIT_MB the whole buffer is read once and digested.
 * Beyond that the digest is skipped and the server decides.
 */
async function digestFile(file: File): Promise<string> {
  const limit = HASH_LIMIT_MB * 1024 * 1024
  if (file.size > limit || typeof crypto === 'undefined' || !crypto.subtle) return ''
  const buffer = await file.arrayBuffer()
  const hash = await crypto.subtle.digest('SHA-256', buffer)
  return Array.from(new Uint8Array(hash))
    .map((byte) => byte.toString(16).padStart(2, '0'))
    .join('')
}

interface InitReply {
  status: 'pending' | 'instant'
  upload_id?: string
  part_bytes?: number
  parts_expected?: number
  asset_path?: string
  reason?: string
}

interface StateReply {
  upload_id?: string
  status?: string
  parts_received?: number[]
  parts_expected?: number
  size?: number
  filename?: string
  message?: string
}

interface CompleteReply {
  status: string
  asset_path?: string
  size?: number
  deduped?: boolean
  message?: string
  /** True when the server actually handed this file to its cloud uploader. */
  oss_queued?: boolean
  /** Whether this install has a cloud bucket configured at all. */
  oss_configured?: boolean
}

function json<T>(payload: string): T {
  try {
    return JSON.parse(payload) as T
  } catch {
    return {} as T
  }
}

async function call<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init)
  const text = await response.text()
  if (!response.ok) {
    const body = json<{ detail?: unknown }>(text)
    const detail = typeof body.detail === 'string' ? body.detail : text || response.statusText
    throw new Error(detail || '请求失败')
  }
  return json<T>(text)
}

/** Remember enough to resume a session after a refresh or a crash. */
function remember(name: string, size: number, uploadId: string): void {
  try {
    const saved = JSON.parse(localStorage.getItem(RESUME_KEY) || '{}') as Record<string, string>
    saved[name + '|' + size] = uploadId
    localStorage.setItem(RESUME_KEY, JSON.stringify(saved))
  } catch {
    // localStorage can be full or blocked; resuming is a bonus, not a promise.
  }
}

function recall(name: string, size: number): string {
  try {
    const saved = JSON.parse(localStorage.getItem(RESUME_KEY) || '{}') as Record<string, string>
    return saved[name + '|' + size] || ''
  } catch {
    return ''
  }
}

function forget(name: string, size: number): void {
  try {
    const saved = JSON.parse(localStorage.getItem(RESUME_KEY) || '{}') as Record<string, string>
    delete saved[name + '|' + size]
    localStorage.setItem(RESUME_KEY, JSON.stringify(saved))
  } catch {
    /* nothing to do */
  }
}

async function sleep(ms: number): Promise<void> {
  await new Promise((resolve) => window.setTimeout(resolve, ms))
}

/**
 * Upload one file end to end. Resolves once the file is stored, or once every
 * retry is exhausted — it never throws, so a queue keeps moving past a bad file
 * and the caller reads the outcome off the item.
 */
export async function uploadOne(
  item: UploadItem,
  nodeKey: string | null,
  hooks: UploadHooks = {},
  signal?: AbortSignal
): Promise<UploadItem> {
  const emit = (): void => hooks.onChange?.(item)

  const fail = (message: string): UploadItem => {
    item.phase = 'failed'
    item.message = message
    emit()
    return item
  }

  try {
    if (!item.sha256) {
      item.phase = 'hashing'
      item.message = '正在计算校验和…'
      emit()
      item.sha256 = await digestFile(item.file)
    }
    if (signal?.aborted) return fail('已取消')

    let init: InitReply
    // Reset per attempt: these come off the server's reply, and a resumed file
    // that never reaches `complete` must not keep a stale "went to the cloud".
    item.ossQueued = false
    item.ossConfigured = undefined
    const resumeId = recall(item.file.name, item.file.size)
    if (resumeId) {
      // A previous attempt may have left parts on the server; ask before
      // starting over, which is the whole point of chunking.
      try {
        const state = await call<StateReply>('/api/uploads/' + encodeURIComponent(resumeId))
        if (state.status === 'pending' && Number(state.size) === item.file.size) {
          init = {
            status: 'pending',
            upload_id: resumeId,
            part_bytes: Math.max(1, Math.floor(item.file.size / Math.max(1, Number(state.parts_expected) || 1))),
            parts_expected: Number(state.parts_expected) || 1
          }
          item.uploadId = resumeId
          item.message = '接着上次继续…'
          emit()
        } else {
          forget(item.file.name, item.file.size)
          init = await openSession(item, nodeKey)
        }
      } catch {
        forget(item.file.name, item.file.size)
        init = await openSession(item, nodeKey)
      }
    } else {
      init = await openSession(item, nodeKey)
    }

    if (init.status === 'instant') {
      item.phase = 'skipped'
      item.sent = item.size
      item.progress = 1
      item.assetPath = init.asset_path || ''
      item.message = '这份文件之前已经收过，直接接上了'
      emit()
      return item
    }

    const uploadId = String(init.upload_id || '')
    const partBytes = Math.max(1, Number(init.part_bytes) || 4 * 1024 * 1024)
    const expected = Math.max(1, Number(init.parts_expected) || 1)
    item.uploadId = uploadId
    if (init.status === 'pending') remember(item.file.name, item.file.size, uploadId)

    // Which parts are already up there? Only matters when resuming.
    const have = new Set<number>()
    if (item.message.startsWith('接着上次')) {
      try {
        const state = await call<StateReply>('/api/uploads/' + encodeURIComponent(uploadId))
        for (const index of state.parts_received || []) have.add(index)
      } catch {
        /* a stale answer just means we resend everything */
      }
    }

    item.phase = 'uploading'
    item.message = '上传中…'
    emit()

    let cursor = 0
    const failures: string[] = []
    const worker = async (): Promise<void> => {
      while (cursor < expected) {
        const index = cursor
        cursor += 1
        const number = index + 1
        if (have.has(number)) {
          item.sent += partSize(index)
          item.progress = Math.min(1, item.sent / item.file.size)
          emit()
          continue
        }
        const start = index * partBytes
        const blob = item.file.slice(start, start + partBytes)
        let attempt = 0
        for (;;) {
          if (signal?.aborted) {
            failures.push('已取消')
            return
          }
          try {
            await call('/api/uploads/' + encodeURIComponent(uploadId) + '/parts/' + number, {
              method: 'PUT',
              headers: { 'Content-Type': 'application/octet-stream' },
              body: blob,
              signal
            })
            item.sent += blob.size
            item.progress = item.file.size ? Math.min(1, item.sent / item.file.size) : null
            item.message = `上传中 ${Math.round((item.progress || 0) * 100)}%`
            emit()
            break
          } catch (error) {
            attempt += 1
            if (attempt > MAX_RETRY) {
              failures.push((error as Error).message || String(error))
              return
            }
            // Exponential back-off: a flaky phone link usually recovers, and
            // hammering it immediately is what turns a hiccup into a failure.
            await sleep(400 * 2 ** (attempt - 1))
          }
        }
      }
    }

    const partSize = (index: number): number =>
      Math.max(0, Math.min(partBytes, item.file.size - index * partBytes))

    await Promise.all(Array.from({ length: Math.min(PART_CONCURRENCY, expected) }, worker))
    if (signal?.aborted) return fail('已取消')
    if (failures.length) return fail(failures[0])

    item.phase = 'finishing'
    item.message = '正在校验并归档…'
    emit()
    const done = await call<CompleteReply>('/api/uploads/' + encodeURIComponent(uploadId) + '/complete', {
      method: 'POST'
    })
    forget(item.file.name, item.file.size)
    if (done.status !== 'done' && done.status !== 'instant') {
      return fail(done.message || '服务器没有收下这份文件')
    }
    item.phase = 'done'
    item.progress = 1
    item.sent = Number(done.size) || item.file.size
    item.assetPath = done.asset_path || ''
    // `oss_queued` is the server saying whether this file is on its way to a
    // cloud bucket. On a local-only install — the default — it is false, and
    // claiming otherwise would be the exact lie that sent someone hunting
    // through their bucket for a photo that never left this disk.
    item.ossQueued = Boolean(done.oss_queued)
    if (typeof done.oss_configured === 'boolean') item.ossConfigured = done.oss_configured
    item.message = done.deduped ? '收下了（和已有的一份相同，没有重复占空间）' : '收下了'
    emit()
    return item
  } catch (error) {
    return fail((error as Error).message || String(error))
  }
}

async function openSession(item: UploadItem, nodeKey: string | null): Promise<InitReply> {
  return call<InitReply>('/api/uploads', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      filename: item.file.name,
      size: item.file.size,
      sha256: item.sha256 || null,
      node_key: nodeKey
    })
  })
}

/** Build a queue entry. `id` is local; the server id arrives with the session. */
export function makeItem(file: File): UploadItem {
  return {
    id: makeId(),
    file,
    name: file.name,
    size: file.size,
    phase: 'queued',
    sent: 0,
    progress: 0,
    message: '排队中',
    uploadId: '',
    assetPath: '',
    sha256: ''
  }
}

export function totalsOf(items: UploadItem[]): UploadTotals {
  const totals: UploadTotals = {
    total: items.length,
    done: 0,
    skipped: 0,
    failed: 0,
    bytes: 0,
    sent: 0,
    ossQueued: items.reduce((acc, item) => acc + (item.ossQueued ? 1 : 0), 0),
    // Any item the server answered for tells us which world we are in; they all
    // come from the same install, so the last one is as good as the first.
    ossConfigured: items.reduce<boolean | null>(
      (acc, item) => (typeof item.ossConfigured === 'boolean' ? item.ossConfigured : acc),
      null
    )
  }
  for (const item of items) {
    if (item.phase === 'done') totals.done += 1
    else if (item.phase === 'skipped') totals.skipped += 1
    else if (item.phase === 'failed') totals.failed += 1
    totals.bytes += item.size
    totals.sent += item.sent
  }
  return totals
}

/**
 * Run a queue with bounded file-level concurrency. Two files at a time: enough
 * to keep the pipe busy, few enough that a phone on 4G does not stall every
 * part at once.
 */
export async function runQueue(
  items: UploadItem[],
  nodeKey: string | null,
  hooks: UploadHooks = {},
  concurrency = 2,
  signal?: AbortSignal
): Promise<UploadTotals> {
  let cursor = 0
  const worker = async (): Promise<void> => {
    while (cursor < items.length) {
      const index = cursor
      cursor += 1
      await uploadOne(items[index], nodeKey, hooks, signal)
    }
  }
  await Promise.all(Array.from({ length: Math.max(1, Math.min(concurrency, items.length || 1)) }, worker))
  const totals = totalsOf(items)
  hooks.onSettled?.(totals)
  return totals
}
