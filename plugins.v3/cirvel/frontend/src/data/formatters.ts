export type MediaImageVariant = 'stage' | 'card' | 'poster'

const UNITS = ['KB', 'MB', 'GB', 'TB', 'PB'] as const
const TMDB_SIZE: Record<MediaImageVariant, string> = { stage: 'w1280', card: 'w500', poster: 'w300' }

export function formatTrimmedNumber(value: number, decimals: number): string {
  if (!Number.isFinite(value)) return '0'
  return decimals <= 0 ? Math.round(value).toString() : Number(value.toFixed(decimals)).toString()
}

export function splitBytesValue(bytes: number): { value: number; unit: string; decimals: number } {
  if (!Number.isFinite(bytes) || bytes <= 0) return { value: 0, unit: 'GB', decimals: 0 }
  if (bytes < 1024) return { value: Math.round(bytes), unit: 'B', decimals: 0 }
  let value = bytes / 1024
  let idx = 0
  while (value >= 1024 && idx < UNITS.length - 1) {
    value /= 1024
    idx += 1
  }
  return { value, unit: UNITS[idx], decimals: value >= 100 ? 0 : idx >= 3 ? 2 : 1 }
}

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes) || bytes < 0) return ''
  if (bytes < 1024) return `${Math.round(bytes)} B`
  const { value, unit, decimals } = splitBytesValue(bytes)
  return `${formatTrimmedNumber(value, decimals)} ${unit}`
}

const pad2 = (n: number) => String(n).padStart(2, '0')
const startOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()

export function formatClockTime(tsSeconds: number): string {
  const d = new Date(tsSeconds * 1000)
  return `${pad2(d.getHours())}:${pad2(d.getMinutes())}`
}

export function formatDayGroup(tsSeconds: number, nowMs = Date.now()): string {
  const target = new Date(tsSeconds * 1000)
  const now = new Date(nowMs)
  const diffDays = Math.round((startOfDay(now) - startOfDay(target)) / 86400000)
  if (diffDays <= 0) return '今天'
  if (diffDays === 1) return '昨天'
  return target.getFullYear() === now.getFullYear()
    ? `${target.getMonth() + 1} 月 ${target.getDate()} 日`
    : `${target.getFullYear()} 年 ${target.getMonth() + 1} 月 ${target.getDate()} 日`
}

export function formatRelativeTime(tsSeconds: number, nowMs = Date.now()): string {
  const diffSec = Math.max(0, Math.floor(nowMs / 1000 - tsSeconds))
  if (diffSec < 60) return '刚刚'
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)} 分钟前`
  if (diffSec < 21600) return `${Math.floor(diffSec / 3600)} 小时前`
  const day = formatDayGroup(tsSeconds, nowMs)
  return day === '今天' || day === '昨天' ? `${day} ${formatClockTime(tsSeconds)}` : day
}

export function formatLastMessageText(relative: string | undefined): string {
  if (!relative) return ''
  return /[0-9A-Za-z]$/.test(relative) ? `${relative} 有消息` : `${relative}有消息`
}

export function optimizeTmdbImageUrl(
  rawUrl: string | null | undefined,
  variant: MediaImageVariant = 'poster',
): string | undefined {
  const trimmed = typeof rawUrl === 'string' ? rawUrl.trim() : ''
  if (!trimmed) return undefined
  return trimmed.replace(
    /^(https?:\/\/image\.tmdb\.org\/t\/p\/)(?:original|w1280|w780|w500|w342|w300|w185)(\/[^?\s]+)$/i,
    `$1${TMDB_SIZE[variant]}$2`,
  )
}

export function formatProxiedMediaUrl(
  rawUrl: string | null | undefined,
  variant: MediaImageVariant,
  useGlobalImageCache = false,
): { primary?: string; fallback?: string } {
  const direct = optimizeTmdbImageUrl(rawUrl, variant)
  if (!direct) return {}
  if (!/^https?:\/\//i.test(direct)) return { primary: direct }
  if (direct.includes('doubanio.com')) {
    return { primary: `/api/v1/system/img/0?imgurl=${encodeURIComponent(direct)}&cache=true`, fallback: direct }
  }
  const cached = `/api/v1/system/cache/image?url=${encodeURIComponent(direct)}`
  return useGlobalImageCache ? { primary: cached, fallback: direct } : { primary: direct, fallback: cached }
}

export function buildCollageKey(id: string, posters?: readonly { primary: string; fallback?: string }[]): string {
  if (!posters?.length) return id
  return `${id}:${posters
    .slice(0, 4)
    .map(p => `${p.primary}|${p.fallback ?? ''}`)
    .join(',')}`
}

export function ensureSentencePeriod(text: string): string {
  const trimmed = text.trim()
  return !trimmed || /[。！？.!?]$/.test(trimmed) ? trimmed : `${trimmed}。`
}

export function extractErrorInfo(
  error: unknown,
  fallback: string,
): { message: string; status?: number; code?: string } {
  if (!error || typeof error !== 'object') return { message: fallback }
  const rec = error as {
    status?: unknown
    message?: unknown
    payload?: Record<string, unknown>
    response?: { status?: unknown; data?: Record<string, unknown> }
  }
  const st = rec.response?.status ?? rec.status
  const status = typeof st === 'number' && Number.isFinite(st) ? st : undefined
  const payload = rec.payload ?? rec.response?.data
  const code = payload && typeof payload.error === 'string' ? payload.error.trim() || undefined : undefined
  if (payload && typeof payload === 'object') {
    for (const key of ['message', 'detail']) {
      if (typeof payload[key] === 'string' && payload[key].trim()) return { message: payload[key].trim(), status, code }
    }
  }
  if (typeof rec.message === 'string' && rec.message.trim()) return { message: rec.message.trim(), status, code }
  return { message: fallback, status, code }
}
