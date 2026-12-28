import { importShared } from './__federation_fn_import-JrT3xvdd.js';

const _export_sfc = (sfc, props) => {
  const target = sfc.__vccOpts || sfc;
  for (const [key, val] of props) {
    target[key] = val;
  }
  return target;
};

const BOOL_FIELD_KEYS = [
  "enabled",
  "transferRefreshEnabled",
  "subscribeBackfillEnabled",
  "plexmatchEnabled",
  "linkedCleanupEnabled",
  "cloudDeleteEnabled",
  "cloudStrmRemoveEnabled",
  "releaseLocalEnabled",
  "ingestNotifyEnabled",
  "playNotifyEnabled",
  "deleteNotifyEnabled",
  "alertNotifyEnabled"
];
function formatMaskedKey(raw, revealed) {
  if (!raw || revealed || raw.length <= 14) return raw;
  return `${raw.slice(0, 8)}••••••${raw.slice(-4)}`;
}
function parseProtectedTags(value) {
  const rawList = Array.isArray(value) ? value.flatMap((item) => String(item).split(/[,，\n]/)) : typeof value === "string" ? value.split(/[,，\n]/) : ["H&R"];
  const seen = /* @__PURE__ */ new Set();
  const result = [];
  for (const part of rawList) {
    const trimmed = part.trim();
    if (!trimmed || seen.has(trimmed)) continue;
    seen.add(trimmed);
    result.push(trimmed);
  }
  return result;
}
function protectedTagsSignature(value) {
  return parseProtectedTags(value).join(",");
}
function normalizeSeedDays(value) {
  const parsed = Number(value);
  if (!Number.isFinite(parsed) || parsed < 0) return 7;
  return Math.min(365, Math.round(parsed));
}
function normalizeCloudMappings(value) {
  if (!Array.isArray(value)) return [];
  const result = [];
  for (const item of value) {
    if (!item || typeof item !== "object") continue;
    const rec = item;
    const plex_prefix = typeof rec.plex_prefix === "string" ? rec.plex_prefix.trim() : "";
    const storage = typeof rec.storage === "string" ? rec.storage.trim() : "";
    const cloud_prefix = typeof rec.cloud_prefix === "string" ? rec.cloud_prefix.trim() : "";
    const server_id = typeof rec.server_id === "string" && rec.server_id.trim() ? rec.server_id.trim() : null;
    if (plex_prefix || storage || cloud_prefix) result.push({ plex_prefix, storage, cloud_prefix, server_id });
  }
  return result;
}
function cloudMappingsSignature(items) {
  return JSON.stringify(
    items.map((i) => [i.plex_prefix.trim(), i.storage.trim(), i.cloud_prefix.trim(), i.server_id ?? ""])
  );
}
const boolOr = (val, fallback) => typeof val === "boolean" ? val : fallback;
function normalizeConfigDraft(raw) {
  const s = raw && typeof raw === "object" ? raw : {};
  return {
    enabled: boolOr(s.enabled, true),
    pluginKey: typeof s.plugin_key === "string" ? s.plugin_key.trim() : "",
    transferRefreshEnabled: boolOr(s.transfer_refresh_enabled, true),
    subscribeBackfillEnabled: boolOr(s.subscribe_backfill_enabled, true),
    plexmatchEnabled: boolOr(s.plexmatch_enabled, false),
    linkedCleanupEnabled: boolOr(s.linked_cleanup_enabled, false),
    cloudDeleteEnabled: boolOr(s.cloud_delete_enabled, false),
    cloudStrmRemoveEnabled: boolOr(s.cloud_strm_remove_enabled, false),
    cloudMappings: normalizeCloudMappings(s.cloud_mappings),
    releaseLocalEnabled: boolOr(s.release_local_enabled, boolOr(s.release_local, false)),
    releaseLocalMinDays: normalizeSeedDays(s.release_local_min_days),
    protectedTags: "protected_tags" in s ? parseProtectedTags(s.protected_tags) : ["H&R"],
    ingestNotifyEnabled: boolOr(s.ingest_notify_enabled, false),
    playNotifyEnabled: boolOr(s.play_notify_enabled, false),
    deleteNotifyEnabled: boolOr(s.delete_notify_enabled, false),
    alertNotifyEnabled: boolOr(s.alert_notify_enabled, false)
  };
}
function cloneConfigDraft(draft) {
  return { ...draft, protectedTags: [...draft.protectedTags], cloudMappings: draft.cloudMappings.map((i) => ({ ...i })) };
}
function countConfigDiffs(draft, base) {
  let count = BOOL_FIELD_KEYS.filter((key) => draft[key] !== base[key]).length;
  if (cloudMappingsSignature(draft.cloudMappings) !== cloudMappingsSignature(base.cloudMappings)) count += 1;
  if (normalizeSeedDays(draft.releaseLocalMinDays) !== normalizeSeedDays(base.releaseLocalMinDays)) count += 1;
  if (protectedTagsSignature(draft.protectedTags) !== protectedTagsSignature(base.protectedTags)) count += 1;
  return count;
}
function serializeConfigPayload(draft) {
  const cloud_mappings = draft.cloudMappings.map((i) => ({
    plex_prefix: i.plex_prefix.trim(),
    storage: i.storage.trim(),
    cloud_prefix: i.cloud_prefix.trim(),
    server_id: i.server_id
  })).filter((i) => i.plex_prefix && i.storage && i.cloud_prefix);
  const payload = {
    enabled: draft.enabled,
    transfer_refresh_enabled: draft.transferRefreshEnabled,
    subscribe_backfill_enabled: draft.subscribeBackfillEnabled,
    plexmatch_enabled: draft.plexmatchEnabled,
    linked_cleanup_enabled: draft.linkedCleanupEnabled,
    cloud_delete_enabled: draft.cloudDeleteEnabled,
    cloud_strm_remove_enabled: draft.cloudStrmRemoveEnabled,
    cloud_mappings,
    release_local_enabled: draft.releaseLocalEnabled,
    release_local_min_days: normalizeSeedDays(draft.releaseLocalMinDays),
    protected_tags: draft.protectedTags.join(","),
    ingest_notify_enabled: draft.ingestNotifyEnabled,
    play_notify_enabled: draft.playNotifyEnabled,
    delete_notify_enabled: draft.deleteNotifyEnabled,
    alert_notify_enabled: draft.alertNotifyEnabled
  };
  if (draft.pluginKey) payload.plugin_key = draft.pluginKey;
  return payload;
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
  async function openAppPage(navKey = "main") {
    const push = getSdk()?.navigation?.push;
    if (!push) return false;
    await push({ path: `/plugin-app/${getPluginId()}/${navKey}` });
    return true;
  }
  return { getSdk, getApi, getPluginId, getToast, confirm, openAppPage };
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

const {defineComponent:_defineComponent$2} = await importShared('vue');

const {toDisplayString:_toDisplayString,createElementVNode:_createElementVNode$2,resolveComponent:_resolveComponent,createVNode:_createVNode,createTextVNode:_createTextVNode,normalizeClass:_normalizeClass,withCtx:_withCtx,openBlock:_openBlock$2,createBlock:_createBlock,createCommentVNode:_createCommentVNode,createElementBlock:_createElementBlock$2} = await importShared('vue');

const _hoisted_1$2 = { class: "d-flex flex-column ga-2 cv-min-0" };
const _hoisted_2 = { class: "cv-mono cv-keybox__val" };
const _hoisted_3 = { class: "cv-keybox__actions" };
const _hoisted_4 = {
  key: 0,
  class: "cv-action-hint"
};
const {computed: computed$1,onBeforeUnmount,ref,watch} = await importShared('vue');
const _sfc_main$2 = /* @__PURE__ */ _defineComponent$2({
  __name: "PluginKeyBox",
  props: {
    pluginKey: {},
    tone: { default: "surface" },
    canRotate: { type: Boolean, default: false },
    rotating: { type: Boolean, default: false },
    rotateDisabled: { type: Boolean, default: false },
    rotateHint: { default: null },
    autoRevealOnChange: { type: Boolean, default: false }
  },
  emits: ["rotate", "copyFailed"],
  setup(__props, { emit: __emit }) {
    const props = __props;
    const emit = __emit;
    const revealed = ref(false);
    const copied = ref(false);
    let copyTimer;
    watch(
      () => props.pluginKey,
      (next, prev) => {
        if (props.autoRevealOnChange && prev && next && next !== prev) revealed.value = true;
      }
    );
    onBeforeUnmount(() => copyTimer && clearTimeout(copyTimer));
    const displayKey = computed$1(
      () => props.pluginKey ? formatMaskedKey(props.pluginKey, revealed.value) : "启用插件后自动生成密钥"
    );
    async function handleCopy() {
      if (!props.pluginKey) return;
      if (!await copyToClipboard(props.pluginKey)) {
        emit("copyFailed");
        return;
      }
      copied.value = true;
      if (copyTimer) clearTimeout(copyTimer);
      copyTimer = setTimeout(() => copied.value = false, 1800);
    }
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent("VIcon");
      const _component_VBtn = _resolveComponent("VBtn");
      return _openBlock$2(), _createElementBlock$2("div", _hoisted_1$2, [
        _createElementVNode$2("div", {
          class: _normalizeClass(["cv-keybox", `cv-keybox--${__props.tone}`])
        }, [
          _createElementVNode$2("code", _hoisted_2, _toDisplayString(displayKey.value), 1),
          _createElementVNode$2("div", _hoisted_3, [
            __props.pluginKey ? (_openBlock$2(), _createBlock(_component_VBtn, {
              key: 0,
              color: __props.tone === "stage" ? void 0 : "default",
              size: "small",
              variant: __props.tone === "stage" ? "outlined" : "text",
              class: _normalizeClass({ "cv-btn-ghost": __props.tone === "stage" }),
              onClick: _cache[0] || (_cache[0] = ($event) => revealed.value = !revealed.value)
            }, {
              default: _withCtx(() => [
                _createVNode(_component_VIcon, {
                  icon: revealed.value ? "mdi-eye-off-outline" : "mdi-eye-outline",
                  size: "15",
                  start: ""
                }, null, 8, ["icon"]),
                _createTextVNode(_toDisplayString(revealed.value ? "隐藏" : "显示"), 1)
              ]),
              _: 1
            }, 8, ["color", "variant", "class"])) : _createCommentVNode("", true),
            _createVNode(_component_VBtn, {
              color: __props.tone === "stage" ? void 0 : "primary",
              size: "small",
              variant: __props.tone === "stage" ? "outlined" : "tonal",
              class: _normalizeClass({ "cv-btn-tide": __props.tone === "stage" }),
              disabled: !__props.pluginKey,
              onClick: handleCopy
            }, {
              default: _withCtx(() => [
                _createVNode(_component_VIcon, {
                  icon: copied.value ? "mdi-check" : "mdi-content-copy",
                  size: "14",
                  start: ""
                }, null, 8, ["icon"]),
                _createTextVNode(_toDisplayString(copied.value ? "已复制" : "复制"), 1)
              ]),
              _: 1
            }, 8, ["color", "variant", "class", "disabled"]),
            __props.canRotate ? (_openBlock$2(), _createBlock(_component_VBtn, {
              key: 1,
              color: "default",
              size: "small",
              variant: "text",
              disabled: __props.rotateDisabled,
              loading: __props.rotating,
              onClick: _cache[1] || (_cache[1] = ($event) => emit("rotate"))
            }, {
              default: _withCtx(() => [
                _createVNode(_component_VIcon, {
                  icon: "mdi-refresh",
                  size: "16",
                  start: ""
                }),
                _cache[2] || (_cache[2] = _createTextVNode("换新 ", -1))
              ]),
              _: 1
            }, 8, ["disabled", "loading"])) : _createCommentVNode("", true)
          ])
        ], 2),
        __props.canRotate && __props.rotateHint ? (_openBlock$2(), _createElementBlock$2("div", _hoisted_4, _toDisplayString(__props.rotateHint), 1)) : _createCommentVNode("", true)
      ]);
    };
  }
});

