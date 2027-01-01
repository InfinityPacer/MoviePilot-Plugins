import { importShared } from './__federation_fn_import-JrT3xvdd.js';

const _export_sfc = (sfc, props) => {
  const target = sfc.__vccOpts || sfc;
  for (const [key, val] of props) {
    target[key] = val;
  }
  return target;
};

const UNITS = ["KB", "MB", "GB", "TB", "PB"];
const TMDB_SIZE = { stage: "w1280", card: "w500", poster: "w300" };
function formatTrimmedNumber(value, decimals) {
  if (!Number.isFinite(value)) return "0";
  return decimals <= 0 ? Math.round(value).toString() : Number(value.toFixed(decimals)).toString();
}
function splitBytesValue(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) return { value: 0, unit: "GB", decimals: 0 };
  if (bytes < 1024) return { value: Math.round(bytes), unit: "B", decimals: 0 };
  let value = bytes / 1024;
  let idx = 0;
  while (value >= 1024 && idx < UNITS.length - 1) {
    value /= 1024;
    idx += 1;
  }
  return { value, unit: UNITS[idx], decimals: value >= 100 ? 0 : idx >= 3 ? 2 : 1 };
}
function formatBytes(bytes) {
  if (bytes === null || bytes === void 0 || !Number.isFinite(bytes) || bytes < 0) return "";
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  const { value, unit, decimals } = splitBytesValue(bytes);
  return `${formatTrimmedNumber(value, decimals)} ${unit}`;
}
const pad2 = (n) => String(n).padStart(2, "0");
const startOfDay = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
function formatClockTime(tsSeconds) {
  const d = new Date(tsSeconds * 1e3);
  return `${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
}
function formatDayGroup(tsSeconds, nowMs = Date.now()) {
  const target = new Date(tsSeconds * 1e3);
  const now = new Date(nowMs);
  const diffDays = Math.round((startOfDay(now) - startOfDay(target)) / 864e5);
  if (diffDays <= 0) return "今天";
  if (diffDays === 1) return "昨天";
  return target.getFullYear() === now.getFullYear() ? `${target.getMonth() + 1} 月 ${target.getDate()} 日` : `${target.getFullYear()} 年 ${target.getMonth() + 1} 月 ${target.getDate()} 日`;
}
function formatRelativeTime(tsSeconds, nowMs = Date.now()) {
  const diffSec = Math.max(0, Math.floor(nowMs / 1e3 - tsSeconds));
  if (diffSec < 60) return "刚刚";
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)} 分钟前`;
  if (diffSec < 21600) return `${Math.floor(diffSec / 3600)} 小时前`;
  const day = formatDayGroup(tsSeconds, nowMs);
  return day === "今天" || day === "昨天" ? `${day} ${formatClockTime(tsSeconds)}` : day;
}
function formatLastMessageText(relative) {
  if (!relative) return "";
  return /[0-9A-Za-z]$/.test(relative) ? `${relative} 有消息` : `${relative}有消息`;
}
function optimizeTmdbImageUrl(rawUrl, variant = "poster") {
  const trimmed = typeof rawUrl === "string" ? rawUrl.trim() : "";
  if (!trimmed) return void 0;
  return trimmed.replace(
    /^(https?:\/\/image\.tmdb\.org\/t\/p\/)(?:original|w1280|w780|w500|w342|w300|w185)(\/[^?\s]+)$/i,
    `$1${TMDB_SIZE[variant]}$2`
  );
}
function formatProxiedMediaUrl(rawUrl, variant, useGlobalImageCache = false) {
  const direct = optimizeTmdbImageUrl(rawUrl, variant);
  if (!direct) return {};
  if (!/^https?:\/\//i.test(direct)) return { primary: direct };
  if (direct.includes("doubanio.com")) {
    return { primary: `/api/v1/system/img/0?imgurl=${encodeURIComponent(direct)}&cache=true`, fallback: direct };
  }
  const cached = `/api/v1/system/cache/image?url=${encodeURIComponent(direct)}`;
  return useGlobalImageCache ? { primary: cached, fallback: direct } : { primary: direct, fallback: cached };
}
function buildCollageKey(id, posters) {
  if (!posters?.length) return id;
  return `${id}:${posters.slice(0, 4).map((p) => `${p.primary}|${p.fallback ?? ""}`).join(",")}`;
}
function ensureSentencePeriod(text) {
  const trimmed = text.trim();
  return !trimmed || /[。！？.!?]$/.test(trimmed) ? trimmed : `${trimmed}。`;
}
function extractErrorInfo(error, fallback) {
  if (!error || typeof error !== "object") return { message: fallback };
  const rec = error;
  const st = rec.response?.status ?? rec.status;
  const status = typeof st === "number" && Number.isFinite(st) ? st : void 0;
  const payload = rec.payload ?? rec.response?.data;
  const code = payload && typeof payload.error === "string" ? payload.error.trim() || void 0 : void 0;
  if (payload && typeof payload === "object") {
    for (const key of ["message", "detail"]) {
      if (typeof payload[key] === "string" && payload[key].trim()) return { message: payload[key].trim(), status, code };
    }
  }
  if (typeof rec.message === "string" && rec.message.trim()) return { message: rec.message.trim(), status, code };
  return { message: fallback, status, code };
}

const {inject} = await importShared('vue');

function useHostBridge(props) {
  const injectedSdk = inject("moviepilot:sdk", null);
  const injectedToast = inject("moviepilot:toast", null);
  const injectedConfirm = inject("moviepilot:confirm", null);
  const getSdk = () => props.hostSdk ?? injectedSdk ?? null;
  const getApi = () => getSdk()?.api ?? props.api ?? null;
  const getPluginId = () => props.pluginId || getSdk()?.context?.pluginId || "Cirvel";
  const getToast = () => getSdk()?.ui?.toast ?? injectedToast ?? null;
  const confirm = async (options) => {
    const fn = getSdk()?.ui?.confirm ?? injectedConfirm;
    return typeof fn === "function" ? Boolean(await fn(options)) : false;
  };
  async function navigateTo(path) {
    const push = getSdk()?.navigation?.push;
    if (!push) return false;
    try {
      await push({ path });
      return true;
    } catch {
      return false;
    }
  }
  function openAppPage(navKey = "main") {
    return navigateTo(`/plugin-app/${getPluginId()}/${navKey}`);
  }
  return { getSdk, getApi, getPluginId, getToast, confirm, navigateTo, openAppPage };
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
  const el = document.createElement("textarea");
  el.value = text;
  el.setAttribute("readonly", "");
  el.style.cssText = "position:fixed;opacity:0";
  document.body.appendChild(el);
  el.select();
  let copied;
  try {
    copied = document.execCommand("copy");
  } catch {
    copied = false;
  }
  document.body.removeChild(el);
  return copied;
}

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

const SILENT_OPTIONS = { feedback: "silent" };
const STATUS_SYNC_EVENT = "cirvel:status-changed";
function isEnvelope(value) {
  return Boolean(
    value && typeof value === "object" && !Array.isArray(value) && typeof value.success === "boolean" && "data" in value
  );
}
function unwrapEnvelope(raw, fallbackError) {
  if (isEnvelope(raw)) {
    const message = typeof raw.message === "string" ? raw.message.trim() : "";
    if (raw.success) return { ok: true, data: raw.data, message };
    const extra = raw;
    return {
      ok: false,
      data: raw.data ?? null,
      message: message || fallbackError,
      status: typeof extra.status === "number" ? extra.status : void 0,
      code: typeof extra.error === "string" ? extra.error.trim() : void 0
    };
  }
  if (raw !== null && raw !== void 0) return { ok: true, data: raw, message: "" };
  return { ok: false, data: null, message: fallbackError };
}
function createCirvelApi(getApi, getPluginId) {
  const base = () => `plugin/${getPluginId()}`;
  async function request(method, path, fallback, bodyOrParams, preserveEmptyKeys) {
    const api = getApi();
    const fn = api?.[method];
    if (!fn) return { ok: false, data: null, message: "暂时无法连接插件服务" };
    try {
      let raw;
      if (method === "get") {
        const clean = {};
        let hasArrayParam = false;
        if (bodyOrParams && typeof bodyOrParams === "object") {
          for (const [k, v] of Object.entries(bodyOrParams)) {
            if (Array.isArray(v)) {
              const items = v.map((item) => String(item).trim()).filter(Boolean);
              if (items.length > 0) {
                clean[k] = items;
                hasArrayParam = true;
              } else if (preserveEmptyKeys?.includes(k)) {
                clean[k] = "";
              }
            } else if (v !== void 0 && (v !== "" || preserveEmptyKeys?.includes(k))) {
              clean[k] = String(v);
            }
          }
        }
        raw = await api.get(
          path,
          Object.keys(clean).length ? {
            ...SILENT_OPTIONS,
            params: clean,
            ...hasArrayParam ? { paramsSerializer: { indexes: null } } : {}
          } : SILENT_OPTIONS
        );
      } else {
        raw = await api[method](path, bodyOrParams, SILENT_OPTIONS);
      }
      return unwrapEnvelope(raw, fallback);
    } catch (error) {
      const info = extractErrorInfo(error, fallback);
      return { ok: false, data: null, message: info.message, status: info.status, code: info.code };
    }
  }
  return {
    getStatus: () => request("get", `${base()}/status`, "读取插件状态失败，请稍后重试"),
    refreshStatus: () => request("post", `${base()}/refresh`, "刷新插件状态失败，请稍后重试", {}),
    regenerateKey: () => request("post", `${base()}/key/regenerate`, "更换密钥失败，请稍后重试", {}),
    retryTask: (taskId) => request("post", `${base()}/tasks/retry`, "安排重试失败，请稍后重试", { task_id: taskId }),
    ignoreTask: (taskId) => request("post", `${base()}/tasks/ignore`, "忽略该项失败，请稍后重试", { task_id: taskId }),
    getCloudMappingCandidates: (params) => request(
      "get",
      `${base()}/cloud-mappings/candidates`,
      "读取可选目录失败，请稍后重试",
      params
    ),
    previewCloudMapping: (body) => request(
      "post",
      `${base()}/cloud-mappings/preview`,
      "试算目录对应失败，请稍后重试",
      body
    ),
    getReleasePreview: (params) => request("get", `${base()}/release/preview`, "读取释放清单失败，请稍后重试", params, [
      "protected_tags",
      "skip_collections"
    ]),
    searchReleaseLocal: (params) => request("get", `${base()}/release/search`, "搜索本地媒体库失败，请稍后重试", {
      q: params.q,
      limit: params.limit ?? 20
    }),
    confirmReleaseLocal: (body) => request("post", `${base()}/release/confirm`, "确认释放本地失败，请稍后重试", body),
    keepReleaseLocal: (body) => request("post", `${base()}/release/keep`, "设为保留本地失败，请稍后重试", body),
    restoreKeptReleaseLocal: (unitKeys) => request(
      "post",
      `${base()}/release/restore-kept`,
      "恢复保留本地项失败，请稍后重试",
      unitKeys?.length ? { unit_keys: unitKeys } : {}
    ),
    backfillPlexmatch: () => request("post", `${base()}/plexmatch/backfill`, "补全 .plexmatch 失败，请稍后重试", {}),
    sendTestNotification: () => request("post", `${base()}/notify/test`, "发送测试通知失败，请稍后重试", {}),
    getDownloaders: () => request("get", `${base()}/downloaders`, "暂时读不到下载器状态"),
    savePluginConfig: (payload) => request("put", `plugin/${getPluginId()}`, "保存设置失败，请稍后重试", payload),
    async getPluginConfig() {
      const res = await request(
        "get",
        `plugin/form/${getPluginId()}`,
        "读取插件配置失败，请稍后重试"
      );
      if (!res.ok) return res;
      const model = res.data?.model;
      if (model && typeof model === "object") return { ok: true, data: model, message: "" };
      return { ok: false, data: null, message: "读取插件配置失败，请稍后重试" };
    }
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
function notifyCirvelStatusChanged() {
  if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent(STATUS_SYNC_EVENT));
}
function subscribeCirvelStatusChanged(listener) {
  if (typeof window === "undefined") return () => void 0;
  window.addEventListener(STATUS_SYNC_EVENT, listener);
  return () => window.removeEventListener(STATUS_SYNC_EVENT, listener);
}

export { CirvelMark as C, _export_sfc as _, CirvelWordmark as a, formatBytes as b, createCirvelApi as c, buildCollageKey as d, ensureSentencePeriod as e, formatLastMessageText as f, copyToClipboard as g, formatProxiedMediaUrl as h, formatRelativeTime as i, formatClockTime as j, formatDayGroup as k, splitBytesValue as l, formatTrimmedNumber as m, notifyCirvelStatusChanged as n, resolveHostGlobalImageCache as r, subscribeCirvelStatusChanged as s, useHostBridge as u };
