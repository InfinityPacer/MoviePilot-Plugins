import { importShared } from './__federation_fn_import-JrT3xvdd.js';

const {defineComponent:_defineComponent$1} = await importShared('vue');

const {createElementVNode:_createElementVNode$1,openBlock:_openBlock$1,createElementBlock:_createElementBlock$1} = await importShared('vue');

const _hoisted_1$1 = ["width", "height"];
const _sfc_main$1 = /* @__PURE__ */ _defineComponent$1({
  __name: "CirvelMark",
  props: {
    size: { default: 28 }
  },
  setup(__props) {
    return (_ctx, _cache) => {
      return _openBlock$1(), _createElementBlock$1("svg", {
        width: __props.size,
        height: __props.size,
        viewBox: "0 0 64 64",
        "aria-hidden": "true",
        class: "cirvel-mark"
      }, [..._cache[0] || (_cache[0] = [
        _createElementVNode$1("rect", {
          width: "64",
          height: "64",
          rx: "16",
          fill: "#0f5c6e"
        }, null, -1),
        _createElementVNode$1("path", {
          d: "M44 22a14 14 0 1 0 0 20",
          fill: "none",
          stroke: "#e6f0ef",
          "stroke-width": "6",
          "stroke-linecap": "round"
        }, null, -1),
        _createElementVNode$1("circle", {
          cx: "46",
          cy: "32",
          r: "4",
          fill: "#7fd6c8"
        }, null, -1)
      ])], 8, _hoisted_1$1);
    };
  }
});

const _export_sfc = (sfc, props) => {
  const target = sfc.__vccOpts || sfc;
  for (const [key, val] of props) {
    target[key] = val;
  }
  return target;
};

const CirvelMark = /* @__PURE__ */ _export_sfc(_sfc_main$1, [["__scopeId", "data-v-db5661dd"]]);

const {defineComponent:_defineComponent} = await importShared('vue');

const {createElementVNode:_createElementVNode,normalizeStyle:_normalizeStyle,openBlock:_openBlock,createElementBlock:_createElementBlock} = await importShared('vue');

const _hoisted_1 = ["stroke"];
const {computed} = await importShared('vue');

const {useTheme} = await importShared('vuetify');

const _sfc_main = /* @__PURE__ */ _defineComponent({
  __name: "CirvelWordmark",
  props: {
    height: { default: 15 },
    tone: { default: "auto" }
  },
  setup(__props) {
    const props = __props;
    const theme = useTheme();
    const strokeColor = computed(() => {
      if (props.tone === "light") return "#e6f0ef";
      if (props.tone === "dark") return "#0f2a2a";
      return theme.current.value.dark ? "#e6f0ef" : "#0f2a2a";
    });
    return (_ctx, _cache) => {
      return _openBlock(), _createElementBlock("svg", {
        style: _normalizeStyle({ height: `${__props.height}px`, width: "auto" }),
        viewBox: "0 0 255.35 72",
        role: "img",
        "aria-label": "Cirvel",
        class: "cirvel-wordmark"
      }, [
        _createElementVNode("path", {
          d: "M54.35,9.79 A32 32 0 1 0 54.35,62.21 M75.35,26 V68 M75.35,8 v0 M96.35,26 V68 M96.35,47 A19 19 0 0 1 115.35,26 M131.35,26 L150.35,68 L169.35,26 M188.35,47 H230.35 A21 21 0 1 0 224.2,61.85 M251.35,4 V68",
          fill: "none",
          stroke: strokeColor.value,
          "stroke-width": "8",
          "stroke-linecap": "round",
          "stroke-linejoin": "round"
        }, null, 8, _hoisted_1)
      ], 4);
    };
  }
});

const CirvelWordmark = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-a5a008db"]]);