const PluginKeyBox = /* @__PURE__ */ _export_sfc(_sfc_main$2, [["__scopeId", "data-v-e70be857"]]);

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

function isReleasePhase2Item(item) {
  const id = (item.item_id ?? item.id ?? "").trim();
  return item.category === "release_phase2" || id.startsWith("task:release_p2_") || id.startsWith("release_p2_") || id.startsWith("task:release_phase2") || id.startsWith("release_phase2");
}
const IGNORE_ONLY = [{ id: "ignore", label: "忽略", variant: "ghost" }];
const retryOrIgnore = (retryable, id, label) => retryable ? [{ id, label, variant: "tonal" }, ...IGNORE_ONLY] : IGNORE_ONLY;
const CATEGORY_MAP = {
  admin_required: { icon: "mdi-shield-key-outline", tone: "error", mode: "recheck" },
  unsafe: { icon: "mdi-shield-alert-outline", tone: "error", mode: "ignore" },
  protected_tag: { icon: "mdi-shield-lock-outline", tone: "warning", mode: "recheck" },
  cloud_ambiguous: { icon: "mdi-file-multiple", tone: "warning", mode: "ignore" },
  downloader_offline: { icon: "mdi-download-network-outline", tone: "warning", mode: "retry" },
  disk_offline: { icon: "mdi-folder-alert-outline", tone: "error", mode: "retry" },
  cloud_rate_limit: { icon: "mdi-cloud-alert-outline", tone: "warning", mode: "retry" },
  torrent_active: { icon: "mdi-download-circle-outline", tone: "warning", mode: "ignore" }
};
function getPendingRenderSpec(item) {
  if (item.category === "release_unconfirmed") {
    return {
      icon: "mdi-clipboard-check-outline",
      tone: "warning",
      actions: [{ id: "open_settings", label: "前往设置", variant: "tonal" }]
    };
  }
  if (item.category === "release_confirm") {
    return {
      icon: "mdi-alert-outline",
      tone: "warning",
      actions: [
        { id: "keep_local", label: "保留本地", variant: "tonal" },
        { id: "force_release", label: "仍然释放", variant: "danger-text" }
      ]
    };
  }
  if (item.preventIgnore || isReleasePhase2Item(item)) {
    const meta2 = CATEGORY_MAP[item.category] ?? {
      icon: "mdi-clock-outline",
      tone: "warning",
      mode: "retry"
    };
    const actions2 = item.retryable ? [
      meta2.mode === "recheck" ? { id: "recheck", label: "重新检查", variant: "tonal" } : { id: "retry", label: "立即重试", variant: "tonal" }
    ] : [];
    return {
      icon: meta2.icon,
      tone: meta2.tone,
      actions: actions2,
      waitingHint: actions2.length === 0 ? item.group === "waiting" ? "等待自动继续" : "等待条件恢复" : void 0
    };
  }
  if (item.source === "transfer_refresh") {
    return {
      icon: "mdi-folder-search-outline",
      tone: "warning",
      actions: retryOrIgnore(item.retryable, "recheck", "重新检查")
    };
  }
  if (item.source === "plexmatch") {
    return { icon: "mdi-folder-alert-outline", tone: "warning", actions: IGNORE_ONLY };
  }
  const meta = CATEGORY_MAP[item.category] ?? {
    icon: "mdi-alert-circle-outline",
    tone: "warning",
    mode: "retry"
  };
  const actions = meta.mode === "ignore" ? IGNORE_ONLY : retryOrIgnore(item.retryable, meta.mode, meta.mode === "recheck" ? "重新检查" : "立即重试");
  return { icon: meta.icon, tone: meta.tone, actions };
}
function splitBreakablePath(path) {
  return path.split(/(?<=[/._])/).filter(Boolean);
}
function clampTitleBeforeYear(title, maxUnits) {
  let units = 0;
  let cutIndex = title.length;
  for (let i = 0; i < title.length; i += 1) {
    units += title.charCodeAt(i) > 11903 ? 2 : 1;
    if (units > maxUnits) {
      cutIndex = i;
      break;
    }
  }
  if (cutIndex >= title.length) return title;
  const sliced = title.slice(0, cutIndex).trimEnd();
  if (/^[A-Za-z0-9]/.test(title[cutIndex] || "")) {
    const lastSpace = sliced.lastIndexOf(" ");
    if (lastSpace > sliced.length * 0.55) return `${sliced.slice(0, lastSpace)}…`;
  }
  return `${sliced}…`;
}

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
        if (bodyOrParams && typeof bodyOrParams === "object") {
          for (const [k, v] of Object.entries(bodyOrParams)) {
            if (v !== void 0 && (v !== "" || preserveEmptyKeys?.includes(k))) clean[k] = String(v);
          }
        }
        raw = await api.get(path, Object.keys(clean).length ? { ...SILENT_OPTIONS, params: clean } : SILENT_OPTIONS);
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
      "protected_tags"
    ]),
    confirmReleaseLocal: (body) => request("post", `${base()}/release/confirm`, "确认释放本地失败，请稍后重试", body),
    decideReleaseSmall: (groupId, action) => request("post", `${base()}/release/confirm-small`, "提交处理决定失败，请稍后重试", {
      group_id: groupId,
      action
    }),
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

export { serializeConfigPayload as A, CirvelMark as C, PluginKeyBox as P, _export_sfc as _, CirvelWordmark as a, clampTitleBeforeYear as b, createCirvelApi as c, splitBytesValue as d, ensureSentencePeriod as e, formatBytes as f, getPendingRenderSpec as g, formatTrimmedNumber as h, formatLastMessageText as i, formatProxiedMediaUrl as j, formatRelativeTime as k, isReleasePhase2Item as l, formatClockTime as m, formatDayGroup as n, subscribeCirvelStatusChanged as o, notifyCirvelStatusChanged as p, cloudMappingsSignature as q, resolveHostGlobalImageCache as r, splitBreakablePath as s, protectedTagsSignature as t, useHostBridge as u, normalizeSeedDays as v, normalizeConfigDraft as w, countConfigDiffs as x, cloneConfigDraft as y, parseProtectedTags as z };
