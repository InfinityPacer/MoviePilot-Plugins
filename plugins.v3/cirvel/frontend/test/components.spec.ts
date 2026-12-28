import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { createVuetify } from 'vuetify'
import * as components from 'vuetify/components'
import * as directives from 'vuetify/directives'

import CirvelSaveBar from '@/components/CirvelSaveBar.vue'
import Config from '@/components/Config.vue'
import SettingsPanel from '@/components/SettingsPanel.vue'
import StatusPanel from '@/components/StatusPanel.vue'
import type { HostPluginApi } from '@/types/cirvel'

import {
  buildMockCloudCandidates,
  buildMockCloudPreview,
  buildMockDownloaders,
  buildMockReleasePreview,
  buildMockStatusData,
  buildSamplePluginKey,
} from './fixtures/mockScenarios'

function makeVuetify() {
  return createVuetify({ components, directives })
}

const VDialogCloseBtnStub = {
  name: 'VDialogCloseBtn',
  props: ['innerClass'],
  emits: ['click'],
  template: '<button type="button" data-test="dialog-close" @click="$emit(\'click\')">x</button>',
}

function createFakeHostApi(customGet?: (url: string, options?: Record<string, unknown>) => Promise<unknown>) {
  const get = vi.fn(async (url: string, options?: Record<string, unknown>) => {
    if (customGet) return customGet(url, options)
    if (url.endsWith('/status')) return { success: true, message: '', data: buildMockStatusData('many-pending') }
    if (url.endsWith('/downloaders')) return { success: true, message: '', data: buildMockDownloaders() }
    if (url.endsWith('/cloud-mappings/candidates')) {
      return { success: true, message: '', data: buildMockCloudCandidates() }
    }
    if (url.endsWith('/release/preview')) {
      const params = (options?.params ?? {}) as Record<string, string>
      const days = Number(params.min_seeding_days ?? 7)
      const includeUnseeded = params.include_unseeded === 'true'
      return { success: true, message: '', data: buildMockReleasePreview(days, includeUnseeded) }
    }
    if (url === 'system/global') return { success: true, message: '', data: { GLOBAL_IMAGE_CACHE: false } }
    return { success: true, message: '', data: null }
  })
  const post = vi.fn(async (url: string, body?: unknown) => {
    if (url.endsWith('/cloud-mappings/preview')) {
      return {
        success: true,
        message: '',
        data: buildMockCloudPreview(body as Parameters<typeof buildMockCloudPreview>[0]),
      }
    }
    return { success: true, message: 'ok', data: null }
  })
  const put = vi.fn<(url?: string, body?: unknown) => Promise<{ success: boolean; message: string; data: null }>>(
    async () => ({ success: true, message: 'saved', data: null }),
  )
  const api: HostPluginApi = {
    get: get as unknown as HostPluginApi['get'],
    post: post as unknown as HostPluginApi['post'],
    put: put as unknown as HostPluginApi['put'],
  }
  return { api, get, post, put }
}

