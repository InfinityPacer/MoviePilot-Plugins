import { inject, onActivated, onBeforeMount, onDeactivated, onUnmounted, watch, type ComputedRef, type Ref } from 'vue'

/** 对齐宿主 MoviePilot-Frontend `useDynamicHeaderTab.ts` 的页签与附加按钮契约。 */
export interface HostDynamicHeaderTabItem {
  title: string
  icon?: string
  tab: string
}

export interface HostDynamicHeaderTabButton {
  title?: string
  icon: string
  color?: string | ComputedRef<string>
  variant?: 'flat' | 'text' | 'elevated' | 'tonal' | 'outlined' | 'plain'
  size?: string
  class?: string
  action?: () => void
  show?: boolean | ComputedRef<boolean>
  loading?: boolean | ComputedRef<boolean>
  disabled?: boolean | ComputedRef<boolean>
}

interface HostDynamicHeaderTabConfig {
  ownerId?: string
  items: HostDynamicHeaderTabItem[]
  modelValue: string
  appendButtons?: HostDynamicHeaderTabButton[]
  routePath?: string
  onUpdateModelValue?: (value: string) => void
}

type RegisterDynamicHeaderTabFn = (config: HostDynamicHeaderTabConfig) => void
type UnregisterDynamicHeaderTabFn = (routePath?: string, ownerId?: string) => void

interface HostDynamicHeaderWindow extends Window {
  __VUE_INJECT_DYNAMIC_HEADER_TAB__?: RegisterDynamicHeaderTabFn
  __VUE_UNINJECT_DYNAMIC_HEADER_TAB__?: UnregisterDynamicHeaderTabFn
}

function getWindowBridge(): HostDynamicHeaderWindow | null {
  return typeof window !== 'undefined' ? (window as HostDynamicHeaderWindow) : null
}

/**
 * 将插件整页的页签与顶栏操作注册到 MoviePilot 宿主顶栏，避免手机与桌面出现双层吸顶顶栏。
 * 优先走 Vue inject，联邦隔离边界下回退至宿主暴露的全局桥接函数，并严格按 ownerId 注销。
 */
export function useHostDynamicHeaderTab(options: {
  items: HostDynamicHeaderTabItem[]
  modelValue: Ref<string>
  appendButtons?: HostDynamicHeaderTabButton[]
  onSelectTab: (next: string) => void | Promise<void>
}) {
  const injectedRegister = inject<RegisterDynamicHeaderTabFn | undefined>('registerDynamicHeaderTab', undefined)
  const injectedUnregister = inject<UnregisterDynamicHeaderTabFn | undefined>('unregisterDynamicHeaderTab', undefined)

  const resolveRegister = (): RegisterDynamicHeaderTabFn | undefined =>
    injectedRegister ?? getWindowBridge()?.__VUE_INJECT_DYNAMIC_HEADER_TAB__

  const resolveUnregister = (): UnregisterDynamicHeaderTabFn | undefined =>
    injectedUnregister ?? getWindowBridge()?.__VUE_UNINJECT_DYNAMIC_HEADER_TAB__

  const hasHostHeaderTab = Boolean(resolveRegister())
  const ownerId = `cirvel-header:${globalThis.crypto?.randomUUID?.() ?? `${Date.now()}:${Math.random().toString(36).slice(2)}`}`

  let active = false
  let boundRoutePath: string | undefined

  function publish() {
    if (!active) return
    const register = resolveRegister()
    if (!register) return
    const config: HostDynamicHeaderTabConfig = {
      ownerId,
      items: options.items,
      modelValue: options.modelValue.value,
      appendButtons: options.appendButtons,
      routePath: boundRoutePath,
      onUpdateModelValue: next => {
        void options.onSelectTab(next)
      },
    }
    register(config)
    // 宿主注册后会把当前真实 Vue Router 路径写回 config.routePath，记录下来用于按 owner 精确注销。
    if (config.routePath) {
      boundRoutePath = config.routePath
    }
  }

  function registerNow() {
    active = true
    boundRoutePath = undefined
    publish()
  }

  function unregisterNow() {
    active = false
    const unregister = resolveUnregister()
    unregister?.(boundRoutePath, ownerId)
  }

  watch(options.modelValue, () => {
    publish()
  })

  onBeforeMount(registerNow)
  onActivated(registerNow)
  onDeactivated(unregisterNow)
  onUnmounted(unregisterNow)

  return {
    hasHostHeaderTab,
    syncHeaderTab: publish,
  }
}
