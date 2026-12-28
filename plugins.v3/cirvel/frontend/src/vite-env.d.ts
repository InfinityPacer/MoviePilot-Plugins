/// <reference types="vite/client" />

import type { DefineComponent } from 'vue'

declare module 'vue' {
  export interface GlobalComponents {
    /** 宿主主应用与插件壳全局注册的弹窗关闭按钮。 */
    VDialogCloseBtn: DefineComponent<{
      innerClass?: string
      onClick?: () => void
    }>
  }
}
