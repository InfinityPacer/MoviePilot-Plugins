import type {
  AttentionItem,
  CirvelStatusData,
  CloudMappingCandidatesData,
  CloudMappingPreviewData,
  CloudMappingPreviewRequest,
  CloudPathMappingInput,
  DownloaderStatusItem,
  RecentCleanupActivity,
  ReleasePreviewGroup,
  ReleasePreviewReadyResponse,
  ReleaseSearchItem,
  SubscribeBackfillActivity,
} from '@/types/cirvel'

import posterBright from '../assets/posters/bright.webp'
import posterBusy from '../assets/posters/busy.webp'
import posterDark from '../assets/posters/dark.webp'
import posterFramed from '../assets/posters/framed.webp'
import posterTitle from '../assets/posters/title.webp'
import { buildEmptyStatusData } from './emptyScenarios'
import type { CirvelScenarioId } from './mockRuntime'

const SAMPLE_HEX_BLOCKS = ['4f8a91c2', '7e3db6a0', '5c19e4f2', '8a3d6b10', 'c7e542a9', 'd0f318b6']
const GIB = 1024 ** 3

/** 生成 48 位小写十六进制测试密钥（与真实后端 secrets.token_hex(24) 格式一致）。 */
export function buildSamplePluginKey(revision = 0): string {
  if (revision === 0) return SAMPLE_HEX_BLOCKS.join('')
  return SAMPLE_HEX_BLOCKS.map((block, index) => {
    const base = Number.parseInt(block, 16)
    const mixed = (base ^ ((revision + 1) * (index + 3) * 0x1041a3)) >>> 0
    return mixed.toString(16).padStart(8, '0')
  }).join('')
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
      summary: '新增第 1 至 6 集（4K · 杜比视界）',
      deleted_files: [],
      removed_torrents: [],
      kept_torrents: [],
      kept_notes: [],
      removed_dirs: [],
      deleted_history_count: 0,
      freed_bytes: 0,
      completed_at: base - 600,
    },
    {
      activity_id: 'ingest:evt-1001b',
      kind: 'library_new',
      title: '深海信号',
      year: 2024,
      media_type: 'movie',
      poster: null,
      backdrop: posterDark,
      item_count: 1,
      summary: '4K · 杜比视界 · Atmos',
      deleted_files: [],
      removed_torrents: [],
      kept_torrents: [],
      kept_notes: [],
      removed_dirs: [],
      deleted_history_count: 0,
      freed_bytes: 0,
      completed_at: base - 1200,
    },
    {
      activity_id: 'ingest:evt-1001c',
      kind: 'library_new',
      title: '冬日灯塔',
      year: 2023,
      media_type: 'movie',
      poster: null,
      backdrop: posterBusy,
      item_count: 1,
      summary: '4K · REMUX · HDR10',
      deleted_files: [],
      removed_torrents: [],
      kept_torrents: [],
      kept_notes: [],
      removed_dirs: [],
      deleted_history_count: 0,
      freed_bytes: 0,
      completed_at: base - 1800,
    },
    {
      activity_id: 'clean:evt-1002',
      kind: 'plex_delete',
      title: '夜场歌剧院',
      year: 2024,
      media_type: 'movie',
      poster: posterDark,
      item_count: 1,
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
      freed_bytes: Math.round(42.6 * GIB),
      completed_at: base - 2400,
    },
    {
      activity_id: 'clean:evt-1002b',
      kind: 'plex_delete',
      title: 'RC AllSwitch',
      year: 2025,
      media_type: 'movie',
      poster: null,
      item_count: 1,
      summary: '源文件已保留，未清理任何本地文件或种子',
      deleted_files: [],
      removed_torrents: [],
      kept_torrents: [],
      kept_notes: ['源文件仍被其他硬链接引用，已跳过删除', '关联种子带有保护标签「H&R」，已保留做种'],
      removed_dirs: [],
      deleted_history_count: 0,
      freed_bytes: 0,
      completed_at: base - 3200,
    },
    {
      activity_id: 'release:job-1003',
      kind: 'release_local',
      title: '静默轨道',
      year: 2025,
      media_type: 'movie',
      poster: posterBusy,
      item_count: 1,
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
      freed_bytes: Math.round(31.4 * GIB),
      completed_at: base - 90000,
    },
    {
      activity_id: 'alert:evt-1006',
      kind: 'server_alert',
      title: '客厅 Plex 网盘挂载抖动',
      year: null,
      media_type: null,
      poster: null,
      item_count: 1,
      summary: '远端存储短暂返回 503，已自动恢复',
      deleted_files: [],
      removed_torrents: [],
      kept_torrents: [],
      kept_notes: [],
      removed_dirs: [],
      deleted_history_count: 0,
      freed_bytes: 0,
      completed_at: base - 94000,
    },
    {
      activity_id: 'clean:evt-1004',
      kind: 'cloud_delete',
      title: "The Architecture of Silent Horizons Extended Director's Cut",
      year: 2023,
      media_type: 'movie',
      poster: posterTitle,
      item_count: 1,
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
      freed_bytes: Math.round(28.4 * GIB),
      completed_at: base - 172800,
    },
    {
      activity_id: 'clean:evt-1005',
      kind: 'plex_delete',
      title: '旧年风物 第 1 季',
      year: 2025,
      media_type: 'tv',
      poster: posterFramed,
      item_count: 12,
      summary: '整季已清掉 12 个源文件、1 个种子和 12 条整理记录',
      deleted_files: [],
      removed_torrents: [
        { name: 'Old.Year.Chronicles.S01.2160p.WEB-DL', downloader: 'qBittorrent', hash: 'h4', reason: null },
      ],
      kept_torrents: [],
      kept_notes: [],
      removed_dirs: ['/downloads/tv/Old.Year.Chronicles.S01'],
      deleted_history_count: 12,
      freed_bytes: Math.round(54.2 * GIB),
      completed_at: base - 259200,
    },
  ]
}

