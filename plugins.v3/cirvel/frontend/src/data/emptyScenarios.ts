import type {
  CirvelScenarioId,
  CirvelStatusData,
  CloudMappingCandidatesData,
  CloudMappingPreviewData,
  CloudMappingPreviewRequest,
  CloudMappingsData,
  DownloaderStatusItem,
  ReleaseConfirmRequest,
  ReleasePreviewData,
} from '@/types/cirvel'

/** 正式构建下的空桩，确保样张数据与海报资源完全不进入生产产物。 */
export function buildMockStatusData(_scenario: CirvelScenarioId): CirvelStatusData | null {
  void _scenario
  return null
}

/** 正式构建下不内置样张密钥，真实密钥由后端插件生成。 */
export function buildSamplePluginKey(_revision = 0): string {
  void _revision
  return ''
}

export function buildMockCloudMappings(): CloudMappingsData {
  return { enabled: false, mappings: [] }
}

export function buildMockCloudCandidates(): CloudMappingCandidatesData {
  return {
    plex_roots: [],
    plex_subdirs: [],
    plex_error: null,
    storages: [],
    cloud_dirs: [],
    cloud_error: null,
  }
}

export function buildMockCloudPreview(req: CloudMappingPreviewRequest): CloudMappingPreviewData {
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

export function buildMockReleasePreview(): ReleasePreviewData {
  return {
    enabled: false,
    confirmed: false,
    min_seeding_days: 7,
    total_groups: 0,
    total_estimated_freed_bytes: 0,
    groups: [],
    skipped_notes: [],
  }
}

export function buildMockDownloaders(): DownloaderStatusItem[] {
  return []
}

export function submitMockReleaseLocalConfirm(_payload: ReleaseConfirmRequest): void {
  void _payload
}
