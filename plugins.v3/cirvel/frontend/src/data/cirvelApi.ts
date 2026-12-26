import { extractErrorMessage } from '@/data/formatters'
import type {
  ApiEnvelope,
  CirvelPluginConfig,
  CirvelStatusData,
  CloudMappingCandidatesData,
  CloudMappingPreviewData,
  CloudMappingPreviewRequest,
  CloudMappingsData,
  CloudPathMappingInput,
  DownloaderStatusItem,
  HostPluginApi,
  PlexMatchBackfillSummary,
  ReleaseLocalStatus,
  ReleasePreviewData,
} from '@/types/cirvel'

/** 统一的插件接口返回结果，区分成功载荷与业务/网络失败原因。 */
export type CirvelApiResult<T> = { ok: true; data: T; message: string } | { ok: false; data: T | null; message: string }

function isEnvelope(value: unknown): value is ApiEnvelope<unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const record = value as Record<string, unknown>
  return typeof record.success === 'boolean' && 'data' in record
}

function unwrapEnvelope<T>(raw: unknown, fallbackError: string): CirvelApiResult<T> {
  if (isEnvelope(raw)) {
    const message = typeof raw.message === 'string' ? raw.message.trim() : ''
    if (raw.success) {
      return { ok: true, data: raw.data as T, message }
    }
    return { ok: false, data: (raw.data as T) ?? null, message: message || fallbackError }
  }
  if (raw !== null && raw !== undefined) {
    return { ok: true, data: raw as T, message: '' }
  }
  return { ok: false, data: null, message: fallbackError }
}

const SILENT_OPTIONS = { feedback: 'silent' } as const

