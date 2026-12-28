import { inject, onActivated, onBeforeMount, onDeactivated, onUnmounted, watch, type ComputedRef, type Ref } from 'vue'

export interface HostDynamicHeaderTabItem {
  title: string
  icon?: string
  tab: string
}

export interface HostDynamicHeaderTabButton {
  title?: string
  icon: string
  variant?: 'flat' | 'text' | 'elevated' | 'tonal' | 'outlined' | 'plain'
  action?: () => void
  show?: boolean | ComputedRef<boolean>
  loading?: boolean | ComputedRef<boolean>
}

interface TabConfig {
  ownerId?: string
  items: HostDynamicHeaderTabItem[]
  modelValue: string
  appendButtons?: HostDynamicHeaderTabButton[]
  routePath?: string
  onUpdateModelValue?: (value: string) => void
}

type RegisterFn = (config: TabConfig) => void
type UnregisterFn = (routePath?: string, ownerId?: string) => void

interface HostHeaderWindow extends Window {
  __VUE_INJECT_DYNAMIC_HEADER_TAB__?: RegisterFn
  __VUE_UNINJECT_DYNAMIC_HEADER_TAB__?: UnregisterFn
}

/** 将插件整页页签与顶栏动作注册到宿主顶栏，按 ownerId 精确注销。 */
export function useHostDynamicHeaderTab(options: {
  items: HostDynamicHeaderTabItem[]
  modelValue: Ref<string>
  appendButtons?: HostDynamicHeaderTabButton[]
  onSelectTab: (next: string) => void | Promise<void>
}) {
  const injectedReg = inject<RegisterFn | undefined>('registerDynamicHeaderTab', undefined)
  const injectedUnreg = inject<UnregisterFn | undefined>('unregisterDynamicHeaderTab', undefined)
  const win = () => (typeof window !== 'undefined' ? (window as HostHeaderWindow) : null)
  const resolveReg = () => injectedReg ?? win()?.__VUE_INJECT_DYNAMIC_HEADER_TAB__
  const resolveUnreg = () => injectedUnreg ?? win()?.__VUE_UNINJECT_DYNAMIC_HEADER_TAB__

  const hasHostHeaderTab = Boolean(resolveReg())
  const ownerId = `cirvel-header:${globalThis.crypto?.randomUUID?.() ?? `${Date.now()}:${Math.random().toString(36).slice(2)}`}`
  let active = false
  let boundRoutePath: string | undefined

  function publish() {
    if (!active) return
    const register = resolveReg()
    if (!register) return
    const config: TabConfig = {
      ownerId,
      items: options.items,
      modelValue: options.modelValue.value,
      appendButtons: options.appendButtons,
      routePath: boundRoutePath,
      onUpdateModelValue: next => void options.onSelectTab(next),
    }
    register(config)
    if (config.routePath) boundRoutePath = config.routePath
  }

  const registerNow = () => {
    active = true
    boundRoutePath = undefined
    publish()
  }
  const unregisterNow = () => {
    active = false
    resolveUnreg()?.(boundRoutePath, ownerId)
  }

  watch(options.modelValue, publish)
  onBeforeMount(registerNow)
  onActivated(registerNow)
  onDeactivated(unregisterNow)
  onUnmounted(unregisterNow)

  return { hasHostHeaderTab, syncHeaderTab: publish }
}
