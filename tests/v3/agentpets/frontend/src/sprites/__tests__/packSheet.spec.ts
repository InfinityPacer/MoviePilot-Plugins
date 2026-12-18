import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'

import { createMockPet } from '@/dev/mockHost'
import AgentPetSprite from '@/sprites/AgentPetSprite.vue'
import { buildPackRequestPath, pluginApiBase, pluginSheetUrl } from '@/sprites/packSheet'

function stubControlledImages() {
  const requests: ControlledImage[] = []
  class ControlledImage {
    onload: (() => void) | null = null
    onerror: (() => void) | null = null
    naturalWidth = 1536
    naturalHeight = 2288
    src = ''
    constructor() {
      requests.push(this)
    }
  }
  vi.stubGlobal('Image', ControlledImage)
  return requests
}

describe('pack sheet endpoint URL resolution', () => {
  it('preserves Web root, reverse-proxy subpath, iOS mp-plugin:// and Android virtual origins', () => {
    expect(
      pluginApiBase('https://mp.test/api/v1/plugin/file/AgentPets/frontend/dist/assets/build-1/AgentPetSprite.js'),
    ).toBe('https://mp.test/api/v1')
    expect(
      pluginApiBase('https://mp.test/mp/api/v1/plugin/file/AgentPets/frontend/dist/assets/build-1/AgentPetSprite.js'),
    ).toBe('https://mp.test/mp/api/v1')
    expect(
      pluginApiBase('mp-plugin://shell/plugin-remote/agentpets/0.1.13/frontend/dist/assets/build-1/AgentPetSprite.js'),
    ).toBe('mp-plugin://shell/api/v1')
    expect(
      pluginApiBase(
        'https://plugin-shell.moviepilot.local/plugin-remote/agentpets/0.1.13/frontend/dist/assets/build-1/AgentPetSprite.js',
      ),
    ).toBe('https://plugin-shell.moviepilot.local/api/v1')
    expect(
      pluginSheetUrl(
        'AgentPets',
        'codex-bigfish',
        'rev123',
        'mp-plugin://shell/plugin-remote/agentpets/0.1.13/frontend/dist/assets/build-1/AgentPetSprite.js',
      ),
    ).toBe('mp-plugin://shell/api/v1/plugin/AgentPets/pack/sheet?key=codex-bigfish&v=rev123')
  })

  it('builds url and inline pack request paths consistently', () => {
    expect(buildPackRequestPath('AgentPets', 'codex-1', { sheetMode: 'url' })).toBe(
      'plugin/AgentPets/pack?key=codex-1&sheet_mode=url',
    )
    expect(buildPackRequestPath('AgentPets', 'codex-1', { knownSheet: 'r1', sheetMode: 'url' })).toBe(
      'plugin/AgentPets/pack?key=codex-1&known_sheet=r1&sheet_mode=url',
    )
    expect(buildPackRequestPath('AgentPets', 'codex-1', { sheetMode: 'inline' })).toBe(
      'plugin/AgentPets/pack?key=codex-1',
    )
  })
})

describe('AgentPetSprite binary endpoint transport and parallel builtin loading', () => {
  it('loads uploaded sprite sheets via binary endpoint without base64 JSON', async () => {
    const requests = stubControlledImages()
    const api = {
      get: vi.fn().mockResolvedValue({
        success: true,
        data: {
          pack: { id: 'codex-fish', name: '大肥鱼', grid: { cols: 8, rows: 11 }, frames: { idle: 0 }, actions: {} },
          sheet_src: '',
          sheet_revision: 'rev-fish',
          sheet_transport: 'endpoint',
        },
      }),
      post: vi.fn(),
    }
    const view = mount(AgentPetSprite, {
      props: { api, pluginId: 'AgentPets', pet: createMockPet('stage', 'codex-fish') },
    })
    try {
      await flushPromises()
      expect(api.get).toHaveBeenCalledTimes(1)
      expect(api.get).toHaveBeenCalledWith('plugin/AgentPets/pack?key=codex-fish&sheet_mode=url')
      expect(requests).toHaveLength(1)
      expect(requests[0].src).toContain('/api/v1/plugin/AgentPets/pack/sheet?key=codex-fish&v=rev-fish')
      requests[0].onload?.()
      await flushPromises()
      expect(view.attributes('data-pack')).toBe('codex-fish')
      expect(view.emitted('load-state')).toContainEqual(['ready'])
    } finally {
      view.unmount()
    }
  })

  it('falls back once to inline data URL when binary sheet endpoint fails', async () => {
    const requests = stubControlledImages()
    const api = {
      get: vi
        .fn()
        .mockResolvedValueOnce({
          success: true,
          data: {
            pack: { id: 'codex-fish', name: '大肥鱼', grid: { cols: 8, rows: 11 }, frames: { idle: 0 }, actions: {} },
            sheet_src: '',
            sheet_revision: 'rev-fish',
            sheet_transport: 'endpoint',
          },
        })
        .mockResolvedValueOnce({
          success: true,
          data: {
            pack: { id: 'codex-fish', name: '大肥鱼', grid: { cols: 8, rows: 11 }, frames: { idle: 0 }, actions: {} },
            sheet_src: 'data:image/png;base64,AAAA',
            sheet_revision: 'rev-fish',
          },
        }),
      post: vi.fn(),
    }
    const view = mount(AgentPetSprite, {
      props: { api, pluginId: 'AgentPets', pet: createMockPet('stage', 'codex-fish') },
    })
    try {
      await flushPromises()
      expect(requests[0].src).toContain('/pack/sheet?key=codex-fish&v=rev-fish')
      requests[0].onerror?.()
      await flushPromises()
      expect(api.get).toHaveBeenNthCalledWith(2, 'plugin/AgentPets/pack?key=codex-fish')
      expect(requests).toHaveLength(2)
      expect(requests[1].src).toBe('data:image/png;base64,AAAA')
      requests[1].onload?.()
      await flushPromises()
      expect(view.attributes('data-pack')).toBe('codex-fish')
      expect(view.emitted('load-state')).toContainEqual(['ready'])
    } finally {
      view.unmount()
    }
  })

  it('starts loading builtin sprite sheet in parallel with calibration request', async () => {
    const requests = stubControlledImages()
    let resolveCalibration!: (value: unknown) => void
    const api = {
      get: vi.fn().mockReturnValue(new Promise(done => (resolveCalibration = done))),
      post: vi.fn(),
    }
    const view = mount(AgentPetSprite, {
      props: { api, pluginId: 'AgentPets', pet: createMockPet('stage', 'builtin-nailong') },
    })
    try {
      await flushPromises()
      // 校准接口尚未返回前，内置精灵图请求就已经并发发出。
      expect(requests.some(image => image.src.includes('packs/builtin-nailong/sheet.webp'))).toBe(true)
      resolveCalibration({ success: false, message: 'skip' })
      requests.find(image => image.src.includes('packs/builtin-nailong/sheet.webp'))!.onload?.()
      await flushPromises()
      expect(view.attributes('data-pack')).toBe('builtin-nailong')
      expect(view.emitted('load-state')).toContainEqual(['ready'])
    } finally {
      view.unmount()
    }
  })
})