/** 封装 Cirvel 插件的全部真实后端接口调用，复用宿主认证与实例路径。 */
export function createCirvelApi(getApi: () => HostPluginApi | null, getPluginId: () => string) {
  function basePath(): string {
    return `plugin/${getPluginId()}`
  }

  async function callGet<T>(
    path: string,
    fallbackError: string,
    params?: Record<string, string | undefined>,
  ): Promise<CirvelApiResult<T>> {
    const api = getApi()
    if (!api?.get) return { ok: false, data: null, message: '暂时无法连接插件服务' }
    const cleanParams: Record<string, string> = {}
    if (params) {
      for (const [k, v] of Object.entries(params)) {
        if (v !== undefined && v !== '') cleanParams[k] = v
      }
    }
    try {
      const options = Object.keys(cleanParams).length > 0 ? { ...SILENT_OPTIONS, params: cleanParams } : SILENT_OPTIONS
      const raw = await api.get(path, options)
      return unwrapEnvelope<T>(raw, fallbackError)
    } catch (error) {
      return { ok: false, data: null, message: extractErrorMessage(error, fallbackError) }
    }
  }

  async function callPost<T>(path: string, body: unknown, fallbackError: string): Promise<CirvelApiResult<T>> {
    const api = getApi()
    if (!api?.post) return { ok: false, data: null, message: '暂时无法连接插件服务' }
    try {
      const raw = await api.post(path, body, SILENT_OPTIONS)
      return unwrapEnvelope<T>(raw, fallbackError)
    } catch (error) {
      return { ok: false, data: null, message: extractErrorMessage(error, fallbackError) }
    }
  }

  async function callPut<T>(path: string, body: unknown, fallbackError: string): Promise<CirvelApiResult<T>> {
    const api = getApi()
    if (!api?.put) return { ok: false, data: null, message: '暂时无法连接插件服务' }
    try {
      const raw = await api.put(path, body, SILENT_OPTIONS)
      return unwrapEnvelope<T>(raw, fallbackError)
    } catch (error) {
      return { ok: false, data: null, message: extractErrorMessage(error, fallbackError) }
    }
  }

  return {
    getStatus: () => callGet<CirvelStatusData>(`${basePath()}/status`, '读取插件状态失败，请稍后重试'),

    refreshStatus: () => callPost<CirvelStatusData>(`${basePath()}/refresh`, {}, '刷新插件状态失败，请稍后重试'),

    regenerateKey: () => callPost<CirvelStatusData>(`${basePath()}/key/regenerate`, {}, '更换密钥失败，请稍后重试'),

    retryTask: (taskId: string) =>
      callPost<CirvelStatusData>(`${basePath()}/tasks/retry`, { task_id: taskId }, '安排重试失败，请稍后重试'),

    ignoreTask: (taskId: string) =>
      callPost<CirvelStatusData>(`${basePath()}/tasks/ignore`, { task_id: taskId }, '忽略该项失败，请稍后重试'),

    getCloudMappings: () =>
      callGet<CloudMappingsData>(`${basePath()}/cloud-mappings`, '读取网盘目录对应失败，请稍后重试'),

    getCloudMappingCandidates: (params?: {
      plex_server?: string
      plex_section_id?: string
      plex_parent?: string
      storage?: string
      cloud_parent?: string
    }) =>
      callGet<CloudMappingCandidatesData>(
        `${basePath()}/cloud-mappings/candidates`,
        '读取可选目录失败，请稍后重试',
        params,
      ),

    previewCloudMapping: (request: CloudMappingPreviewRequest) =>
      callPost<CloudMappingPreviewData>(
        `${basePath()}/cloud-mappings/preview`,
        request,
        '试算目录对应失败，请稍后重试',
      ),

    saveCloudMappings: (mappings: CloudPathMappingInput[]) =>
      callPut<CloudMappingsData>(`${basePath()}/cloud-mappings`, { mappings }, '保存网盘目录对应失败，请稍后重试'),

    getReleasePreview: () =>
      callGet<ReleasePreviewData>(`${basePath()}/release/preview`, '读取首次释放清单失败，请稍后重试'),

    confirmReleaseLocal: (keepLocalGroupIds: string[]) =>
      callPost<ReleaseLocalStatus>(
        `${basePath()}/release/confirm`,
        { keep_local_group_ids: keepLocalGroupIds },
        '确认释放本地失败，请稍后重试',
      ),

    decideReleaseSmall: (groupId: string, action: 'force_release' | 'keep_local') =>
      callPost<ReleaseLocalStatus>(
        `${basePath()}/release/confirm-small`,
        { group_id: groupId, action },
        '提交处理决定失败，请稍后重试',
      ),

    restoreKeptReleaseLocal: () =>
      callPost<ReleaseLocalStatus>(`${basePath()}/release/restore-kept`, {}, '恢复保留本地项失败，请稍后重试'),

    backfillPlexmatch: () =>
      callPost<PlexMatchBackfillSummary>(`${basePath()}/plexmatch/backfill`, {}, '补全 .plexmatch 失败，请稍后重试'),

    sendTestNotification: () =>
      callPost<Record<string, string>>(`${basePath()}/notify/test`, {}, '发送测试通知失败，请稍后重试'),

    async getPluginConfig(): Promise<CirvelApiResult<Record<string, unknown>>> {
      const api = getApi()
      if (!api?.get) return { ok: false, data: null, message: '暂时无法连接插件服务' }
      try {
        const raw = await api.get(`plugin/form/${getPluginId()}`, SILENT_OPTIONS)
        const payload = isEnvelope(raw) ? raw.data : raw
        if (payload && typeof payload === 'object') {
          const record = payload as Record<string, unknown>
          if (record.model && typeof record.model === 'object') {
            return { ok: true, data: record.model as Record<string, unknown>, message: '' }
          }
        }
        return { ok: false, data: null, message: '读取插件配置失败，请稍后重试' }
      } catch (error) {
        return { ok: false, data: null, message: extractErrorMessage(error, '读取插件配置失败，请稍后重试') }
      }
    },

    savePluginConfig: (payload: CirvelPluginConfig) =>
      callPut<unknown>(`plugin/${getPluginId()}`, payload, '保存设置失败，请稍后重试'),

    getDownloaders: () => callGet<DownloaderStatusItem[]>(`${basePath()}/downloaders`, '暂时读不到下载器状态'),
  }
}

let cachedGlobalImageCache: boolean | null = null
let globalImageCachePromise: Promise<boolean> | null = null

/** 读取宿主「全局图片缓存」开关（单次会话只查一次，失败默认直连并保留缓存地址兜底）。 */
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

const STATUS_SYNC_EVENT = 'cirvel:status-changed'

/** 通知同页面挂载的其他 Cirvel 联邦组件（如侧栏页与首页卡片）刷新状态。 */
export function notifyCirvelStatusChanged(): void {
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent(STATUS_SYNC_EVENT))
  }
}

export function subscribeCirvelStatusChanged(listener: () => void): () => void {
  if (typeof window === 'undefined') return () => undefined
  window.addEventListener(STATUS_SYNC_EVENT, listener)
  return () => window.removeEventListener(STATUS_SYNC_EVENT, listener)
}
