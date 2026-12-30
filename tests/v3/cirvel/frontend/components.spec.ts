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
    expect(groupLabels).toEqual(['基础', '连接密钥', '整理与入库', '清理与空间释放', '用 MoviePilot 发通知'])

    // 仅开启删除网盘文件时不显示保护标签；且 VCombobox 不传 label
    const protectedSection = wrapper.find('#cv-protected-tags')
    expect(protectedSection.exists()).toBe(true)
    const combobox = wrapper.findComponent({ name: 'VCombobox' })
    expect(combobox.exists()).toBe(true)
    expect(combobox.props('label')).toBeUndefined()
    expect(wrapper.find('#cv-protected-tags').isVisible()).toBe(false)

    // 删除通知开关与新版订阅进度同步文案存在
    expect(wrapper.find('#cv-notify-delete').exists()).toBe(true)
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

    // 展开「已保留本地」列表并对单项点击「取消保留」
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

  it('renders clean Dashboard operational summary without bare Plex or fake arrivals, and collapses mass cloud leaf directories in CloudMappingsSection', async () => {
    // 1. 刚连接无活动无统计且服务器名为默认 Plex 时，展示四项能力矩阵与媒体库数，不出现孤立 Plex、进入按钮或新片文案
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
    expect(dash.text()).toContain('Plex · 2 个媒体库')
    expect(dash.text()).not.toContain('有新片会出现在这里')
    expect(dash.text()).not.toContain('进入')
    expect(dash.find('.cv-cinema-pill--brand').exists()).toBe(true)
    expect(dash.find('.cv-cinema-pill--status').classes()).toContain('cv-cinema-pill--pinned')

    const activeData = buildMockStatusData('normal')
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
    expect(cinemaSlides.findAll('button.cv-cinema-page').length).toBeGreaterThan(1)
    await cinemaSlides.findAll('button.cv-cinema-page')[1].trigger('click')
    await flushPromises()
    expect(cinemaSlides.findAll('button.cv-cinema-page')[1].classes()).toContain('is-active')

    // 2. 网盘目录对应：深层路径保留末段目录名并渲染完整可折行路径；网盘分类下成批影片目录默认折叠
    const movieLeafDirs = [
      { path: '/媒体/电影/华语电影/93国际列车.2023' },
      { path: '/媒体/电影/华语电影/9413.1998' },
      { path: '/媒体/电影/华语电影/97家有喜事 (1997)' },
      { path: '/媒体/电影/华语电影/A计划.1983' },
      { path: '/媒体/电影/华语电影/A计划续集 (1987)' },
      { path: '/媒体/电影/华语电影/B+侦探.2011' },
    ]
    const { api: settingsApi } = createFakeHostApi(async url => {
      if (url.endsWith('/status')) return { success: true, message: '', data: freshStatus }
      if (url.endsWith('/downloaders')) return { success: true, message: '', data: buildMockDownloaders() }
      if (url.includes('/cloud-mappings/candidates')) {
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
            cloud_dirs: movieLeafDirs,
            cloud_error: null,
          },
        }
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
    await flushPromises()

    expect(settings.text()).toContain('/Volumes/…/电影/华语电影')
    expect(settings.find('.cv-dir-selection').attributes('title')).toBe('/Volumes/data/mp/media/电影/华语电影')
    const expandBtn = settings.findAll('button').find(b => b.text().includes('展开 6 个下级目录'))
    expect(expandBtn).toBeDefined()
    await expandBtn!.trigger('click')
    await flushPromises()
    expect(settings.findAll('button').some(b => b.text().includes('展开 6 个下级目录'))).toBe(false)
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
})
