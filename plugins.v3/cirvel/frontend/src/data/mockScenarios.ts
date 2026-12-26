import posterBright from '@/assets/posters/bright.webp'
import posterBusy from '@/assets/posters/busy.webp'
import posterDark from '@/assets/posters/dark.webp'
import posterFramed from '@/assets/posters/framed.webp'
import posterTitle from '@/assets/posters/title.webp'
import type {
  AttentionItem,
  CirvelScenarioId,
  CirvelStatusData,
  CloudMappingCandidatesData,
  CloudMappingPreviewData,
  CloudMappingPreviewRequest,
  CloudMappingsData,
  DownloaderStatusItem,
  RecentCleanupActivity,
  ReleaseConfirmRequest,
  ReleasePreviewData,
  ReleasePreviewGroup,
  ReleaseSmallConfirmItem,
  SubscribeBackfillActivity,
} from '@/types/cirvel'

const SAMPLE_HEX_BLOCKS = ['4f8a91c2', '7e3db6a0', '5c19e4f2', '8a3d6b10', 'c7e542a9', 'd0f318b6']
const GIB = 1024 ** 3

/** 生成 48 位小写十六进制样张密钥，与真实后端 secrets.token_hex(24) 格式一致。 */
export function buildSamplePluginKey(revision = 0): string {
  if (revision === 0) return SAMPLE_HEX_BLOCKS.join('')
  return SAMPLE_HEX_BLOCKS.map((block, index) => {
    const base = Number.parseInt(block, 16)
    const mixed = (base ^ ((revision + 1) * (index + 3) * 0x1041a3)) >>> 0
    return mixed.toString(16).padStart(8, '0')
  }).join('')
}

function nowSec(): number {
  return Math.floor(Date.now() / 1000)
}

