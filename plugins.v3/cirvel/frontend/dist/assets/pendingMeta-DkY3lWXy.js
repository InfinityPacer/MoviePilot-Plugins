import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { g as copyToClipboard, _ as _export_sfc } from './layout-C6pHd3Z8.js';

const BOOL_FIELD_KEYS = [
  "enabled",
  "sidebarNavEnabled",
  "transferRefreshEnabled",
  "subscribeBackfillEnabled",
  "deleteCancelSubscribeEnabled",
  "plexmatchEnabled",
  "linkedCleanupEnabled",
  "cloudDeleteEnabled",
  "cloudStrmRemoveEnabled",
  "releaseLocalEnabled",
  "releaseLocalIncludeUnseeded",
  "releaseLocalSkipFavorites",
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
  const rawList = Array.isArray(value) ? value.flatMap((item) => String(item).split(/[,，;；\r\n]+/)) : typeof value === "string" ? value.split(/[,，;；\r\n]+/) : ["H&R"];
  const seen = /* @__PURE__ */ new Set();
  const result = [];
  for (const part of rawList) {
    const trimmed = part.trim();
    const key = trimmed.toLowerCase();
    if (!trimmed || seen.has(key)) continue;
    seen.add(key);
    result.push(trimmed);
  }
  return result;
}
function protectedTagsSignature(value) {
  return parseProtectedTags(value).join(",");
}
function parseSkipCollections(value) {
  const rawList = Array.isArray(value) ? value.filter((item) => typeof item === "string") : typeof value === "string" ? value.split(/[,，\r\n]+/) : [];
  const seen = /* @__PURE__ */ new Set();
  const result = [];
  for (const part of rawList) {
    const trimmed = part.trim();
    const key = trimmed.toLowerCase();
    if (!trimmed || seen.has(key)) continue;
    seen.add(key);
    result.push(trimmed);
  }
  return result;
}
function skipCollectionsSignature(value) {
  return JSON.stringify(parseSkipCollections(value));
}
function skipCollectionsPreviewKey(value) {
  return JSON.stringify(parseSkipCollections(value).map((item) => item.toLowerCase()));
}
function normalizeSeedDays(value, fallback = 7) {
  if (value === null || value === void 0 || typeof value === "string" && value.trim() === "") return fallback;
  const parsed = Number(value);
  if (!Number.isFinite(parsed) || parsed < 0) return fallback;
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
    sidebarNavEnabled: boolOr(s.sidebar_nav_enabled, true),
    pluginKey: typeof s.plugin_key === "string" ? s.plugin_key.trim() : "",
    transferRefreshEnabled: boolOr(s.transfer_refresh_enabled, true),
    subscribeBackfillEnabled: boolOr(s.subscribe_backfill_enabled, true),
    deleteCancelSubscribeEnabled: boolOr(s.delete_cancel_subscribe_enabled, false),
    plexmatchEnabled: boolOr(s.plexmatch_enabled, false),
    linkedCleanupEnabled: boolOr(s.linked_cleanup_enabled, false),
    cloudDeleteEnabled: boolOr(s.cloud_delete_enabled, false),
    cloudStrmRemoveEnabled: boolOr(s.cloud_strm_remove_enabled, false),
    cloudMappings: normalizeCloudMappings(s.cloud_mappings),
    releaseLocalEnabled: boolOr(s.release_local_enabled, boolOr(s.release_local, false)),
    releaseLocalMinDays: normalizeSeedDays(s.release_local_min_days),
    releaseLocalIncludeUnseeded: boolOr(s.release_local_include_unseeded, false),
    releaseLocalSkipFavorites: boolOr(s.release_local_skip_favorites, false),
    releaseLocalSkipCollections: parseSkipCollections(s.release_local_skip_collections),
    protectedTags: "protected_tags" in s ? parseProtectedTags(s.protected_tags) : ["H&R"],
    ingestNotifyEnabled: boolOr(s.ingest_notify_enabled, false),
    playNotifyEnabled: boolOr(s.play_notify_enabled, false),
    deleteNotifyEnabled: boolOr(s.delete_notify_enabled, false),
    alertNotifyEnabled: boolOr(s.alert_notify_enabled, false)
  };
}
function cloneConfigDraft(draft) {
  return {
    ...draft,
    releaseLocalSkipCollections: [...draft.releaseLocalSkipCollections],
    protectedTags: [...draft.protectedTags],
    cloudMappings: draft.cloudMappings.map((i) => ({ ...i }))
  };
}
function countConfigDiffs(draft, base) {
  let count = BOOL_FIELD_KEYS.filter((key) => draft[key] !== base[key]).length;
  if (cloudMappingsSignature(draft.cloudMappings) !== cloudMappingsSignature(base.cloudMappings)) count += 1;
  if (normalizeSeedDays(draft.releaseLocalMinDays) !== normalizeSeedDays(base.releaseLocalMinDays)) count += 1;
  if (skipCollectionsSignature(draft.releaseLocalSkipCollections) !== skipCollectionsSignature(base.releaseLocalSkipCollections)) {
    count += 1;
  }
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
    sidebar_nav_enabled: draft.sidebarNavEnabled,
    transfer_refresh_enabled: draft.transferRefreshEnabled,
    subscribe_backfill_enabled: draft.subscribeBackfillEnabled,
    delete_cancel_subscribe_enabled: draft.deleteCancelSubscribeEnabled,
    plexmatch_enabled: draft.plexmatchEnabled,
    linked_cleanup_enabled: draft.linkedCleanupEnabled,
    cloud_delete_enabled: draft.cloudDeleteEnabled,
    cloud_strm_remove_enabled: draft.cloudStrmRemoveEnabled,
    cloud_mappings,
    release_local_enabled: draft.releaseLocalEnabled,
    release_local_min_days: normalizeSeedDays(draft.releaseLocalMinDays),
    release_local_include_unseeded: draft.releaseLocalIncludeUnseeded,
    release_local_skip_favorites: draft.releaseLocalSkipFavorites,
    release_local_skip_collections: parseSkipCollections(draft.releaseLocalSkipCollections),
    protected_tags: draft.protectedTags.join(","),
    ingest_notify_enabled: draft.ingestNotifyEnabled,
    play_notify_enabled: draft.playNotifyEnabled,
    delete_notify_enabled: draft.deleteNotifyEnabled,
    alert_notify_enabled: draft.alertNotifyEnabled
  };
  if (draft.pluginKey) payload.plugin_key = draft.pluginKey;
  return payload;
}