function buildMockSubscribeActivities(base: number): SubscribeBackfillActivity[] {
  return [
    {
      activity_id: 'sub:301',
      kind: 'subscribe_backfill',
      title: '星海漫游 · 第 1 季',
      year: 2025,
      poster: posterBright,
      episodes: [1, 2, 3, 4, 5, 6],
      summary: '已有第 1 至 6 集，不再重复下载',
      completed_at: base - 4200,
    },
    {
      activity_id: 'sub:302',
      kind: 'subscribe_backfill',
      title: '潮汐纪年 · 第 2 季',
      year: 2024,
      poster: posterDark,
      episodes: [1, 2, 3, 4, 5, 6, 7, 8],
      summary: '已有第 1 至 8 集，不再重复下载',
      completed_at: base - 4240,
    },
    {
      activity_id: 'sub:303',
      kind: 'subscribe_backfill',
      title: '云端守望 · 第 1 季',
      year: 2025,
      poster: posterBusy,
      episodes: [1, 2, 3, 4],
      summary: '已有第 1 至 4 集，不再重复下载',
      completed_at: base - 4290,
    },
    {
      activity_id: 'sub:201',
      kind: 'subscribe_backfill',
      title: '旧年风物 第 1 季',
      episodes: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12],
      summary: '已有第 1 至 12 集，不再重复下载',
      completed_at: base - 91000,
    },
  ]
}

