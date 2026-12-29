import { inject } from 'vue'

import type { HostConfirm, HostPluginApi, HostPluginSdk, HostToast } from '@/types/cirvel'

export interface HostBridgeProps {
  api?: HostPluginApi
  hostSdk?: HostPluginSdk | null
  pluginId?: string
}

/** 统一解析 MoviePilot 宿主 SDK 与旧版独立注入键。 */
export function useHostBridge(props: HostBridgeProps) {
  const injectedSdk = inject<HostPluginSdk | null>('moviepilot:sdk', null)
  const injectedToast = inject<HostToast | null>('moviepilot:toast', null)
  const injectedConfirm = inject<HostConfirm | null>('moviepilot:confirm', null)

  const getSdk = () => props.hostSdk ?? injectedSdk ?? null
  const getApi = () => getSdk()?.api ?? props.api ?? null
  const getPluginId = () => props.pluginId || getSdk()?.context?.pluginId || 'Cirvel'
  const getToast = () => getSdk()?.ui?.toast ?? injectedToast ?? null

  const confirm: HostConfirm = async options => {
    const fn = getSdk()?.ui?.confirm ?? injectedConfirm
    return typeof fn === 'function' ? Boolean(await fn(options)) : false
  }

  async function navigateTo(path: string): Promise<boolean> {
    const push = getSdk()?.navigation?.push
    if (!push) return false
    try {
      await push({ path })
      return true
    } catch {
      return false
    }
  }

  function openAppPage(navKey = 'main'): Promise<boolean> {
    return navigateTo(`/plugin-app/${getPluginId()}/${navKey}`)
  }

  return { getSdk, getApi, getPluginId, getToast, confirm, navigateTo, openAppPage }
}

/** 复制纯文本到剪贴板，非安全上下文提供临时文本域回退。 */
export async function copyToClipboard(text: string): Promise<boolean> {
  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text)
      return true
    } catch {
      // 回落至临时文本域复制
    }
  }
  if (typeof document === 'undefined') return false
  const el = document.createElement('textarea')
  el.value = text
  el.setAttribute('readonly', '')
  el.style.cssText = 'position:fixed;opacity:0'
  document.body.appendChild(el)
  el.select()
  let copied: boolean
  try {
    copied = document.execCommand('copy')
  } catch {
    copied = false
  }
  document.body.removeChild(el)
  return copied
}
