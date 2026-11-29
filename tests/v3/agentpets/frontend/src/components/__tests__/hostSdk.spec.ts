import { describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { defineComponent, h, inject, onBeforeUnmount, shallowReactive } from 'vue'
import { createHostEntry, resolveHost, useHostBack } from '@/hostEntry'
import { createPluginHostSDK } from '@/sdk/moviepilot/v1'
import type { PluginAPI } from '@/sdk/moviepilot/v1'
import type { MoviePilotAgentHost as SDKAgentHost } from '@/sdk/moviepilot/v1/agent'
import { createMockHost } from '@/dev/mockHost'
import { AGENT_HOST_KEY } from '@/host'
import HostConfig from '@/entries/Config.vue'
import Config from '@/components/Config.vue'

const api = () => ({ get: vi.fn().mockResolvedValue({}), post: vi.fn().mockResolvedValue({}) }) as unknown as PluginAPI
describe('SDK host entries', () => {
  it('prefers prop SDK then injection and falls back independently for missing services', () => {
    const old = api(),
      current = api(),
      agent = createMockHost('AgentPets')
    const sdk = createPluginHostSDK({
      hostVersion: 'test',
      context: () => ({ pluginId: 'Clone', surface: 'page' }),
      api: () => current,
    })
    const resolved = resolveHost({ hostSdk: sdk, api: old, pluginId: 'Legacy', agent }, null)
    expect(resolved.api).toBe(current)
    expect(resolved.pluginId).toBe('Clone')
    expect(resolved.agent).toBe(agent)
    expect(resolveHost({ hostSdk: { apiVersion: 2 } }, sdk).sdk).toBe(sdk)
    expect(resolveHost({ api: old }, null).api).toBe(old)
  })
  it('provides SDK agent, toast and confirm to nested components and remounts a changed identity', async () => {
    const legacyToast = { success: vi.fn() },
      toast = { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() }
    const confirm = vi.fn().mockResolvedValue(false),
      agent = createMockHost('Clone')
    const owner = shallowReactive({ id: 'Clone', api: api() })
    const sdk = createPluginHostSDK({
      hostVersion: 'test',
      context: () => ({ pluginId: owner.id, surface: 'config' }),
      api: () => owner.api,
      agent: agent as unknown as SDKAgentHost,
      ui: { toast, confirm, dialog: vi.fn() },
    })
    const disposed = vi.fn(),
      seen: unknown[] = []
    const Child = defineComponent({
      props: { api: Object, pluginId: String },
      setup(props) {
        seen.push({
          id: props.pluginId,
          api: props.api,
          agent: inject(AGENT_HOST_KEY),
          toast: inject('moviepilot:toast'),
          confirm: inject('moviepilot:confirm'),
        })
        onBeforeUnmount(disposed)
        return () => null
      },
    })
    const wrapper = mount(createHostEntry(Child), {
      props: { hostSdk: sdk },
      global: { provide: { 'moviepilot:toast': legacyToast } },
    })
    expect(seen[0]).toEqual({ id: 'Clone', api: owner.api, agent, toast, confirm })
    owner.id = 'Next'
    await flushPromises()
    expect(disposed).toHaveBeenCalledTimes(1)
    expect(seen).toHaveLength(2)
    expect(await confirm()).toBe(false)
    expect(legacyToast.success).not.toHaveBeenCalled()
    wrapper.unmount()
  })
  it('the real configuration entry receives API and agent through SDK only', async () => {
    const client = api(),
      agent = createMockHost('AgentPets')
    const sdk = createPluginHostSDK({
      hostVersion: 'test',
      context: () => ({ pluginId: 'SdkPets', surface: 'config' }),
      api: () => client,
      agent: agent as unknown as SDKAgentHost,
    })
    const wrapper = mount(HostConfig, { props: { hostSdk: sdk }, global: { stubs: { Config: true } } })
    expect(wrapper.findComponent(Config).props('api')).toBe(client)
    expect(wrapper.findComponent(Config).props('pluginId')).toBe('SdkPets')
    wrapper.unmount()
  })
  it('back listeners unregister when the entry identity changes and on unmount', async () => {
    const remove = vi.fn(),
      handlers: Array<() => unknown> = []
    const sdk = createPluginHostSDK({
      hostVersion: 'test',
      context: () => ({ pluginId: 'Pets', surface: 'config' }),
      api: () => api(),
      navigation: {
        push: vi.fn(),
        replace: vi.fn(),
        onBack: handler => {
          handlers.push(handler)
          return remove
        },
      },
    })
    const Child = defineComponent({
      setup() {
        useHostBack(() => true)
        return () => h('div')
      },
    })
    const wrapper = mount(createHostEntry(Child), { props: { hostSdk: sdk } })
    expect(handlers[0]?.()).toBe(true)
    wrapper.unmount()
    expect(remove).toHaveBeenCalledTimes(1)
  })
})