function buildMockRecentActivities(base: number): RecentCleanupActivity[] {
  return [
    {
      activity_id: 'ingest:evt-1001',
      kind: 'library_new',
      title: '极昼观测站 · 第 1 季',
      year: 2025,
      media_type: 'tv',
      poster: null,
      backdrop: posterBright,
      item_count: 1,
      counted_item_keys: [],
      summary: '新增第 1 至 6 集（4K · 杜比视界）',
      deleted_files: [],
      removed_torrents: [],
      kept_torrents: [],
      kept_notes: [],
      removed_dirs: [],
      deleted_history_count: 0,
      deleted_history_ids: [],
      freed_bytes: 0,
      completed_at: base - 600,
    },
    {
      activity_id: 'clean:evt-1002',
      kind: 'plex_delete',
      title: '夜场歌剧院',
      year: 2024,
      media_type: 'movie',
      poster: posterDark,
      item_count: 1,
      counted_item_keys: [],
      summary: '已清理源文件、2 个种子和 3 条整理记录',
      deleted_files: [
        {
          name: 'Nocturne.2024.mkv',
          path: '/downloads/movies/Nocturne.2024.2160p.REMUX/Nocturne.2024.mkv',
          storage: 'local',
          size: Math.round(42.6 * GIB),
          freed_size: Math.round(42.6 * GIB),
        },
      ],
      removed_torrents: [
        { name: 'Nocturne.2024.2160p.BluRay.REMUX', downloader: 'qBittorrent', hash: 'h1', reason: null },
        { name: 'Nocturne.2024.2160p.BluRay.REMUX（辅种）', downloader: 'Transmission', hash: 'h2', reason: null },
      ],
      kept_torrents: [],
      kept_notes: [],
      removed_dirs: [],
      deleted_history_count: 3,
      deleted_history_ids: [101, 102, 103],
      freed_bytes: Math.round(42.6 * GIB),
      completed_at: base - 2400,
    },
    {
      activity_id: 'release:job-1003',
      kind: 'release_local',
      title: '静默轨道',
      year: 2025,
      media_type: 'movie',
      poster: posterBusy,
      item_count: 1,
      counted_item_keys: [],
      summary: '本地版本已删除，保留网盘版本与播放记录',
      deleted_files: [
        {
          name: 'Silent.Orbit.2160p.mkv',
          path: '/media/local/静默轨道 (2025)/Silent.Orbit.2160p.mkv',
          storage: 'local',
          size: Math.round(31.4 * GIB),
          freed_size: Math.round(31.4 * GIB),
        },
      ],
      removed_torrents: [
        { name: 'Silent.Orbit.2025.2160p.REMUX', downloader: 'qBittorrent', hash: 'h3', reason: null },
      ],
      kept_torrents: [],
      kept_notes: ['网盘 STRM 与 Plex 播放记录保持原样'],
      removed_dirs: [],
      deleted_history_count: 1,
      deleted_history_ids: [104],
      freed_bytes: Math.round(31.4 * GIB),
      completed_at: base - 7200,
    },
    {
      activity_id: 'clean:evt-1004',
      kind: 'cloud_delete',
      title: "The Architecture of Silent Horizons Extended Director's Cut",
      year: 2023,
      media_type: 'movie',
      poster: posterTitle,
      item_count: 1,
      counted_item_keys: [],
      summary: '已同步删除网盘视频文件并清理整理记录',
      deleted_files: [
        {
          name: 'Silent.Horizons.2160p.mkv',
          path: '/媒体/电影/The Architecture of Silent Horizons (2023)/Silent.Horizons.2160p.mkv',
          storage: '115网盘',
          size: Math.round(28.4 * GIB),
          freed_size: Math.round(28.4 * GIB),
        },
      ],
      removed_torrents: [],
      kept_torrents: [],
      kept_notes: [],
      removed_dirs: [],
      deleted_history_count: 1,
      deleted_history_ids: [105],
      freed_bytes: Math.round(28.4 * GIB),
      completed_at: base - 90000,
    },
    {
      activity_id: 'clean:evt-1005',
      kind: 'plex_delete',
      title: '旧年风物 第 1 季',
      year: 2025,
      media_type: 'tv',
      poster: posterFramed,
      item_count: 12,
      counted_item_keys: [],
      summary: '整季已清掉 12 个源文件、1 个种子和 12 条整理记录',
      deleted_files: [],
      removed_torrents: [
        { name: 'Old.Year.Chronicles.S01.2160p.WEB-DL', downloader: 'qBittorrent', hash: 'h4', reason: null },
      ],
      kept_torrents: [],
      kept_notes: [],
      removed_dirs: ['/downloads/tv/Old.Year.Chronicles.S01'],
      deleted_history_count: 12,
      deleted_history_ids: [],
      freed_bytes: Math.round(54.2 * GIB),
      completed_at: base - 172800,
    },
  ]
}

function buildMockSubscribeActivities(base: number): SubscribeBackfillActivity[] {
  return [
    {
      activity_id: 'sub:201',
      kind: 'subscribe_backfill',
      subscribe_id: 201,
      title: '旧年风物 第 1 季',
      season: 1,
      episodes: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12],
      summary: '已有第 1 至 12 集，不再重复下载',
      completed_at: base - 900,
    },
  ]
}

function buildMockLinkedAttentions(base: number): {
  attentions: AttentionItem[]
  smalls: ReleaseSmallConfirmItem[]
} {
  const small: ReleaseSmallConfirmItem = {
    group_id: 'movie:tmdb:890201',
    title: 'Winter Lanterns in the Mist of Northern Fjords',
    year: 2025,
    media_type: 'movie',
    poster: null,
    local_size: Math.round(22.8 * GIB),
    cloud_size: Math.round(6.4 * GIB),
    checked_at: base - 1080,
    strm_sizes: { '501': Math.round(6.4 * GIB) },
    reason: '网盘文件比本地小很多，确认后再决定保留本地还是仍然释放',
    created_at: base - 1080,
  }
  const attentions: AttentionItem[] = [
    {
      item_id: `release_small:${small.group_id}`,
      title: small.title,
      category: 'release_confirm',
      reason: small.reason,
      location: null,
      size: small.local_size,
      retryable: false,
      created_at: small.created_at,
    },
    {
      item_id: 'task:mock-hr',
      title: '夜场歌剧院 4K 典藏版',
      category: 'protected_tag',
      reason: '种子带有保护标签「H&R」，暂未删除。先去下载器去掉标签再重新检查，或直接忽略',
      location: null,
      size: Math.round(48.2 * GIB),
      retryable: true,
      created_at: base - 1560,
    },
    {
      item_id: 'task:mock-qb-offline',
      title: '静默轨道',
      category: 'downloader_offline',
      reason: '下载器 qBittorrent 暂时连不上，恢复连接后会自动继续清理',
      location: 'qBittorrent',
      size: Math.round(31.4 * GIB),
      retryable: true,
      created_at: base - 720,
    },
  ]
  return { attentions, smalls: [small] }
}