function buildMockAttentions(base: number): AttentionItem[] {
  return [
    {
      item_id: 'release_unconfirmed',
      title: '待确认释放清单',
      category: 'release_unconfirmed',
      reason: '释放本地已开启但尚未确认释放清单，确认前不会自动删除本地文件',
      location: null,
      size: null,
      retryable: false,
      created_at: base - 1080,
    },
    {
      item_id: 'task:mock-hr',
      title: '夜场歌剧院 4K 典藏版',
      category: 'protected_tag',
      reason: '种子带有保护标签「H&R」，暂未删除。先去下载器去掉标签再重新检查，或直接忽略',
      location: '/downloads/movies/Nocturne.2024.2160p.REMUX.mkv',
      size: Math.round(48.2 * GIB),
      retryable: true,
      created_at: base - 1560,
    },
    {
      item_id: 'task:mock-manual',
      title: 'Winter Lanterns in the Mist of Northern Fjords',
      year: 2025,
      category: 'manual_check',
      reason: '源文件大小与整理记录不一致，可能是重新下载的版本，请手动核对',
      location: '/downloads/movies/Winter.Lanterns.2025.2160p.UHD.mkv',
      size: Math.round(22.8 * GIB),
      retryable: false,
      created_at: base - 2100,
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
}

const MOCK_AVAILABLE_COLLECTIONS = ['4K 珍藏', '经典必留', '日漫收藏', 'IMAX 增强版']

/** 构造包含真实边界态的测试状态快照（含健康空态、故障动态、待办、待确认释放等）。 */
export function buildMockStatusData(
  scenario: CirvelScenarioId,
  nowSec = Math.floor(Date.now() / 1000),
): CirvelStatusData {
  const key = buildSamplePluginKey(0)
  const empty = buildEmptyStatusData(scenario)
  empty.connection.plugin_key = key

  if (scenario === 'first-install') return empty

  if (scenario === 'connected-empty') {
    return {
      ...empty,
      connection: {
        connected: true,
        last_message_at: nowSec - 90,
        last_server_name: '客厅 Plex',
        plugin_key: key,
      },
      servers: [
        {
          name: '客厅 Plex',
          error: null,
          libraries_error: null,
          libraries: [
            { id: '1', title: '电影', type: 'movie' },
            { id: '2', title: '剧集', type: 'show' },
            { id: '3', title: '4K 影院', type: 'movie' },
            { id: '4', title: '动画', type: 'show' },
          ],
        },
      ],
      attention_items: [],
      recent_activities: [],
      kept_local_count: 0,
      linked_cleanup: {
        enabled: true,
        protected_tags: ['H&R'],
        attention_items: [],
        recent_activities: [],
      },
      cloud_delete: {
        enabled: false,
        strm_remove_enabled: false,
        mappings: [],
      },
      transfer_refresh: {
        enabled: true,
        pending_count: 0,
        attention_items: [],
      },
      subscribe_backfill: {
        enabled: true,
        delete_cancel_subscribe_enabled: false,
        recent_activities: [],
      },
      plexmatch: {
        enabled: false,
        attention_items: [],
      },
      ingest_notify: {
        enabled: true,
        play_enabled: false,
        delete_enabled: false,
        alert_enabled: true,
      },
      release_local: {
        enabled: true,
        confirmed: true,
        confirmed_min_days: 7,
        min_seeding_days: 7,
        include_unseeded: false,
        skip_favorites: false,
        skip_collections: [],
        available_collections: [...MOCK_AVAILABLE_COLLECTIONS],
        kept_local_count: 0,
        kept_items: [],
      },
      stats: {
        week_added_titles: 0,
        week_freed_bytes: 0,
        week_cleaned_count: 0,
        total_freed_bytes: 0,
        total_cleaned_count: 0,
      },
    }
  }

  const attentions = buildMockAttentions(nowSec)
  return {
    ...empty,
    connection: {
      connected: true,
      last_message_at: nowSec - 120,
      last_server_name: '客厅 Plex',
      plugin_key: key,
    },
    servers: [
      {
        name: '客厅 Plex',
        error: null,
        libraries_error: null,
        libraries: [
          { id: '1', title: '电影', type: 'movie' },
          { id: '2', title: '剧集', type: 'show' },
          { id: '3', title: '4K 影院', type: 'movie' },
          { id: '4', title: '动画', type: 'show' },
        ],
      },
    ],
    attention_items: scenario === 'many-pending' ? attentions : [],
    recent_activities: [...buildMockRecentActivities(nowSec), ...buildMockSubscribeActivities(nowSec)],
    kept_local_count: 2,
    linked_cleanup: {
      enabled: true,
      protected_tags: ['H&R'],
      attention_items: [],
      recent_activities: [],
    },
    cloud_delete: {
      enabled: true,
      strm_remove_enabled: true,
      mappings: buildMockCloudMappings(),
    },
    transfer_refresh: {
      enabled: true,
      pending_count: 0,
      attention_items: [],
    },
    subscribe_backfill: {
      enabled: true,
      delete_cancel_subscribe_enabled: scenario === 'many-pending',
      recent_activities: [],
    },
    plexmatch: {
      enabled: true,
      attention_items: [],
    },
    ingest_notify: {
      enabled: true,
      play_enabled: false,
      delete_enabled: true,
      alert_enabled: true,
    },
    release_local: {
      enabled: scenario === 'many-pending',
      confirmed: false,
      confirmed_min_days: null,
      min_seeding_days: 7,
      include_unseeded: false,
      skip_favorites: scenario === 'many-pending',
      skip_collections: scenario === 'many-pending' ? ['4K 珍藏'] : [],
      available_collections: [...MOCK_AVAILABLE_COLLECTIONS],
      kept_local_count: 2,
      kept_items: [
        {
          title: '深海信号',
          year: 2024,
          media_type: 'movie',
          item_count: 1,
          estimated_freed_bytes: Math.round(38.2 * GIB),
          unit_keys: ['movie:tmdb:890001'],
        },
        {
          title: '极昼观测站 第 1 季',
          year: 2025,
          media_type: 'tv',
          item_count: 6,
          estimated_freed_bytes: Math.round(44.6 * GIB),
          unit_keys: Array.from({ length: 6 }, (_, i) => `tv:tmdb:890002:S01:E${String(i + 1).padStart(2, '0')}`),
        },
      ],
    },
    stats: {
      week_added_titles: 12,
      week_freed_bytes: Math.round(286 * GIB),
      week_cleaned_count: 5,
      total_freed_bytes: Math.round(1.28 * 1024 * GIB),
      total_cleaned_count: 28,
    },
  }
}

export function buildMockCloudMappings(): CloudPathMappingInput[] {
  return [
    {
      plex_prefix: '/plex-strm/电影',
      storage: 'u115',
      cloud_prefix: '/媒体/电影',
      server_id: 'srv-mock-1',
    },
  ]
}

export function buildMockCloudCandidates(): CloudMappingCandidatesData {
  return {
    plex_roots: [
      {
        server_name: '客厅 Plex',
        server_id: 'srv-mock-1',
        library_id: '1',
        library_title: '电影',
        path: '/plex-strm/电影',
      },
      {
        server_name: '客厅 Plex',
        server_id: 'srv-mock-1',
        library_id: '2',
        library_title: '剧集',
        path: '/plex-strm/剧集',
      },
    ],
    plex_subdirs: [],
    plex_error: null,
    storages: [{ id: 'u115', name: '115网盘' }],
    cloud_dirs: [{ path: '/媒体/电影' }, { path: '/媒体/剧集' }],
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

export interface MockReleasePreviewOptions {
  skipFavorites?: boolean
  skipCollections?: readonly string[]
}

const MOCK_PREVIEW_META: Record<string, { favorite?: boolean; collections?: string[] }> = {
  'movie:tmdb:890101': { favorite: true, collections: ['4K 珍藏'] },
  'tv:tmdb:890103:s1': { collections: ['经典必留'] },
  'tv:tmdb:890201:s1': { favorite: true, collections: ['日漫收藏'] },
}

export function buildMockReleasePreview(
  minDays = 7,
  includeUnseeded = false,
  options?: MockReleasePreviewOptions,
): ReleasePreviewReadyResponse {
  const skipFav = Boolean(options?.skipFavorites)
  const skipCols = new Set((options?.skipCollections ?? []).map(c => c.trim().toLowerCase()).filter(Boolean))
  const keepCandidate = (group: ReleasePreviewGroup) => {
    const meta = MOCK_PREVIEW_META[group.group_id]
    if (!meta) return true
    if (skipFav && meta.favorite) return false
    if (skipCols.size > 0 && meta.collections?.some(col => skipCols.has(col.toLowerCase()))) return false
    return true
  }

  const allGroups: ReleasePreviewGroup[] = [
    {
      group_id: 'movie:tmdb:890101',
      unit_keys: ['movie:tmdb:890101'],
      title: '静默轨道',
      year: 2025,
      media_type: 'movie',
      item_count: 1,
      estimated_freed_bytes: Math.round(31.4 * GIB),
      seeding_days: 14,
      torrent_names: ['Silent.Orbit.2025'],
      files: ['/media/local/静默轨道 (2025)/Silent.Orbit.2025.2160p.mkv'],
    },
    {
      group_id: 'tv:tmdb:890103:s1',
      unit_keys: Array.from({ length: 12 }, (_, i) => `tv:tmdb:890103:S01:E${String(i + 1).padStart(2, '0')}`),
      title: '港口信号灯 第 1 季',
      year: 2025,
      media_type: 'tv',
      item_count: 12,
      estimated_freed_bytes: Math.round(16.2 * GIB),
      seeding_days: 9,
      torrent_names: ['Harbor.Beacon.S01'],
      files: ['/media/local/港口信号灯 (2025)/Season 01/Harbor.Beacon.S01E01.mkv'],
    },
  ]
  if (includeUnseeded) {
    allGroups.push({
      group_id: 'movie:tmdb:890105',
      unit_keys: ['movie:tmdb:890105'],
      title: '无风海域',
      year: 2024,
      media_type: 'movie',
      item_count: 1,
      estimated_freed_bytes: Math.round(18.5 * GIB),
      seeding_days: null,
      torrent_names: [],
    })
  }
  const groups = allGroups.filter(keepCandidate)
  const rawSeedingGroups: ReleasePreviewGroup[] =
    minDays > 0
      ? [
          {
            group_id: 'tv:tmdb:890201:s1',
            unit_keys: Array.from({ length: 4 }, (_, i) => `tv:tmdb:890201:S01:E${String(i + 1).padStart(2, '0')}`),
            title: '北岸气象站 第 1 季',
            year: 2025,
            media_type: 'tv',
            item_count: 4,
            estimated_freed_bytes: Math.round(12.8 * GIB),
            seeding_days: Math.max(0, Math.min(2, minDays - 1)),
            torrent_names: ['North.Coast.Weather.S01'],
          },
          {
            group_id: 'movie:tmdb:890202',
            unit_keys: ['movie:tmdb:890202'],
            title: 'Long Horizon Echoes Across the Winter Archipelago Director Cut',
            year: 2025,
            media_type: 'movie',
            item_count: 1,
            estimated_freed_bytes: Math.round(24.5 * GIB),
            seeding_days: null,
            torrent_names: ['Long.Horizon.2025.2160p'],
          },
        ]
      : []
  const seedingGroups = rawSeedingGroups.filter(keepCandidate)
  return {
    state: 'ready',
    min_seeding_days: minDays,
    include_unseeded: includeUnseeded,
    total_groups: groups.length,
    total_estimated_freed_bytes: groups.reduce((acc, g) => acc + g.estimated_freed_bytes, 0),
    groups,
    seeding_groups: seedingGroups,
    next_cursor: null,
    skipped_notes: [],
  }
}

const MOCK_LOCAL_LIBRARY_WORKS: Array<Omit<ReleaseSearchItem, 'already_kept'>> = [
  {
    unit_key: 'movie:tmdb:890001',
    title: '深海信号',
    year: 2024,
    media_type: 'movie',
    server_name: '客厅 Plex',
    library_title: '4K 影院',
  },
  {
    unit_key: 'tv:themoviedb:890002',
    title: '极昼观测站',
    year: 2025,
    media_type: 'tv',
    server_name: '客厅 Plex',
    library_title: '剧集',
  },
  {
    unit_key: 'movie:tmdb:890101',
    title: '静默轨道',
    year: 2025,
    media_type: 'movie',
    server_name: '客厅 Plex',
    library_title: '电影',
  },
  {
    unit_key: 'tv:tmdb:890103',
    title: '港口信号灯',
    year: 2025,
    media_type: 'tv',
    server_name: '客厅 Plex',
    library_title: '剧集',
  },
  {
    unit_key: 'tv:themoviedb:890301',
    title: '星海漫游',
    year: 2025,
    media_type: 'tv',
    server_name: '客厅 Plex',
    library_title: '剧集',
  },
  {
    unit_key: 'movie:themoviedb:890302',
    title: '冬日灯塔',
    year: 2023,
    media_type: 'movie',
    server_name: '客厅 Plex',
    library_title: '4K 影院',
  },
  {
    unit_key: 'movie:themoviedb:890303',
    title: "The Architecture of Silent Horizons Extended Director's Cut",
    year: 2023,
    media_type: 'movie',
    server_name: '客厅 Plex',
    library_title: '电影',
  },
  {
    unit_key: 'plex:show:srv-mock-1:9001',
    title: '云端守望（未刮削合集测试）',
    year: null,
    media_type: 'tv',
    server_name: '客厅 Plex',
    library_title: '动画',
  },
]

/** 模拟 GET /release/search 返回本地库作品级候选，含缺年份、长英文标题与整剧键边界。 */
export function buildMockReleaseSearchItems(
  query: string,
  keptUnitKeys: ReadonlySet<string> = new Set(),
  limit = 20,
): ReleaseSearchItem[] {
  const kw = query.trim().toLowerCase()
  if (!kw) return []
  return MOCK_LOCAL_LIBRARY_WORKS.filter(
    item =>
      item.title.toLowerCase().includes(kw) ||
      item.library_title.toLowerCase().includes(kw) ||
      (item.year !== null && item.year !== undefined && String(item.year).includes(kw)),
  )
    .slice(0, Math.max(1, Math.min(20, limit)))
    .map(item => ({
      ...item,
      already_kept: keptUnitKeys.has(item.unit_key),
    }))
}

export function buildMockDownloaders(): DownloaderStatusItem[] {
  return [
    { name: 'qBittorrent', type: 'qbittorrent', online: true },
    { name: 'Transmission', type: 'transmission', online: false },
  ]
}
