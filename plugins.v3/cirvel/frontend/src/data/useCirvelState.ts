import { computed, onBeforeUnmount, onMounted, ref } from 'vue'

import {
  createCirvelApi,
  notifyCirvelStatusChanged,
  resolveHostGlobalImageCache,
  subscribeCirvelStatusChanged,
} from '@/data/cirvelApi'
import { createEmptyStatusViewModel, mapCirvelStatusToViewModel } from '@/data/statusMapper'
import type { CirvelStatusData, CirvelStatusViewModel, HostPluginApi, HostToast, PendingViewItem } from '@/types/cirvel'

/** 管理状态页、独立全页与首页小组件的真实状态读取与交互。 */
export function useCirvelStatus(
  getApi: () => HostPluginApi | null,
  getPluginId: () => string,
  getToast: () => HostToast | null,
) {
  const api = createCirvelApi(getApi, getPluginId)
  const rawStatus = ref<CirvelStatusData | null>(null)
  const snapshot = ref<CirvelStatusViewModel>(createEmptyStatusViewModel())
  const isLoading = ref(true)
  const errorMessage = ref<string | null>(null)
  const refreshing = ref(false)
  const busyIds = ref<string[]>([])
  let useGlobalImageCache = false
  let unsubscribe: (() => void) | null = null

  function applyStatus(data: CirvelStatusData) {
    rawStatus.value = data
    snapshot.value = mapCirvelStatusToViewModel(data, Date.now(), useGlobalImageCache)
    errorMessage.value = null
  }

  async function fetchStatus(options?: { silent?: boolean; forceRefresh?: boolean }) {
    const force = Boolean(options?.forceRefresh)
    if (!options?.silent && !rawStatus.value) isLoading.value = true
    if (force) refreshing.value = true
    try {
      const [globalCache, res] = await Promise.all([
        resolveHostGlobalImageCache(getApi()),
        force ? api.refreshStatus() : api.getStatus(),
      ])
      useGlobalImageCache = globalCache
      if (res.ok && res.data) {
        applyStatus(res.data)
        if (force) getToast()?.success?.(res.message || '状态已更新')
      } else {
        errorMessage.value = res.message
        if (force) getToast()?.error?.(res.message)
      }
    } finally {
      isLoading.value = false
      refreshing.value = false
    }
  }

  async function runBusy(id: string, fn: () => Promise<void>) {
    if (busyIds.value.includes(id)) return
    busyIds.value = [...busyIds.value, id]
    try {
      await fn()
    } finally {
      busyIds.value = busyIds.value.filter(entry => entry !== id)
    }
  }

  const runTaskAction = (item: PendingViewItem, kind: 'retry' | 'ignore') =>
    runBusy(item.id, async () => {
      const res = kind === 'retry' ? await api.retryTask(item.id) : await api.ignoreTask(item.id)
      if (res.data) applyStatus(res.data)
      if (res.ok) {
        getToast()?.success?.(res.message || (kind === 'retry' ? '已安排立即重试' : '已忽略该项'))
        notifyCirvelStatusChanged()
      } else {
        getToast()?.error?.(res.message)
      }
    })

  onMounted(() => {
    unsubscribe = subscribeCirvelStatusChanged(() => void fetchStatus({ silent: true }))
    void fetchStatus()
  })
  onBeforeUnmount(() => unsubscribe?.())

  const decisionItems = computed(() => snapshot.value.pendingItems.filter(i => i.group === 'decision'))
  const waitingItems = computed(() => snapshot.value.pendingItems.filter(i => i.group === 'waiting'))

  return {
    rawStatus,
    snapshot,
    decisionItems,
    waitingItems,
    activeDecisionCount: computed(() => decisionItems.value.length),
    activeWaitingCount: computed(() => waitingItems.value.length),
    isLoading,
    isError: computed(() => Boolean(errorMessage.value)),
    errorMessage,
    refreshing,
    busyIds,
    refresh: () => (refreshing.value ? Promise.resolve() : fetchStatus({ forceRefresh: true })),
    silentPoll: () => (refreshing.value || isLoading.value ? Promise.resolve() : fetchStatus({ silent: true })),
    retryPendingItem: (item: PendingViewItem) => runTaskAction(item, 'retry'),
    ignorePendingItem: (item: PendingViewItem) => runTaskAction(item, 'ignore'),
    decideReleaseSmall: (item: PendingViewItem, action: 'keep_local' | 'force_release') =>
      runBusy(item.id, async () => {
        const res = await api.decideReleaseSmall(item.releaseGroupId || item.id.replace(/^release_small:/, ''), action)
        if (res.ok) {
          getToast()?.success?.(
            res.message || (action === 'force_release' ? '已开始释放本地文件' : '已保留本地，不再自动释放'),
          )
          await fetchStatus({ silent: true })
          notifyCirvelStatusChanged()
        } else {
          getToast()?.error?.(res.message)
        }
      }),
  }
}
