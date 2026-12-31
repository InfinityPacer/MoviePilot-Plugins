import type {
  CirvelStatusData,
  CloudMappingCandidatesData,
  CloudMappingPreviewData,
  CloudMappingPreviewRequest,
  DownloaderStatusItem,
  ReleasePreviewReadyResponse,
} from '@/types/cirvel'

import type { CirvelScenarioId } from './mockRuntime'

/** 空白测试桩集合，供单测按需构造最小空态夹具。 */
export function buildEmptyStatusData(_scenario?: CirvelScenarioId): CirvelStatusData {
  void _scenario
  return {
    enabled: true,
    sidebar_nav_enabled: true,
    host_compat: { history_deleted_supported: true, message: null },
    connection: {
      connected: false,
      last_message_at: null,
      last_server_name: null,
      plugin_key: '',
    },
    servers: [],
    attention_items: [],
    recent_activities: [],
    kept_local_count: 0,
    release_local: {
      enabled: false,
      confirmed: false,
      confirmed_min_days: null,
      min_seeding_days: 7,
      include_unseeded: false,
      skip_favorites: false,
      skip_collections: [],
      available_collections: [],
      kept_local_count: 0,
      kept_items: [],
    },
    transfer_refresh: { enabled: false, pending_count: 0, attention_items: [] },
    subscribe_backfill: { enabled: false, delete_cancel_subscribe_enabled: false, recent_activities: [] },
    plexmatch: { enabled: false, attention_items: [] },
    linked_cleanup: { enabled: false, protected_tags: [], attention_items: [], recent_activities: [] },
    cloud_delete: { enabled: false, strm_remove_enabled: false, mappings: [] },
    ingest_notify: { enabled: false, play_enabled: false, delete_enabled: false, alert_enabled: false },
  }
}

export function buildEmptyCloudCandidates(): CloudMappingCandidatesData {
  return {
    plex_roots: [],
    plex_subdirs: [],
    plex_error: null,
    storages: [],
    cloud_dirs: [],
    cloud_error: null,
  }
}

export function buildEmptyCloudPreview(req: CloudMappingPreviewRequest): CloudMappingPreviewData {
  return {
    plex_prefix: req.plex_prefix,
    storage: req.storage,
    storage_name: req.storage,
    cloud_prefix: req.cloud_prefix,
    sample_count: 0,
    matched_count: 0,
    items: [],
    plex_error: null,
  }
}

export function buildEmptyReleasePreview(): ReleasePreviewReadyResponse {
  return {
    state: 'ready',
    min_seeding_days: 7,
    total_groups: 0,
    total_estimated_freed_bytes: 0,
    groups: [],
    seeding_groups: [],
    next_cursor: null,
    skipped_notes: [],
  }
}

export function buildEmptyDownloaders(): DownloaderStatusItem[] {
  return []
}
