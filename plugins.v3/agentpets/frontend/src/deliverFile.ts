import type { PluginHostSDK } from './sdk/moviepilot/v1'

export const MAX_NATIVE_FILE_BYTES = 15 * 1024 * 1024

function fileBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => {
      const data = String(reader.result || '')
      const comma = data.indexOf(',')
      if (comma < 0) reject(new Error('文件读取失败'))
      else resolve(data.slice(comma + 1))
    }
    reader.onerror = () => reject(new Error('文件读取失败'))
    reader.onabort = () => reject(Object.assign(new Error('已取消'), { code: 'CANCELLED' }))
    reader.readAsDataURL(blob)
  })
}

/** Native sharing returns an actual completion/cancellation; Web only starts a download. */
export async function deliverFile(
  blob: Blob,
  fileName: string,
  sdk: PluginHostSDK | null | undefined,
  isCurrent: () => boolean = () => true,
): Promise<'stale' | 'cancelled' | 'shared' | 'downloaded'> {
  if (!isCurrent()) return 'stale'
  // eslint-disable-next-line no-control-regex -- Control bytes are invalid in exported filenames.
  const safeName = String(fileName || 'export.bin').replace(/[<>:"/\\|?*\u0000-\u001f]/g, '_')
  if (sdk?.supports('native.device') && sdk.native?.device) {
    const device = sdk.native.device
    if (typeof device.share !== 'function') throw new Error('当前客户端不支持文件分享，请使用网页下载')
    if (blob.size > MAX_NATIVE_FILE_BYTES) {
      throw new Error('文件超过当前 App 的 15 MiB 分享上限，请在网页下载；原文件不会被删除')
    }
    if (typeof device.getCapabilities === 'function') {
      const capabilities = await device.getCapabilities()
      if (!isCurrent()) return 'stale'
      if (!capabilities?.capabilities?.includes('device.share')) {
        throw new Error('当前客户端不支持文件分享，请使用网页下载')
      }
    }
    const base64 = await fileBase64(blob)
    if (!isCurrent()) return 'stale'
    const result = await device.share({ base64, fileName: safeName, mimeType: blob.type || 'application/octet-stream' })
    if (!isCurrent()) return 'stale'
    if (result?.cancelled === true || result?.completed === false) return 'cancelled'
    if (result?.completed !== true) throw new Error('未收到文件分享完成回执，请核对保存结果')
    return 'shared'
  }
  const href = URL.createObjectURL(blob)
  try {
    const anchor = document.createElement('a')
    anchor.href = href
    anchor.download = safeName
    document.body.appendChild(anchor)
    try {
      anchor.click()
    } finally {
      anchor.remove()
    }
  } finally {
    setTimeout(() => URL.revokeObjectURL(href), 1000)
  }
  return 'downloaded'
}