describe('Cirvel components integration', () => {
  it('places 连接密钥 right after 基础, adds 删除通知, and removes cloudDeleteEnabled from 保护标签', async () => {
    const { api } = createFakeHostApi()
    const wrapper = mount(SettingsPanel, {
      props: {
        api,
        initialConfig: {
          enabled: true,
          plugin_key: buildSamplePluginKey(0),
          cloud_delete_enabled: true,
          linked_cleanup_enabled: false,
          release_local_enabled: false,
          delete_notify_enabled: false,
        },
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()

    const groupLabels = wrapper.findAll('section.cv-group').map(el => el.attributes('aria-label'))
    expect(groupLabels).toEqual(['基础', '连接密钥', '整理与入库', '清理与空间释放', '用 MoviePilot 发通知'])

    // 仅开启删除网盘文件时不显示保护标签；且 VCombobox 不传 label
    const protectedSection = wrapper.find('#cv-protected-tags')
    expect(protectedSection.exists()).toBe(true)
    const combobox = wrapper.findComponent({ name: 'VCombobox' })
    expect(combobox.exists()).toBe(true)
    expect(combobox.props('label')).toBeUndefined()
    expect(wrapper.find('#cv-protected-tags').isVisible()).toBe(false)

    // 删除通知开关存在
    expect(wrapper.find('#cv-notify-delete').exists()).toBe(true)
  })

  it('requires cloud mapping preview even when plugin is disabled and unlocks save once previewed', async () => {
    const { api, post, put } = createFakeHostApi()
    const wrapper = mount(SettingsPanel, {
      props: {
        api,
        initialConfig: {
          enabled: false,
          plugin_key: buildSamplePluginKey(0),
          cloud_delete_enabled: true,
          cloud_mappings: [],
        },
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()

    const vm = wrapper.vm as unknown as { saveBlockedReason: string | null; commitSave: () => Promise<boolean> }

    // 空态文案应引导点击「添加对应」，不再承诺自动匹配
    expect(wrapper.text()).toContain('删除网盘文件与同步移除 STRM 共用这里的目录对应，改动后先试算再保存。')
    expect(wrapper.text()).toContain('添加对应')
    expect(wrapper.text()).not.toContain('直接整理到网盘的影片会自动匹配')

    const addBtn = wrapper.findAll('button').find(btn => btn.text().includes('添加对应'))
    expect(addBtn).toBeDefined()
    await addBtn!.trigger('click')
    await flushPromises()

    // 未启用态改了映射同样必须先试算再保存，不允许免试算直接保存
    expect(vm.saveBlockedReason).toBe('请先点「试算对应结果」核对后再保存')
    expect(await vm.commitSave()).toBe(false)
    expect(put).not.toHaveBeenCalled()

    // 未启用态试算按钮可直接点击，不被 runtimeActionsEnabled 锁死
    const previewBtn = wrapper.findAll('button').find(btn => btn.text().includes('试算对应结果'))
    expect(previewBtn).toBeDefined()
    expect(previewBtn!.attributes('disabled')).toBeUndefined()
    await previewBtn!.trigger('click')
    await flushPromises()
    expect(post).toHaveBeenCalledWith(
      'plugin/Cirvel/cloud-mappings/preview',
      expect.objectContaining({ storage: 'u115' }),
      expect.anything(),
    )

    // 试算通过后解锁保存
    expect(vm.saveBlockedReason).toBeNull()
    const ok = await vm.commitSave()
    expect(ok).toBe(true)
    expect(put).toHaveBeenCalledWith(
      'plugin/Cirvel',
      expect.objectContaining({
        enabled: false,
        cloud_mappings: expect.any(Array),
      }),
      expect.anything(),
    )
  })

  it('blocks saving when cloud delete or cloud strm remove is enabled without any configured cloud mapping', async () => {
    const { api, put } = createFakeHostApi()
    const wrapper = mount(SettingsPanel, {
      props: {
        api,
        initialConfig: {
          enabled: true,
          plugin_key: buildSamplePluginKey(0),
          cloud_delete_enabled: false,
          cloud_strm_remove_enabled: false,
          cloud_mappings: [],
        },
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()

    const vm = wrapper.vm as unknown as { saveBlockedReason: string | null; commitSave: () => Promise<boolean> }

    // 仅开启「删除网盘文件」但无目录对应时必须阻断保存
    await wrapper.find('#cv-delete-cloud').setValue(true)
    await flushPromises()
    expect(vm.saveBlockedReason).toBe('请先添加并试算至少一条「网盘目录对应」')
    expect(await vm.commitSave()).toBe(false)
    expect(put).not.toHaveBeenCalled()

    // 关闭「删除网盘文件」改为开启「同步移除 STRM」同样必须阻断保存
    await wrapper.find('#cv-delete-cloud').setValue(false)
    await wrapper.find('#cv-remove-cloud-strm').setValue(true)
    await flushPromises()
    expect(vm.saveBlockedReason).toBe('请先添加并试算至少一条「网盘目录对应」')
    expect(await vm.commitSave()).toBe(false)
    expect(put).not.toHaveBeenCalled()
  })

  it('emits @saved (not @save) from Config.vue on successful save', async () => {
    const { api, put } = createFakeHostApi()
    const wrapper = mount(Config, {
      props: {
        api,
        initialConfig: {
          enabled: true,
          plugin_key: buildSamplePluginKey(0),
          delete_notify_enabled: false,
        },
      },
      global: {
        plugins: [makeVuetify()],
        stubs: { VDialogCloseBtn: VDialogCloseBtnStub },
      },
    })
    await flushPromises()

    await wrapper.find('#cv-notify-delete').setValue(true)
    await flushPromises()

    const saveBtn = wrapper.findAll('button').find(btn => btn.text().trim() === '保存')
    expect(saveBtn).toBeDefined()
    await saveBtn!.trigger('click')
    await flushPromises()

    expect(wrapper.emitted('saved')).toBeTruthy()
    expect(wrapper.emitted('save')).toBeUndefined()
    expect(put).toHaveBeenCalledWith(
      'plugin/Cirvel',
      expect.objectContaining({ delete_notify_enabled: true }),
      expect.anything(),
    )
  })

  it('refreshes release preview strictly read-only without calling PUT save and explains equal-size Plex-delete rules', async () => {
    let previewCall = 0
    const { api, get, put } = createFakeHostApi(async (url: string, options?: Record<string, unknown>) => {
      if (url.endsWith('/status')) return { success: true, message: '', data: buildMockStatusData('normal') }
      if (url.endsWith('/downloaders')) return { success: true, message: '', data: buildMockDownloaders() }
      if (url.endsWith('/release/preview')) {
        previewCall += 1
        const params = (options?.params ?? {}) as Record<string, string>
        const days = Number(params.min_seeding_days ?? 7)
        const includeUnseeded = params.include_unseeded === 'true'
        if (previewCall === 1) {
          return { success: true, message: '', data: { state: 'building', scanned: 0, total: 0 } }
        }
        if (previewCall === 2) {
          return { success: true, message: '', data: { state: 'building', scanned: 10, total: 100 } }
        }
        return { success: true, message: '', data: buildMockReleasePreview(days, includeUnseeded) }
      }
      return { success: true, message: '', data: null }
    })

    const wrapper = mount(SettingsPanel, {
      props: {
        api,
        initialConfig: {
          enabled: true,
          plugin_key: buildSamplePluginKey(0),
          release_local_enabled: true,
          release_local_min_days: 7,
        },
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('同一部电影或同一集的 STRM 可访问且单文件字节数相等')
    expect(wrapper.text()).toContain('允许删除媒体')
    expect(wrapper.text()).toContain('同时释放没有做种任务的本地文件')
    expect(wrapper.text()).toContain('只移除 Plex 媒体库本地版本，不动下载源和种子')
    expect(wrapper.text()).toContain('正在核对媒体库本地与 STRM 副本，生成只读释放清单…')
    expect(wrapper.text()).not.toContain('仅处理仍在下载器做种的已整理本地影片')
    expect(get).toHaveBeenCalledWith(
      'plugin/Cirvel/release/preview',
      expect.objectContaining({
        params: expect.objectContaining({ min_seeding_days: '7', include_unseeded: 'false' }),
      }),
    )
    expect(put).not.toHaveBeenCalled()
  })

  it('requires preview, save, and confirm when expanding release_local scope with include_unseeded and keeps per-item keep', async () => {
    const status = buildMockStatusData('normal')
    status.release_local = {
      enabled: true,
      confirmed: true,
      confirmed_min_days: 7,
      min_seeding_days: 7,
      include_unseeded: false,
      kept_local_count: 0,
    }
    const { api, get, post, put } = createFakeHostApi(async (url: string, options?: Record<string, unknown>) => {
      if (url.endsWith('/status')) return { success: true, message: '', data: status }
      if (url.endsWith('/downloaders')) return { success: true, message: '', data: buildMockDownloaders() }
      if (url.endsWith('/release/preview')) {
        const params = (options?.params ?? {}) as Record<string, string>
        return {
          success: true,
          message: '',
          data: buildMockReleasePreview(Number(params.min_seeding_days ?? 7), params.include_unseeded === 'true'),
        }
      }
      return { success: true, message: '', data: null }
    })
    const confirmMock = vi.fn(async () => true)
    const wrapper = mount(SettingsPanel, {
      props: {
        api,
        hostSdk: {
          context: { pluginId: 'Cirvel' },
          api,
          ui: { confirm: confirmMock },
        },
        initialConfig: {
          enabled: true,
          plugin_key: buildSamplePluginKey(0),
          release_local_enabled: true,
          release_local_min_days: 7,
          release_local_include_unseeded: false,
          delete_notify_enabled: false,
        },
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()

    // 已确认状态下初始收起预览清单
    expect(wrapper.text()).toContain('已开启自动释放')
    expect(wrapper.text()).not.toContain('待确认释放清单')

    // 同屏修改无关开关（删除通知）再开启「同时释放没有做种任务的本地文件」扩范围
    await wrapper.find('#cv-notify-delete').setValue(true)
    await wrapper.find('#cv-release-include-unseeded').setValue(true)
    await flushPromises()

    // 扩范围立刻触发 include_unseeded=true 预览，且只发一次请求、展示无关联种子项
    const includeTrueCalls = get.mock.calls.filter(
      call =>
        String(call[0]).endsWith('/release/preview') &&
        ((call[1] as { params?: Record<string, string> } | undefined)?.params?.include_unseeded ?? '') === 'true',
    )
    expect(includeTrueCalls).toHaveLength(1)
    expect(wrapper.text()).toContain('待确认释放清单')
    expect(wrapper.text()).toContain('无风海域')
    expect(wrapper.text()).toContain('无关联种子 · 仅移除媒体库本地版本')

    // 逐项保留：点击第 3 项「无风海域」的保留本地
    const keepButtons = wrapper.findAll('button').filter(b => b.text().trim() === '保留本地')
    expect(keepButtons).toHaveLength(3)
    await keepButtons[2].trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('恢复已保留本地的 1 项')

    // 保留整个剧集包，确认时带上每集的键。
    await keepButtons[1].trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('恢复已保留本地的 2 项')

    // 点击确认：先保存 release_local_include_unseeded=true，再 POST /release/confirm 携带 include_unseeded=true 与 keep_local_unit_keys
    const confirmBtn = wrapper.findAll('button').find(b => b.text().includes('确认释放清单'))
    expect(confirmBtn).toBeDefined()
    await confirmBtn!.trigger('click')
    await flushPromises()

    expect(put).toHaveBeenCalledWith(
      'plugin/Cirvel',
      expect.objectContaining({
        release_local_enabled: true,
        release_local_min_days: 7,
        release_local_include_unseeded: true,
        delete_notify_enabled: false,
      }),
      expect.anything(),
    )
    expect(post).toHaveBeenCalledWith(
      'plugin/Cirvel/release/confirm',
      {
        min_seeding_days: 7,
        include_unseeded: true,
        keep_local_unit_keys: [
          'movie:tmdb:890105',
          ...Array.from({ length: 12 }, (_, i) => `tv:tmdb:890103:S01:E${String(i + 1).padStart(2, '0')}`),
        ],
      },
      expect.anything(),
    )

    // 收窄范围（关掉 include_unseeded）不要求重新确认；保存后再次打开则重新进入待确认
    await wrapper.find('#cv-release-include-unseeded').setValue(false)
    await flushPromises()
    expect(wrapper.text()).not.toContain('待确认释放清单')

    const vm = wrapper.vm as unknown as { commitSave: () => Promise<boolean> }
    expect(await vm.commitSave()).toBe(true)
    await flushPromises()

    await wrapper.find('#cv-release-include-unseeded').setValue(true)
    await flushPromises()
    expect(wrapper.text()).toContain('待确认释放清单')
  })

  it('aligns 今天 inline beside 替你做的 in StatusPanel to level desktop dual columns', async () => {
    const { api } = createFakeHostApi()
    const wrapper = mount(StatusPanel, {
      props: {
        api,
        twoColumn: true,
        hideNewArrivals: true,
        hideOnboarding: true,
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()

    const activitiesSection = wrapper.find('.cv-area-activities')
    const head = activitiesSection.find('.cv-section-head')
    expect(head.text()).toContain('替你做的')
    expect(head.text()).toContain('今天')

    // 第一个日期组不再单独渲染顶层日期行，第二个日期组才渲染「昨天」
    const dayGroups = activitiesSection.findAll('.cv-day-group')
    expect(dayGroups.length).toBeGreaterThanOrEqual(2)
    expect(dayGroups[0].find('.cv-day-label-wrap').exists()).toBe(false)
    expect(dayGroups[1].find('.cv-day-label-wrap').text()).toContain('昨天')
  })

  it('preserves unsaved sibling draft edits when confirming release checklist echoes @saved back to initialConfig', async () => {
    const { api, post, put } = createFakeHostApi()
    const confirmMock = vi.fn(async () => true)
    const wrapper = mount(SettingsPanel, {
      props: {
        api,
        hostSdk: {
          context: { pluginId: 'Cirvel' },
          api,
          ui: { confirm: confirmMock },
        },
        initialConfig: {
          enabled: true,
          plugin_key: buildSamplePluginKey(0),
          release_local_enabled: false,
          release_local_min_days: 7,
          delete_notify_enabled: false,
        },
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()

    // 用户先改同屏其他开关（删除通知），未点底栏保存，再打开释放本地并确认释放清单
    await wrapper.find('#cv-notify-delete').setValue(true)
    await wrapper.find('#cv-release-local').setValue(true)
    await flushPromises()

    const confirmBtn = wrapper.findAll('button').find(b => b.text().includes('确认释放清单'))
    expect(confirmBtn).toBeDefined()
    await confirmBtn!.trigger('click')
    await flushPromises()

    // 模拟 AppPage 收到 @saved 后把保存的快照回写到 initialConfig prop
    const savedEvents = wrapper.emitted('saved')
    expect(savedEvents).toBeTruthy()
    await wrapper.setProps({ initialConfig: { ...(savedEvents![0][0] as unknown as Record<string, unknown>) } })
    await flushPromises()

    expect(put).toHaveBeenCalledTimes(1)
    expect(post).toHaveBeenCalledWith(
      'plugin/Cirvel/release/confirm',
      { min_seeding_days: 7, include_unseeded: false },
      expect.anything(),
    )
    // 同屏未保存的删除通知改动仍保留在草稿中，未被回流重置
    expect((wrapper.find('#cv-notify-delete').element as HTMLInputElement).checked).toBe(true)
    expect((wrapper.vm as unknown as { dirtyCount: number }).dirtyCount).toBe(1)
  })

  it('uses snapshot total_groups and total_estimated_freed_bytes minus excluded items when paginated over 100 groups', async () => {
    const GIB = 1024 ** 3
    const page1Groups = Array.from({ length: 100 }, (_, i) => ({
      group_id: `g-${i}`,
      unit_keys: [`u-${i}`],
      title: `影片 ${i + 1}`,
      year: 2024,
      media_type: 'movie' as const,
      item_count: 1,
      estimated_freed_bytes: 10 * GIB,
      seeding_days: 12,
      torrent_names: [`t-${i}`],
    }))
    const { api } = createFakeHostApi(async (url: string) => {
      if (url.endsWith('/status')) return { success: true, message: '', data: buildMockStatusData('normal') }
      if (url.endsWith('/downloaders')) return { success: true, message: '', data: buildMockDownloaders() }
      if (url.endsWith('/release/preview')) {
        return {
          success: true,
          message: '',
          data: {
            state: 'ready',
            min_seeding_days: 7,
            total_groups: 300,
            total_estimated_freed_bytes: 300 * 10 * GIB,
            groups: page1Groups,
            seeding_groups: [],
            next_cursor: 'page-2',
            skipped_notes: [],
          },
        }
      }
      return { success: true, message: '', data: null }
    })
    const confirmMock = vi.fn(async () => false)

    const wrapper = mount(SettingsPanel, {
      props: {
        api,
        hostSdk: {
          context: { pluginId: 'Cirvel' },
          api,
          ui: { confirm: confirmMock },
        },
        initialConfig: {
          enabled: true,
          plugin_key: buildSamplePluginKey(0),
          release_local_enabled: true,
          release_local_min_days: 7,
        },
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()

    // 初始展示全量 300 部与 2.93 TB，而非仅已加载的 100 部
    expect(wrapper.text()).toContain('300 部 · 预计腾出 2.93 TB')

    // 排除第 1 部（10 GB）后，Chip 与确认框均按总量扣减显示 299 部与 2.92 TB
    const keepBtn = wrapper.findAll('button').find(b => b.text().trim() === '保留本地')
    expect(keepBtn).toBeDefined()
    await keepBtn!.trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('299 部 · 预计腾出 2.92 TB')

    const confirmBtn = wrapper.findAll('button').find(b => b.text().includes('确认释放清单'))
    expect(confirmBtn).toBeDefined()
    await confirmBtn!.trigger('click')
    await flushPromises()

    expect(confirmMock).toHaveBeenCalledWith(
      expect.objectContaining({
        content: expect.stringContaining('299 部影片（预计腾出 2.92 TB）'),
      }),
    )
  })

  it('syncs draft protectedTags and enabled before release confirm and requires preview refresh when tags change', async () => {
    const { api, get, post, put } = createFakeHostApi()
    const confirmMock = vi.fn(async () => true)
    const toastInfo = vi.fn()
    const wrapper = mount(SettingsPanel, {
      props: {
        api,
        hostSdk: {
          context: { pluginId: 'Cirvel' },
          api,
          ui: { confirm: confirmMock, toast: { info: toastInfo } },
        },
        initialConfig: {
          enabled: true,
          plugin_key: buildSamplePluginKey(0),
          release_local_enabled: true,
          release_local_min_days: 7,
          protected_tags: 'H&R',
          delete_notify_enabled: false,
        },
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()

    // 初始预览透传当前草稿 protected_tags
    expect(get).toHaveBeenCalledWith(
      'plugin/Cirvel/release/preview',
      expect.objectContaining({
        params: expect.objectContaining({ min_seeding_days: '7', protected_tags: 'H&R' }),
      }),
    )

    // 同屏修改无关开关（删除通知）并新增保护标签，未点底栏保存
    await wrapper.find('#cv-notify-delete').setValue(true)
    const combobox = wrapper.findComponent({ name: 'VCombobox' })
    combobox.vm.$emit('update:modelValue', ['H&R', '保种'])
    await flushPromises()

    // 修改保护标签后，已有 ready 快照立即标记过期并展示刷新提示
    expect(wrapper.text()).toContain('保护标签已改动，请先刷新清单核对后再确认。')

    // 未刷新直接点确认必须被拦住，不得按旧标签调用确认
    const confirmBtn = wrapper.findAll('button').find(b => b.text().includes('确认释放清单'))
    expect(confirmBtn).toBeDefined()
    await confirmBtn!.trigger('click')
    await flushPromises()
    expect(toastInfo).toHaveBeenCalledWith(expect.stringContaining('保护标签已改动'))
    expect(confirmMock).not.toHaveBeenCalled()
    expect(put).not.toHaveBeenCalled()
    expect(post).not.toHaveBeenCalled()

    // 点击「刷新释放清单」后透传新草稿 protected_tags
    const refreshBtn = wrapper.findAll('button').find(b => b.text().includes('刷新释放清单'))
    expect(refreshBtn).toBeDefined()
    await refreshBtn!.trigger('click')
    await flushPromises()
    expect(get).toHaveBeenCalledWith(
      'plugin/Cirvel/release/preview',
      expect.objectContaining({
        params: expect.objectContaining({ min_seeding_days: '7', protected_tags: 'H&R,保种' }),
      }),
    )
    expect(wrapper.text()).not.toContain('保护标签已改动，请先刷新清单核对后再确认。')

    // 刷新后再确认：先 PUT 保存新 protected_tags 与 enabled，再 POST /release/confirm，且不覆盖同屏未保存的其他开关
    await confirmBtn!.trigger('click')
    await flushPromises()
    expect(put).toHaveBeenCalledTimes(1)
    expect(put).toHaveBeenCalledWith(
      'plugin/Cirvel',
      expect.objectContaining({
        enabled: true,
        release_local_enabled: true,
        release_local_min_days: 7,
        protected_tags: 'H&R,保种',
        delete_notify_enabled: false,
      }),
      expect.anything(),
    )
    expect(post).toHaveBeenCalledWith(
      'plugin/Cirvel/release/confirm',
      { min_seeding_days: 7, include_unseeded: false },
      expect.anything(),
    )

    const savedEvents = wrapper.emitted('saved')
    expect(savedEvents).toBeTruthy()
    await wrapper.setProps({ initialConfig: { ...(savedEvents![0][0] as unknown as Record<string, unknown>) } })
    await flushPromises()
    expect((wrapper.find('#cv-notify-delete').element as HTMLInputElement).checked).toBe(true)
    expect((wrapper.vm as unknown as { dirtyCount: number }).dirtyCount).toBe(1)

    // 清空全部保护标签后刷新预览，应显式透传空字符串 protected_tags="" 而非省略参数
    combobox.vm.$emit('update:modelValue', [])
    await flushPromises()
    const recalcBtn = wrapper.findAll('button').find(b => b.text().includes('刷新释放清单'))
    if (recalcBtn) {
      await recalcBtn.trigger('click')
      await flushPromises()
    } else {
      const recheckBtn = wrapper.findAll('button').find(b => b.text().includes('重新核对'))
      expect(recheckBtn).toBeDefined()
      await recheckBtn!.trigger('click')
      await flushPromises()
    }
    expect(get).toHaveBeenCalledWith(
      'plugin/Cirvel/release/preview',
      expect.objectContaining({
        params: expect.objectContaining({ min_seeding_days: '7', protected_tags: '' }),
      }),
    )
  })

  it('backfills auto-generated plugin_key after first-time enable save', async () => {
    const generatedKey = buildSamplePluginKey(2)
    let savedEnabled = false
    const { api, get, put } = createFakeHostApi(async (url: string) => {
      if (url.endsWith('/status')) {
        const status = buildMockStatusData('first-install')
        status.enabled = savedEnabled
        status.connection.plugin_key = savedEnabled ? generatedKey : ''
        return { success: true, message: '', data: status }
      }
      if (url.endsWith('/downloaders')) return { success: true, message: '', data: buildMockDownloaders() }
      return { success: true, message: '', data: null }
    })
    put.mockImplementation(async (...args) => {
      const body = args[1] as Record<string, unknown> | undefined
      savedEnabled = Boolean(body?.enabled)
      return { success: true, message: 'saved', data: null }
    })

    const wrapper = mount(SettingsPanel, {
      props: {
        api,
        initialConfig: {
          enabled: false,
          plugin_key: '',
        },
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('启用插件后自动生成密钥')
    const statusCallsBefore = get.mock.calls.filter(call => String(call[0]).endsWith('/status')).length

    await wrapper.find('#cv-enabled').setValue(true)
    await flushPromises()

    const vm = wrapper.vm as unknown as { commitSave: () => Promise<boolean>; dirtyCount: number }
    expect(await vm.commitSave()).toBe(true)
    await flushPromises()

    const statusCallsAfter = get.mock.calls.filter(call => String(call[0]).endsWith('/status')).length
    expect(statusCallsAfter).toBe(statusCallsBefore + 1)
    expect(wrapper.text()).toContain(`${generatedKey.slice(0, 8)}••••••${generatedKey.slice(-4)}`)

    // 父组件将 @saved 回写到 initialConfig 时应保留自动回填的 plugin_key 且 dirtyCount 为 0
    const savedEvents = wrapper.emitted('saved')
    expect(savedEvents).toBeTruthy()
    expect((savedEvents![0][0] as unknown as Record<string, unknown>).plugin_key).toBe(generatedKey)
    await wrapper.setProps({ initialConfig: { ...(savedEvents![0][0] as unknown as Record<string, unknown>) } })
    await flushPromises()
    expect(wrapper.text()).toContain(`${generatedKey.slice(0, 8)}••••••${generatedKey.slice(-4)}`)
    expect(vm.dirtyCount).toBe(0)
  })

  it('never renders legacy force-release buttons in StatusPanel and relies on structured category/retryable', async () => {
    const { api } = createFakeHostApi()
    const wrapper = mount(StatusPanel, {
      props: { api, twoColumn: true, hideNewArrivals: true, hideOnboarding: true },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('等你决定')
    expect(wrapper.text()).toContain('确认前不会自动删除文件')
    expect(wrapper.text()).toContain('前往设置')
    expect(wrapper.text()).not.toContain('仍然释放')
    expect(wrapper.text()).not.toContain('网盘文件比本地小很多')
  })

  it('renders CirvelSaveBar actions without host DOM sniffing', async () => {
    const wrapper = mount(CirvelSaveBar, {
      props: { dirtyCount: 2, mode: 'page' },
      global: { plugins: [makeVuetify()] },
    })
    expect(wrapper.text()).toContain('2 项修改尚未保存')
    const saveBtn = wrapper.findAll('button').find(b => b.text().trim() === '保存')
    await saveBtn!.trigger('click')
    expect(wrapper.emitted('save')).toHaveLength(1)
  })
})
