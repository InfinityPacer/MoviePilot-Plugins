import type { ApiResponse } from '@/host'
import { loadImage, PACK_LOAD_TIMEOUT_MS } from '@/loading'
import { validatePack, type SpritePack } from '@/sprites/schema'

export interface PackApiPayload {
  pack: unknown
  sheet_src?: string
  sheet_revision?: string
  sheet_transport?: 'inline' | 'endpoint'
}

export interface ResolvedPackSheet {
  pack: SpritePack
  source: string
  revision: string
  viaEndpoint: boolean
  reused: boolean
}

const ASSET_BASE = import.meta.url

function trimTrailingSlashes(value: string): string {
  let end = value.length
  while (end > 0 && value[end - 1] === '/') end -= 1
  return value.slice(0, end)
}

/** 推导当前运行时可用的 MoviePilot API 前缀，兼容反向代理子路径与 App 虚拟源。 */
export function pluginApiBase(base: string = ASSET_BASE): string {
  try {
    const url = new URL(base)
    const marker = '/plugin/file/'
    const markerIndex = url.pathname.toLowerCase().indexOf(marker)
    if (markerIndex >= 0) {
      return trimTrailingSlashes(new URL(url.pathname.slice(0, markerIndex) || '/api/v1', url).href)
    }
    if (url.pathname.startsWith('/plugin-remote/')) {
      return trimTrailingSlashes(new URL('/api/v1', url).href)
    }
  } catch {
    // 非 URL 环境下回退到同源默认 API 前缀。
  }
  return '/api/v1'
}

/** 构造素材包精灵图二进制读取地址，附带修订号以启用版本化强缓存。 */
export function pluginSheetUrl(instanceId: string, key: string, revision: string, base: string = ASSET_BASE): string {
  const query = `key=${encodeURIComponent(key)}&v=${encodeURIComponent(revision)}`
  return `${pluginApiBase(base)}/plugin/${encodeURIComponent(instanceId)}/pack/sheet?${query}`
}

/** 构造 `/pack` 请求路径；渲染读取默认走 `sheet_mode=url`，避免把数 MB Base64 塞进 JSON。 */
export function buildPackRequestPath(
  instanceId: string,
  key: string,
  options: { knownSheet?: string; sheetMode?: 'url' | 'inline' } = {},
): string {
  const params = [`key=${encodeURIComponent(key)}`]
  if (options.knownSheet) params.push(`known_sheet=${encodeURIComponent(options.knownSheet)}`)
  if (options.sheetMode === 'url') params.push('sheet_mode=url')
  return `plugin/${instanceId}/pack?${params.join('&')}`
}

/** 校验 `/pack` 响应并解析精灵图地址（直接地址、缓存复用或二进制端点）。 */
export function resolvePackResponse(
  response: ApiResponse<PackApiPayload> | null | undefined,
  options: {
    instanceId: string
    key: string
    knownRevision?: string
    cachedSource?: string
    base?: string
  },
): ResolvedPackSheet {
  const { pack } = validatePack(response?.data?.pack)
  const revision = typeof response?.data?.sheet_revision === 'string' ? response.data.sheet_revision : ''
  const returnedSource = typeof response?.data?.sheet_src === 'string' ? response.data.sheet_src : ''
  const transport = response?.data?.sheet_transport
  const canReuse = !!options.knownRevision && !!revision && revision === options.knownRevision && !!options.cachedSource

  if (!response?.success || !pack) throw new Error(response?.message || 'invalid pack')
  if (returnedSource) {
    return { pack, source: returnedSource, revision, viaEndpoint: false, reused: false }
  }
  if (canReuse) {
    return { pack, source: options.cachedSource!, revision, viaEndpoint: false, reused: true }
  }
  if (transport === 'endpoint' && revision) {
    return {
      pack,
      source: pluginSheetUrl(options.instanceId, options.key, revision, options.base),
      revision,
      viaEndpoint: true,
      reused: false,
    }
  }
  throw new Error(response?.message || 'invalid pack')
}

/** 加载精灵图；二进制端点不可用时自动回退一次内联 data URL 读取。 */
export async function loadPackSheetImage(
  resolved: ResolvedPackSheet,
  options: {
    instanceId: string
    key: string
    signal: AbortSignal
    timeout?: number
    fetchInline: () => Promise<ApiResponse<PackApiPayload> | null | undefined>
  },
): Promise<{ source: string; revision: string; dimensions: { width: number; height: number } }> {
  const timeout = options.timeout ?? PACK_LOAD_TIMEOUT_MS
  try {
    const dimensions = await loadImage(resolved.source, options.signal, timeout)
    return { source: resolved.source, revision: resolved.revision, dimensions }
  } catch (error) {
    if (!resolved.viaEndpoint || options.signal.aborted) throw error
    const fallbackResponse = await options.fetchInline()
    const inline = resolvePackResponse(fallbackResponse, {
      instanceId: options.instanceId,
      key: options.key,
    })
    if (!inline.source || inline.viaEndpoint) throw error
    const dimensions = await loadImage(inline.source, options.signal, timeout)
    return { source: inline.source, revision: inline.revision, dimensions }
  }
}