/** 构造与后端 CirvelStatusData 完全同构的样张状态快照。 */
export function buildMockStatusData(scenario: CirvelScenarioId): CirvelStatusData {
  const base = nowSec()
  const key = buildSamplePluginKey(0)
  const empty: CirvelStatusData = {
    plugin_version: '0.1.0',
    enabled: true,
    host_compat: { history_deleted_supported: true, message: null },
    connection: {
      connected: false,
      last_message_at: null,
      last_server_uuid: null,
      last_server_name: null,
      plugin_key: key,
    },
    servers: [],
    delete_sync: { active: true, pending_cleanups: [] },
    linked_cleanup: { enabled: true, protected_tags: ['H&R'], tasks: [], attention_items: [], recent_activities: [] },
    cloud_delete: { enabled: false, mappings: [] },
    release_local: {
      enabled: false,
      confirmed: false,
      min_seeding_days: 7,
      kept_local_count: 0,
      active_jobs: [],
      small_confirm_items: [],
    },
    transfer_refresh: { enabled: true, pending_count: 0, attention_items: [] },
    subscribe_backfill: { enabled: true, recent_activities: [] },
    plexmatch: { enabled: false, attention_items: [] },
    ingest_notify: { enabled: false, play_enabled: false, alert_enabled: false },
  }

  if (scenario === 'first-install') return empty

  const { attentions, smalls } = buildMockLinkedAttentions(base)
  return {
    ...empty,
    connection: {
      connected: true,
      last_message_at: base - 120,
      last_server_uuid: 'srv-mock-1',
      last_server_name: '客厅 Plex',
      plugin_key: key,
    },
    servers: [
      {
        name: '客厅 Plex',
        host: 'http://127.0.0.1:32400',
        server_id: 'srv-mock-1',
        error: null,
        libraries: [
          { id: '1', title: '电影', type: 'movie', locations: ['/plex-strm/电影'], is_multi_root: false },
          { id: '2', title: '剧集', type: 'show', locations: ['/plex-strm/剧集'], is_multi_root: false },
        ],
        libraries_synced_at: base - 300,
        libraries_error: null,
      },
    ],
    linked_cleanup: {
      enabled: true,
      protected_tags: ['H&R'],
      tasks: [],
      attention_items: scenario === 'many-pending' ? attentions : [],
      recent_activities: buildMockRecentActivities(base),
    },
    release_local: {
      enabled: false,
      confirmed: false,
      min_seeding_days: 7,
      kept_local_count: 2,
      active_jobs: [],
      small_confirm_items: scenario === 'many-pending' ? smalls : [],
    },
    transfer_refresh: {
      enabled: true,
      pending_count: 0,
      attention_items:
        scenario === 'many-pending'
          ? [
              {
                item_id: 'refresh_unmatched:/media/local/movies/潮汐之间 (2024)',
                title: '潮汐之间',
                category: 'manual_check',
                reason: '新片没进 Plex，请核对文件夹是否在 Plex 媒体库目录内或检查命名',
                location: '/media/local/movies/潮汐之间 (2024)',
                size: null,
                retryable: true,
                created_at: base - 480,
              },
            ]
          : [],
    },
    subscribe_backfill: {
      enabled: true,
      recent_activities: buildMockSubscribeActivities(base),
    },
    stats: {
      week_added_titles: 12,
      week_freed_bytes: Math.round(286 * GIB),
      week_cleaned_count: 8,
      total_freed_bytes: Math.round(1.28 * 1024 * GIB),
      total_cleaned_count: 36,
      since: base - 30 * 86400,
    },
  }
}

