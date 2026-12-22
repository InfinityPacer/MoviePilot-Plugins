import type { DownloadDirectoryItem, PluginApi, SummaryPayload } from '@/config/api'
import { vi } from 'vitest'

export function createSummary(overrides: Partial<SummaryPayload> = {}): SummaryPayload {
  return {
    domains: {
      completion_guard: 'balanced',
      download_monitor: true,
      pending: true,
    },
    pending_count: 2,
    monitored_torrents: 3,
    ...overrides,
  }
}

export function createDownloadPaths(
  items: DownloadDirectoryItem[] = [
    { name: '电影下载', save_path: '/downloads/movies', media_type: '电影' },
    { name: '剧集下载', save_path: '/downloads/tv', media_type: '电视剧' },
    { name: '通用下载', save_path: '/downloads/shared', media_type: '' },
    { name: '音乐下载', save_path: '/downloads/music', media_type: '音乐' },
  ],
): DownloadDirectoryItem[] {
  return structuredClone(items)
}

/** 构造宿主注入的认证 API 边界，并暴露调用记录供行为断言。 */
export function createHostApi(
  payload: SummaryPayload = createSummary(),
  downloadPaths: DownloadDirectoryItem[] = createDownloadPaths(),
) {
  const get = vi.fn().mockImplementation(async (url: string) => {
    if (url === 'download/paths') {
      return { success: true, message: '', data: downloadPaths }
    }
    return { success: true, message: '', data: payload }
  })
  const api: PluginApi = { get }
  return { api, get }
}