function formatTrimmedNumber(value, decimals) {
  if (!Number.isFinite(value)) return "0";
  if (decimals <= 0) return Math.round(value).toString();
  return Number(value.toFixed(decimals)).toString();
}
function formatBytes(bytes) {
  if (bytes === null || bytes === void 0 || !Number.isFinite(bytes) || bytes < 0) return "";
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  const units = ["KB", "MB", "GB", "TB", "PB"];
  let value = bytes / 1024;
  let idx = 0;
  while (value >= 1024 && idx < units.length - 1) {
    value /= 1024;
    idx += 1;
  }
  const decimals = value >= 100 ? 0 : idx >= 3 ? 2 : 1;
  const fixed = formatTrimmedNumber(value, decimals);
  return `${fixed} ${units[idx]}`;
}
function splitBytesValue(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) return { value: 0, unit: "GB", decimals: 0 };
  if (bytes < 1024) return { value: Math.round(bytes), unit: "B", decimals: 0 };
  const units = ["KB", "MB", "GB", "TB", "PB"];
  let value = bytes / 1024;
  let idx = 0;
  while (value >= 1024 && idx < units.length - 1) {
    value /= 1024;
    idx += 1;
  }
  const decimals = value >= 100 ? 0 : idx >= 3 ? 2 : 1;
  return { value, unit: units[idx], decimals };
}
function pad2(num) {
  return String(num).padStart(2, "0");
}
function startOfLocalDay(date) {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
}
function formatClockTime(tsSeconds) {
  const date = new Date(tsSeconds * 1e3);
  return `${pad2(date.getHours())}:${pad2(date.getMinutes())}`;
}
function formatDayGroup(tsSeconds, nowMs = Date.now()) {
  const target = new Date(tsSeconds * 1e3);
  const now = new Date(nowMs);
  const diffDays = Math.round((startOfLocalDay(now) - startOfLocalDay(target)) / 864e5);
  if (diffDays <= 0) return "今天";
  if (diffDays === 1) return "昨天";
  if (target.getFullYear() === now.getFullYear()) {
    return `${target.getMonth() + 1} 月 ${target.getDate()} 日`;
  }
  return `${target.getFullYear()} 年 ${target.getMonth() + 1} 月 ${target.getDate()} 日`;
}
function formatRelativeTime(tsSeconds, nowMs = Date.now()) {
  const diffSec = Math.max(0, Math.floor(nowMs / 1e3 - tsSeconds));
  if (diffSec < 60) return "刚刚";
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)} 分钟前`;
  if (diffSec < 21600) return `${Math.floor(diffSec / 3600)} 小时前`;
  const day = formatDayGroup(tsSeconds, nowMs);
  if (day === "今天") return `今天 ${formatClockTime(tsSeconds)}`;
  if (day === "昨天") return `昨天 ${formatClockTime(tsSeconds)}`;
  return day;
}
function formatLastMessageText(relative) {
  if (!relative) return "";
  const needsSpace = /[0-9A-Za-z]$/.test(relative);
  return needsSpace ? `${relative} 有消息` : `${relative}有消息`;
}
const TMDB_SIZE_BY_VARIANT = {
  stage: "w1280",
  card: "w500",
  poster: "w300"
};
function optimizeTmdbImageUrl(rawUrl, variant = "poster") {
  if (!rawUrl || typeof rawUrl !== "string") return void 0;
  const trimmed = rawUrl.trim();
  if (!trimmed) return void 0;
  const targetSize = TMDB_SIZE_BY_VARIANT[variant];
  return trimmed.replace(
    /^(https?:\/\/image\.tmdb\.org\/t\/p\/)(?:original|w1280|w780|w500|w342|w300|w185)(\/[^?\s]+)$/i,
    `$1${targetSize}$2`
  );
}
function formatProxiedMediaUrl(rawUrl, variant, useGlobalImageCache = false) {
  const direct = optimizeTmdbImageUrl(rawUrl, variant);
  if (!direct) return {};
  if (!/^https?:\/\//i.test(direct)) {
    return { primary: direct };
  }
  if (direct.includes("doubanio.com")) {
    return {
      primary: `/api/v1/system/img/0?imgurl=${encodeURIComponent(direct)}&cache=true`,
      fallback: direct
    };
  }
  const hostCached = `/api/v1/system/cache/image?url=${encodeURIComponent(direct)}`;
  if (useGlobalImageCache) {
    return {
      primary: hostCached,
      fallback: direct
    };
  }
  return {
    primary: direct,
    fallback: hostCached
  };
}
function ensureSentencePeriod(text) {
  const trimmed = text.trim();
  if (!trimmed) return "";
  if (/[。！？.!?]$/.test(trimmed)) return trimmed;
  return `${trimmed}。`;
}
function extractErrorMessage(error, fallback) {
  if (error && typeof error === "object") {
    const record = error;
    const payload = record.payload ?? record.response?.data;
    if (payload && typeof payload === "object") {
      for (const key of ["message", "detail"]) {
        const val = payload[key];
        if (typeof val === "string" && val.trim()) return val.trim();
      }
    }
    if (typeof record.message === "string" && record.message.trim()) {
      return record.message.trim();
    }
  }
  return fallback;
}

const {inject} = await importShared('vue');

const PLUGIN_HOST_SDK_KEY = "moviepilot:sdk";
const LEGACY_TOAST_KEY = "moviepilot:toast";
const LEGACY_CONFIRM_KEY = "moviepilot:confirm";
function useHostBridge(props) {
  const injectedSdk = inject(PLUGIN_HOST_SDK_KEY, null);
  const injectedToast = inject(LEGACY_TOAST_KEY, null);
  const injectedConfirm = inject(LEGACY_CONFIRM_KEY, null);
  function getSdk() {
    return props.hostSdk ?? injectedSdk ?? null;
  }
  function getApi() {
    return getSdk()?.api ?? props.api ?? null;
  }
  function getPluginId() {
    return props.pluginId || getSdk()?.context?.pluginId || "Cirvel";
  }
  function getToast() {
    return getSdk()?.ui?.toast ?? injectedToast ?? null;
  }
  async function confirm(options) {
    const fn = getSdk()?.ui?.confirm ?? injectedConfirm;
    if (typeof fn === "function") {
      return Boolean(await fn(options));
    }
    return false;
  }
  async function openAppPage(navKey = "main") {
    const pluginId = getPluginId();
    const nav = getSdk()?.navigation;
    if (nav?.push) {
      await nav.push({ path: `/plugin-app/${pluginId}/${navKey}` });
      return true;
    }
    return false;
  }
  return {
    getSdk,
    getApi,
    getPluginId,
    getToast,
    confirm,
    openAppPage
  };
}
async function copyToClipboard(text) {
  if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
    }
  }
  if (typeof document === "undefined") return false;
  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.setAttribute("readonly", "");
  textarea.style.position = "fixed";
  textarea.style.opacity = "0";
  document.body.appendChild(textarea);
  textarea.select();
  let copied;
  try {
    copied = document.execCommand("copy");
  } catch {
    copied = false;
  }
  document.body.removeChild(textarea);
  return copied;
}

function isEnvelope(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const record = value;
  return typeof record.success === "boolean" && "data" in record;
}
function unwrapEnvelope(raw, fallbackError) {
  if (isEnvelope(raw)) {
    const message = typeof raw.message === "string" ? raw.message.trim() : "";
    if (raw.success) {
      return { ok: true, data: raw.data, message };
    }
    return { ok: false, data: raw.data ?? null, message: message || fallbackError };
  }
  if (raw !== null && raw !== void 0) {
    return { ok: true, data: raw, message: "" };
  }
  return { ok: false, data: null, message: fallbackError };
}
const SILENT_OPTIONS = { feedback: "silent" };
function createCirvelApi(getApi, getPluginId) {
  function basePath() {
    return `plugin/${getPluginId()}`;
  }
  async function callGet(path, fallbackError, params) {
    const api = getApi();
    if (!api?.get) return { ok: false, data: null, message: "暂时无法连接插件服务" };
    const cleanParams = {};
    if (params) {
      for (const [k, v] of Object.entries(params)) {
        if (v !== void 0 && v !== "") cleanParams[k] = v;
      }
    }
    try {
      const options = Object.keys(cleanParams).length > 0 ? { ...SILENT_OPTIONS, params: cleanParams } : SILENT_OPTIONS;
      const raw = await api.get(path, options);
      return unwrapEnvelope(raw, fallbackError);
    } catch (error) {
      return { ok: false, data: null, message: extractErrorMessage(error, fallbackError) };
    }
  }
  async function callPost(path, body, fallbackError) {
    const api = getApi();
    if (!api?.post) return { ok: false, data: null, message: "暂时无法连接插件服务" };
    try {
      const raw = await api.post(path, body, SILENT_OPTIONS);
      return unwrapEnvelope(raw, fallbackError);
    } catch (error) {
      return { ok: false, data: null, message: extractErrorMessage(error, fallbackError) };
    }
  }
  async function callPut(path, body, fallbackError) {
    const api = getApi();
    if (!api?.put) return { ok: false, data: null, message: "暂时无法连接插件服务" };
    try {
      const raw = await api.put(path, body, SILENT_OPTIONS);
      return unwrapEnvelope(raw, fallbackError);
    } catch (error) {
      return { ok: false, data: null, message: extractErrorMessage(error, fallbackError) };
    }
  }
  return {
    getStatus: () => callGet(`${basePath()}/status`, "读取插件状态失败，请稍后重试"),
    refreshStatus: () => callPost(`${basePath()}/refresh`, {}, "刷新插件状态失败，请稍后重试"),
    regenerateKey: () => callPost(`${basePath()}/key/regenerate`, {}, "更换密钥失败，请稍后重试"),
    retryTask: (taskId) => callPost(`${basePath()}/tasks/retry`, { task_id: taskId }, "安排重试失败，请稍后重试"),
    ignoreTask: (taskId) => callPost(`${basePath()}/tasks/ignore`, { task_id: taskId }, "忽略该项失败，请稍后重试"),
    getCloudMappings: () => callGet(`${basePath()}/cloud-mappings`, "读取网盘目录对应失败，请稍后重试"),
    getCloudMappingCandidates: (params) => callGet(
      `${basePath()}/cloud-mappings/candidates`,
      "读取可选目录失败，请稍后重试",
      params
    ),
    previewCloudMapping: (request) => callPost(
      `${basePath()}/cloud-mappings/preview`,
      request,
      "试算目录对应失败，请稍后重试"
    ),
    saveCloudMappings: (mappings) => callPut(`${basePath()}/cloud-mappings`, { mappings }, "保存网盘目录对应失败，请稍后重试"),
    getReleasePreview: () => callGet(`${basePath()}/release/preview`, "读取首次释放清单失败，请稍后重试"),
    confirmReleaseLocal: (keepLocalGroupIds) => callPost(
      `${basePath()}/release/confirm`,
      { keep_local_group_ids: keepLocalGroupIds },
      "确认释放本地失败，请稍后重试"
    ),
    decideReleaseSmall: (groupId, action) => callPost(
      `${basePath()}/release/confirm-small`,
      { group_id: groupId, action },
      "提交处理决定失败，请稍后重试"
    ),
    restoreKeptReleaseLocal: () => callPost(`${basePath()}/release/restore-kept`, {}, "恢复保留本地项失败，请稍后重试"),
    backfillPlexmatch: () => callPost(`${basePath()}/plexmatch/backfill`, {}, "补全 .plexmatch 失败，请稍后重试"),
    sendTestNotification: () => callPost(`${basePath()}/notify/test`, {}, "发送测试通知失败，请稍后重试"),
    async getPluginConfig() {
      const api = getApi();
      if (!api?.get) return { ok: false, data: null, message: "暂时无法连接插件服务" };
      try {
        const raw = await api.get(`plugin/form/${getPluginId()}`, SILENT_OPTIONS);
        const payload = isEnvelope(raw) ? raw.data : raw;
        if (payload && typeof payload === "object") {
          const record = payload;
          if (record.model && typeof record.model === "object") {
            return { ok: true, data: record.model, message: "" };
          }
        }
        return { ok: false, data: null, message: "读取插件配置失败，请稍后重试" };
      } catch (error) {
        return { ok: false, data: null, message: extractErrorMessage(error, "读取插件配置失败，请稍后重试") };
      }
    },
    savePluginConfig: (payload) => callPut(`plugin/${getPluginId()}`, payload, "保存设置失败，请稍后重试"),
    getDownloaders: () => callGet(`${basePath()}/downloaders`, "暂时读不到下载器状态")
  };
}
let cachedGlobalImageCache = null;
let globalImageCachePromise = null;
async function resolveHostGlobalImageCache(api) {
  if (cachedGlobalImageCache !== null) return cachedGlobalImageCache;
  if (!api?.get) return false;
  if (!globalImageCachePromise) {
    globalImageCachePromise = api.get("system/global", { ...SILENT_OPTIONS, params: { token: "moviepilot" } }).then((raw) => {
      const payload = isEnvelope(raw) ? raw.data : raw;
      const enabled = Boolean(
        payload && typeof payload === "object" && payload.GLOBAL_IMAGE_CACHE
      );
      cachedGlobalImageCache = enabled;
      return enabled;
    }).catch(() => false).finally(() => {
      globalImageCachePromise = null;
    });
  }
  return globalImageCachePromise;
}
const STATUS_SYNC_EVENT = "cirvel:status-changed";
function notifyCirvelStatusChanged() {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent(STATUS_SYNC_EVENT));
  }
}
function subscribeCirvelStatusChanged(listener) {
  if (typeof window === "undefined") return () => void 0;
  window.addEventListener(STATUS_SYNC_EVENT, listener);
  return () => window.removeEventListener(STATUS_SYNC_EVENT, listener);
}

export { CirvelMark as C, _export_sfc as _, formatBytes as a, formatProxiedMediaUrl as b, formatClockTime as c, formatDayGroup as d, ensureSentencePeriod as e, formatRelativeTime as f, createCirvelApi as g, CirvelWordmark as h, formatLastMessageText as i, copyToClipboard as j, formatTrimmedNumber as k, splitBytesValue as l, notifyCirvelStatusChanged as n, resolveHostGlobalImageCache as r, subscribeCirvelStatusChanged as s, useHostBridge as u };