export function buildMockCloudMappings(): CloudMappingsData {
  return {
    enabled: false,
    mappings: [
      {
        mapping_id: 'map-movies',
        plex_prefix: '/plex-strm/电影',
        storage: 'u115',
        storage_name: '115网盘',
        cloud_prefix: '/媒体/电影',
        server_id: 'srv-mock-1',
      },
    ],
  }
}

export function buildMockCloudCandidates(): CloudMappingCandidatesData {
  return {
    plex_roots: [
      {
        server_name: '客厅 Plex',
        server_id: 'srv-mock-1',
        library_id: '1',
        library_title: '电影',
        library_type: 'movie',
        path: '/plex-strm/电影',
      },
      {
        server_name: '客厅 Plex',
        server_id: 'srv-mock-1',
        library_id: '2',
        library_title: '剧集',
        library_type: 'show',
        path: '/plex-strm/剧集',
      },
    ],
    plex_subdirs: [],
    plex_error: null,
    storages: [{ id: 'u115', name: '115网盘', type: 'u115' }],
    cloud_dirs: [
      { name: '电影', path: '/媒体/电影' },
      { name: '剧集', path: '/媒体/剧集' },
    ],
    cloud_error: null,
  }
}

export function buildMockCloudPreview(req: CloudMappingPreviewRequest): CloudMappingPreviewData {
  return {
    plex_prefix: req.plex_prefix,
    storage: req.storage,
    storage_name: req.storage === 'u115' ? '115网盘' : req.storage,
    cloud_prefix: req.cloud_prefix,
    sample_count: 1,
    matched_count: 1,
    items: [
      {
        plex_path: `${req.plex_prefix}/夜场歌剧院 (2024)/Nocturne.2024.strm`,
        mapped_cloud_path: `${req.cloud_prefix}/夜场歌剧院 (2024)/Nocturne.2024.mkv`,
        status: 'matched',
        matched_path: `${req.cloud_prefix}/夜场歌剧院 (2024)/Nocturne.2024.mkv`,
        matched_size: Math.round(42.6 * GIB),
        message: '已唯一命中网盘文件',
      },
    ],
    plex_error: null,
  }
}

export function buildMockReleasePreview(): ReleasePreviewData {
  const groups: ReleasePreviewGroup[] = [
    {
      group_id: 'movie:tmdb:890101',
      title: '静默轨道',
      year: 2025,
      media_type: 'movie',
      poster: null,
      item_count: 1,
      estimated_freed_bytes: Math.round(31.4 * GIB),
      seeding_days: 14,
      torrent_names: ['Silent.Orbit.2025'],
      files: ['/media/local/静默轨道 (2025)/Silent.Orbit.mkv'],
    },
    {
      group_id: 'tv:tmdb:890103:s1',
      title: '港口信号灯 第 1 季',
      year: 2025,
      media_type: 'tv',
      poster: null,
      item_count: 12,
      estimated_freed_bytes: Math.round(16.2 * GIB),
      seeding_days: 9,
      torrent_names: ['Harbor.Beacon.S01'],
      files: ['/media/local/港口信号灯 (2025)/Season 01/S01E01.mkv'],
    },
  ]
  return {
    enabled: false,
    confirmed: false,
    min_seeding_days: 7,
    total_groups: groups.length,
    total_estimated_freed_bytes: groups.reduce((acc, g) => acc + g.estimated_freed_bytes, 0),
    groups,
    skipped_notes: [],
  }
}

export function buildMockDownloaders(): DownloaderStatusItem[] {
  return [
    { name: 'qBittorrent', type: 'qbittorrent', online: true },
    { name: 'Transmission', type: 'transmission', online: false },
  ]
}

export function submitMockReleaseLocalConfirm(payload: ReleaseConfirmRequest): void {
  if (typeof window === 'undefined') return
  const target = window as unknown as { __cirvelMock?: Record<string, unknown> }
  if (target.__cirvelMock) {
    target.__cirvelMock.lastReleaseConfirm = {
      keep_local_group_ids: [...payload.keep_local_group_ids],
    }
  }
}
