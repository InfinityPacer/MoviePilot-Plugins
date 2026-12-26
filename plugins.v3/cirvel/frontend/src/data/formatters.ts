/** 将数值按指定小数位格式化并去掉末尾多余的零。 */
export function formatTrimmedNumber(value: number, decimals: number): string {
  if (!Number.isFinite(value)) return '0'
  if (decimals <= 0) return Math.round(value).toString()
  return Number(value.toFixed(decimals)).toString()
}

/** 将字节数格式化为简洁可读的大小文本：GB/MB 统一一位小数（满百取整），TB 保留两位以区分精度。 */
export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes) || bytes < 0) return ''
  if (bytes < 1024) return `${Math.round(bytes)} B`
  const units = ['KB', 'MB', 'GB', 'TB', 'PB']
  let value = bytes / 1024
  let idx = 0
  while (value >= 1024 && idx < units.length - 1) {
    value /= 1024
    idx += 1
  }
  const decimals = value >= 100 ? 0 : idx >= 3 ? 2 : 1
  const fixed = formatTrimmedNumber(value, decimals)
  return `${fixed} ${units[idx]}`
}

/** 将字节数拆分为数值与单位，供首屏数字滚动动画与排版使用。 */
export function splitBytesValue(bytes: number): { value: number; unit: string; decimals: number } {
  if (!Number.isFinite(bytes) || bytes <= 0) return { value: 0, unit: 'GB', decimals: 0 }
  if (bytes < 1024) return { value: Math.round(bytes), unit: 'B', decimals: 0 }
  const units = ['KB', 'MB', 'GB', 'TB', 'PB']
  let value = bytes / 1024
  let idx = 0
  while (value >= 1024 && idx < units.length - 1) {
    value /= 1024
    idx += 1
  }
  const decimals = value >= 100 ? 0 : idx >= 3 ? 2 : 1
  return { value, unit: units[idx], decimals }
}

function pad2(num: number): string {
  return String(num).padStart(2, '0')
}

function startOfLocalDay(date: Date): number {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime()
}

/** 格式化 Unix 秒级时间戳为时钟时间（HH:mm）。 */
export function formatClockTime(tsSeconds: number): string {
  const date = new Date(tsSeconds * 1000)
  return `${pad2(date.getHours())}:${pad2(date.getMinutes())}`
}

/** 将 Unix 秒级时间戳归类到「今天」「昨天」或具体日期分组。 */
export function formatDayGroup(tsSeconds: number, nowMs = Date.now()): string {
  const target = new Date(tsSeconds * 1000)
  const now = new Date(nowMs)
  const diffDays = Math.round((startOfLocalDay(now) - startOfLocalDay(target)) / 86400000)
  if (diffDays <= 0) return '今天'
  if (diffDays === 1) return '昨天'
  if (target.getFullYear() === now.getFullYear()) {
    return `${target.getMonth() + 1} 月 ${target.getDate()} 日`
  }
  return `${target.getFullYear()} 年 ${target.getMonth() + 1} 月 ${target.getDate()} 日`
}

/** 将 Unix 秒级时间戳格式化为简明相对时间，用于连接条与待办行。 */
export function formatRelativeTime(tsSeconds: number, nowMs = Date.now()): string {
  const diffSec = Math.max(0, Math.floor(nowMs / 1000 - tsSeconds))
  if (diffSec < 60) return '刚刚'
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)} 分钟前`
  if (diffSec < 21600) return `${Math.floor(diffSec / 3600)} 小时前`
  const day = formatDayGroup(tsSeconds, nowMs)
  if (day === '今天') return `今天 ${formatClockTime(tsSeconds)}`
  if (day === '昨天') return `昨天 ${formatClockTime(tsSeconds)}`
  return day
}

/** 规范拼接「最近消息时间 + 有消息」，数字结尾时补半角空格避免「昨天 23:55有消息」粘连。 */
export function formatLastMessageText(relative: string | undefined): string {
  if (!relative) return ''
  const needsSpace = /[0-9A-Za-z]$/.test(relative)
  return needsSpace ? `${relative} 有消息` : `${relative}有消息`
}

export type MediaImageVariant = 'stage' | 'card' | 'poster'

const TMDB_SIZE_BY_VARIANT: Record<MediaImageVariant, string> = {
  stage: 'w1280',
  card: 'w500',
  poster: 'w300',
}

/** 按展示槽位把 TMDB 图片地址转换为对应尺寸，其余地址保持原样。 */
export function optimizeTmdbImageUrl(
  rawUrl: string | null | undefined,
  variant: MediaImageVariant = 'poster',
): string | undefined {
  if (!rawUrl || typeof rawUrl !== 'string') return undefined
  const trimmed = rawUrl.trim()
  if (!trimmed) return undefined
  const targetSize = TMDB_SIZE_BY_VARIANT[variant]
  return trimmed.replace(
    /^(https?:\/\/image\.tmdb\.org\/t\/p\/)(?:original|w1280|w780|w500|w342|w300|w185)(\/[^?\s]+)$/i,
    `$1${targetSize}$2`,
  )
}

/** 兼容旧调用名称，默认返回竖版小图地址。 */
export function optimizePosterUrl(rawUrl: string | null | undefined): string | undefined {
  return optimizeTmdbImageUrl(rawUrl, 'poster')
}

/**
 * 对齐宿主 getDisplayImageUrl 策略：
 * - 宿主开启「全局图片缓存」时优先走 `/api/v1/system/cache/image`，失败退回直连；
 * - 宿主未开启时优先直连 TMDB，直连不通时自动退回 `/api/v1/system/cache/image`（豆瓣等受限域走 `/api/v1/system/img/0`）。
 */
export function formatProxiedMediaUrl(
  rawUrl: string | null | undefined,
  variant: MediaImageVariant,
  useGlobalImageCache = false,
): { primary?: string; fallback?: string } {
  const direct = optimizeTmdbImageUrl(rawUrl, variant)
  if (!direct) return {}
  if (!/^https?:\/\//i.test(direct)) {
    return { primary: direct }
  }
  if (direct.includes('doubanio.com')) {
    return {
      primary: `/api/v1/system/img/0?imgurl=${encodeURIComponent(direct)}&cache=true`,
      fallback: direct,
    }
  }
  const hostCached = `/api/v1/system/cache/image?url=${encodeURIComponent(direct)}`
  if (useGlobalImageCache) {
    return {
      primary: hostCached,
      fallback: direct,
    }
  }
  return {
    primary: direct,
    fallback: hostCached,
  }
}

/** 补齐完整中文句子的结尾句号，已有终止标点时保持原样。 */
export function ensureSentencePeriod(text: string): string {
  const trimmed = text.trim()
  if (!trimmed) return ''
  if (/[。！？.!?]$/.test(trimmed)) return trimmed
  return `${trimmed}。`
}

/** 从异常对象中提取面向用户的可读错误原因，优先使用后端返回的 message/detail。 */
export function extractErrorMessage(error: unknown, fallback: string): string {
  if (error && typeof error === 'object') {
    const record = error as {
      message?: unknown
      payload?: Record<string, unknown>
      response?: { data?: Record<string, unknown> }
    }
    const payload = record.payload ?? record.response?.data
    if (payload && typeof payload === 'object') {
      for (const key of ['message', 'detail']) {
        const val = payload[key]
        if (typeof val === 'string' && val.trim()) return val.trim()
      }
    }
    if (typeof record.message === 'string' && record.message.trim()) {
      return record.message.trim()
    }
  }
  return fallback
}
