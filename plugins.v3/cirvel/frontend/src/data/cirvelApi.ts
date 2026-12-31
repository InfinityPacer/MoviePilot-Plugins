import { extractErrorInfo } from '@/data/formatters'
import type {
  ApiEnvelope,
  CirvelPluginConfig,
  CirvelStatusData,
  CloudMappingCandidatesData,
  CloudMappingPreviewData,
  CloudMappingPreviewRequest,
  DownloaderStatusItem,
  HostPluginApi,
  ReleaseConfirmRequest,
  ReleaseKeepLocalRequest,
  ReleaseLocalStatus,
  ReleasePreviewResponse,
  ReleaseSearchItem,
} from '@/types/cirvel'

export type CirvelApiResult<T> =
  | { ok: true; data: T; message: string }
  | { ok: false; data: T | null; message: string; status?: number; code?: string }

const SILENT_OPTIONS = { feedback: 'silent' } as const
const STATUS_SYNC_EVENT = 'cirvel:status-changed'

function isEnvelope(value: unknown): value is ApiEnvelope<unknown> {
  return Boolean(
    value &&
    typeof value === 'object' &&
    !Array.isArray(value) &&
    typeof (value as Record<string, unknown>).success === 'boolean' &&
    'data' in value,
  )
}

function unwrapEnvelope<T>(raw: unknown, fallbackError: string): CirvelApiResult<T> {
  if (isEnvelope(raw)) {
    const message = typeof raw.message === 'string' ? raw.message.trim() : ''
    if (raw.success) return { ok: true, data: raw.data as T, message }
    const extra = raw as unknown as Record<string, unknown>
    return {
      ok: false,
      data: (raw.data as T) ?? null,
      message: message || fallbackError,
      status: typeof extra.status === 'number' ? extra.status : undefined,
      code: typeof extra.error === 'string' ? extra.error.trim() : undefined,
    }
  }
  if (raw !== null && raw !== undefined) return { ok: true, data: raw as T, message: '' }
  return { ok: false, data: null, message: fallbackError }
}

