import { inject } from 'vue'

import type { HostConfirm, HostConfirmOptions, HostPluginApi, HostPluginSdk, HostToast } from '@/types/cirvel'

const PLUGIN_HOST_SDK_KEY = 'moviepilot:sdk'
const LEGACY_TOAST_KEY = 'moviepilot:toast'
const LEGACY_CONFIRM_KEY = 'moviepilot:confirm'

export interface HostBridgeProps {
  api?: HostPluginApi
  hostSdk?: HostPluginSdk | null
  pluginId?: string
}

/** 统一解析 MoviePilot 宿主 SDK 与旧版独立注入键，提供确认框、提示、导航与认证 API。 */
export function useHostBridge(props: HostBridgeProps) {
  const injectedSdk = inject<HostPluginSdk | null>(PLUGIN_HOST_SDK_KEY, null)
  const injectedToast = inject<HostToast | null>(LEGACY_TOAST_KEY, null)
  const injectedConfirm = inject<HostConfirm | null>(LEGACY_CONFIRM_KEY, null)

  function getSdk(): HostPluginSdk | null {
    return props.hostSdk ?? injectedSdk ?? null
  }

  function getApi(): HostPluginApi | null {
    return getSdk()?.api ?? props.api ?? null
  }

  function getPluginId(): string {
    return props.pluginId || getSdk()?.context?.pluginId || 'Cirvel'
  }

  function getToast(): HostToast | null {
    return getSdk()?.ui?.toast ?? injectedToast ?? null
  }

  async function confirm(options: HostConfirmOptions): Promise<boolean> {
    const fn = getSdk()?.ui?.confirm ?? injectedConfirm
    if (typeof fn === 'function') {
      return Boolean(await fn(options))
    }
    return false
  }

  async function openAppPage(navKey = 'main'): Promise<boolean> {
    const pluginId = getPluginId()
    const nav = getSdk()?.navigation
    if (nav?.push) {
      await nav.push({ path: `/plugin-app/${pluginId}/${navKey}` })
      return true
    }
    return false
  }

  return {
    getSdk,
    getApi,
    getPluginId,
    getToast,
    confirm,
    openAppPage,
  }
}

/** 复制纯文本到剪贴板，在非安全上下文保留温和回退。 */
export async function copyToClipboard(text: string): Promise<boolean> {
  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text)
      return true
    } catch {
      // 回落到临时文本域复制。
    }
  }

  if (typeof document === 'undefined') return false
  const textarea = document.createElement('textarea')
  textarea.value = text
  textarea.setAttribute('readonly', '')
  textarea.style.position = 'fixed'
  textarea.style.opacity = '0'
  document.body.appendChild(textarea)
  textarea.select()
  let copied: boolean
  try {
    copied = document.execCommand('copy')
  } catch {
    copied = false
  }
  document.body.removeChild(textarea)
  return copied
}