const {defineComponent:_defineComponent} = await importShared('vue');

const {toDisplayString:_toDisplayString,createElementVNode:_createElementVNode,resolveComponent:_resolveComponent,createVNode:_createVNode,openBlock:_openBlock,createElementBlock:_createElementBlock,createCommentVNode:_createCommentVNode,Fragment:_Fragment,createTextVNode:_createTextVNode,withCtx:_withCtx,createBlock:_createBlock,normalizeClass:_normalizeClass} = await importShared('vue');

const _hoisted_1 = { class: "d-flex flex-column ga-2 cv-min-0" };
const _hoisted_2 = { class: "cv-mono cv-keybox__val" };
const _hoisted_3 = { class: "cv-keybox__actions" };
const _hoisted_4 = ["disabled"];
const _hoisted_5 = {
  key: 0,
  class: "cv-action-hint"
};
const {computed,onBeforeUnmount,ref,watch} = await importShared('vue');
const _sfc_main = /* @__PURE__ */ _defineComponent({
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
    const displayKey = computed(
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
      return _openBlock(), _createElementBlock("div", _hoisted_1, [
        _createElementVNode("div", {
          class: _normalizeClass(["cv-keybox", `cv-keybox--${__props.tone}`])
        }, [
          _createElementVNode("code", _hoisted_2, _toDisplayString(displayKey.value), 1),
          _createElementVNode("div", _hoisted_3, [
            __props.tone === "stage" ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
              __props.pluginKey ? (_openBlock(), _createElementBlock("button", {
                key: 0,
                type: "button",
                class: "cv-stage-key-btn cv-btn-ghost",
                onClick: _cache[0] || (_cache[0] = ($event) => revealed.value = !revealed.value)
              }, [
                _createVNode(_component_VIcon, {
                  icon: revealed.value ? "mdi-eye-off-outline" : "mdi-eye-outline",
                  size: "15",
                  "aria-hidden": "true"
                }, null, 8, ["icon"]),
                _createElementVNode("span", null, _toDisplayString(revealed.value ? "隐藏" : "显示"), 1)
              ])) : _createCommentVNode("", true),
              _createElementVNode("button", {
                type: "button",
                class: "cv-stage-key-btn cv-btn-tide",
                disabled: !__props.pluginKey,
                onClick: handleCopy
              }, [
                _createVNode(_component_VIcon, {
                  icon: copied.value ? "mdi-check" : "mdi-content-copy",
                  size: "14",
                  "aria-hidden": "true"
                }, null, 8, ["icon"]),
                _createElementVNode("span", null, _toDisplayString(copied.value ? "已复制" : "复制"), 1)
              ], 8, _hoisted_4)
            ], 64)) : (_openBlock(), _createElementBlock(_Fragment, { key: 1 }, [
              __props.pluginKey ? (_openBlock(), _createBlock(_component_VBtn, {
                key: 0,
                color: "default",
                size: "small",
                variant: "text",
                onClick: _cache[1] || (_cache[1] = ($event) => revealed.value = !revealed.value)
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
              })) : _createCommentVNode("", true),
              _createVNode(_component_VBtn, {
                color: "primary",
                size: "small",
                variant: "tonal",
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
              }, 8, ["disabled"])
            ], 64)),
            __props.canRotate ? (_openBlock(), _createBlock(_component_VBtn, {
              key: 2,
              color: "default",
              size: "small",
              variant: "text",
              disabled: __props.rotateDisabled,
              loading: __props.rotating,
              onClick: _cache[2] || (_cache[2] = ($event) => emit("rotate"))
            }, {
              default: _withCtx(() => [
                _createVNode(_component_VIcon, {
                  icon: "mdi-refresh",
                  size: "16",
                  start: ""
                }),
                _cache[3] || (_cache[3] = _createTextVNode("换新 ", -1))
              ]),
              _: 1
            }, 8, ["disabled", "loading"])) : _createCommentVNode("", true)
          ])
        ], 2),
        __props.canRotate && __props.rotateHint ? (_openBlock(), _createElementBlock("div", _hoisted_5, _toDisplayString(__props.rotateHint), 1)) : _createCommentVNode("", true)
      ]);
    };
  }
});

