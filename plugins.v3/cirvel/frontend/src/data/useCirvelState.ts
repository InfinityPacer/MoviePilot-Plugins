import { buildMockStatusData } from '@cirvel-mock-scenarios'
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

import {
  createCirvelApi,
  notifyCirvelStatusChanged,
  resolveHostGlobalImageCache,
  subscribeCirvelStatusChanged,
} from '@/data/cirvelApi'
import { installMockWindowHelper, readMockScenario, setMockScenario, subscribeMockScenario } from '@/data/mockRuntime'
import { createEmptyStatusViewModel, mapCirvelStatusToViewModel } from '@/data/statusMapper'
import type {
  CirvelScenarioId,
  CirvelStatusData,
  CirvelStatusViewModel,
  HostPluginApi,
  HostToast,
  PendingViewItem,
} from '@/types/cirvel'

/**
 * 管理状态页、独立全页与首页小组件的真实状态读取与交互。
 * 正式构建全部走真实后端接口；仅在 __CIRVEL_MOCK__ 构建下使用样张数据。
 */
export function useCirvelStatus(
  getApi: () => HostPluginApi | null,
  getPluginId: () => string,
  getToast: () => HostToast | null,
) {
  const cirvelApi = createCirvelApi(getApi, getPluginId)

  const activeScenario = ref<CirvelScenarioId>(__CIRVEL_MOCK__ ? readMockScenario() : 'normal')
  const rawStatus = ref<CirvelStatusData | null>(null)
  const snapshot = ref<CirvelStatusViewModel>(createEmptyStatusViewModel())
  const isLoading = ref(true)
  const errorMessage = ref<string | null>(null)
  const refreshing = ref(false)
  const busyIds = ref<string[]>([])
  let useGlobalImageCache = false

  let unsubscribeMock: (() => void) | null = null
  let unsubscribeStatusSync: (() => void) | null = null

  function applyStatusData(data: CirvelStatusData) {
    rawStatus.value = data
    snapshot.value = mapCirvelStatusToViewModel(data, Date.now(), useGlobalImageCache)
    errorMessage.value = null
  }

  function loadMockScenario(scenario: CirvelScenarioId) {
    activeScenario.value = scenario
    busyIds.value = []
    if (scenario === 'loading') {
      isLoading.value = true
      errorMessage.value = null
      return
    }
    if (scenario === 'error') {
      isLoading.value = false
      errorMessage.value = '插件服务可能正在重启，或者网络连接暂时中断'
      return
    }
    const mockData = buildMockStatusData(scenario)
    if (mockData) applyStatusData(mockData)
    isLoading.value = false
  }

  async function fetchStatus(options?: { silent?: boolean; forceRefresh?: boolean }) {
    if (__CIRVEL_MOCK__) {
      if (activeScenario.value === 'error') {
        setMockScenario('normal')
      } else {
        loadMockScenario(activeScenario.value)
      }
      if (options?.forceRefresh) getToast()?.success?.('状态已更新')
      return
    }

    const silent = Boolean(options?.silent)
    const forceRefresh = Boolean(options?.forceRefresh)

    if (!silent && !rawStatus.value) isLoading.value = true
    if (forceRefresh) refreshing.value = true

    try {
      const [globalCache, result] = await Promise.all([
        resolveHostGlobalImageCache(getApi()),
        forceRefresh ? cirvelApi.refreshStatus() : cirvelApi.getStatus(),
      ])
      useGlobalImageCache = globalCache
      if (result.ok && result.data) {
        applyStatusData(result.data)
        if (forceRefresh) getToast()?.success?.(result.message || '状态已更新')
      } else {
        errorMessage.value = result.message
        if (forceRefresh) getToast()?.error?.(result.message)
      }
    } finally {
      isLoading.value = false
      refreshing.value = false
    }
  }

  onMounted(() => {
    if (__CIRVEL_MOCK__) {
      installMockWindowHelper()
      unsubscribeMock = subscribeMockScenario(next => {
        loadMockScenario(next)
      })
      loadMockScenario(readMockScenario())
      return
    }

    unsubscribeStatusSync = subscribeCirvelStatusChanged(() => {
      void fetchStatus({ silent: true })
    })
    void fetchStatus()
  })

  onBeforeUnmount(() => {
    unsubscribeMock?.()
    unsubscribeStatusSync?.()
  })

  const isError = computed(() => Boolean(errorMessage.value))

  const decisionItems = computed(() => snapshot.value.pendingItems.filter(item => item.group === 'decision'))
  const waitingItems = computed(() => snapshot.value.pendingItems.filter(item => item.group === 'waiting'))
  const activeDecisionCount = computed(() => decisionItems.value.length)
  const activeWaitingCount = computed(() => waitingItems.value.length)

  async function refresh() {
    if (refreshing.value) return
    await fetchStatus({ forceRefresh: true })
  }

  async function silentPoll() {
    if (refreshing.value || isLoading.value) return
    await fetchStatus({ silent: true })
  }

  function markBusy(id: string, busy: boolean) {
    if (busy) {
      if (!busyIds.value.includes(id)) busyIds.value = [...busyIds.value, id]
    } else {
      busyIds.value = busyIds.value.filter(item => item !== id)
    }
  }

  /** 立即重试 / 重新检查（联动清理、整理后刷新、释放本地统一走 POST /tasks/retry）。 */
  async function retryPendingItem(item: PendingViewItem) {
    if (busyIds.value.includes(item.id)) return
    markBusy(item.id, true)
    try {
      if (__CIRVEL_MOCK__) {
        await new Promise(resolve => setTimeout(resolve, 260))
        if (item.source === 'transfer_refresh') {
          getToast()?.info?.('已安排重新检查入库状态')
        } else if (item.category === 'protected_tag') {
          getToast()?.info?.('已安排重新检查保护标签')
        } else {
          snapshot.value.pendingItems = snapshot.value.pendingItems.filter(entry => entry.id !== item.id)
          getToast()?.success?.('已安排立即重试')
        }
        return
      }

      const result = await cirvelApi.retryTask(item.id)
      if (result.data) applyStatusData(result.data)
      if (result.ok) {
        getToast()?.success?.(result.message || '已安排立即重试')
        notifyCirvelStatusChanged()
      } else {
        getToast()?.error?.(result.message)
      }
    } finally {
      markBusy(item.id, false)
    }
  }

  /** 忽略指定待处理项（联动清理、整理后刷新、.plexmatch、释放本地统一走 POST /tasks/ignore）。 */
  async function ignorePendingItem(item: PendingViewItem) {
    if (busyIds.value.includes(item.id)) return
    markBusy(item.id, true)
    try {
      if (__CIRVEL_MOCK__) {
        await new Promise(resolve => setTimeout(resolve, 200))
        snapshot.value.pendingItems = snapshot.value.pendingItems.filter(entry => entry.id !== item.id)
        getToast()?.success?.('已忽略，不会再删这些文件')
        return
      }

      const result = await cirvelApi.ignoreTask(item.id)
      if (result.data) applyStatusData(result.data)
      if (result.ok) {
        getToast()?.success?.(result.message || '已忽略该项')
        notifyCirvelStatusChanged()
      } else {
        getToast()?.error?.(result.message)
      }
    } finally {
      markBusy(item.id, false)
    }
  }

  /** 网盘文件较小时的决定：保留本地或仍然释放，走 POST /release/confirm-small。 */
  async function decideReleaseSmall(item: PendingViewItem, action: 'keep_local' | 'force_release') {
    if (busyIds.value.includes(item.id)) return
    const groupId = item.releaseGroupId || item.id.replace(/^release_small:/, '')
    markBusy(item.id, true)
    try {
      if (__CIRVEL_MOCK__) {
        await new Promise(resolve => setTimeout(resolve, 240))
        snapshot.value.pendingItems = snapshot.value.pendingItems.filter(entry => entry.id !== item.id)
        getToast()?.success?.(action === 'force_release' ? '已开始释放本地文件' : '已保留本地，不再自动释放')
        return
      }

      const result = await cirvelApi.decideReleaseSmall(groupId, action)
      if (result.ok) {
        getToast()?.success?.(
          result.message || (action === 'force_release' ? '已开始释放本地文件' : '已保留本地，不再自动释放'),
        )
        await fetchStatus({ silent: true })
        notifyCirvelStatusChanged()
      } else {
        getToast()?.error?.(result.message)
      }
    } finally {
      markBusy(item.id, false)
    }
  }

  return {
    activeScenario,
    rawStatus,
    snapshot,
    decisionItems,
    waitingItems,
    activeDecisionCount,
    activeWaitingCount,
    isLoading,
    isError,
    errorMessage,
    refreshing,
    busyIds,
    refresh,
    silentPoll,
    retryPendingItem,
    ignorePendingItem,
    decideReleaseSmall,
  }
}
