import { describe, expect, it, vi } from 'vitest'
import { deliverFile, MAX_NATIVE_FILE_BYTES } from '@/deliverFile'
import { createPluginHostSDK, type PluginNativeHostServices, type PluginAPI } from '@/sdk/moviepilot/v1'
const makeSDK = (share: ReturnType<typeof vi.fn>) =>
  createPluginHostSDK({
    hostVersion: 'test',
    api: () => ({ get: vi.fn(), post: vi.fn() }) as unknown as PluginAPI,
    context: () => ({ pluginId: 'Pets', surface: 'page' }),
    native: {
      device: {
        share,
        getCapabilities: async () => ({ capabilities: ['device.share'] }),
      },
    } as unknown as PluginNativeHostServices,
  })
describe('native file delivery', () => {
  it('shares the actual archive bytes and honors cancellation without a browser fallback', async () => {
    const share = vi.fn().mockResolvedValue({ completed: true })
    const sdk = makeSDK(share)
    expect(await deliverFile(new Blob(['zip'], { type: 'application/zip' }), 'pet.zip', sdk)).toBe('shared')
    expect(share).toHaveBeenCalledWith({
      base64: 'emlw',
      fileName: 'pet.zip',
      mimeType: 'application/zip',
    })
    share.mockResolvedValue({ completed: false, cancelled: true })
    expect(await deliverFile(new Blob(['zip']), 'pet.zip', sdk)).toBe('cancelled')
    share.mockRejectedValue(Object.assign(new Error('denied'), { code: 'DENIED' }))
    await expect(deliverFile(new Blob(['zip']), 'pet.zip', sdk)).rejects.toThrow('denied')
  })
  it('rejects missing completion, oversized archives and stale owners', async () => {
    const share = vi.fn().mockResolvedValue({})
    await expect(deliverFile(new Blob(['x']), 'x', makeSDK(share))).rejects.toThrow('回执')
    share.mockClear()
    await expect(
      deliverFile(new Blob([new Uint8Array(MAX_NATIVE_FILE_BYTES + 1)]), 'x', makeSDK(share)),
    ).rejects.toThrow('15 MiB')
    expect(await deliverFile(new Blob(['x']), 'x', makeSDK(share), () => false)).toBe('stale')
    expect(share).not.toHaveBeenCalled()
  })
})

import { mount, flushPromises } from '@vue/test-utils'
import { createVuetify } from 'vuetify'
import * as components from 'vuetify/components'
import * as directives from 'vuetify/directives'
import PackManager from '@/sprites/PackManager.vue'
import * as packArchive from '@/sprites/packArchive'
import { PLUGIN_HOST_SDK_KEY } from '@/sdk/moviepilot/v1'

async function packView(share: ReturnType<typeof vi.fn>) {
  const pack = {
    id: 'rem',
    name: 'Rem',
    builtin: false,
    source: 'upload',
    description: '',
    preview: '',
    grid: null,
    frame_count: 1,
    action_count: 1,
  }
  const api = {
    get: vi.fn().mockResolvedValue({ success: true, data: [pack] }),
    post: vi.fn(),
  }
  const view = mount(PackManager, {
    props: { api, pluginId: 'Clone1' },
    global: {
      plugins: [createVuetify({ components, directives })],
      provide: { [PLUGIN_HOST_SDK_KEY]: makeSDK(share) },
    },
  })
  await flushPromises()
  return { view, api }
}

describe('PackManager native export entry', () => {
  it('delivers its archive to the injected native host and keeps cancellation quiet', async () => {
    const archive = vi
      .spyOn(packArchive, 'exportPackArchive')
      .mockResolvedValue(new Blob(['zip'], { type: 'application/zip' }))
    const share = vi.fn().mockResolvedValue({ completed: false, cancelled: true })
    const { view, api } = await packView(share)
    try {
      await view.get('button[aria-label="导出 Rem"]').trigger('click')
      await vi.waitFor(() => expect(share).toHaveBeenCalledTimes(1))
      await flushPromises()
      expect(archive).toHaveBeenCalledWith(api, 'Clone1', 'rem')
      expect(share.mock.calls[0][0]).toEqual({
        base64: 'emlw',
        fileName: 'rem.agentpets.zip',
        mimeType: 'application/zip',
      })
      expect(view.text()).not.toContain('导出未完成')
      expect(api.post).not.toHaveBeenCalled()
    } finally {
      view.unmount()
      archive.mockRestore()
    }
  })
  it('drops an archive completed after the instance changed away and back', async () => {
    let finish!: (blob: Blob) => void
    const archive = vi.spyOn(packArchive, 'exportPackArchive').mockReturnValue(
      new Promise(resolve => {
        finish = resolve
      }),
    )
    const share = vi.fn().mockResolvedValue({ completed: true })
    const { view } = await packView(share)
    try {
      await view.get('button[aria-label="导出 Rem"]').trigger('click')
      await view.setProps({ pluginId: 'Clone2' })
      await view.setProps({ pluginId: 'Clone1' })
      finish(new Blob(['zip']))
      await flushPromises()
      expect(share).not.toHaveBeenCalled()
    } finally {
      view.unmount()
      archive.mockRestore()
    }
  })
})
