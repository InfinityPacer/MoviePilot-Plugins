import { inject, onBeforeUnmount, provide, type InjectionKey } from 'vue'

import type { ApiResponse, PluginApi } from '@/host'
import { PACK_LOAD_TIMEOUT_MS } from '@/loading'
import { buildPackRequestPath, loadPackSheetImage, resolvePackResponse, type PackApiPayload } from '@/sprites/packSheet'
import type { SpritePack } from '@/sprites/schema'

interface ImageDimensions {
  width: number
  height: number
}

export interface PreviewPack {
  pack: SpritePack
  sheetSrc: string
  sheetRevision: string
  dimensions: ImageDimensions
}

interface ScopeKey {
  api: PluginApi
  instanceId: string
  key: string
}

interface CachedImage extends ScopeKey {
  source: string
  revision: string
  dimensions: ImageDimensions
}

interface PendingPack extends ScopeKey {
  promise: Promise<PreviewPack>
}

const MAX_PENDING_PACKS = 4
const MAX_CACHED_IMAGES = 4
const MAX_CACHED_IMAGE_CHARS = 16 * 1024 * 1024
const MAX_HOST_READS_PER_INSTANCE = 4
const MAX_TOTAL_HOST_READS = 16
const hostReads = new WeakMap<PluginApi, Map<string, number>>()
let activeHostReads = 0

/** Share only the live-request budget, never an editor's images or metadata. */
function reserveHostRead(api: PluginApi, instanceId: string): (() => void) | null {
  const instances = hostReads.get(api) ?? new Map<string, number>()
  const count = instances.get(instanceId) ?? 0
  if (count >= MAX_HOST_READS_PER_INSTANCE || activeHostReads >= MAX_TOTAL_HOST_READS) return null
  instances.set(instanceId, count + 1)
  hostReads.set(api, instances)
  activeHostReads++
  let released = false
  return () => {
    if (released) return
    released = true
    const remaining = (instances.get(instanceId) ?? 1) - 1
    if (remaining) instances.set(instanceId, remaining)
    else instances.delete(instanceId)
    if (!instances.size) hostReads.delete(api)
    activeHostReads--
  }
}

function sameKey(left: ScopeKey, right: ScopeKey): boolean {
  return left.api === right.api && left.instanceId === right.instanceId && left.key === right.key
}

/** One editor owns its images; metadata is revalidated on every settled load. */
export class PreviewPackAssets {
  private readonly controller = new AbortController()
  private images: CachedImage[] = []
  private readonly pending: PendingPack[] = []
  private disposed = false

  load(api: PluginApi, instanceId: string, key: string): Promise<PreviewPack> {
    if (this.disposed) return Promise.reject(new Error('preview closed'))
    const scope = { api, instanceId, key }
    const pending = this.pending.find(item => sameKey(item, scope))
    if (pending) return pending.promise
    if (this.pending.length >= MAX_PENDING_PACKS) return Promise.reject(new Error('preview reads busy'))
    const cached = this.images.find(item => sameKey(item, scope))
    const entry = { ...scope, promise: this.read(scope, cached) }
    this.pending.push(entry)
    const release = () => {
      const index = this.pending.indexOf(entry)
      if (index >= 0) this.pending.splice(index, 1)
    }
    // Host promises cannot be cancelled. A caller timeout does not release a live request's slot.
    void entry.promise.then(release, release)
    return entry.promise
  }

  dispose() {
    this.disposed = true
    this.controller.abort()
    for (const image of this.images) image.source = ''
    this.images = []
  }

  private async fetchHostPack(scope: ScopeKey, path: string): Promise<ApiResponse<PackApiPayload> | null | undefined> {
    const releaseHostRead = reserveHostRead(scope.api, scope.instanceId)
    if (!releaseHostRead) throw new Error('preview reads busy')
    try {
      return await scope.api.get<PackApiPayload>(path)
    } finally {
      // Scope disposal and consumer timeout do not settle the exposed host promise.
      releaseHostRead()
    }
  }

  private async read(scope: ScopeKey, cached: CachedImage | undefined): Promise<PreviewPack> {
    const known = cached?.revision ?? ''
    const path = buildPackRequestPath(scope.instanceId, scope.key, { knownSheet: known, sheetMode: 'url' })
    // Each consumer applies its own timeout/abort; none can cancel a sibling's shared read.
    const response = await this.fetchHostPack(scope, path)
    if (this.disposed) throw new Error('preview closed')
    const resolved = resolvePackResponse(response, {
      instanceId: scope.instanceId,
      key: scope.key,
      knownRevision: known,
      cachedSource: cached?.source,
    })
    const reuse =
      !!cached && !!resolved.revision && resolved.revision === cached.revision && resolved.source === cached.source
    let source = resolved.source
    let revision = resolved.revision
    let dimensions: ImageDimensions
    if (reuse) {
      dimensions = cached.dimensions
    } else {
      const loaded = await loadPackSheetImage(resolved, {
        instanceId: scope.instanceId,
        key: scope.key,
        signal: this.controller.signal,
        timeout: PACK_LOAD_TIMEOUT_MS,
        fetchInline: () =>
          this.fetchHostPack(scope, buildPackRequestPath(scope.instanceId, scope.key, { sheetMode: 'inline' })),
      })
      source = loaded.source
      revision = loaded.revision
      dimensions = loaded.dimensions
    }
    if (this.disposed) throw new Error('preview closed')
    this.images = this.images.filter(item => !sameKey(item, scope))
    // URL images have no revision and may change at the same URL, so they are never retained.
    if (revision && source.length <= MAX_CACHED_IMAGE_CHARS) {
      this.images.push({ ...scope, source, revision, dimensions })
      while (
        this.images.length > MAX_CACHED_IMAGES ||
        this.images.reduce((size, item) => size + item.source.length, 0) > MAX_CACHED_IMAGE_CHARS
      )
        this.images.shift()
    }
    return { pack: resolved.pack, sheetSrc: source, sheetRevision: revision, dimensions }
  }
}

const PREVIEW_PACK_ASSETS: InjectionKey<PreviewPackAssets> = Symbol('agentpets-preview-pack-assets')

export function providePreviewPackAssets(): PreviewPackAssets {
  const assets = new PreviewPackAssets()
  provide(PREVIEW_PACK_ASSETS, assets)
  onBeforeUnmount(() => assets.dispose())
  return assets
}

export function usePreviewPackAssets(): PreviewPackAssets | null {
  return inject(PREVIEW_PACK_ASSETS, null)
}