const PluginKeyBox = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-e9194e77"]]);

const IGNORE_ONLY = [{ id: "ignore", label: "忽略", variant: "ghost" }];
const retryOrIgnore = (retryable, id, label) => retryable ? [{ id, label, variant: "tonal" }, ...IGNORE_ONLY] : IGNORE_ONLY;
const CATEGORY_MAP = {
  admin_required: { icon: "mdi-shield-key-outline", tone: "error", retryAction: "recheck" },
  unsafe: { icon: "mdi-shield-alert-outline", tone: "error", retryAction: "recheck" },
  protected_tag: { icon: "mdi-shield-lock-outline", tone: "warning", retryAction: "recheck" },
  cloud_ambiguous: { icon: "mdi-file-multiple", tone: "warning", retryAction: "recheck" },
  downloader_offline: { icon: "mdi-download-network-outline", tone: "warning", retryAction: "retry" },
  disk_offline: { icon: "mdi-folder-alert-outline", tone: "error", retryAction: "retry" },
  cloud_rate_limit: { icon: "mdi-cloud-alert-outline", tone: "warning", retryAction: "retry" },
  torrent_active: { icon: "mdi-download-circle-outline", tone: "warning", retryAction: "retry" }
};
function getPendingRenderSpec(item) {
  if (item.category === "release_unconfirmed") {
    return {
      icon: "mdi-clipboard-check-outline",
      tone: "warning",
      actions: [{ id: "open_settings", label: "前往设置", variant: "tonal" }]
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
    return {
      icon: "mdi-folder-alert-outline",
      tone: "warning",
      actions: retryOrIgnore(item.retryable, "recheck", "重新检查")
    };
  }
  const meta = CATEGORY_MAP[item.category] ?? {
    icon: "mdi-alert-circle-outline",
    tone: "warning",
    retryAction: "retry"
  };
  const actions = retryOrIgnore(
    item.retryable,
    meta.retryAction,
    meta.retryAction === "recheck" ? "重新检查" : "立即重试"
  );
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

export { PluginKeyBox as P, cloudMappingsSignature as a, protectedTagsSignature as b, clampTitleBeforeYear as c, skipCollectionsPreviewKey as d, normalizeConfigDraft as e, countConfigDiffs as f, getPendingRenderSpec as g, cloneConfigDraft as h, skipCollectionsSignature as i, parseProtectedTags as j, serializeConfigPayload as k, normalizeSeedDays as n, parseSkipCollections as p, splitBreakablePath as s };
