/// <reference types="vite/client" />

/** 仅在 --mode mock 样张构建时为 true，正式构建静态裁剪掉全部假数据与样图。 */
declare const __CIRVEL_MOCK__: boolean
