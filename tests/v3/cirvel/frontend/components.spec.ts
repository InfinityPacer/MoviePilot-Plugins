import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import { createVuetify } from 'vuetify'
import * as components from 'vuetify/components'
import * as directives from 'vuetify/directives'

import AppPage from '@/components/AppPage.vue'
import CirvelSaveBar from '@/components/CirvelSaveBar.vue'
import CirvelStage from '@/components/CirvelStage.vue'
import Config from '@/components/Config.vue'
import Dashboard from '@/components/Dashboard.vue'
import DialogHeader from '@/components/DialogHeader.vue'
import NewArrivalsStrip from '@/components/NewArrivalsStrip.vue'
import Page from '@/components/Page.vue'
import SettingsPanel from '@/components/SettingsPanel.vue'
import StatusPanel from '@/components/StatusPanel.vue'
import type { HostPluginApi } from '@/types/cirvel'

import { buildEmptyStatusData } from './fixtures/emptyScenarios'
import {
  buildMockCloudCandidates,
  buildMockCloudPreview,
  buildMockDownloaders,
  buildMockReleasePreview,
  buildMockReleaseSearchItems,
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
    if (customGet) {
      const res = await customGet(url, options)
      if (res !== undefined) return res
    }
    if (url.endsWith('/status')) return { success: true, message: '', data: buildMockStatusData('many-pending') }
    if (url.endsWith('/downloaders')) return { success: true, message: '', data: buildMockDownloaders() }
    if (url.endsWith('/cloud-mappings/candidates')) {
      return { success: true, message: '', data: buildMockCloudCandidates() }
    }
    if (url.endsWith('/release/search')) {
      const params = (options?.params ?? {}) as Record<string, string>
      return { success: true, message: '', data: buildMockReleaseSearchItems(params.q ?? '') }
    }
    if (url.endsWith('/release/preview')) {
      const params = (options?.params ?? {}) as Record<string, unknown>
      const days = Number(params.min_seeding_days ?? 7)
      const includeUnseeded = params.include_unseeded === 'true'
      const skipFavorites = params.skip_favorites === 'true'
      const rawCols = params.skip_collections
      const skipCollections = Array.isArray(rawCols)
        ? rawCols.map(String)
        : typeof rawCols === 'string' && rawCols
          ? [rawCols]
          : []
      return {
        success: true,
        message: '',
        data: buildMockReleasePreview(days, includeUnseeded, { skipFavorites, skipCollections }),
      }
    }
    if (url === 'system/global') return { success: true, message: '', data: { GLOBAL_IMAGE_CACHE: false } }
    return { success: true, message: '', data: null }
  })
  const post = vi.fn<(url: string, body?: unknown) => Promise<unknown>>(async (url: string, body?: unknown) => {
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
    expect(groupLabels).toEqual(['基础', '连接密钥', '入库与订阅', '清理与空间释放', '用 MoviePilot 发通知'])

    // 仅开启删除网盘文件时不显示保护标签；且 VCombobox 不传 label
    const protectedSection = wrapper.find('#cv-protected-tags')
    expect(protectedSection.exists()).toBe(true)
    const combobox = wrapper.findAllComponents({ name: 'VCombobox' }).find(c => c.find('#cv-protected-tags').exists())
    expect(combobox).toBeDefined()
    expect(combobox!.props('label')).toBeUndefined()
    expect(wrapper.find('#cv-protected-tags').isVisible()).toBe(false)

    // 删除通知开关、删片后取消订阅开关（默认关闭）与新版订阅进度同步文案存在
    expect(wrapper.find('#cv-notify-delete').exists()).toBe(true)
    const cancelSubToggle = wrapper.find('#cv-delete-cancel-sub')
    expect(cancelSubToggle.exists()).toBe(true)
    expect((cancelSubToggle.element as HTMLInputElement).checked).toBe(false)
    expect(wrapper.text()).toContain('删片后取消订阅')
    expect(wrapper.text()).toContain('在 Plex 删空整部电影或剧集某一季')
    expect(wrapper.text()).toContain('整理历史中删除文件不触发')
    expect(wrapper.text()).toContain('同步在库剧集到订阅进度')
    expect(wrapper.text()).toContain('把 Plex 已有但订阅漏记的集数标为已下载，防止手动下载或外部入库后又被订阅重下。')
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

    // 空态文案应引导直接输入或点选路径并强调多库共用总目录
    expect(wrapper.text()).toContain(
      '删除网盘文件与同步移除 STRM 共用这里的目录对应，支持直接输入或点选路径。多个媒体库共用同一上级目录时填一条总目录即可，改动后先试算再保存。',
    )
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

    expect(wrapper.text()).toContain('做种期满且网盘 STRM 可用时自动移除 Plex 本地副本')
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
    // 仍在做种期的条目同列表展示，但上方可执行计数与容量不含做种项（3 部 = 31.4 + 16.2 + 18.5 = 66.1 GB）
    expect(wrapper.text()).toContain('北岸气象站 第 1 季')
    expect(wrapper.text()).toContain('仍在做种')
    expect(wrapper.text()).toContain('3 部 · 预计腾出 66.1 GB')

    // 逐项保留：点击第 3 项「无风海域」立即调用 POST /release/keep 保存并从候选移除
    const keepButtons = wrapper.findAll('button').filter(b => b.text().trim() === '保留本地')
    expect(keepButtons).toHaveLength(5)
    await keepButtons[2].trigger('click')
    await flushPromises()
    expect(post).toHaveBeenCalledWith(
      'plugin/Cirvel/release/keep',
      {
        items: [
          expect.objectContaining({
            title: '无风海域',
            year: 2024,
            item_count: 1,
            unit_keys: ['movie:tmdb:890105'],
          }),
        ],
      },
      expect.anything(),
    )
    expect(wrapper.text()).toContain('将释放 2 部 · 预计腾出 47.6 GB')
    expect(wrapper.text()).toContain('已保留本地 1 项，不会自动释放。')

    // 保留整个剧集包，立即提交整季全部 unit_keys
    const keepSeasonBtn = wrapper
      .findAll('.cv-release-row')
      .find(row => row.text().includes('港口信号灯 第 1 季'))
      ?.find('button')
    expect(keepSeasonBtn).toBeDefined()
    await keepSeasonBtn!.trigger('click')
    await flushPromises()
    expect(post).toHaveBeenCalledWith(
      'plugin/Cirvel/release/keep',
      {
        items: [
          expect.objectContaining({
            title: '港口信号灯 第 1 季',
            item_count: 12,
            unit_keys: Array.from({ length: 12 }, (_, i) => `tv:tmdb:890103:S01:E${String(i + 1).padStart(2, '0')}`),
          }),
        ],
      },
      expect.anything(),
    )
    expect(wrapper.text()).toContain('将释放 1 部 · 预计腾出 31.4 GB')

    // 提前保留仍在做种期的整季包，不影响上方当前可执行数量与容量，立即提交全部 unit_keys
    const seedingKeepBtn = wrapper
      .findAll('.cv-release-row')
      .find(row => row.text().includes('北岸气象站 第 1 季'))
      ?.find('button')
    expect(seedingKeepBtn).toBeDefined()
    await seedingKeepBtn!.trigger('click')
    await flushPromises()
    expect(post).toHaveBeenCalledWith(
      'plugin/Cirvel/release/keep',
      {
        items: [
          expect.objectContaining({
            title: '北岸气象站 第 1 季',
            item_count: 4,
            unit_keys: Array.from({ length: 4 }, (_, i) => `tv:tmdb:890201:S01:E${String(i + 1).padStart(2, '0')}`),
          }),
        ],
      },
      expect.anything(),
    )
    expect(wrapper.text()).toContain('将释放 1 部 · 预计腾出 31.4 GB')
    expect(wrapper.findAll('.cv-release-row').some(r => r.text().includes('北岸气象站 第 1 季'))).toBe(false)

    // 点击确认：先保存 release_local_include_unseeded=true，再 POST /release/confirm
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
        skip_favorites: false,
        skip_collections: [],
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

  it('renders cohesive 替你做的 filter header, integrated day headers, and resident 联动概况 right column in StatusPanel', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date(2026, 11, 30, 15, 0, 0))
    try {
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
      expect(head.text()).toContain('全部')
      expect(head.text()).toContain('清理与释放')
      expect(head.text()).toContain('订阅进度')
      expect(head.text()).not.toContain('最近入库')

      // 日期分组标题集成在各日卡片顶部（今天 / 昨天）
      const dayHeaders = activitiesSection.findAll('.cv-day-header')
      expect(dayHeaders.length).toBeGreaterThanOrEqual(2)
      expect(dayHeaders[0].text()).toContain('今天')
      expect(dayHeaders[1].text()).toContain('昨天')

      // 右栏常驻联动概况区域存在
      const overview = wrapper.find('.cv-area-overview')
      expect(overview.exists()).toBe(true)
      expect(overview.text()).toContain('联动概况')
    } finally {
      vi.useRealTimers()
    }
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
      { min_seeding_days: 7, include_unseeded: false, skip_favorites: false, skip_collections: [] },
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
    const combobox = wrapper.findAllComponents({ name: 'VCombobox' }).find(c => c.find('#cv-protected-tags').exists())!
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
      { min_seeding_days: 7, include_unseeded: false, skip_favorites: false, skip_collections: [] },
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

  it('keeps load-more reachable after keeping all loaded rows, displays kept count by item, and supports seeding-only restore/confirm', async () => {
    const GIB = 1024 ** 3
    const page1 = {
      state: 'ready' as const,
      min_seeding_days: 7,
      include_unseeded: false,
      total_groups: 4,
      total_estimated_freed_bytes: 40 * GIB,
      groups: [
        {
          group_id: 'g-1',
          unit_keys: ['u-1'],
          title: '可执行一',
          year: 2024,
          media_type: 'movie' as const,
          item_count: 1,
          estimated_freed_bytes: 10 * GIB,
          seeding_days: 12,
          torrent_names: ['t-1'],
        },
        {
          group_id: 'g-2',
          unit_keys: ['u-2'],
          title: '可执行二',
          year: 2024,
          media_type: 'movie' as const,
          item_count: 1,
          estimated_freed_bytes: 10 * GIB,
          seeding_days: 11,
          torrent_names: ['t-2'],
        },
      ],
      seeding_groups: [
        {
          group_id: 's-1',
          unit_keys: ['s-1-e1', 's-1-e2'],
          title: '仍在做种剧集',
          year: 2025,
          media_type: 'tv' as const,
          item_count: 2,
          estimated_freed_bytes: 25 * GIB,
          seeding_days: 2,
          torrent_names: ['ts-1'],
        },
      ],
      next_cursor: '2',
      skipped_notes: [],
    }
    const page2 = {
      ...page1,
      groups: [
        {
          group_id: 'g-3',
          unit_keys: ['u-3'],
          title: '可执行三',
          year: 2024,
          media_type: 'movie' as const,
          item_count: 1,
          estimated_freed_bytes: 10 * GIB,
          seeding_days: 10,
          torrent_names: ['t-3'],
        },
        {
          group_id: 'g-4',
          unit_keys: ['u-4'],
          title: '可执行四',
          year: 2024,
          media_type: 'movie' as const,
          item_count: 1,
          estimated_freed_bytes: 10 * GIB,
          seeding_days: 9,
          torrent_names: ['t-4'],
        },
      ],
      next_cursor: null,
    }
    const status = buildMockStatusData('normal')
    status.kept_local_count = 12
    status.release_local = {
      enabled: true,
      confirmed: false,
      confirmed_min_days: null,
      min_seeding_days: 7,
      include_unseeded: false,
      kept_local_count: 12,
      kept_items: [],
    }

    const storedKept: Array<{
      title: string
      year?: number | null
      media_type?: 'movie' | 'tv' | null
      item_count: number
      estimated_freed_bytes?: number
      unit_keys: string[]
    }> = []
    let storedKeptCount = 12

    const { api, get, post } = createFakeHostApi(async (url: string, options?: Record<string, unknown>) => {
      if (url.endsWith('/status')) return { success: true, message: '', data: status }
      if (url.endsWith('/downloaders')) return { success: true, message: '', data: buildMockDownloaders() }
      if (url.endsWith('/release/preview')) {
        const cursor = ((options?.params ?? {}) as Record<string, string>).cursor
        return { success: true, message: '', data: cursor === '2' ? page2 : page1 }
      }
      return { success: true, message: '', data: null }
    })
    post.mockImplementation(async (url: string, body?: unknown) => {
      if (url.endsWith('/release/keep')) {
        const req = (body ?? {}) as { items?: typeof storedKept }
        for (const it of req.items ?? []) {
          storedKept.unshift(it)
          storedKeptCount += 1
        }
        return {
          success: true,
          message: '已设为保留本地',
          data: {
            enabled: true,
            confirmed: false,
            confirmed_min_days: null,
            min_seeding_days: 7,
            include_unseeded: false,
            kept_local_count: storedKeptCount,
            kept_items: [...storedKept],
          },
        }
      }
      if (url.endsWith('/release/restore-kept')) {
        const req = (body ?? {}) as { unit_keys?: string[] }
        if (req.unit_keys?.length) {
          const removeSet = new Set(req.unit_keys)
          const remaining = storedKept.filter(it => !it.unit_keys.some(k => removeSet.has(k)))
          storedKept.splice(0, storedKept.length, ...remaining)
          storedKeptCount = Math.max(0, storedKeptCount - 1)
          return {
            success: true,
            message: '已取消保留',
            data: {
              enabled: true,
              confirmed: false,
              confirmed_min_days: null,
              min_seeding_days: 7,
              include_unseeded: false,
              kept_local_count: storedKeptCount,
              kept_items: [...storedKept],
            },
          }
        }
        storedKept.splice(0, storedKept.length)
        storedKeptCount = 0
        return {
          success: true,
          message: '已恢复全部保留本地记录',
          data: {
            enabled: true,
            confirmed: false,
            confirmed_min_days: null,
            min_seeding_days: 7,
            include_unseeded: false,
            kept_local_count: 0,
            kept_items: [],
          },
        }
      }
      return { success: true, message: 'ok', data: null }
    })
    const confirmMock = vi.fn(async () => true)

    const wrapper = mount(SettingsPanel, {
      props: {
        api,
        hostSdk: { context: { pluginId: 'Cirvel' }, api, ui: { confirm: confirmMock } },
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

    // 保留数量按「项」展示，且可执行数量与容量不含 25 GB 的仍在做种项
    expect(wrapper.text()).toContain('已保留本地 12 项，不会自动释放。')
    expect(wrapper.text()).not.toContain('12 部本地影片')
    expect(wrapper.text()).toContain('将释放 4 部 · 预计腾出 40 GB')
    expect(wrapper.text()).toContain('仍在做种剧集')
    expect(wrapper.text()).toContain('加载更多（已显示 2 / 共 4 部）')

    // 将第 1 页全部 2 个可执行项和 1 个做种项全部点「保留本地」，立即调用 /release/keep 保存
    for (let i = 0; i < 3; i += 1) {
      const btn = wrapper.findAll('button').find(b => b.text().trim() === '保留本地')
      expect(btn).toBeDefined()
      await btn!.trigger('click')
      await flushPromises()
    }
    expect(wrapper.text()).toContain('将释放 2 部 · 预计腾出 20 GB')
    expect(wrapper.text()).toContain('已保留本地 15 项，不会自动释放。')

    // 全部保留后「加载更多」按钮依然可用
    const loadMoreBtn = wrapper.findAll('button').find(b => b.text().includes('加载更多（还有 2 部未显示）'))
    expect(loadMoreBtn).toBeDefined()
    await loadMoreBtn!.trigger('click')
    await flushPromises()

    expect(get).toHaveBeenCalledWith(
      'plugin/Cirvel/release/preview',
      expect.objectContaining({ params: expect.objectContaining({ cursor: '2', limit: '500' }) }),
    )
    expect(wrapper.text()).toContain('可执行三')
    expect(wrapper.text()).toContain('可执行四')
    expect(wrapper.findAll('.cv-release-row').some(r => r.text().includes('可执行一'))).toBe(false)

    // 常驻已保留名单已紧凑展示，支持收起/展开并对单项点击「取消保留」
    const collapseKeptBtn = wrapper.findAll('button').find(b => b.text().includes('收起'))
    expect(collapseKeptBtn).toBeDefined()
    await collapseKeptBtn!.trigger('click')
    await flushPromises()
    const expandKeptBtn = wrapper.findAll('button').find(b => b.text().includes('展开查看'))
    expect(expandKeptBtn).toBeDefined()
    await expandKeptBtn!.trigger('click')
    await flushPromises()

    const cancelKeepBtn = wrapper
      .findAll('.cv-kept-row')
      .find(row => row.text().includes('仍在做种剧集'))
      ?.find('button')
    expect(cancelKeepBtn).toBeDefined()
    await cancelKeepBtn!.trigger('click')
    await flushPromises()
    expect(post).toHaveBeenCalledWith(
      'plugin/Cirvel/release/restore-kept',
      { unit_keys: ['s-1-e1', 's-1-e2'] },
      expect.anything(),
    )
    expect(wrapper.text()).toContain('已保留本地 14 项，不会自动释放。')

    // 点击「全部重新允许释放」时确认框同样按「项」计量
    const restoreKeptBtn = wrapper.findAll('button').find(b => b.text().trim() === '全部重新允许释放')
    expect(restoreKeptBtn).toBeDefined()
    await restoreKeptBtn!.trigger('click')
    await flushPromises()
    expect(confirmMock).toHaveBeenCalledWith(
      expect.objectContaining({
        content: expect.stringContaining('14 项已保留本地的条目'),
      }),
    )
    expect(wrapper.text()).not.toContain('已保留本地 14 项')
  })

  it('persists keep-local immediately without trapping user with unsaved-keep blockers on collapse, save, or leave', async () => {
    const status = buildMockStatusData('normal')
    status.release_local = {
      enabled: true,
      confirmed: true,
      confirmed_min_days: 7,
      min_seeding_days: 7,
      include_unseeded: false,
      kept_local_count: 0,
      kept_items: [],
    }
    const { api, post, put } = createFakeHostApi(async (url: string, options?: Record<string, unknown>) => {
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
    const confirmMock = vi.fn(async () => false)
    const wrapper = mount(SettingsPanel, {
      props: {
        api,
        hostSdk: { context: { pluginId: 'Cirvel' }, api, ui: { confirm: confirmMock } },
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

    // 打开「重新核对」并立即保留仍在做种期的整季包
    const recheckBtn = wrapper.findAll('button').find(b => b.text().trim() === '重新核对')
    expect(recheckBtn).toBeDefined()
    await recheckBtn!.trigger('click')
    await flushPromises()

    const seedingKeepBtn = wrapper
      .findAll('.cv-release-row')
      .find(row => row.text().includes('北岸气象站 第 1 季'))
      ?.find('button')
    expect(seedingKeepBtn).toBeDefined()
    await seedingKeepBtn!.trigger('click')
    await flushPromises()

    expect(post).toHaveBeenCalledWith(
      'plugin/Cirvel/release/keep',
      {
        items: [
          expect.objectContaining({
            title: '北岸气象站 第 1 季',
            unit_keys: Array.from({ length: 4 }, (_, i) => `tv:tmdb:890201:S01:E${String(i + 1).padStart(2, '0')}`),
          }),
        ],
      },
      expect.anything(),
    )

    // 保留项已立即持久化，直接离开或收起清单不再弹窗拦截，修改其他设置也可直接保存
    const vm = wrapper.vm as unknown as {
      saveBlockedReason: string | null
      commitSave: () => Promise<boolean>
      confirmLeaveIfDirty: () => Promise<boolean>
    }
    expect(await vm.confirmLeaveIfDirty()).toBe(true)
    expect(confirmMock).not.toHaveBeenCalled()

    await wrapper.find('#cv-notify-delete').setValue(true)
    await flushPromises()
    expect(vm.saveBlockedReason).toBeNull()
    expect(await vm.commitSave()).toBe(true)
    expect(put).toHaveBeenCalledTimes(1)

    const collapseBtn = wrapper.findAll('button').find(b => b.text().trim() === '收起')
    expect(collapseBtn).toBeDefined()
    await collapseBtn!.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('已开启自动释放')
    expect(wrapper.text()).toContain('已保留本地 1 项，不会自动释放。')
  })

  it('supports seeding-only preview and syncs releaseConfirmed to false if confirm fails after expanding scope', async () => {
    const GIB = 1024 ** 3
    const status = buildMockStatusData('normal')
    status.release_local = {
      enabled: true,
      confirmed: true,
      confirmed_min_days: 7,
      min_seeding_days: 7,
      include_unseeded: false,
      kept_local_count: 0,
      kept_items: [],
    }
    const { api, post, put } = createFakeHostApi(async (url: string) => {
      if (url.endsWith('/status')) return { success: true, message: '', data: status }
      if (url.endsWith('/downloaders')) return { success: true, message: '', data: buildMockDownloaders() }
      if (url.endsWith('/release/preview')) {
        return {
          success: true,
          message: '',
          data: {
            state: 'ready',
            min_seeding_days: 3,
            include_unseeded: false,
            total_groups: 0,
            total_estimated_freed_bytes: 0,
            groups: [],
            seeding_groups: [
              {
                group_id: 's-only',
                unit_keys: ['tv:tmdb:100:S01:E01', 'tv:tmdb:100:S01:E02'],
                title: '仅做种剧集',
                year: 2025,
                media_type: 'tv',
                item_count: 2,
                estimated_freed_bytes: 15 * GIB,
                seeding_days: 1,
                torrent_names: ['Only.Seeding.S01'],
              },
            ],
            next_cursor: null,
            skipped_notes: [],
          },
        }
      }
      return { success: true, message: '', data: null }
    })
    post.mockImplementation(async (url: string) => {
      if (url.endsWith('/release/confirm')) return { success: false, message: 'network error', data: null }
      return {
        success: true,
        message: '已设为保留本地',
        data: {
          enabled: true,
          confirmed: true,
          confirmed_min_days: 7,
          min_seeding_days: 7,
          include_unseeded: false,
          kept_local_count: 1,
          kept_items: [
            {
              title: '仅做种剧集',
              year: 2025,
              media_type: 'tv',
              item_count: 2,
              estimated_freed_bytes: 15 * GIB,
              unit_keys: ['tv:tmdb:100:S01:E01', 'tv:tmdb:100:S01:E02'],
            },
          ],
        },
      }
    })
    const confirmMock = vi.fn(async () => true)
    const wrapper = mount(SettingsPanel, {
      props: {
        api,
        hostSdk: { context: { pluginId: 'Cirvel' }, api, ui: { confirm: confirmMock } },
        initialConfig: {
          enabled: true,
          plugin_key: buildSamplePluginKey(0),
          release_local_enabled: true,
          release_local_min_days: 7,
          release_local_include_unseeded: false,
        },
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()

    // 调低天数至 3 触发待确认清单：0 部可执行、列表仍展示仅做种项并允许提前保留
    await wrapper.find('#cv-min-seed-days').setValue('3')
    await flushPromises()
    expect(wrapper.text()).toContain('将释放 0 部 · 预计腾出 0 B')
    expect(wrapper.text()).toContain('仅做种剧集')
    expect(wrapper.text()).toContain('仍在做种')

    const keepBtn = wrapper.findAll('button').find(b => b.text().trim() === '保留本地')
    expect(keepBtn).toBeDefined()
    await keepBtn!.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('已保留本地 1 项，不会自动释放。')

    // 点确认：先置 PUT 保存 min_days=3 成功，紧接着 POST /release/confirm 失败；确认态已同步置为未确认
    const confirmBtn = wrapper.findAll('button').find(b => b.text().includes('确认释放清单'))
    expect(confirmBtn).toBeDefined()
    await confirmBtn!.trigger('click')
    await flushPromises()

    expect(put).toHaveBeenCalledTimes(1)
    expect(wrapper.text()).toContain('待确认释放清单')

    // 即使随后把天数改回 7，因为后端确认已失效，清单仍保持待确认而不会误显示已开启
    await wrapper.find('#cv-min-seed-days').setValue('7')
    await flushPromises()
    expect(wrapper.text()).toContain('待确认释放清单')
  })

  it('falls back to mirrored still backdrop without C emblem or fake arrivals when no backdrop exists or real image breaks', async () => {
    const baseProps = {
      connected: true,
      serverName: 'LabPlex',
      stats: { weekAddedTitles: 0, weekFreedBytes: 16 * 1024 ** 2, totalFreedBytes: 16 * 1024 ** 2 },
      pendingDecisionCount: 0,
    }

    // 1. 无最近入库时显示镜像兜底剧照，无大 C 叠图，也不冒充入库条目
    const emptyStage = mount(CirvelStage, {
      props: { ...baseProps, compact: true, newArrivals: [] },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()
    expect(emptyStage.find('.cv-stage__emblem').exists()).toBe(false)
    expect(emptyStage.find('.cv-stage--fallback-backdrop').exists()).toBe(true)
    const fallbackImg = emptyStage.find('.cv-stage__backdrop')
    expect(fallbackImg.exists()).toBe(true)
    expect(fallbackImg.classes()).toContain('cv-stage__backdrop--fallback')
    expect(fallbackImg.attributes('alt')).toBe('')
    expect(fallbackImg.attributes('src')).toBeTruthy()
    expect(emptyStage.text()).not.toContain('最新入库')

    // 2. 有真实剧照时优先显示真实图且不应用兜底镜像；加载失败后自动回落到镜像兜底图
    const realStage = mount(CirvelStage, {
      props: {
        ...baseProps,
        compact: true,
        newArrivals: [
          {
            id: 'ingest:1',
            title: '极昼观测站',
            year: 2025,
            mediaType: 'tv',
            specLabel: '4K',
            timeLabel: '刚刚',
            completedAt: 1_735_300_000,
            stageBackdropUrl: 'https://image.tmdb.org/t/p/w1280/demo.jpg',
            cardBackdropUrl: 'https://image.tmdb.org/t/p/w500/demo.jpg',
          },
        ],
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()
    expect(realStage.find('.cv-stage--fallback-backdrop').exists()).toBe(false)
    const realImg = realStage.find('.cv-stage__backdrop')
    expect(realImg.classes()).not.toContain('cv-stage__backdrop--fallback')
    expect(realImg.attributes('src')).toBe('https://image.tmdb.org/t/p/w500/demo.jpg')
    expect(realStage.text()).toContain('最新入库 · 极昼观测站')

    await realImg.trigger('error')
    await flushPromises()
    expect(realStage.find('.cv-stage--fallback-backdrop').exists()).toBe(true)
    expect(realStage.find('.cv-stage__backdrop').classes()).toContain('cv-stage__backdrop--fallback')
    expect(realStage.find('.cv-stage__emblem').exists()).toBe(false)

    // 3. 弹窗 Page 维持无剧照兜底舞台；首页小组件 Dashboard 采用联动状态卡片布局且不伪造新片提示或剧照背景
    const noPosterStatus = buildMockStatusData('normal')
    noPosterStatus.recent_activities = (noPosterStatus.recent_activities ?? []).filter(a => a.kind !== 'library_new')
    const { api } = createFakeHostApi(async (url: string) => {
      if (url.endsWith('/status')) return { success: true, message: '', data: noPosterStatus }
      if (url === 'system/global') return { success: true, message: '', data: { GLOBAL_IMAGE_CACHE: false } }
      return { success: true, message: '', data: null }
    })

    const pageDialog = mount(Page, {
      props: { api },
      global: { plugins: [makeVuetify()], stubs: { VDialogCloseBtn: VDialogCloseBtnStub } },
    })
    const widget = mount(Dashboard, {
      props: { api, allowRefresh: false },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()

    expect(pageDialog.find('.cv-stage__backdrop--fallback').exists()).toBe(true)
    expect(pageDialog.find('.cv-stage__emblem').exists()).toBe(false)
    expect(widget.find('.cv-cinema-image--fallback').exists()).toBe(true)
    expect(widget.text()).not.toContain('有新片会出现在这里')
    expect(widget.text()).not.toContain('最新入库')
  })

  it('keeps snapshot on silent poll error, points docs to integration guide, guards empty seed input, clears cloud preview on discard, and removes redundant refresh/open-page chrome', async () => {
    const GUIDE_URL = 'https://cirvel.tidewren.com/guide/integrations/#integrations-moviepilot'

    // 1. 教程链接统一指向 MoviePilot 集成章节，顶栏不再渲染多余刷新按钮
    const header = mount(DialogHeader, {
      global: { plugins: [makeVuetify()], stubs: { VDialogCloseBtn: VDialogCloseBtnStub } },
    })
    const headerLinks = header.findAll('a').map(a => a.attributes('href'))
    expect(headerLinks).toEqual([GUIDE_URL, GUIDE_URL])
    expect(header.find('button[aria-label="刷新状态"]').exists()).toBe(false)

    const registeredHeaderConfigs: Array<{ appendButtons?: Array<{ title?: string }> }> = []
    const { api: appApi } = createFakeHostApi()
    const appPage = mount(AppPage, {
      props: { api: appApi },
      global: {
        plugins: [makeVuetify()],
        provide: {
          registerDynamicHeaderTab: (cfg: { appendButtons?: Array<{ title?: string }> }) => {
            registeredHeaderConfigs.push(cfg)
          },
          unregisterDynamicHeaderTab: () => undefined,
        },
      },
    })
    await flushPromises()
    expect(appPage.find('button[aria-label="刷新状态"]').exists()).toBe(false)
    expect(registeredHeaderConfigs.at(-1)?.appendButtons?.map(b => b.title)).toEqual(['Cirvel 教程'])

    const appPageFallback = mount(AppPage, { props: { api: appApi }, global: { plugins: [makeVuetify()] } })
    await flushPromises()
    expect(appPageFallback.findAll('a').some(a => a.attributes('href') === GUIDE_URL)).toBe(true)
    expect(appPageFallback.find('button[aria-label="刷新状态"]').exists()).toBe(false)
    expect(appPageFallback.find('.cirvel-mark').exists()).toBe(false)
    expect(appPageFallback.find('.cirvel-wordmark').exists()).toBe(false)

    // 2. 静默轮询偶发失败保留现有快照，不写 errorMessage 打白状态页
    let failPoll = false
    const { api: pollApi } = createFakeHostApi(async (url: string) => {
      if (url.endsWith('/status')) {
        if (failPoll) return { success: false, message: '网络超时', data: null }
        return { success: true, message: '', data: buildMockStatusData('normal') }
      }
      if (url === 'system/global') return { success: true, message: '', data: { GLOBAL_IMAGE_CACHE: false } }
      return { success: true, message: '', data: null }
    })
    const statusPanel = mount(StatusPanel, {
      props: { api: pollApi, twoColumn: true, hideNewArrivals: true, hideOnboarding: true },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()
    const statusVm = statusPanel.vm as unknown as {
      isError: boolean
      errorMessage: string | null
      silentPoll?: () => Promise<void>
    }
    expect(statusVm.isError).toBe(false)
    failPoll = true
    // 触发跨标签状态变更事件走 silent fetch
    window.dispatchEvent(new CustomEvent('cirvel:status-changed'))
    await flushPromises()
    expect(statusVm.isError).toBe(false)
    expect(statusVm.errorMessage).toBeNull()

    // 3. Page.vue 状态弹窗顶栏无刷新按钮、舞台右上角无「打开整页」按钮且舞台主区域不可点开整页，宽弹框与 Config 一致为 72rem
    const pageDialog = mount(Page, {
      props: { api: appApi },
      global: { plugins: [makeVuetify()], stubs: { VDialogCloseBtn: VDialogCloseBtnStub } },
    })
    await flushPromises()
    expect(pageDialog.emitted('layout')).toEqual([[{ maxWidth: '72rem' }]])
    expect(pageDialog.find('button[aria-label="刷新状态"]').exists()).toBe(false)
    expect(pageDialog.find('button.cv-open-btn').exists()).toBe(false)
    expect(pageDialog.text()).not.toContain('打开整页')
    expect(pageDialog.find('.cv-stage__main').attributes('role')).toBeUndefined()
    expect(pageDialog.findComponent(StatusPanel).props('twoColumn')).toBe(true)

    // 4. 临时删空最少做种天数不误报范围扩大；放弃网盘草稿同步清空旧试算结果
    const confirmedStatus = buildMockStatusData('normal')
    confirmedStatus.release_local = {
      enabled: true,
      confirmed: true,
      confirmed_min_days: 7,
      min_seeding_days: 7,
      include_unseeded: false,
      kept_local_count: 0,
    }
    const { api: settingsApi } = createFakeHostApi(async (url: string) => {
      if (url.endsWith('/status')) return { success: true, message: '', data: confirmedStatus }
      if (url.endsWith('/downloaders')) return { success: true, message: '', data: buildMockDownloaders() }
      if (url.endsWith('/cloud-mappings/candidates')) {
        return { success: true, message: '', data: buildMockCloudCandidates() }
      }
      return { success: true, message: '', data: null }
    })
    const settings = mount(SettingsPanel, {
      props: {
        api: settingsApi,
        initialConfig: {
          enabled: true,
          plugin_key: buildSamplePluginKey(0),
          cloud_delete_enabled: true,
          cloud_mappings: [],
          release_local_enabled: true,
          release_local_min_days: 7,
          release_local_include_unseeded: false,
        },
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()
    expect(settings.text()).not.toContain('待确认释放清单')

    const daysInput = settings.find('#cv-min-seed-days')
    await daysInput.setValue('')
    await flushPromises()
    expect(settings.text()).not.toContain('待确认释放清单')
    await daysInput.trigger('blur')
    await flushPromises()
    expect((daysInput.element as HTMLInputElement).value).toBe('7')

    const addMapBtn = settings.findAll('button').find(b => b.text().includes('添加对应'))
    await addMapBtn!.trigger('click')
    await flushPromises()
    const previewMapBtn = settings.findAll('button').find(b => b.text().includes('试算对应结果'))
    await previewMapBtn!.trigger('click')
    await flushPromises()
    expect(settings.text()).toContain('试算结果')

    ;(settings.vm as unknown as { discardChanges: () => void }).discardChanges()
    await flushPromises()
    expect(settings.text()).not.toContain('试算结果')
  })

  it('renders dark stage action buttons as native buttons isolated from Vuetify theme overrides', async () => {
    const baseStats = { weekAddedTitles: 2, weekFreedBytes: 1024 ** 3, totalFreedBytes: 2 * 1024 ** 3 }

    // 1. 紧凑已连接舞台：右上「进入」与底部「N 件事等你决定」均为原生按钮且无 v-btn / text-primary
    const compactConnected = mount(CirvelStage, {
      props: {
        compact: true,
        connected: true,
        serverName: 'LabPlex',
        stats: baseStats,
        newArrivals: [],
        pendingDecisionCount: 3,
      },
      global: { plugins: [makeVuetify()] },
    })
    const openBtn = compactConnected.find('button.cv-open-btn')
    const pendingBtn = compactConnected.find('button.cv-pill')
    expect(openBtn.exists()).toBe(true)
    expect(openBtn.attributes('type')).toBe('button')
    expect(openBtn.classes()).not.toContain('v-btn')
    expect(openBtn.classes()).not.toContain('text-primary')
    expect(pendingBtn.exists()).toBe(true)
    expect(pendingBtn.attributes('type')).toBe('button')
    expect(pendingBtn.classes()).not.toContain('v-btn')
    expect(pendingBtn.classes()).not.toContain('text-primary')
    await openBtn.trigger('click')
    await pendingBtn.trigger('click')
    expect(compactConnected.emitted('open')).toHaveLength(2)

    // 2. 紧凑未连接与停用态：「查看连接步骤」与「去设置」均不带 v-btn / text-primary
    const compactDisconnected = mount(CirvelStage, {
      props: {
        compact: true,
        enabled: false,
        showBrand: false,
        connected: false,
        stats: baseStats,
        newArrivals: [],
        pendingDecisionCount: 0,
      },
      global: { plugins: [makeVuetify()] },
    })
    const connBtn = compactDisconnected.find('button.cv-conn-btn')
    const guideBtn = compactDisconnected.find('button.cv-pill--tide')
    expect(connBtn.exists()).toBe(true)
    expect(connBtn.classes()).not.toContain('v-btn')
    expect(guideBtn.exists()).toBe(true)
    expect(guideBtn.classes()).not.toContain('v-btn')
    await connBtn.trigger('click')
    expect(compactDisconnected.emitted('openSettings')).toHaveLength(1)

    // 3. 错误重试按钮：支持刷新中禁用并触发 refresh，全页待决策按钮触发 jumpToPending
    const errorStage = mount(CirvelStage, {
      props: {
        compact: false,
        connected: false,
        error: true,
        errorMessage: '网络超时',
        refreshing: false,
        stats: baseStats,
        newArrivals: [],
        pendingDecisionCount: 0,
      },
      global: { plugins: [makeVuetify()] },
    })
    const retryBtn = errorStage.find('button.cv-pill--tide')
    expect(retryBtn.exists()).toBe(true)
    expect(retryBtn.classes()).not.toContain('v-btn')
    await retryBtn.trigger('click')
    expect(errorStage.emitted('refresh')).toHaveLength(1)
    await errorStage.setProps({ refreshing: true })
    expect(retryBtn.attributes('disabled')).toBeDefined()

    const fullPending = mount(CirvelStage, {
      props: {
        compact: false,
        connected: true,
        stats: baseStats,
        newArrivals: [],
        pendingDecisionCount: 2,
      },
      global: { plugins: [makeVuetify()] },
    })
    const fullPendingBtn = fullPending.find('button.cv-pill')
    expect(fullPendingBtn.exists()).toBe(true)
    expect(fullPendingBtn.classes()).not.toContain('v-btn')
    await fullPendingBtn.trigger('click')
    expect(fullPending.emitted('jumpToPending')).toHaveLength(1)

    // 4. 全页未连接舞台（含 OnboardingGuide 与 PluginKeyBox tone="stage"）：舞台子树零 .v-btn
    const fullOnboarding = mount(CirvelStage, {
      props: {
        compact: false,
        connected: false,
        pluginKey: buildSamplePluginKey(1),
        stats: baseStats,
        newArrivals: [],
        pendingDecisionCount: 0,
      },
      global: { plugins: [makeVuetify()] },
    })
    expect(fullOnboarding.findAll('.cv-stage .v-btn')).toHaveLength(0)
    const revealBtn = fullOnboarding.find('button.cv-btn-ghost')
    const copyBtn = fullOnboarding.find('button.cv-btn-tide')
    const onboardBtn = fullOnboarding.find('button.cv-onboard-btn')
    expect(revealBtn.exists()).toBe(true)
    expect(copyBtn.exists()).toBe(true)
    expect(onboardBtn.exists()).toBe(true)
    for (const b of [revealBtn, copyBtn, onboardBtn]) {
      expect(b.attributes('type')).toBe('button')
      expect(b.classes()).not.toContain('v-btn')
      expect(b.classes()).not.toContain('text-primary')
    }
    await revealBtn.trigger('click')
    expect(revealBtn.text()).toContain('隐藏')
    await onboardBtn.trigger('click')
    expect(fullOnboarding.emitted('openSettings')).toHaveLength(1)

    // 5. NewArrivalsStrip variant="stage" 翻页按钮在可滚动时同样渲染为原生按钮，零 .v-btn
    const stripItems = Array.from({ length: 4 }, (_, idx) => ({
      id: `ing:${idx}`,
      title: `新片 ${idx}`,
      year: 2025,
      mediaType: 'movie' as const,
      specLabel: '4K',
      timeLabel: '刚刚',
      completedAt: 1_735_300_000 + idx,
    }))
    const stageStrip = mount(NewArrivalsStrip, {
      props: { items: stripItems, variant: 'stage', interactive: true },
      global: { plugins: [makeVuetify()] },
    })
    const trackEl = stageStrip.find('.cv-track').element as HTMLElement
    Object.defineProperty(trackEl, 'scrollWidth', { value: 1200, configurable: true })
    Object.defineProperty(trackEl, 'clientWidth', { value: 400, configurable: true })
    Object.defineProperty(trackEl, 'scrollLeft', { value: 0, writable: true, configurable: true })
    await stageStrip.find('.cv-track').trigger('scroll')
    await flushPromises()
    const navBtns = stageStrip.findAll('button.cv-stage-nav')
    expect(navBtns).toHaveLength(2)
    expect(stageStrip.findAll('.v-btn')).toHaveLength(0)
    for (const b of navBtns) {
      expect(b.attributes('type')).toBe('button')
      expect(b.classes()).not.toContain('v-btn')
      expect(b.classes()).not.toContain('text-primary')
    }
  })

  it('controls sidebar nav toggle, redirects AppPage to /plugins on hide/disable, and hides Dashboard entry when sidebarNavEnabled is false', async () => {
    const pushMock = vi.fn(async () => undefined)
    const { api, put } = createFakeHostApi(async (url: string) => {
      if (url.endsWith('/status')) return { success: true, message: '', data: buildMockStatusData('normal') }
      if (url.endsWith('/downloaders')) return { success: true, message: '', data: buildMockDownloaders() }
      if (url === 'plugin/form/Cirvel') {
        return {
          success: true,
          message: '',
          data: { model: { enabled: true, sidebar_nav_enabled: true, plugin_key: buildSamplePluginKey(0) } },
        }
      }
      if (url === 'system/global') return { success: true, message: '', data: { GLOBAL_IMAGE_CACHE: false } }
      return { success: true, message: '', data: null }
    })

    // 1. AppPage 设置页切换「在侧边栏显示入口」关闭并保存后，平滑跳回 /plugins
    const appPage = mount(AppPage, {
      props: {
        api,
        hostSdk: { context: { pluginId: 'Cirvel' }, api, navigation: { push: pushMock } },
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()

    const settingsTab = appPage.findAll('button').find(b => b.text().includes('设置'))
    expect(settingsTab).toBeDefined()
    await settingsTab!.trigger('click')
    await flushPromises()

    const sidebarToggle = appPage.find('#cv-sidebar-nav')
    expect(sidebarToggle.exists()).toBe(true)
    expect((sidebarToggle.element as HTMLInputElement).checked).toBe(true)
    await sidebarToggle.setValue(false)
    await flushPromises()

    const saveBtn = appPage.findAll('button').find(b => b.text().trim() === '保存')
    expect(saveBtn).toBeDefined()
    await saveBtn!.trigger('click')
    await flushPromises()

    expect(put).toHaveBeenCalledWith(
      'plugin/Cirvel',
      expect.objectContaining({ enabled: true, sidebar_nav_enabled: false }),
      expect.anything(),
    )
    expect(pushMock).toHaveBeenCalledWith({ path: '/plugins' })

    // 2. Dashboard 不渲染冗余「进入」按钮，sidebar_nav_enabled=false 时整卡不可点击，为 true 时整卡点击跳转全页
    const dashPush = vi.fn(async () => undefined)
    const statusHidden = buildMockStatusData('normal')
    statusHidden.sidebar_nav_enabled = false
    const { api: hiddenApi } = createFakeHostApi(async (url: string) => {
      if (url.endsWith('/status')) return { success: true, message: '', data: statusHidden }
      if (url === 'system/global') return { success: true, message: '', data: { GLOBAL_IMAGE_CACHE: false } }
      return { success: true, message: '', data: null }
    })
    const dashHidden = mount(Dashboard, {
      props: {
        api: hiddenApi,
        allowRefresh: false,
        hostSdk: { context: { pluginId: 'Cirvel' }, api: hiddenApi, navigation: { push: dashPush } },
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()
    expect(dashHidden.find('button.cv-open-btn').exists()).toBe(false)
    expect(dashHidden.find('.cv-dashboard-card').attributes('role')).toBeUndefined()
    await dashHidden.find('.cv-dashboard-card').trigger('click')
    expect(dashPush).not.toHaveBeenCalled()

    const statusShown = buildMockStatusData('normal')
    statusShown.sidebar_nav_enabled = true
    const { api: shownApi } = createFakeHostApi(async (url: string) => {
      if (url.endsWith('/status')) return { success: true, message: '', data: statusShown }
      if (url === 'system/global') return { success: true, message: '', data: { GLOBAL_IMAGE_CACHE: false } }
      return { success: true, message: '', data: null }
    })
    const dashShown = mount(Dashboard, {
      props: {
        api: shownApi,
        allowRefresh: false,
        hostSdk: { context: { pluginId: 'Cirvel' }, api: shownApi, navigation: { push: dashPush } },
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()
    expect(dashShown.find('button.cv-open-btn').exists()).toBe(false)
    expect(dashShown.find('.cv-dashboard-card').attributes('role')).toBe('link')
    await dashShown.find('.cv-dashboard-card').trigger('click')
    await flushPromises()
    expect(dashPush).toHaveBeenCalledWith({ path: '/plugin-app/Cirvel/main' })
  })

  it('hides .plexmatch backfill until enabled and requires warning confirmation before POST', async () => {
    const { api, post } = createFakeHostApi()
    const confirmMock = vi.fn(async () => false)
    const wrapper = mount(SettingsPanel, {
      props: {
        api,
        hostSdk: { context: { pluginId: 'Cirvel' }, api, ui: { confirm: confirmMock } },
        initialConfig: {
          enabled: true,
          plugin_key: buildSamplePluginKey(0),
          plexmatch_enabled: false,
        },
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()

    // 关闭态隐藏补全按钮，且设置行内不堆砌大段风险说明文字
    expect(wrapper.findAll('button').some(b => b.text().includes('按整理记录补全一次'))).toBe(false)
    expect(wrapper.text()).not.toContain('仅适配默认重命名目录结构')

    // 开启后露出补全按钮，行内依然简洁，风险说明仅在二次确认弹窗展示
    await wrapper.find('#cv-plexmatch').setValue(true)
    await flushPromises()
    const backfillBtn = wrapper.findAll('button').find(b => b.text().includes('按整理记录补全一次'))
    expect(backfillBtn).toBeDefined()
    expect(wrapper.text()).not.toContain('仅适配默认重命名目录结构')

    // 点取消不发请求
    await backfillBtn!.trigger('click')
    await flushPromises()
    expect(confirmMock).toHaveBeenCalledWith(
      expect.objectContaining({
        type: 'warn',
        title: '按整理记录补全 .plexmatch',
        content: expect.stringContaining('重新扫描片头片尾'),
        confirmText: '确认补全',
        cancelText: '取消',
      }),
    )
    expect(post).not.toHaveBeenCalledWith('plugin/Cirvel/plexmatch/backfill', expect.anything(), expect.anything())

    // 点确认才发 POST /plexmatch/backfill
    confirmMock.mockResolvedValueOnce(true)
    await backfillBtn!.trigger('click')
    await flushPromises()
    expect(post).toHaveBeenCalledWith('plugin/Cirvel/plexmatch/backfill', {}, expect.anything())
  })

  it('omits empty stage subline element when connected with no weekly stats and keeps compact widget server name', async () => {
    const GIB = 1024 ** 3
    const idleStats = { weekAddedTitles: 0, weekFreedBytes: 0, totalFreedBytes: 0 }
    const totalOnlyStats = { weekAddedTitles: 0, weekFreedBytes: 0, totalFreedBytes: 32 * GIB }

    // 1. 整页视图无本周统计（空态与仅累计腾出态）：不渲染空 .cv-stage__subline 元素且不出现「近 7 天」
    for (const stats of [idleStats, totalOnlyStats]) {
      const fullStage = mount(CirvelStage, {
        props: {
          compact: false,
          showBrand: false,
          connected: true,
          serverName: 'LabPlex',
          stats,
          newArrivals: [],
          pendingDecisionCount: 0,
        },
        global: { plugins: [makeVuetify()] },
      })
      await flushPromises()
      expect(fullStage.find('.cv-stage__subline').exists()).toBe(false)
      expect(fullStage.text()).toContain('媒体库一切就绪')
      expect(fullStage.text()).not.toContain('近 7 天')
    }

    // 2. 弹窗紧凑视图（顶栏已展示 serverName）：无本周统计时不渲染空副行，也不重复 serverName
    const dialogStage = mount(CirvelStage, {
      props: {
        compact: true,
        showBrand: false,
        connected: true,
        serverName: 'LabPlex',
        stats: idleStats,
        newArrivals: [],
        pendingDecisionCount: 0,
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()
    expect(dialogStage.find('.cv-conn-server').text()).toBe('LabPlex')
    expect(dialogStage.find('.cv-stage__subline').exists()).toBe(false)
    expect(dialogStage.text()).not.toContain('近 7 天')

    // 3. 仪表盘紧凑视图（顶栏展示品牌不展示 serverName）：有 serverName 时仅展示 serverName，无 serverName 时不渲染副行元素
    const widgetWithServer = mount(CirvelStage, {
      props: {
        compact: true,
        showBrand: true,
        connected: true,
        serverName: 'LabPlex',
        stats: totalOnlyStats,
        newArrivals: [],
        pendingDecisionCount: 0,
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()
    expect(widgetWithServer.find('.cv-stage__subline').text()).toBe('LabPlex')
    expect(widgetWithServer.text()).not.toContain('近 7 天')

    const widgetWithoutServer = mount(CirvelStage, {
      props: {
        compact: true,
        showBrand: true,
        connected: true,
        stats: idleStats,
        newArrivals: [],
        pendingDecisionCount: 0,
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()
    expect(widgetWithoutServer.find('.cv-stage__subline').exists()).toBe(false)
    expect(widgetWithoutServer.text()).not.toContain('近 7 天')

    // 4. 有本周统计时正常展示近 7 天副行
    const activeStage = mount(CirvelStage, {
      props: {
        compact: false,
        showBrand: false,
        connected: true,
        serverName: 'LabPlex',
        stats: { weekAddedTitles: 2, weekFreedBytes: 10 * GIB, totalFreedBytes: 42 * GIB },
        newArrivals: [],
        pendingDecisionCount: 0,
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()
    expect(activeStage.find('.cv-stage__subline').text()).toBe('近 7 天 · 累计已腾出 42 GB')
  })

  it('activates compact idle posture on full CirvelStage only when connected without arrivals or 7-day stats', async () => {
    const idleStats = { weekAddedTitles: 0, weekFreedBytes: 0, totalFreedBytes: 0 }

    // 1. 已连接、无新片且无 7 天统计的全页舞台进入紧凑空闲态（cv-stage--idle）
    const idleFull = mount(CirvelStage, {
      props: {
        compact: false,
        showBrand: false,
        connected: true,
        serverName: '客厅 Plex',
        stats: idleStats,
        newArrivals: [],
        pendingDecisionCount: 2,
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()
    expect(idleFull.find('.cv-stage').classes()).toContain('cv-stage--idle')
    expect(idleFull.text()).toContain('媒体库一切就绪')
    expect(idleFull.text()).toContain('2 件事等你决定')

    // 2. 有新片入库、有本周统计、未连接或报错时保持完整大舞台，不进入空闲态
    const withArrivals = mount(CirvelStage, {
      props: {
        compact: false,
        connected: true,
        stats: idleStats,
        newArrivals: [
          {
            id: 'a1',
            title: '深海信号',
            year: 2024,
            mediaType: 'movie',
            specLabel: '4K',
            timeLabel: '刚刚',
            completedAt: 1_735_300_000,
          },
        ],
        pendingDecisionCount: 0,
      },
      global: { plugins: [makeVuetify()] },
    })
    expect(withArrivals.find('.cv-stage').classes()).not.toContain('cv-stage--idle')

    const withStats = mount(CirvelStage, {
      props: {
        compact: false,
        connected: true,
        stats: { weekAddedTitles: 3, weekFreedBytes: 0, totalFreedBytes: 0 },
        newArrivals: [],
        pendingDecisionCount: 0,
      },
      global: { plugins: [makeVuetify()] },
    })
    expect(withStats.find('.cv-stage').classes()).not.toContain('cv-stage--idle')

    const disconnected = mount(CirvelStage, {
      props: {
        compact: false,
        connected: false,
        stats: idleStats,
        newArrivals: [],
        pendingDecisionCount: 0,
      },
      global: { plugins: [makeVuetify()] },
    })
    expect(disconnected.find('.cv-stage').classes()).not.toContain('cv-stage--idle')

    // 3. 首页小组件（compact=true）不受 idle 态影响
    const widget = mount(CirvelStage, {
      props: {
        compact: true,
        showBrand: true,
        connected: true,
        stats: idleStats,
        newArrivals: [],
        pendingDecisionCount: 0,
      },
      global: { plugins: [makeVuetify()] },
    })
    expect(widget.find('.cv-stage').classes()).not.toContain('cv-stage--idle')
  })

  it('always renders resident 联动概况 right column even with zero pending items and wires settings and refresh actions', async () => {
    const status = buildMockStatusData('normal')
    status.attention_items = []
    status.release_local = {
      enabled: true,
      confirmed: false,
      confirmed_min_days: null,
      min_seeding_days: 7,
      include_unseeded: false,
      kept_local_count: 2,
      kept_items: [],
    }
    const { api, post } = createFakeHostApi(async (url: string) => {
      if (url.endsWith('/status')) return { success: true, message: '', data: status }
      if (url === 'system/global') return { success: true, message: '', data: { GLOBAL_IMAGE_CACHE: false } }
      return { success: true, message: '', data: null }
    })
    post.mockImplementation(async (url: string) => {
      if (url.endsWith('/refresh')) return { success: true, message: '已刷新', data: status }
      return { success: true, message: 'ok', data: null }
    })

    const wrapper = mount(StatusPanel, {
      props: { api, twoColumn: true, hideNewArrivals: true, hideOnboarding: true },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()

    const grid = wrapper.find('.cv-main-grid')
    expect(grid.classes()).toContain('cv-main-grid--two-col')

    const overview = wrapper.find('.cv-area-overview')
    expect(overview.exists()).toBe(true)
    expect(overview.text()).toContain('联动概况')
    expect(overview.text()).toContain('客厅 Plex · 4 个媒体库')
    expect(overview.text()).toContain('累计腾出')
    expect(overview.text()).toContain('累计清理')
    expect(overview.text()).toContain('28 次')
    expect(overview.text()).toContain('保留本地')
    expect(overview.text()).toContain('2 项')
    expect(overview.text()).toContain('入库同步')
    expect(overview.text()).toContain('联动清理')
    expect(overview.text()).toContain('本地与网盘双向已开启')
    expect(overview.text()).toContain('释放本地')
    expect(overview.text()).toContain('待确认清单')
    expect(overview.text()).toContain('消息通知')
    expect(overview.text()).toContain('入库 / 删除 / 故障')

    // 点击告警胶囊「待确认清单」跳转设置
    const pendingReleaseBtn = overview.find('button.cv-cap-pill--warning')
    expect(pendingReleaseBtn.exists()).toBe(true)
    await pendingReleaseBtn.trigger('click')
    expect(wrapper.emitted('openSettings')).toHaveLength(1)

    // 点击刷新图标触发 POST /refresh
    const refreshBtn = overview.find('button[aria-label="刷新联动概况"]')
    expect(refreshBtn.exists()).toBe(true)
    await refreshBtn.trigger('click')
    await flushPromises()
    expect(post).toHaveBeenCalledWith('plugin/Cirvel/refresh', {}, expect.anything())
  })

  it('folds consecutive subscribe_backfill bursts, switches category filters, expands multi-note skipped items, and aligns static timestamps', async () => {
    const { api } = createFakeHostApi()

    // 1. hideNewArrivals=true：折叠 3 条连续补订阅为 1 条批次行，支持点击展开查看逐部剧集
    const panel = mount(StatusPanel, {
      props: { api, twoColumn: true, hideNewArrivals: true, hideOnboarding: true },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()

    expect(panel.text()).toContain('星海漫游 · 第 1 季 等 3 部剧集')
    expect(panel.text()).toContain('已将 Plex 在库剧集补标为订阅已下载，避免重复下载')
    expect(panel.text()).toContain('同步订阅进度')

    const batchBtn = panel.findAll('button.cv-row-btn').find(b => b.text().includes('星海漫游 · 第 1 季 等 3 部剧集'))
    expect(batchBtn).toBeDefined()
    await batchBtn!.trigger('click')
    await flushPromises()
    expect(panel.text()).toContain('本次同步的剧集（3 部）')
    expect(panel.text()).toContain('潮汐纪年 · 第 2 季')
    expect(panel.text()).toContain('云端守望 · 第 1 季')

    // 2. 多原因跳过项（RC AllSwitch 2025）显示「未删跳过」且可展开逐条阅读原因
    const skippedBtn = panel.findAll('button.cv-row-btn').find(b => b.text().includes('RC AllSwitch'))
    expect(skippedBtn).toBeDefined()
    expect(skippedBtn!.text()).toContain('未删跳过')
    await skippedBtn!.trigger('click')
    await flushPromises()
    expect(panel.text()).toContain('源文件仍被其他硬链接引用，已跳过删除')
    expect(panel.text()).toContain('关联种子带有保护标签「H&R」，已保留做种')

    // 3. 静态不可展开行（如运行提醒）与可展开行共用尾部 .cv-chevron-slot 对齐右侧时间列，且静态行不渲染箭头图标
    const alertRow = panel.findAll('.cv-row-btn--static').find(el => el.text().includes('客厅 Plex 网盘挂载抖动'))
    expect(alertRow).toBeDefined()
    expect(alertRow!.text()).toContain('运行提醒')
    expect(alertRow!.find('.cv-chevron-slot').exists()).toBe(true)
    expect(alertRow!.find('.cv-chevron').exists()).toBe(false)

    // 4. 筛选胶囊切换：切到「清理与释放」隐藏补订阅记录，切到「订阅防重」仅保留补订阅记录
    const cleanupFilter = panel.findAll('button.cv-filter-pill').find(b => b.text().includes('清理与释放'))
    expect(cleanupFilter).toBeDefined()
    await cleanupFilter!.trigger('click')
    await flushPromises()
    expect(panel.text()).toContain('夜场歌剧院')
    expect(panel.text()).not.toContain('星海漫游 · 第 1 季 等 3 部剧集')

    const subFilter = panel.findAll('button.cv-filter-pill').find(b => b.text().includes('订阅进度'))
    expect(subFilter).toBeDefined()
    await subFilter!.trigger('click')
    await flushPromises()
    const activitiesText = panel.find('.cv-area-activities').text()
    expect(activitiesText).toContain('星海漫游 · 第 1 季 等 3 部剧集')
    expect(activitiesText).not.toContain('夜场歌剧院')

    // 5. hideNewArrivals=false 且有 library_new 记录时显示「最近入库」筛选胶囊
    const inlinePanel = mount(StatusPanel, {
      props: { api, twoColumn: true, hideNewArrivals: false, hideOnboarding: true },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()
    const arrivalFilter = inlinePanel.findAll('button.cv-filter-pill').find(b => b.text().includes('最近入库'))
    expect(arrivalFilter).toBeDefined()
    await arrivalFilter!.trigger('click')
    await flushPromises()
    expect(inlinePanel.text()).toContain('新入库')
    expect(inlinePanel.text()).toContain('极昼观测站 · 第 1 季')
  })

  it('uses native scrollable list (no VVirtualScroll), requests limit=500, supports live search, and disables keep when plugin is not enabled', async () => {
    const { api, get } = createFakeHostApi()

    // 1. 启用态：无 VVirtualScroll、首次请求带 limit=500、支持实时搜索与空态清空
    const enabledWrapper = mount(SettingsPanel, {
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

    expect(enabledWrapper.findComponent({ name: 'VVirtualScroll' }).exists()).toBe(false)
    expect(get).toHaveBeenCalledWith(
      'plugin/Cirvel/release/preview',
      expect.objectContaining({ params: expect.objectContaining({ limit: '500' }) }),
    )

    const searchInput = enabledWrapper.find('input[aria-label="搜索候选影片"]')
    expect(searchInput.exists()).toBe(true)

    await searchInput.setValue('港口信号灯')
    await flushPromises()
    expect(enabledWrapper.text()).toContain('找到 1 / 4 部')
    expect(enabledWrapper.findAll('.cv-release-row')).toHaveLength(1)
    expect(enabledWrapper.find('.cv-release-row').text()).toContain('港口信号灯 第 1 季')

    await searchInput.setValue('完全不存在的关键词')
    await flushPromises()
    expect(enabledWrapper.text()).toContain('没有匹配的候选影片')
    const clearBtn = enabledWrapper.findAll('button').find(b => b.text().trim() === '清空搜索')
    expect(clearBtn).toBeDefined()
    await clearBtn!.trigger('click')
    await flushPromises()
    expect(enabledWrapper.findAll('.cv-release-row')).toHaveLength(4)

    // 2. 未保存启用态：保留本地按钮禁用并提示「保存启用插件后可操作」
    const disabledWrapper = mount(SettingsPanel, {
      props: {
        api,
        initialConfig: {
          enabled: false,
          plugin_key: buildSamplePluginKey(0),
          release_local_enabled: true,
          release_local_min_days: 7,
        },
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()

    expect(disabledWrapper.text()).toContain('启用插件后可用')
    const disabledKeepBtn = disabledWrapper.findAll('button').find(b => b.text().trim() === '保留本地')
    expect(disabledKeepBtn).toBeDefined()
    expect(disabledKeepBtn!.attributes('disabled')).toBeDefined()
  })

  it('fetches saved config in Config.vue when MoviePilot-App shell passes empty initialConfig {} on surface switch', async () => {
    const { api, get } = createFakeHostApi(async url => {
      if (url === 'plugin/form/Cirvel') {
        return {
          success: true,
          message: '',
          data: {
            model: {
              enabled: true,
              sidebar_nav_enabled: true,
              linked_cleanup_enabled: true,
              cloud_delete_enabled: true,
              cloud_strm_remove_enabled: true,
              cloud_mappings: [
                { plex_prefix: '/plex-strm/电影', storage: 'u115', cloud_prefix: '/媒体/电影', server_id: 's1' },
              ],
              ingest_notify_enabled: true,
            },
          },
        }
      }
      if (url.endsWith('/status')) return { success: true, message: '', data: buildMockStatusData('normal') }
      if (url.endsWith('/downloaders')) return { success: true, message: '', data: buildMockDownloaders() }
      if (url.endsWith('/cloud-mappings/candidates')) {
        return { success: true, message: '', data: buildMockCloudCandidates() }
      }
      return { success: true, message: '', data: null }
    })
    const wrapper = mount(Config, {
      props: {
        api,
        pluginId: 'Cirvel',
        initialConfig: {},
      },
      global: { plugins: [makeVuetify()], stubs: { VDialogCloseBtn: VDialogCloseBtnStub } },
    })
    await flushPromises()

    expect(get).toHaveBeenCalledWith('plugin/form/Cirvel', expect.anything())
    expect((wrapper.find('#cv-linked-cleanup').element as HTMLInputElement).checked).toBe(true)
    expect((wrapper.find('#cv-delete-cloud').element as HTMLInputElement).checked).toBe(true)
    expect((wrapper.find('#cv-remove-cloud-strm').element as HTMLInputElement).checked).toBe(true)
    expect((wrapper.find('#cv-notify-library').element as HTMLInputElement).checked).toBe(true)
  })

  it('renders clean Dashboard operational summary without library counts or fake arrivals, and collapses mass cloud leaf directories in CloudMappingsSection', async () => {
    // 1. 刚连接无活动无统计且服务器名为默认 Plex（含 2 个媒体库）时，小组件仅显示服务器名 Plex，不拼接媒体库数量
    const freshStatus = buildMockStatusData('normal')
    freshStatus.connection = {
      connected: true,
      last_message_at: Math.floor(Date.now() / 1000) - 30,
      last_server_name: 'Plex',
      plugin_key: buildSamplePluginKey(0),
    }
    freshStatus.stats = {
      week_added_titles: 0,
      week_freed_bytes: 0,
      week_cleaned_count: 0,
      total_freed_bytes: 0,
      total_cleaned_count: 0,
    }
    freshStatus.kept_local_count = 0
    freshStatus.release_local = {
      enabled: false,
      confirmed: false,
      confirmed_min_days: null,
      min_seeding_days: 7,
      include_unseeded: false,
      kept_local_count: 0,
      kept_items: [],
    }
    freshStatus.servers = [
      {
        name: 'Plex',
        host: 'http://127.0.0.1:32400',
        server_id: 'srv-1',
        error: null,
        libraries: [
          { id: '1', title: '华语电影', type: 'movie' },
          { id: '2', title: '外语电影', type: 'movie' },
        ],
        libraries_error: null,
      },
    ]
    freshStatus.attention_items = []
    freshStatus.recent_activities = []
    freshStatus.linked_cleanup = { enabled: false, protected_tags: ['H&R'], attention_items: [], recent_activities: [] }
    freshStatus.subscribe_backfill = { enabled: true, recent_activities: [] }
    freshStatus.transfer_refresh = { enabled: true, pending_count: 0, attention_items: [] }
    freshStatus.plexmatch = { enabled: false, attention_items: [] }
    freshStatus.cloud_delete = { enabled: true, strm_remove_enabled: false, mappings: [] }
    freshStatus.ingest_notify = { enabled: true, play_enabled: true, delete_enabled: false, alert_enabled: false }

    const { api: dashApi } = createFakeHostApi(async url => {
      if (url.endsWith('/status')) return { success: true, message: '', data: freshStatus }
      if (url === 'system/global') return { success: true, message: '', data: { GLOBAL_IMAGE_CACHE: false } }
      return { success: true, message: '', data: null }
    })
    const dash = mount(Dashboard, {
      props: { api: dashApi, allowRefresh: false },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()
    expect(dash.text()).toContain('Cirvel 联动已就绪')
    expect(dash.find('.cv-cinema-meta').text()).toContain('Plex')
    expect(dash.text()).not.toContain('个媒体库')
    expect(dash.text()).not.toContain('有新片会出现在这里')
    expect(dash.text()).not.toContain('进入')
    expect(dash.find('.cv-cinema-pill--brand').exists()).toBe(true)
    expect(dash.find('.cv-cinema-pill--status').classes()).toContain('cv-cinema-pill--pinned')

    const activeData = buildMockStatusData('normal')
    activeData.attention_items = []
    if (activeData.release_local) activeData.release_local.confirmed = true
    const { api: activeApi } = createFakeHostApi(async url => {
      if (url.endsWith('/status')) return { success: true, message: '', data: activeData }
      if (url === 'system/global') return { success: true, message: '', data: { GLOBAL_IMAGE_CACHE: false } }
      return { success: true, message: '', data: null }
    })
    const cinemaSlides = mount(Dashboard, {
      props: { api: activeApi, allowRefresh: false },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()
    expect(cinemaSlides.find('.cv-cinema-pill--brand').exists()).toBe(true)
    expect(cinemaSlides.find('.cv-cinema-pill--status').classes()).not.toContain('cv-cinema-pill--pinned')
    expect(cinemaSlides.find('.cv-cinema-pill--status').text()).toBe('客厅 Plex')
    expect(cinemaSlides.text()).not.toContain('个媒体库')
    expect(cinemaSlides.findAll('button.cv-cinema-page').length).toBeGreaterThan(1)
    await cinemaSlides.findAll('button.cv-cinema-page')[1].trigger('click')
    await flushPromises()
    expect(cinemaSlides.findAll('button.cv-cinema-page')[1].classes()).toContain('is-active')

    // 多台服务器与未连接态小组件同样仅保留服务器名，不拼接媒体库数量
    const multiData = structuredClone(activeData)
    multiData.servers = [
      ...(multiData.servers ?? []),
      { ...freshStatus.servers![0], name: '书房 Plex', server_id: 'srv-2' },
    ]
    for (const [connected, sel, expected] of [
      [true, '.cv-cinema-pill--status', '客厅 Plex 等 2 台'],
      [false, '.cv-cinema-meta', '已检测到 客厅 Plex 等 2 台'],
    ] as const) {
      multiData.connection.connected = connected
      if (!connected) multiData.recent_activities = []
      const { api } = createFakeHostApi(async url =>
        url.endsWith('/status') ? { success: true, message: '', data: multiData } : undefined,
      )
      const w = mount(Dashboard, { props: { api, allowRefresh: false }, global: { plugins: [makeVuetify()] } })
      await flushPromises()
      expect(w.find(sel).text()).toBe(expected)
      expect(w.text()).not.toContain('个媒体库')
    }

    // 2. 网盘目录对应：直接展示干净的完整路径输入框，挂载零网盘列目录请求，无外挂尾巴按钮；点开浮层按需加载并在浮层内折叠/展开成批影片目录
    const movieLeafDirs = [
      { path: '/媒体/电影/华语电影/93国际列车.2023' },
      { path: '/媒体/电影/华语电影/9413.1998' },
      { path: '/媒体/电影/华语电影/97家有喜事 (1997)' },
      { path: '/媒体/电影/华语电影/A计划.1983' },
      { path: '/媒体/电影/华语电影/A计划续集 (1987)' },
      { path: '/媒体/电影/华语电影/B+侦探.2011' },
    ]
    const { api: settingsApi, get: settingsGet } = createFakeHostApi(async (url, opts) => {
      if (url.endsWith('/status')) return { success: true, message: '', data: freshStatus }
      if (url.endsWith('/downloaders')) return { success: true, message: '', data: buildMockDownloaders() }
      if (url.includes('/cloud-mappings/candidates')) {
        const params = (opts?.params ?? {}) as Record<string, string>
        return {
          success: true,
          message: '',
          data: {
            plex_roots: [
              {
                server_name: 'Plex',
                server_id: 'srv-1',
                library_id: '1',
                library_title: '电影',
                path: '/Volumes/data/mp/media/电影',
              },
            ],
            plex_subdirs: [],
            plex_error: null,
            storages: [{ id: 'u115', name: '115网盘' }],
            cloud_dirs: params.cloud_parent ? movieLeafDirs : [],
            cloud_error: null,
          },
        }
      }
      return { success: true, message: '', data: null }
    })

    const settings = mount(SettingsPanel, {
      attachTo: document.body,
      props: {
        api: settingsApi,
        initialConfig: {
          enabled: true,
          plugin_key: buildSamplePluginKey(0),
          cloud_delete_enabled: true,
          cloud_mappings: [
            {
              plex_prefix: '/Volumes/data/mp/media/电影/华语电影',
              storage: 'u115',
              cloud_prefix: '/媒体/电影/华语电影',
              server_id: 'srv-1',
            },
          ],
        },
      },
      global: { plugins: [makeVuetify()] },
    })
    try {
      await flushPromises()

      const plexInput = settings.find('input[aria-label="Plex STRM 目录"]')
      const cloudInput = settings.find('input[aria-label="网盘对应目录"]')
      expect((plexInput.element as HTMLInputElement).value).toBe('/Volumes/data/mp/media/电影/华语电影')
      expect((cloudInput.element as HTMLInputElement).value).toBe('/媒体/电影/华语电影')
      expect(settings.text()).not.toContain('返回上一级网盘目录')
      expect(settings.text()).not.toContain('返回上一级 Plex 目录')
      expect(settings.text()).not.toContain('展开 6 个下级目录')

      // 挂载仅拉取一次无参顶层候选，零 cloud_parent 列目录请求
      const mountCandCalls = settingsGet.mock.calls.filter(c => String(c[0]).includes('/cloud-mappings/candidates'))
      expect(mountCandCalls).toHaveLength(1)
      expect((mountCandCalls[0][1] as { params?: unknown } | undefined)?.params).toBeUndefined()

      // 主动点开网盘目录浮层后按需拉取当前目录，在浮层内默认收起成批影片并支持原地展开
      await settings.find('button[aria-label="浏览网盘目录"]').trigger('click')
      await flushPromises()

      const afterOpenCalls = settingsGet.mock.calls.filter(c => String(c[0]).includes('/cloud-mappings/candidates'))
      expect(afterOpenCalls).toHaveLength(2)
      expect((afterOpenCalls[1][1] as { params?: Record<string, string> }).params).toEqual({
        storage: 'u115',
        cloud_parent: '/媒体/电影/华语电影',
      })
      expect(document.body.textContent).toContain('返回上一级（/媒体/电影）')
      expect(document.body.textContent).toContain('展开全部 6 个子目录')

      const expandItem = Array.from(document.body.querySelectorAll('.cv-dir-menu__item')).find(el =>
        el.textContent?.includes('展开全部 6 个子目录'),
      ) as HTMLElement | undefined
      expect(expandItem).toBeDefined()
      expandItem!.click()
      await flushPromises()
      expect(document.body.textContent).not.toContain('展开全部 6 个子目录')
      expect(document.body.textContent).toContain('93国际列车.2023')
      expect(document.body.textContent).toContain('B+侦探.2011')
    } finally {
      settings.unmount()
    }
  })

  it('renders neutral kept/note icons and distinct detail headings (未清理原因 / 已保留与原因 / 其他说明) in StatusPanel', async () => {
    const nowSec = Math.floor(Date.now() / 1000)
    const status = buildEmptyStatusData()
    status.connection.connected = true
    status.servers = [{ name: '客厅 Plex' }]
    status.recent_activities = [
      {
        activity_id: 'act:uncleaned-only',
        kind: 'cloud_delete',
        title: '仅未清理原因',
        year: 2025,
        media_type: 'movie',
        poster: null,
        item_count: 1,
        summary: '网盘对应目录下未找到视频文件，未改动网盘',
        deleted_files: [],
        removed_torrents: [],
        kept_torrents: [],
        kept_notes: [
          '在「115网盘」目录「/cloud/movies/OnlyNote (2025)」下未找到对应视频文件，未改动网盘文件（请核对网盘目录对应）',
        ],
        removed_dirs: [],
        deleted_history_count: 0,
        freed_bytes: 0,
        completed_at: nowSec - 60,
      },
      {
        activity_id: 'act:removed-and-kept',
        kind: 'plex_delete',
        title: '已删且保留种子',
        year: 2025,
        media_type: 'tv',
        poster: null,
        item_count: 2,
        summary: '删除 1 个本地文件，保留 1 个种子（还剩 S01E02.mkv），网盘对应目录下未找到视频文件',
        deleted_files: [
          { name: 'S01E01.mkv', path: '/downloads/Show/S01E01.mkv', storage: 'local', size: 1024, freed_size: 1024 },
        ],
        removed_torrents: [],
        kept_torrents: [{ name: 'Show.S01', downloader: 'qBittorrent', hash: 'h1', reason: '还剩 S01E02.mkv' }],
        kept_notes: [
          '在「115网盘」目录「/cloud/tv/Show/Season 01」下未找到对应视频文件，未改动网盘文件（请核对网盘目录对应）',
        ],
        removed_dirs: [],
        deleted_history_count: 0,
        freed_bytes: 1024,
        completed_at: nowSec - 120,
      },
      {
        activity_id: 'act:removed-and-note-only',
        kind: 'plex_delete',
        title: '已删加其他说明',
        year: 2024,
        media_type: 'movie',
        poster: null,
        item_count: 1,
        summary: '删除 1 个本地文件，网盘对应目录下未找到视频文件',
        deleted_files: [
          { name: 'Film.mkv', path: '/downloads/Film.mkv', storage: 'local', size: 2048, freed_size: 2048 },
        ],
        removed_torrents: [],
        kept_torrents: [],
        kept_notes: [
          '在「115网盘」目录「/cloud/movies/Film (2024)」下未找到对应视频文件，未改动网盘文件（请核对网盘目录对应）',
        ],
        removed_dirs: [],
        deleted_history_count: 0,
        freed_bytes: 2048,
        completed_at: nowSec - 180,
      },
    ]

    const { api } = createFakeHostApi(async url => {
      if (url.endsWith('/status')) return { success: true, message: '', data: status }
      return { success: true, message: '', data: null }
    })

    const wrapper = mount(StatusPanel, {
      props: { api, hideNewArrivals: true, hideOnboarding: true },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()

    const rowButtons = wrapper.findAll('button.cv-activity-grid')
    expect(rowButtons).toHaveLength(3)
    for (const btn of rowButtons) {
      await btn.trigger('click')
    }
    await flushPromises()

    const details = wrapper.findAll('.cv-activity-detail')
    expect(details).toHaveLength(3)

    // 1. 仅 kept_notes（无 removed）-> 标题「未清理原因」，中性 info 图标，绝无绿色 success
    const d0 = details[0]
    expect(d0.findAll('.cv-group-title').map(el => el.text())).toEqual(['未清理原因'])
    const d0Icons = d0.findAll('.v-icon')
    expect(d0Icons).toHaveLength(1)
    expect(d0Icons[0].classes()).toContain('mdi-information-outline')
    expect(d0Icons[0].classes()).toContain('text-medium-emphasis')
    expect(d0Icons[0].classes()).not.toContain('text-success')
    expect(d0.findAll('wbr').length).toBeGreaterThan(0)

    // 2. 有 removed + kept_torrents + kept_notes -> 标题「已保留与原因」，盾牌与 info 图标均为中性色无绿色
    const d1 = details[1]
    expect(d1.findAll('.cv-group-title').map(el => el.text())).toEqual(['已清理', '已保留与原因'])
    const d1Lists = d1.findAll('ul')
    const d1KeptIcons = d1Lists[1].findAll('.v-icon')
    expect(d1KeptIcons).toHaveLength(2)
    expect(d1KeptIcons[0].classes()).toContain('mdi-shield-check-outline')
    expect(d1KeptIcons[0].classes()).toContain('text-medium-emphasis')
    expect(d1KeptIcons[0].classes()).not.toContain('text-success')
    expect(d1KeptIcons[1].classes()).toContain('mdi-information-outline')
    expect(d1KeptIcons[1].classes()).toContain('text-medium-emphasis')
    expect(d1KeptIcons[1].classes()).not.toContain('text-success')

    // 3. 有 removed + 仅 kept_notes -> 标题「其他说明」，中性 info 图标无绿色
    const d2 = details[2]
    expect(d2.findAll('.cv-group-title').map(el => el.text())).toEqual(['已清理', '其他说明'])
    const d2Lists = d2.findAll('ul')
    const d2NoteIcons = d2Lists[1].findAll('.v-icon')
    expect(d2NoteIcons).toHaveLength(1)
    expect(d2NoteIcons[0].classes()).toContain('mdi-information-outline')
    expect(d2NoteIcons[0].classes()).toContain('text-medium-emphasis')
    expect(d2NoteIcons[0].classes()).not.toContain('text-success')
  })

  it('orders release local in three tiers, links skip filters live, supports work-level keep search, and guards C-1/C-2 races', async () => {
    vi.useFakeTimers()
    try {
      const ok = <T>(data: T, message = '') => ({ success: true, message, data })
      const mkStatus = (ov: Record<string, unknown>) => {
        const s = buildMockStatusData('connected-empty')
        return { ...s, release_local: { ...s.release_local!, ...ov } }
      }
      const mountPanel = (api: HostPluginApi, cfg: Record<string, unknown> = {}) =>
        mount(SettingsPanel, {
          props: {
            api,
            initialConfig: {
              enabled: true,
              plugin_key: buildSamplePluginKey(0),
              release_local_enabled: true,
              release_local_min_days: 7,
              ...cfg,
            },
          },
          global: { plugins: [makeVuetify()] },
        })
      const clickBtn = (w: ReturnType<typeof mountPanel>, label: string) =>
        w
          .findAll('button')
          .filter(b => b.text().trim() === label)
          .at(-1)!
          .trigger('click')

      // 1. 三段顺序、C-1 A->B->A 往返竞态、跳过收藏/合集实时联动、常驻保留本地搜索与保存新字段
      const keptStore: Array<{ title: string; unit_keys: string[]; item_count: number }> = []
      const unconf = mkStatus({
        confirmed: false,
        confirmed_min_days: null,
        available_collections: ['4K 珍藏', '经典必留'],
      })
      const keptRes = (m: string) =>
        ok({ ...unconf.release_local!, kept_local_count: keptStore.length, kept_items: [...keptStore] }, m)
      let deferPreview = false
      const pQueue: Array<{ skipFav: boolean; resolve: (v: unknown) => void }> = []
      const { api, get, post, put } = createFakeHostApi(async (url, opts) => {
        if (url.endsWith('/status')) return ok(unconf)
        const p = (opts?.params ?? {}) as Record<string, unknown>
        if (url.endsWith('/release/search'))
          return ok(buildMockReleaseSearchItems(String(p.q ?? ''), new Set(keptStore.flatMap(i => i.unit_keys))))
        if (url.endsWith('/release/preview') && deferPreview)
          return new Promise(r => pQueue.push({ skipFav: p.skip_favorites === 'true', resolve: r }))
        return undefined
      })
      post.mockImplementation(async (url, body) => {
        if (url.endsWith('/release/keep')) {
          keptStore.unshift(...(((body ?? {}) as { items?: typeof keptStore }).items ?? []))
          return keptRes('已设为保留本地')
        }
        if (url.endsWith('/release/restore-kept')) {
          const rm = new Set(((body ?? {}) as { unit_keys?: string[] }).unit_keys ?? [])
          keptStore.splice(0, keptStore.length, ...keptStore.filter(it => !it.unit_keys.some(k => rm.has(k))))
          return keptRes('已取消保留')
        }
        return ok(null, 'ok')
      })

      const w1 = mountPanel(api, {
        delete_cancel_subscribe_enabled: false,
        release_local_skip_favorites: false,
        release_local_skip_collections: [],
      })
      await flushPromises()
      const html = w1.html()
      const ids = [
        'cv-release-skip-favorites',
        'cv-release-skip-collections',
        'cv-release-keep-search',
        '待确认释放清单',
      ]
      const [i0, i1, i2, i3] = ids.map(s => html.indexOf(s))
      expect(i0 > -1 && i0 < i1 && i1 < i2 && i2 < i3).toBe(true)
      expect(w1.text()).toContain('静默轨道')

      // C-1 A->B->A 快速往返：在途 B 晚到报错被丢弃，最终 A 生效且无过期横幅
      deferPreview = true
      const favToggle = w1.find('#cv-release-skip-favorites')
      await favToggle.setValue(true)
      await favToggle.setValue(false)
      expect(pQueue.map(q => q.skipFav)).toEqual([true, false])
      pQueue[0].resolve({ success: false, message: 'stale B error', data: null })
      await flushPromises()
      expect(w1.text()).not.toContain('stale B error')
      pQueue[1].resolve(ok(buildMockReleasePreview(7, false, { skipFavorites: false, skipCollections: [] })))
      await flushPromises()
      expect(w1.text()).toContain('静默轨道')
      expect(w1.text()).not.toContain('跳过收藏影片已改动')
      deferPreview = false

      // 跳过收藏与跳过指定合集实时联动
      await favToggle.setValue(true)
      await flushPromises()
      const lastGet = () => get.mock.calls.at(-1) as [string, Record<string, unknown>]
      expect(lastGet()[1].params).toMatchObject({ skip_favorites: 'true', skip_collections: '' })
      expect(w1.text()).not.toContain('静默轨道')

      const colBox = w1
        .findAllComponents({ name: 'VCombobox' })
        .find(c => c.find('#cv-release-skip-collections').exists())!
      expect(colBox.props('items')).toEqual(['4K 珍藏', '经典必留'])
      colBox.vm.$emit('update:modelValue', ['经典必留'])
      await flushPromises()
      expect(lastGet()[1]).toMatchObject({
        params: { skip_collections: ['经典必留'] },
        paramsSerializer: { indexes: null },
      })
      expect(w1.text()).not.toContain('港口信号灯 第 1 季')

      // 常驻保留本地搜索 -> 作品级保留 -> 取消保留 -> 保存新字段
      await w1.find('#cv-release-keep-search').setValue('星海')
      vi.advanceTimersByTime(300)
      await flushPromises()
      expect([lastGet()[0], lastGet()[1].params]).toEqual(['plugin/Cirvel/release/search', { q: '星海', limit: '20' }])
      await w1.find('.cv-keep-search-row button').trigger('click')
      await flushPromises()
      const keepReq = post.mock.calls.at(-1)?.[1] as { items: Array<{ title: string; unit_keys: string[] }> }
      expect([post.mock.calls.at(-1)?.[0], keepReq.items[0].title, keepReq.items[0].unit_keys]).toEqual([
        'plugin/Cirvel/release/keep',
        '星海漫游',
        ['tv:themoviedb:890301'],
      ])
      const sBtn1 = w1.find('.cv-keep-search-row button')
      expect([sBtn1.text().trim(), sBtn1.attributes('disabled') !== undefined]).toEqual(['已保留', true])
      expect(w1.find('.cv-kept-row').text()).toContain('整部剧')

      await w1.find('.cv-kept-row button').trigger('click')
      await flushPromises()
      expect(w1.find('.cv-keep-search-row button').text().trim()).toBe('保留本地')

      await w1.find('#cv-delete-cancel-sub').setValue(true)
      await flushPromises()
      expect(await (w1.vm as unknown as { commitSave: () => Promise<boolean> }).commitSave()).toBe(true)
      const saved = put.mock.calls.at(-1)?.[1] as Record<string, unknown>
      expect(saved).toMatchObject({
        delete_cancel_subscribe_enabled: true,
        release_local_skip_favorites: true,
        release_local_skip_collections: ['经典必留'],
      })

      // 2. C-1 挂载 /status 守门 + 收起拦截 building 轮询；C-2 防抖丢弃旧错 + 跨等价键重跑搜索
      let resolveStatus!: (v: unknown) => void
      let resolveRecheck!: (v: unknown) => void
      const baseHit = buildMockReleaseSearchItems('星海')[0]
      const keptSeed = { ...baseHit, item_count: 1, estimated_freed_bytes: 0, unit_keys: ['plex:show:srv1:500'] }
      const confStatus = mkStatus({
        confirmed: true,
        confirmed_min_days: 7,
        kept_local_count: 1,
        kept_items: [keptSeed],
      })
      const sQueue: Array<{ q: string; resolve: (v: unknown) => void }> = []
      const cHost = createFakeHostApi(async (url, opts) => {
        if (url.endsWith('/status')) return new Promise(r => (resolveStatus = r))
        if (url.endsWith('/release/preview')) return new Promise(r => (resolveRecheck = r))
        if (url.endsWith('/release/search'))
          return new Promise(r =>
            sQueue.push({ q: String(((opts?.params ?? {}) as Record<string, unknown>).q ?? ''), resolve: r }),
          )
        return undefined
      })
      cHost.post.mockImplementation(async url =>
        url.endsWith('/release/restore-kept')
          ? ok({ ...confStatus.release_local!, kept_local_count: 0, kept_items: [] })
          : ok(null),
      )

      const w2 = mountPanel(cHost.api)
      const previewCalls = () => cHost.get.mock.calls.filter(c => String(c[0]).endsWith('/release/preview')).length
      await Promise.resolve()
      expect(previewCalls()).toBe(0)
      resolveStatus(ok(confStatus))
      await flushPromises()
      expect(previewCalls()).toBe(0)

      await clickBtn(w2, '重新核对')
      await clickBtn(w2, '收起')
      await flushPromises()
      resolveRecheck(ok({ state: 'building', scanned: 1, total: 10 }))
      await flushPromises()
      vi.advanceTimersByTime(3000)
      await flushPromises()
      expect(previewCalls()).toBe(1)

      const epKept = new Set(['tv:themoviedb:890301:S01:E01'])
      expect(buildMockReleaseSearchItems('星海', epKept)[0]?.already_kept).toBe(false)
      const keepInput = w2.find('#cv-release-keep-search')
      await keepInput.setValue('星')
      vi.advanceTimersByTime(280)
      await keepInput.setValue('星海')
      sQueue[0].resolve({ success: false, message: '旧搜索超时失败', data: null })
      await flushPromises()
      expect(w2.text()).not.toContain('旧搜索超时失败')
      vi.advanceTimersByTime(280)
      await Promise.resolve()
      sQueue[1].resolve(ok([{ ...baseHit, already_kept: true }]))
      await flushPromises()
      expect(w2.find('.cv-keep-search-row button').text().trim()).toBe('已保留')
      await w2.find('.cv-kept-row button').trigger('click')
      await flushPromises()
      expect(sQueue.map(s => s.q)).toEqual(['星', '星海', '星海'])
      sQueue[2].resolve(ok([{ ...baseHit, already_kept: false }]))
      await flushPromises()
      expect(w2.find('.cv-keep-search-row button').text().trim()).toBe('保留本地')
    } finally {
      vi.useRealTimers()
    }
  })

  it('defaults addRow to top-most common parent for 18 sub-directory libraries, shows coverage, supports stepping above roots, and fills independent prefix groups', async () => {
    const eighteenRoots = [
      { id: '1', title: '华语电影', path: '/Link/电影/华语电影' },
      { id: '2', title: '外语电影', path: '/Link/电影/外语电影' },
      { id: '3', title: '动画电影', path: '/Link/电影/动画电影' },
      { id: '4', title: '4K电影', path: '/Link/电影/4K' },
      { id: '5', title: '纪录电影', path: '/Link/电影/纪录电影' },
      { id: '6', title: '演唱会', path: '/Link/电影/演唱会' },
      { id: '7', title: '短片电影', path: '/Link/电影/短片' },
      { id: '8', title: '剧场版', path: '/Link/电影/剧场版' },
      { id: '9', title: '国产剧', path: '/Link/电视剧/国产剧' },
      { id: '10', title: '欧美剧', path: '/Link/电视剧/欧美剧' },
      { id: '11', title: '日韩剧', path: '/Link/电视剧/日韩剧' },
      { id: '12', title: '日番', path: '/Link/电视剧/日番' },
      { id: '13', title: '国漫', path: '/Link/电视剧/国漫' },
      { id: '14', title: '儿童剧', path: '/Link/电视剧/儿童' },
      { id: '15', title: '港台剧', path: '/Link/电视剧/港台剧' },
      { id: '16', title: '海外剧', path: '/Link/电视剧/海外剧' },
      { id: '17', title: '纪录片', path: '/Link/纪录片' },
      { id: '18', title: '综艺', path: '/Link/综艺' },
    ].map(lib => ({
      server_name: '客厅 Plex',
      server_id: 'srv-18',
      library_id: lib.id,
      library_title: lib.title,
      path: lib.path,
    }))

    const { api, get, post, put } = createFakeHostApi(async (url, opts) => {
      if (url.endsWith('/cloud-mappings/candidates')) {
        const params = (opts?.params ?? {}) as Record<string, string>
        return {
          success: true,
          message: '',
          data: {
            plex_roots: eighteenRoots,
            plex_subdirs:
              params.plex_section_id === '1' && params.plex_parent === '/Link/电影/华语电影'
                ? ['/Link/电影/华语电影/2025']
                : [],
            plex_error: null,
            storages: [{ id: 'u115', name: '115网盘' }],
            cloud_dirs: [],
            cloud_error: null,
          },
        }
      }
      return undefined
    })

    const wrapper = mount(SettingsPanel, {
      attachTo: document.body,
      props: {
        api,
        initialConfig: {
          enabled: true,
          plugin_key: buildSamplePluginKey(0),
          cloud_delete_enabled: true,
          cloud_mappings: [],
        },
      },
      global: { plugins: [makeVuetify()] },
    })
    try {
      await flushPromises()

      // 点一次「添加对应」直接预填最顶层公共总目录 /Link 并标明覆盖 18 个媒体库，只需 1 行
      const addBtn = wrapper.findAll('button').find(b => b.text().includes('添加对应'))
      expect(addBtn).toBeDefined()
      await addBtn!.trigger('click')
      await flushPromises()

      const plexInputs = wrapper.findAll('input[aria-label="Plex STRM 目录"]')
      expect(plexInputs).toHaveLength(1)
      expect((plexInputs[0].element as HTMLInputElement).value).toBe('/Link')
      expect(wrapper.find('.cv-coverage-pill').text()).toBe('已覆盖 18 个媒体库')

      // 添加行不触发网盘或 Plex 子目录扫描
      const candCalls = () => get.mock.calls.filter(c => String(c[0]).includes('/cloud-mappings/candidates'))
      expect(candCalls()).toHaveLength(1)

      // 打开 Plex 目录浮层：首屏优先展示「当前目录子项」（由前端从 plex_roots 推导，零后端采样），其后展示严格父目录的「公共上级目录」
      await wrapper.find('button[aria-label="浏览 Plex 目录"]').trigger('click')
      await flushPromises()
      expect(candCalls()).toHaveLength(1)
      const sectionOrder = Array.from(document.body.querySelectorAll('.cv-dir-menu__section')).map(el =>
        el.textContent?.trim(),
      )
      expect(sectionOrder.slice(0, 2)).toEqual(['当前目录子项', '公共上级目录'])
      expect(document.body.textContent).toContain('公共目录 · 18 个库')
      expect(document.body.textContent).toContain('公共目录 · 8 个库')

      // 模拟向下滚动后切换目录，列表容器 scrollTop 自动归零
      const plexListEl = document.body.querySelector('.cv-dir-menu__list') as HTMLElement | null
      expect(plexListEl).not.toBeNull()
      plexListEl!.scrollTop = 180

      // 从 /Link 下钻 -> /Link/电影 -> /Link/电影/华语电影（仅命中具体库后按需请求 1 次 plex_section_id）
      const clickMenuItem = async (text: string) => {
        const el = Array.from(document.body.querySelectorAll('.cv-dir-menu__item')).find(n =>
          n.textContent?.includes(text),
        ) as HTMLElement | undefined
        expect(el, `应存在浮层条目: ${text}`).toBeDefined()
        el!.click()
        await flushPromises()
      }

      await clickMenuItem('↳')
      // 点击直接下级「电影」后变为 /Link/电影（覆盖 8 个库），scrollTop 归零且零后端请求
      expect(plexListEl!.scrollTop).toBe(0)
      expect((wrapper.find('input[aria-label="Plex STRM 目录"]').element as HTMLInputElement).value).toBe('/Link/电影')
      expect(wrapper.find('.cv-coverage-pill').text()).toBe('已覆盖 8 个媒体库')
      expect(candCalls()).toHaveLength(1)

      // 进入具体媒体库 /Link/电影/华语电影 -> 按需发起 1 次 plex_section_id 采样，精确命中单库显示「已覆盖 1 个媒体库」
      await clickMenuItem('华语电影')
      expect((wrapper.find('input[aria-label="Plex STRM 目录"]').element as HTMLInputElement).value).toBe(
        '/Link/电影/华语电影',
      )
      expect(wrapper.find('.cv-coverage-pill').text()).toBe('已覆盖 1 个媒体库')
      expect(candCalls()).toHaveLength(2)
      expect((candCalls()[1][1] as { params?: Record<string, string> }).params).toMatchObject({
        plex_section_id: '1',
        plex_parent: '/Link/电影/华语电影',
      })

      // 手填未命中任何媒体库的路径时隐藏覆盖徽标，改回后恢复
      const plexInput = wrapper.find('input[aria-label="Plex STRM 目录"]')
      await plexInput.setValue('/NoSuchPath')
      await flushPromises()
      expect(wrapper.find('.cv-coverage-pill').exists()).toBe(false)
      await plexInput.setValue('/Link/电影/华语电影')
      await flushPromises()
      expect(wrapper.find('.cv-coverage-pill').text()).toBe('已覆盖 1 个媒体库')

      // 放开向上退级：从媒体库根目录 /Link/电影/华语电影 一键退回 /Link/电影 再退回 /Link（零额外后端采样）
      await clickMenuItem('返回上一级（/Link/电影）')
      expect((wrapper.find('input[aria-label="Plex STRM 目录"]').element as HTMLInputElement).value).toBe('/Link/电影')
      expect(wrapper.find('.cv-coverage-pill').text()).toBe('已覆盖 8 个媒体库')

      await clickMenuItem('返回上一级（/Link）')
      expect((wrapper.find('input[aria-label="Plex STRM 目录"]').element as HTMLInputElement).value).toBe('/Link')
      expect(wrapper.find('.cv-coverage-pill').text()).toBe('已覆盖 18 个媒体库')
      expect(candCalls()).toHaveLength(2)

      // 手填网盘路径 /Media，试算并保存，1 行即完成 18 个媒体库映射
      const cloudInput = wrapper.find('input[aria-label="网盘对应目录"]')
      await cloudInput.setValue('/Media')
      await cloudInput.trigger('blur')
      await flushPromises()

      const previewBtn = wrapper.findAll('button').find(b => b.text().includes('试算对应结果'))
      await previewBtn!.trigger('click')
      await flushPromises()
      expect(post).toHaveBeenCalledWith(
        'plugin/Cirvel/cloud-mappings/preview',
        expect.objectContaining({ plex_prefix: '/Link', storage: 'u115', cloud_prefix: '/Media', server_id: 'srv-18' }),
        expect.anything(),
      )
      const vm = wrapper.vm as unknown as { commitSave: () => Promise<boolean> }
      expect(await vm.commitSave()).toBe(true)
      expect(put).toHaveBeenCalledWith(
        'plugin/Cirvel',
        expect.objectContaining({
          cloud_mappings: [{ plex_prefix: '/Link', storage: 'u115', cloud_prefix: '/Media', server_id: 'srv-18' }],
        }),
        expect.anything(),
      )
    } finally {
      wrapper.unmount()
    }

    // 独立前缀组场景：10 个库在 /strm-mp/...、8 个库在 /strm-mp2/... -> 两次「添加对应」分别预填两组总目录，2 行全包 18 个库
    const splitRoots = [
      ...Array.from({ length: 10 }, (_, idx) => ({
        server_name: '客厅 Plex',
        server_id: 'srv-split',
        library_id: `a-${idx + 1}`,
        library_title: `A库${idx + 1}`,
        path: `/strm-mp/分类${idx + 1}`,
      })),
      ...Array.from({ length: 8 }, (_, idx) => ({
        server_name: '客厅 Plex',
        server_id: 'srv-split',
        library_id: `b-${idx + 1}`,
        library_title: `B库${idx + 1}`,
        path: `/strm-mp2/分类${idx + 1}`,
      })),
    ]
    // 同路径共享叶子库（两库共用同一叶子目录 /strm-mp/同路径库）不得重复出现在「公共上级目录」中
    const sharedLeafRoots = [
      ...splitRoots,
      {
        server_name: '客厅 Plex',
        server_id: 'srv-split',
        library_id: 'leaf-1',
        library_title: '同路径库A',
        path: '/strm-mp/同路径库',
      },
      {
        server_name: '客厅 Plex',
        server_id: 'srv-split',
        library_id: 'leaf-2',
        library_title: '同路径库B',
        path: '/strm-mp/同路径库',
      },
    ]
    const { api: splitApi } = createFakeHostApi(async url => {
      if (url.endsWith('/cloud-mappings/candidates')) {
        return {
          success: true,
          message: '',
          data: {
            plex_roots: sharedLeafRoots,
            plex_subdirs: [],
            plex_error: null,
            storages: [{ id: 'u115', name: '115网盘' }],
            cloud_dirs: [],
            cloud_error: null,
          },
        }
      }
      return undefined
    })
    const splitWrapper = mount(SettingsPanel, {
      attachTo: document.body,
      props: {
        api: splitApi,
        initialConfig: {
          enabled: true,
          plugin_key: buildSamplePluginKey(0),
          cloud_delete_enabled: true,
          cloud_mappings: [],
        },
      },
      global: { plugins: [makeVuetify()] },
    })
    try {
      await flushPromises()

      const splitAddBtn = splitWrapper.findAll('button').find(b => b.text().includes('添加对应'))!
      await splitAddBtn.trigger('click')
      await flushPromises()
      await splitAddBtn.trigger('click')
      await flushPromises()

      const splitInputs = splitWrapper.findAll('input[aria-label="Plex STRM 目录"]')
      expect(splitInputs.map(i => (i.element as HTMLInputElement).value)).toEqual(['/strm-mp', '/strm-mp2'])
      expect(splitWrapper.findAll('.cv-coverage-pill').map(el => el.text())).toEqual([
        '已覆盖 12 个媒体库',
        '已覆盖 8 个媒体库',
      ])

      // 打开第一行 Plex 浮层确认「公共上级目录」仅包含严格父目录 /strm-mp、/strm-mp2，不含无分支叶子 /strm-mp/同路径库
      await splitWrapper.findAll('button[aria-label="浏览 Plex 目录"]')[0].trigger('click')
      await flushPromises()
      const commonBadges = Array.from(document.body.querySelectorAll('.cv-dir-option__badge--primary')).map(el =>
        el.closest('.cv-dir-menu__item')?.textContent?.trim(),
      )
      expect(commonBadges.some(t => t?.includes('/strm-mp/同路径库'))).toBe(false)
      expect(commonBadges.some(t => t?.includes('/strm-mp') && t?.includes('公共目录 · 12 个库'))).toBe(true)
      expect(commonBadges.some(t => t?.includes('/strm-mp2') && t?.includes('公共目录 · 8 个库'))).toBe(true)
    } finally {
      splitWrapper.unmount()
    }
  })

  it('never auto-lists cloud_parent on mount with 18 saved rows, normalizes manual path input, caches lazy cloud browsing, and validates preview before save', async () => {
    const saved18 = Array.from({ length: 18 }, (_, idx) => ({
      plex_prefix: `/Link/库${idx + 1}`,
      storage: 'u115',
      cloud_prefix: `/Media/库${idx + 1}`,
      server_id: 'srv-1',
    }))
    const cloudTree: Record<string, Array<{ path: string }>> = {
      '/': [{ path: '/Media' }, { path: '/Backup' }],
      '/Media': [{ path: '/Media/MP' }, { path: '/Media/Other' }],
      '/Media/MP': [{ path: '/Media/MP/Movies' }, { path: '/Media/MP/TV' }],
    }
    const { api, get, post, put } = createFakeHostApi(async (url, opts) => {
      if (url.endsWith('/cloud-mappings/candidates')) {
        const params = (opts?.params ?? {}) as Record<string, string>
        return {
          success: true,
          message: '',
          data: {
            plex_roots: saved18.map((m, idx) => ({
              server_name: '客厅 Plex',
              server_id: 'srv-1',
              library_id: String(idx + 1),
              library_title: `库${idx + 1}`,
              path: m.plex_prefix,
            })),
            plex_subdirs: [],
            plex_error: null,
            storages: [{ id: 'u115', name: '115网盘' }],
            cloud_dirs: params.cloud_parent ? (cloudTree[params.cloud_parent] ?? []) : [],
            cloud_error: null,
          },
        }
      }
      return undefined
    })

    const wrapper = mount(SettingsPanel, {
      attachTo: document.body,
      props: {
        api,
        initialConfig: {
          enabled: true,
          plugin_key: buildSamplePluginKey(0),
          cloud_delete_enabled: true,
          cloud_mappings: saved18,
        },
      },
      global: { plugins: [makeVuetify()] },
    })
    try {
      await flushPromises()

      // 18 条已保存记录挂载时仅请求 1 次无参顶层候选，零 cloud_parent / plex_parent 请求
      const candCalls = () => get.mock.calls.filter(c => String(c[0]).includes('/cloud-mappings/candidates'))
      expect(candCalls()).toHaveLength(1)
      expect((candCalls()[0][1] as { params?: unknown } | undefined)?.params).toBeUndefined()
      expect(wrapper.text()).not.toContain('返回上一级网盘目录')
      expect(wrapper.text()).not.toContain('返回上一级 Plex 目录')

      // 手动输入/粘贴未规整路径（无前导 /、带首尾空格与反斜杠），失焦或回车自动规整并实时触发待试算状态
      const firstPlex = wrapper.findAll('input[aria-label="Plex STRM 目录"]')[0]
      const firstCloud = wrapper.findAll('input[aria-label="网盘对应目录"]')[0]
      await firstPlex.setValue('  Link/  ')
      await firstPlex.trigger('blur')
      await firstCloud.setValue('  Media\\MP/  ')
      await firstCloud.trigger('keydown.enter')
      await flushPromises()

      expect((firstPlex.element as HTMLInputElement).value).toBe('/Link')
      expect((firstCloud.element as HTMLInputElement).value).toBe('/Media/MP')

      const vm = wrapper.vm as unknown as { saveBlockedReason: string | null; commitSave: () => Promise<boolean> }
      expect(vm.saveBlockedReason).toBe('请先点「试算对应结果」核对后再保存')
      expect(await vm.commitSave()).toBe(false)
      expect(put).not.toHaveBeenCalled()

      // 点开第一行网盘目录浮层按需加载 /Media/MP；退回 /Media 后再进入 /Media/MP 命中会话缓存不重复请求
      await wrapper.findAll('button[aria-label="浏览网盘目录"]')[0].trigger('click')
      await flushPromises()
      expect(candCalls()).toHaveLength(2)
      expect((candCalls()[1][1] as { params?: Record<string, string> }).params).toEqual({
        storage: 'u115',
        cloud_parent: '/Media/MP',
      })
      expect(document.body.textContent).toContain('Movies')

      const clickCloudItem = async (text: string) => {
        const el = Array.from(document.body.querySelectorAll('.cv-dir-menu__item')).find(n =>
          n.textContent?.includes(text),
        ) as HTMLElement | undefined
        expect(el, `应存在网盘浮层条目: ${text}`).toBeDefined()
        el!.click()
        await flushPromises()
      }

      await clickCloudItem('返回上一级（/Media）')
      expect((firstCloud.element as HTMLInputElement).value).toBe('/Media')
      expect(candCalls()).toHaveLength(3)

      await clickCloudItem('MP')
      expect((firstCloud.element as HTMLInputElement).value).toBe('/Media/MP')
      // 命中会话缓存，未发出第 4 次请求
      expect(candCalls()).toHaveLength(3)

      // 试算后解锁保存并提交规整后的 /Link 与 /Media/MP
      const previewBtn = wrapper.findAll('button').find(b => b.text().includes('试算对应结果'))!
      await previewBtn.trigger('click')
      await flushPromises()
      expect(post).toHaveBeenCalledWith(
        'plugin/Cirvel/cloud-mappings/preview',
        expect.objectContaining({ plex_prefix: '/Link', storage: 'u115', cloud_prefix: '/Media/MP' }),
        expect.anything(),
      )
      expect(vm.saveBlockedReason).toBeNull()
      expect(await vm.commitSave()).toBe(true)
      expect(put).toHaveBeenCalledWith(
        'plugin/Cirvel',
        expect.objectContaining({
          cloud_mappings: expect.arrayContaining([
            expect.objectContaining({ plex_prefix: '/Link', storage: 'u115', cloud_prefix: '/Media/MP' }),
          ]),
        }),
        expect.anything(),
      )
    } finally {
      wrapper.unmount()
    }
  })

  it('renders pure-DOM PosterCollage across NewArrivalsStrip, CirvelStage, and Dashboard with graceful per-image degradation', async () => {
    const collagePosters = [
      { primary: 'https://image.tmdb.org/t/p/w300/p1.jpg', fallback: '/api/v1/system/cache/image?url=p1' },
      { primary: 'https://image.tmdb.org/t/p/w300/p2.jpg', fallback: '/api/v1/system/cache/image?url=p2' },
      { primary: 'https://image.tmdb.org/t/p/w300/p3.jpg', fallback: '/api/v1/system/cache/image?url=p3' },
      { primary: 'https://image.tmdb.org/t/p/w300/p4.jpg', fallback: '/api/v1/system/cache/image?url=p4' },
    ]
    const summaryItem = {
      id: 'ingest:sum-1',
      title: '新增 126 部影视',
      specLabel: '电影 84 部，电视剧 42 部',
      timeLabel: '刚刚',
      completedAt: 1_735_300_000,
      itemCount: 126,
      collagePosters,
    }

    // 1. NewArrivalsStrip：4 -> fallback -> 3 -> 2 -> 1（单图封面）-> 0（空图标），全程无 <canvas>
    const strip = mount(NewArrivalsStrip, {
      props: { items: [summaryItem], variant: 'inline' },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()
    expect(strip.find('canvas').exists()).toBe(false)
    expect(strip.find('.cv-collage').attributes('data-collage-mode')).toBe('grid')
    expect(strip.findAll('.cv-collage__img')).toHaveLength(4)
    expect(strip.findAll('.cv-collage__ref-img')).toHaveLength(4)

    // 第一张主图失败先切 fallback，再失败才移除槽位（剩余 3 张）
    await strip.findAll('.cv-collage__img')[0].trigger('error')
    await flushPromises()
    expect(strip.findAll('.cv-collage__img')).toHaveLength(4)
    expect(strip.findAll('.cv-collage__img')[0].attributes('src')).toBe('/api/v1/system/cache/image?url=p1')
    await strip.findAll('.cv-collage__img')[0].trigger('error')
    await flushPromises()
    expect(strip.findAll('.cv-collage__img')).toHaveLength(3)
    expect(strip.find('.cv-collage').attributes('data-collage-count')).toBe('3')

    // 继续令第 2、3 张（primary + fallback）失效 -> 仅剩 1 张切为单图封面
    for (let k = 0; k < 2; k += 1) {
      await strip.findAll('.cv-collage__img')[0].trigger('error')
      await flushPromises()
      await strip.findAll('.cv-collage__img')[0].trigger('error')
      await flushPromises()
    }
    expect(strip.find('.cv-collage').attributes('data-collage-mode')).toBe('single')
    expect(strip.find('.cv-collage__single').attributes('src')).toBe('https://image.tmdb.org/t/p/w300/p4.jpg')

    // 最后 1 张也失效 -> 退回空图标
    await strip.find('.cv-collage__single').trigger('error')
    await flushPromises()
    await strip.find('.cv-collage__single').trigger('error')
    await flushPromises()
    expect(strip.find('.cv-collage').exists()).toBe(false)
    expect(strip.find('.cv-card__empty').exists()).toBe(true)
    strip.unmount()

    // 2. CirvelStage：展示 4 图拼贴作为英雄舞台与环境光底图，全部失效后退回 still.webp 兜底舞台
    const stage = mount(CirvelStage, {
      props: {
        connected: true,
        serverName: '客厅 Plex',
        stats: { weekAddedTitles: 126, weekFreedBytes: 0, totalFreedBytes: 0 },
        newArrivals: [
          {
            ...summaryItem,
            collagePosters: [
              { primary: 'https://image.tmdb.org/t/p/w300/a.jpg' },
              { primary: 'https://image.tmdb.org/t/p/w300/b.jpg' },
            ],
          },
        ],
        pendingDecisionCount: 0,
      },
      global: { plugins: [makeVuetify()] },
    })
    await flushPromises()
    expect(stage.find('.cv-stage--fallback-backdrop').exists()).toBe(false)
    expect(stage.find('.cv-stage__backdrop--collage').exists()).toBe(true)
    expect(stage.find('.cv-stage__ambient').attributes('src')).toBe('https://image.tmdb.org/t/p/w300/a.jpg')

    await stage.findAll('.cv-stage__backdrop--collage .cv-collage__img')[0].trigger('error')
    await flushPromises()
    expect(stage.find('.cv-stage__backdrop--collage').attributes('data-collage-mode')).toBe('single')
    expect(stage.find('.cv-stage__ambient').attributes('src')).toBe('https://image.tmdb.org/t/p/w300/b.jpg')

    await stage.find('.cv-stage__backdrop--collage .cv-collage__single').trigger('error')
    await flushPromises()
    expect(stage.find('.cv-stage--fallback-backdrop').exists()).toBe(true)
    expect(stage.find('.cv-stage__backdrop--fallback').exists()).toBe(true)
    stage.unmount()

    // 3. Dashboard：汇总幻灯片展示 PosterCollage，全失效退回 still.webp
    const sumStatus = buildMockStatusData('normal')
    sumStatus.recent_activities = [
      {
        activity_id: 'ingest:dash-sum',
        kind: 'library_new',
        title: '新增 48 部影视',
        year: null,
        media_type: null,
        poster: null,
        backdrop: null,
        posters: ['https://image.tmdb.org/t/p/w500/d1.jpg', 'https://image.tmdb.org/t/p/w500/d2.jpg'],
        item_count: 48,
        summary: '电影 30 部，电视剧 18 部',
        deleted_files: [],
        removed_torrents: [],
        kept_torrents: [],
        kept_notes: [],
        removed_dirs: [],
        deleted_history_count: 0,
        freed_bytes: 0,
        completed_at: Math.floor(Date.now() / 1000) - 30,
      },
    ]
    const { api } = createFakeHostApi(async url => {
      if (url.endsWith('/status')) return { success: true, message: '', data: sumStatus }
      if (url === 'system/global') return { success: true, message: '', data: { GLOBAL_IMAGE_CACHE: false } }
      return { success: true, message: '', data: null }
    })
    const dash = mount(Dashboard, { props: { api, allowRefresh: false }, global: { plugins: [makeVuetify()] } })
    await flushPromises()
    expect(dash.find('.cv-collage').exists()).toBe(true)
    expect(dash.findAll('.cv-collage__img')).toHaveLength(2)

    // 2 张全部失效（主图 + cache fallback）-> 退回 still.webp
    await dash.findAll('.cv-collage__img')[0].trigger('error')
    await flushPromises()
    await dash.findAll('.cv-collage__img')[0].trigger('error')
    await flushPromises()
    expect(dash.find('.cv-collage').attributes('data-collage-mode')).toBe('single')
    await dash.find('.cv-collage__single').trigger('error')
    await flushPromises()
    await dash.find('.cv-collage__single').trigger('error')
    await flushPromises()
    expect(dash.find('.cv-collage').exists()).toBe(false)
    expect(dash.find('.cv-cinema-image--fallback').exists()).toBe(true)
    dash.unmount()
  })

  it('does not lock Dashboard carousel autoplay after mouse-clicking pagination dot or arrow, while pausing on keyboard :focus-visible', async () => {
    vi.useFakeTimers()
    try {
      const status = buildMockStatusData('normal')
      const { api } = createFakeHostApi(async url => {
        if (url.endsWith('/status')) return { success: true, message: '', data: status }
        if (url === 'system/global') return { success: true, message: '', data: { GLOBAL_IMAGE_CACHE: false } }
        return { success: true, message: '', data: null }
      })
      const dash = mount(Dashboard, { props: { api, allowRefresh: false }, global: { plugins: [makeVuetify()] } })
      await flushPromises()

      const dots = dash.findAll('button.cv-cinema-page')
      expect(dots.length).toBeGreaterThanOrEqual(3)
      const cardEl = dash.find('.cv-dashboard-card').element as HTMLElement

      // 模拟指针按下点击第 2 个指示点（即使浏览器启发式把 :focus-visible 判为 true，也应主动 blur 并释放焦锁）
      const dot1 = dots[1].element as HTMLElement
      const blurSpy = vi.spyOn(dot1, 'blur')
      const origMatches = dot1.matches.bind(dot1)
      vi.spyOn(dot1, 'matches').mockImplementation(sel => (sel === ':focus-visible' ? true : origMatches(sel)))
      vi.spyOn(cardEl, 'querySelector').mockImplementation(sel =>
        sel === ':focus-visible' ? null : HTMLElement.prototype.querySelector.call(cardEl, sel),
      )

      await dash.find('.cv-dashboard-card').trigger('mouseenter')
      await dash.find('.cv-dashboard-card').trigger('mousedown')
      await dots[1].trigger('focusin')
      dot1.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, detail: 1 }))
      await flushPromises()
      expect(blurSpy).toHaveBeenCalled()
      // 跨边框或窗口失焦时同样清除悬停并恢复 8s 自动轮播
      window.dispatchEvent(new Event('blur'))
      await flushPromises()
      expect(dash.findAll('button.cv-cinema-page')[1].classes()).toContain('is-active')

      vi.advanceTimersByTime(8000)
      await flushPromises()
      expect(dash.findAll('button.cv-cinema-page')[2].classes()).toContain('is-active')

      // 模拟键盘 Tab 聚焦（:focus-visible 为 true）：即使鼠标移出，也应保持暂停直到失焦
      const nextBtn = dash.find('button.cv-cinema-arrow--next')
      const nextEl = nextBtn.element as HTMLElement
      const origNextMatches = nextEl.matches.bind(nextEl)
      vi.spyOn(nextEl, 'matches').mockImplementation(sel => (sel === ':focus-visible' ? true : origNextMatches(sel)))
      vi.spyOn(cardEl, 'querySelector').mockImplementation(sel =>
        sel === ':focus-visible' ? nextEl : HTMLElement.prototype.querySelector.call(cardEl, sel),
      )

      await nextBtn.trigger('focusin')
      await dash.find('.cv-dashboard-card').trigger('mouseleave')
      vi.advanceTimersByTime(8000)
      await flushPromises()
      expect(dash.findAll('button.cv-cinema-page')[2].classes()).toContain('is-active')

      // 键盘焦点移出卡片后恢复自动轮播
      await dash.find('.cv-dashboard-card').trigger('focusout', { relatedTarget: null })
      vi.advanceTimersByTime(8000)
      await flushPromises()
      expect(dash.findAll('button.cv-cinema-page')[0].classes()).toContain('is-active')

      // N2：触屏滑动切页（未触发 focusin/click）后，紧接着首次外部 Tab 键入必须立即暂停自动轮播
      await dash.find('.cv-dashboard-card').trigger('touchstart', {
        touches: [{ clientX: 240, clientY: 100 }],
        changedTouches: [{ clientX: 240, clientY: 100 }],
      })
      await dash.find('.cv-dashboard-card').trigger('touchend', {
        touches: [],
        changedTouches: [{ clientX: 140, clientY: 100 }],
      })
      await flushPromises()
      expect(dash.findAll('button.cv-cinema-page')[1].classes()).toContain('is-active')
      await nextBtn.trigger('focusin')
      vi.advanceTimersByTime(8000)
      await flushPromises()
      expect(dash.findAll('button.cv-cinema-page')[1].classes()).toContain('is-active')
      await dash.find('.cv-dashboard-card').trigger('focusout', { relatedTarget: null })

      // N2：空白区鼠标按下并释放或指针取消（未触发 focusin/click）后，首次外部 Tab 同样立即暂停自动轮播
      await dash.find('.cv-dashboard-card').trigger('pointerdown')
      await dash.find('.cv-dashboard-card').trigger('pointerup')
      await nextBtn.trigger('focusin')
      vi.advanceTimersByTime(8000)
      await flushPromises()
      expect(dash.findAll('button.cv-cinema-page')[1].classes()).toContain('is-active')
      await dash.find('.cv-dashboard-card').trigger('focusout', { relatedTarget: null })

      await dash.find('.cv-dashboard-card').trigger('pointerdown')
      await dash.find('.cv-dashboard-card').trigger('pointercancel')
      await dash.find('.cv-dashboard-card').trigger('touchstart', {
        touches: [{ clientX: 200, clientY: 100 }],
        changedTouches: [{ clientX: 200, clientY: 100 }],
      })
      await dash.find('.cv-dashboard-card').trigger('touchcancel')
      await nextBtn.trigger('focusin')
      vi.advanceTimersByTime(8000)
      await flushPromises()
      expect(dash.findAll('button.cv-cinema-page')[1].classes()).toContain('is-active')

      dash.unmount()
    } finally {
      vi.useRealTimers()
    }
  })
})
