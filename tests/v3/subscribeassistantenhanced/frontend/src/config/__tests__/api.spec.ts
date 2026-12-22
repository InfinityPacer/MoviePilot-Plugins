import { describe, expect, it, vi } from 'vitest'

import {
  buildDownloadDirectoryOptions,
  loadDownloadDirectories,
  loadSummary,
  type DownloadDirectoryItem,
  type PluginApi,
  type SummaryPayload,
} from '@/config/api'

describe('summary API helper', () => {
  it('returns null without requesting when the host API is omitted', async () => {
    await expect(loadSummary()).resolves.toBeNull()
  })

  it('requests the plugin summary and returns the payload unchanged', async () => {
    const payload: SummaryPayload = {
      domains: {
        pending: true,
        download_monitor: 'guard',
      },
      pending_count: 3,
      monitored_torrents: 5,
    }
    const get = vi.fn().mockResolvedValue({
      success: true,
      message: '',
      data: payload,
    })
    const api: PluginApi = { get }

    const result = await loadSummary(api)

    expect(get).toHaveBeenCalledTimes(1)
    expect(get).toHaveBeenCalledWith('plugin/SubscribeAssistantEnhanced/summary')
    expect(result).toBe(payload)
  })

  it('treats an explicit V3 business failure as unavailable', async () => {
    const get = vi.fn().mockResolvedValue({
      success: false,
      message: 'summary unavailable',
      data: null,
    })
    const api: PluginApi = { get }

    await expect(loadSummary(api)).resolves.toBeNull()
  })

  it('returns null and emits only the fixed warning when the request fails', async () => {
    const rawError = {
      message: 'request failed for a private endpoint',
      config: {
        url: 'plugin/SubscribeAssistantEnhanced/summary',
        headers: { Authorization: 'Bearer private-token' },
      },
    }
    const get = vi.fn().mockRejectedValue(rawError)
    const api: PluginApi = { get }
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)

    await expect(loadSummary(api)).resolves.toBeNull()
    expect(get).toHaveBeenCalledTimes(1)
    expect(warn).toHaveBeenCalledTimes(1)
    expect(warn).toHaveBeenCalledWith('[SubscribeAssistantEnhanced] summary unavailable')
  })
})

describe('download directories API helper', () => {
  it('returns an empty list without requesting when the host API is omitted', async () => {
    await expect(loadDownloadDirectories()).resolves.toEqual([])
  })

  it('unwraps a successful V3 envelope and passes silent feedback', async () => {
    const items: DownloadDirectoryItem[] = [
      { name: '电影 4K', save_path: '/downloads/movies', media_type: '电影' },
      { name: '通用目录', save_path: '/downloads/shared', media_type: '全部' },
    ]
    const get = vi.fn().mockResolvedValue({ success: true, message: '', data: items })
    const api: PluginApi = { get }

    const result = await loadDownloadDirectories(api)

    expect(get).toHaveBeenCalledTimes(1)
    expect(get).toHaveBeenCalledWith('download/paths', { feedback: 'silent' })
    expect(result).toBe(items)
  })

  it('supports bare array responses for host compatibility', async () => {
    const items: DownloadDirectoryItem[] = [{ name: '剧集目录', save_path: '/downloads/tv', media_type: '电视剧' }]
    const get = vi.fn().mockResolvedValue(items)
    const api: PluginApi = { get }

    await expect(loadDownloadDirectories(api)).resolves.toBe(items)
    expect(get).toHaveBeenCalledWith('download/paths', { feedback: 'silent' })
  })

  it('returns an empty list when V3 envelope reports business failure or non-array data', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    const failedApi: PluginApi = {
      get: vi.fn().mockResolvedValue({ success: false, message: 'denied', data: [{ save_path: '/downloads/movies' }] }),
    }
    const invalidDataApi: PluginApi = {
      get: vi.fn().mockResolvedValue({ success: true, message: '', data: {} }),
    }
    const primitiveApi: PluginApi = {
      get: vi.fn().mockResolvedValue(null),
    }

    await expect(loadDownloadDirectories(failedApi)).resolves.toEqual([])
    await expect(loadDownloadDirectories(invalidDataApi)).resolves.toEqual([])
    await expect(loadDownloadDirectories(primitiveApi)).resolves.toEqual([])
    expect(warn).not.toHaveBeenCalled()
  })

  it('silently falls back to an empty list when the request fails', async () => {
    const get = vi.fn().mockRejectedValue(new Error('private download path error'))
    const api: PluginApi = { get }
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)

    await expect(loadDownloadDirectories(api)).resolves.toEqual([])
    expect(warn).not.toHaveBeenCalled()
  })

  it('normalizes paths, deduplicates aliases, and filters by media_type before merging', () => {
    const items: DownloadDirectoryItem[] = [
      { name: ' 电影 4K ', save_path: ' /downloads/movies ', download_path: '/ignored/movies', media_type: '电影' },
      { name: '电影原盘', save_path: '/downloads/movies', media_type: '电影' },
      { name: '电影 4K', save_path: '/downloads/movies', media_type: '电影' },
      { name: '同路径电影别名', save_path: '/downloads/shared', media_type: '电影' },
      { name: '同路径剧集别名', save_path: '/downloads/shared', media_type: '电视剧' },
      { name: '通用全部', save_path: '/downloads/all', media_type: '全部' },
      { name: '   ', save_path: '   ', download_path: ' /downloads/tv ', media_type: '电视剧' },
      { name: '/downloads/anime', save_path: '/downloads/anime', media_type: '' },
      { name: '音乐目录', save_path: '/downloads/music', media_type: '音乐' },
      { name: '无效目录', save_path: '   ', download_path: null, media_type: '电影' },
      null as unknown as DownloadDirectoryItem,
    ]

    expect(buildDownloadDirectoryOptions(items)).toEqual([
      { title: '电影 4K / 电影原盘 (/downloads/movies)', value: '/downloads/movies' },
      { title: '同路径电影别名 / 同路径剧集别名 (/downloads/shared)', value: '/downloads/shared' },
      { title: '通用全部 (/downloads/all)', value: '/downloads/all' },
      { title: '/downloads/tv', value: '/downloads/tv' },
      { title: '/downloads/anime', value: '/downloads/anime' },
      { title: '音乐目录 (/downloads/music)', value: '/downloads/music' },
    ])

    expect(buildDownloadDirectoryOptions(items, '电影')).toEqual([
      { title: '电影 4K / 电影原盘 (/downloads/movies)', value: '/downloads/movies' },
      { title: '同路径电影别名 (/downloads/shared)', value: '/downloads/shared' },
      { title: '通用全部 (/downloads/all)', value: '/downloads/all' },
      { title: '/downloads/anime', value: '/downloads/anime' },
    ])

    expect(buildDownloadDirectoryOptions(items, '电视剧')).toEqual([
      { title: '同路径剧集别名 (/downloads/shared)', value: '/downloads/shared' },
      { title: '通用全部 (/downloads/all)', value: '/downloads/all' },
      { title: '/downloads/tv', value: '/downloads/tv' },
      { title: '/downloads/anime', value: '/downloads/anime' },
    ])
    expect(buildDownloadDirectoryOptions([], '电影')).toEqual([])
  })
})
