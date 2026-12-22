/** `/summary` 返回的粗粒度运行概况，不包含配置明细或私密数据。 */
export interface SummaryPayload {
  /** 各业务域的启用状态或当前模式。 */
  domains: Record<string, boolean | string>
  /** 当前待定订阅数量。 */
  pending_count: number
  /** 当前受监控种子数量。 */
  monitored_torrents: number
}

/** 主程序 `/api/v1/download/paths` 返回的下载目录配置条目。 */
export interface DownloadDirectoryItem {
  name?: string | null
  save_path?: string | null
  download_path?: string | null
  media_type?: string | null
}

/** 洗版保存路径支持的媒体类型过滤值。 */
export type DownloadMediaType = '电影' | '电视剧'

/** 下载目录下拉项：展示「别名 (路径)」或纯路径，值为规范路径字符串。 */
export interface DownloadDirectoryOption {
  title: string
  value: string
}

/** MoviePilot 宿主注入给联邦组件的最小只读 API 契约。 */
export interface PluginApi {
  /** 使用宿主登录态发起 GET 请求。 */
  get<T = unknown>(url: string, config?: unknown): Promise<T>
}

/** MoviePilot V3 的统一 API 响应信封。 */
interface ApiResponse<T> {
  success: boolean
  message: string
  data: T | null
}

function matchesMediaType(directory: DownloadDirectoryItem, mediaType?: DownloadMediaType): boolean {
  if (!mediaType) return true
  const rawType = directory.media_type?.trim()
  return !rawType || rawType === '全部' || rawType === mediaType
}

/**
 * 将主程序下载目录列表规范化为下拉选项。
 * 指定 mediaType 时先筛选通用目录（空或「全部」）及对应媒体类型目录，再优先取 save_path
 * （缺失或空白时回退 download_path），按路径去重并保持顺序，同路径多个非空别名用 " / " 合并。
 */
export function buildDownloadDirectoryOptions(
  directories: readonly DownloadDirectoryItem[],
  mediaType?: DownloadMediaType,
): DownloadDirectoryOption[] {
  const namesByPath = new Map<string, string[]>()
  for (const directory of directories) {
    if (!directory || !matchesMediaType(directory, mediaType)) continue
    const path = directory.save_path?.trim() || directory.download_path?.trim() || ''
    if (!path) continue
    const names = namesByPath.get(path) ?? []
    namesByPath.set(path, names)
    const name = directory.name?.trim()
    if (name && name !== path && !names.includes(name)) names.push(name)
  }
  return [...namesByPath.entries()].map(([path, names]) => ({
    title: names.length ? `${names.join(' / ')} (${path})` : path,
    value: path,
  }))
}

/** 读取可选运行概况；宿主或请求不可用时配置页继续以本地草稿渲染。 */
export async function loadSummary(api?: PluginApi): Promise<SummaryPayload | null> {
  if (!api) return null
  try {
    const response = await api.get<ApiResponse<SummaryPayload>>('plugin/SubscribeAssistantEnhanced/summary')
    if (!response.success) return null
    return response.data
  } catch {
    console.warn('[SubscribeAssistantEnhanced] summary unavailable')
    return null
  }
}

/** 读取主程序已配置的下载目录列表；兼容 V3 响应信封与裸数组，异常或失败时静默回退为空列表。 */
export async function loadDownloadDirectories(api?: PluginApi): Promise<DownloadDirectoryItem[]> {
  if (!api) return []
  try {
    const response = await api.get<ApiResponse<DownloadDirectoryItem[]> | DownloadDirectoryItem[]>('download/paths', {
      feedback: 'silent',
    })
    if (Array.isArray(response)) return response
    if (response && typeof response === 'object' && response.success === true && Array.isArray(response.data)) {
      return response.data
    }
    return []
  } catch {
    return []
  }
}