/** 封装 Cirvel 插件真实后端接口调用，复用宿主认证与实例路径。 */
export function createCirvelApi(getApi: () => HostPluginApi | null, getPluginId: () => string) {
  const base = () => `plugin/${getPluginId()}`

  async function request<T>(
    method: 'get' | 'post' | 'put',
    path: string,
    fallback: string,
    bodyOrParams?: unknown,
    preserveEmptyKeys?: readonly string[],
  ): Promise<CirvelApiResult<T>> {
    const api = getApi()
    const fn = api?.[method]
    if (!fn) return { ok: false, data: null, message: '暂时无法连接插件服务' }
    try {
      let raw: unknown
      if (method === 'get') {
        const clean: Record<string, string | string[]> = {}
        let hasArrayParam = false
        if (bodyOrParams && typeof bodyOrParams === 'object') {
          for (const [k, v] of Object.entries(bodyOrParams as Record<string, unknown>)) {
            if (Array.isArray(v)) {
              const items = v.map(item => String(item).trim()).filter(Boolean)
              if (items.length > 0) {
                clean[k] = items
                hasArrayParam = true
              } else if (preserveEmptyKeys?.includes(k)) {
                clean[k] = ''
              }
            } else if (v !== undefined && (v !== '' || preserveEmptyKeys?.includes(k))) {
              clean[k] = String(v)
            }
          }
        }
        raw = await api.get!(
          path,
          Object.keys(clean).length
            ? {
                ...SILENT_OPTIONS,
                params: clean,
                ...(hasArrayParam ? { paramsSerializer: { indexes: null } } : {}),
              }
            : SILENT_OPTIONS,
        )
      } else {
        raw = await api[method]!(path, bodyOrParams, SILENT_OPTIONS)
      }
      return unwrapEnvelope<T>(raw, fallback)
    } catch (error) {
      const info = extractErrorInfo(error, fallback)
      return { ok: false, data: null, message: info.message, status: info.status, code: info.code }
    }
  }

  return {
    getStatus: () => request<CirvelStatusData>('get', `${base()}/status`, '读取插件状态失败，请稍后重试'),
    refreshStatus: () => request<CirvelStatusData>('post', `${base()}/refresh`, '刷新插件状态失败，请稍后重试', {}),
    regenerateKey: () => request<CirvelStatusData>('post', `${base()}/key/regenerate`, '更换密钥失败，请稍后重试', {}),
    retryTask: (taskId: string) =>
      request<CirvelStatusData>('post', `${base()}/tasks/retry`, '安排重试失败，请稍后重试', { task_id: taskId }),
    ignoreTask: (taskId: string) =>
      request<CirvelStatusData>('post', `${base()}/tasks/ignore`, '忽略该项失败，请稍后重试', { task_id: taskId }),
    getCloudMappingCandidates: (params?: {
      plex_server?: string
      plex_section_id?: string
      plex_parent?: string
      storage?: string
      cloud_parent?: string
    }) =>
      request<CloudMappingCandidatesData>(
        'get',
        `${base()}/cloud-mappings/candidates`,
        '读取可选目录失败，请稍后重试',
        params,
      ),
    previewCloudMapping: (body: CloudMappingPreviewRequest) =>
      request<CloudMappingPreviewData>(
        'post',
        `${base()}/cloud-mappings/preview`,
        '试算目录对应失败，请稍后重试',
        body,
      ),
    getReleasePreview: (params?: {
      min_seeding_days?: number
      protected_tags?: string
      include_unseeded?: boolean
      skip_favorites?: boolean
      skip_collections?: string[]
      cursor?: string
      limit?: number
    }) =>
      request<ReleasePreviewResponse>('get', `${base()}/release/preview`, '读取释放清单失败，请稍后重试', params, [
        'protected_tags',
        'skip_collections',
      ]),
    searchReleaseLocal: (params: { q: string; limit?: number }) =>
      request<ReleaseSearchItem[]>('get', `${base()}/release/search`, '搜索本地媒体库失败，请稍后重试', {
        q: params.q,
        limit: params.limit ?? 20,
      }),
    confirmReleaseLocal: (body: ReleaseConfirmRequest) =>
      request<ReleaseLocalStatus>('post', `${base()}/release/confirm`, '确认释放本地失败，请稍后重试', body),
    keepReleaseLocal: (body: ReleaseKeepLocalRequest) =>
      request<ReleaseLocalStatus>('post', `${base()}/release/keep`, '设为保留本地失败，请稍后重试', body),
    restoreKeptReleaseLocal: (unitKeys?: string[]) =>
      request<ReleaseLocalStatus>(
        'post',
        `${base()}/release/restore-kept`,
        '恢复保留本地项失败，请稍后重试',
        unitKeys?.length ? { unit_keys: unitKeys } : {},
      ),
    backfillPlexmatch: () =>
      request<{ failed: number }>('post', `${base()}/plexmatch/backfill`, '补全 .plexmatch 失败，请稍后重试', {}),
    sendTestNotification: () =>
      request<Record<string, string>>('post', `${base()}/notify/test`, '发送测试通知失败，请稍后重试', {}),
    getDownloaders: () => request<DownloaderStatusItem[]>('get', `${base()}/downloaders`, '暂时读不到下载器状态'),
    savePluginConfig: (payload: CirvelPluginConfig) =>
      request<unknown>('put', `plugin/${getPluginId()}`, '保存设置失败，请稍后重试', payload),
    async getPluginConfig(): Promise<CirvelApiResult<Record<string, unknown>>> {
      const res = await request<Record<string, unknown>>(
        'get',
        `plugin/form/${getPluginId()}`,
        '读取插件配置失败，请稍后重试',
      )
      if (!res.ok) return res
      const model = res.data?.model
      if (model && typeof model === 'object') return { ok: true, data: model as Record<string, unknown>, message: '' }
      return { ok: false, data: null, message: '读取插件配置失败，请稍后重试' }
    },
  }
}

let cachedGlobalImageCache: boolean | null = null
let globalImageCachePromise: Promise<boolean> | null = null

export async function resolveHostGlobalImageCache(api: HostPluginApi | null): Promise<boolean> {
  if (cachedGlobalImageCache !== null) return cachedGlobalImageCache
  if (!api?.get) return false
  if (!globalImageCachePromise) {
    globalImageCachePromise = api
      .get('system/global', { ...SILENT_OPTIONS, params: { token: 'moviepilot' } })
      .then(raw => {
        const payload = isEnvelope(raw) ? raw.data : raw
        const enabled = Boolean(
          payload && typeof payload === 'object' && (payload as Record<string, unknown>).GLOBAL_IMAGE_CACHE,
        )
        cachedGlobalImageCache = enabled
        return enabled
      })
      .catch(() => false)
      .finally(() => {
        globalImageCachePromise = null
      })
  }
  return globalImageCachePromise
}

export type CirvelApiClient = ReturnType<typeof createCirvelApi>

export function notifyCirvelStatusChanged(): void {
  if (typeof window !== 'undefined') window.dispatchEvent(new CustomEvent(STATUS_SYNC_EVENT))
}

export function subscribeCirvelStatusChanged(listener: () => void): () => void {
  if (typeof window === 'undefined') return () => undefined
  window.addEventListener(STATUS_SYNC_EVENT, listener)
  return () => window.removeEventListener(STATUS_SYNC_EVENT, listener)
}
