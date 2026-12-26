import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { _ as _export_sfc, e as formatRelativeTime, b as formatBytes, o as optimizePosterUrl, g as formatClockTime, h as formatDayGroup, i as formatProxiedMediaUrl, s as subscribeCirvelStatusChanged, n as notifyCirvelStatusChanged, d as createCirvelApi } from './layout-CqIp_R-v.js';

const {defineComponent:_defineComponent} = await importShared('vue');

const {openBlock:_openBlock,createElementBlock:_createElementBlock,createCommentVNode:_createCommentVNode,normalizeClass:_normalizeClass,resolveComponent:_resolveComponent,createVNode:_createVNode,toDisplayString:_toDisplayString,createElementVNode:_createElementVNode} = await importShared('vue');

const _hoisted_1 = {
  key: 0,
  class: "cv-poster-back",
  "aria-hidden": "true"
};
const _hoisted_2 = ["aria-label"];
const _hoisted_3 = ["src", "alt"];
const _hoisted_4 = {
  key: 1,
  class: "cv-poster__placeholder",
  "aria-hidden": "true"
};
const _hoisted_5 = {
  key: 2,
  class: "cv-poster__badge cv-num"
};
const {computed: computed$1,ref: ref$1,watch} = await importShared('vue');

const _sfc_main = /* @__PURE__ */ _defineComponent({
  __name: "MediaPoster",
  props: {
    kind: {},
    src: { default: void 0 },
    alt: {},
    mediaType: { default: "movie" },
    batchCount: { default: void 0 },
    size: { default: "md" }
  },
  setup(__props) {
    const props = __props;
    const imageFailed = ref$1(false);
    const isLandscape = ref$1(false);
    watch(
      () => props.src,
      () => {
        imageFailed.value = false;
        isLandscape.value = false;
      }
    );
    function handleImageLoad(event) {
      const img = event.target;
      if (!img || !img.naturalHeight) return;
      isLandscape.value = img.naturalWidth > img.naturalHeight * 1.15;
    }
    const showRealPoster = computed$1(() => Boolean(props.src) && !imageFailed.value && props.kind !== "missing");
    const isStackedMulti = computed$1(() => Boolean(props.batchCount && props.batchCount > 1));
    const fallbackIcon = computed$1(() => {
      if (props.kind === "batch") return "mdi-filmstrip-box-multiple";
      if (props.kind === "release") return "mdi-harddisk";
      return props.mediaType === "tv" ? "mdi-television-classic" : "mdi-filmstrip";
    });
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent("VIcon");
      return _openBlock(), _createElementBlock("div", {
        class: _normalizeClass(["cv-poster-wrap", `cv-poster-wrap--${__props.size}`])
      }, [
        isStackedMulti.value ? (_openBlock(), _createElementBlock("div", _hoisted_1)) : _createCommentVNode("", true),
        _createElementVNode("div", {
          class: _normalizeClass(["cv-poster", [`cv-poster--${__props.size}`, { "cv-poster--tinted": __props.kind === "batch" || __props.kind === "release" }]]),
          "aria-label": __props.alt
        }, [
          showRealPoster.value ? (_openBlock(), _createElementBlock("img", {
            key: 0,
            src: __props.src,
            alt: __props.alt,
            class: _normalizeClass(["cv-poster__img", { "cv-poster__img--landscape": isLandscape.value }]),
            loading: "lazy",
            onLoad: handleImageLoad,
            onError: _cache[0] || (_cache[0] = ($event) => imageFailed.value = true)
          }, null, 42, _hoisted_3)) : (_openBlock(), _createElementBlock("div", _hoisted_4, [
            _createVNode(_component_VIcon, {
              icon: fallbackIcon.value,
              size: __props.size === "sm" ? 16 : 20
            }, null, 8, ["icon", "size"])
          ])),
          isStackedMulti.value && __props.batchCount ? (_openBlock(), _createElementBlock("span", _hoisted_5, _toDisplayString(__props.batchCount), 1)) : _createCommentVNode("", true)
        ], 10, _hoisted_2)
      ], 2);
    };
  }
});

const MediaPoster = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-e2119c41"]]);

const WAITING_CATEGORIES = /* @__PURE__ */ new Set([
  "downloader_offline",
  "disk_offline",
  "cloud_rate_limit",
  "torrent_active"
]);
const SEVEN_DAYS_SEC = 7 * 86400;
function resolvePendingGroup(source, item) {
  if (source === "transfer_refresh" || source === "plexmatch") return "decision";
  if (WAITING_CATEGORIES.has(item.category)) return "waiting";
  return "decision";
}
function stripPlexmatchTitleSuffix(title) {
  const trimmed = title.trim();
  const lower = trimmed.toLowerCase();
  for (const suffix of ["（.plexmatch）", "(.plexmatch)"]) {
    if (lower.endsWith(suffix)) {
      const stripped = trimmed.slice(0, trimmed.length - suffix.length).trim();
      if (stripped) return stripped;
    }
  }
  return title;
}
function splitTrailingYear(rawTitle, existingYear) {
  const trimmed = rawTitle.trim();
  if (existingYear) return { title: trimmed, year: existingYear };
  if (trimmed.length > 7 && trimmed.endsWith(")")) {
    const openIdx = trimmed.lastIndexOf("(");
    if (openIdx > 0) {
      const candidate = trimmed.slice(openIdx + 1, -1).trim();
      if (/^(19|20)\d{2}$/.test(candidate)) {
        const cleanTitle = trimmed.slice(0, openIdx).trim();
        if (cleanTitle) return { title: cleanTitle, year: Number(candidate) };
      }
    }
  }
  return { title: trimmed };
}
function extractArrivalSpec(summary, mediaType) {
  const trimmed = summary.trim();
  if (!trimmed) return mediaType === "tv" ? "已入库剧集" : "已入库";
  const openIdx = trimmed.lastIndexOf("（");
  const closeIdx = trimmed.lastIndexOf("）");
  const hasParen = openIdx > 0 && closeIdx > openIdx;
  const mainPart = hasParen ? trimmed.slice(0, openIdx).trim() : trimmed;
  const qualityPart = hasParen ? trimmed.slice(openIdx + 1, closeIdx).trim() : "";
  if (mediaType === "tv" || mainPart.includes("集")) {
    const epText = mainPart.replace(/^新增/, "").trim();
    if (epText && qualityPart) {
      const shortQuality = qualityPart.split("·")[0]?.trim() || qualityPart;
      return `${epText} · ${shortQuality}`;
    }
    return epText || qualityPart || trimmed;
  }
  if (qualityPart) return qualityPart;
  return mainPart.replace(/^新增/, "").trim() || trimmed;
}
function reasonAlreadyContainsSize(reason, sizeLabel) {
  if (!sizeLabel) return false;
  if (reason.includes(sizeLabel)) return true;
  const match = /^(\d+(?:\.\d+)?)\s*([KMGTP]?B)$/i.exec(sizeLabel);
  if (!match) return false;
  const num = Number(match[1]);
  const unit = match[2];
  if (!Number.isFinite(num)) return false;
  const fixed2 = `${num.toFixed(2)} ${unit}`;
  const fixed1 = `${num.toFixed(1)} ${unit}`;
  return reason.includes(fixed2) || reason.includes(fixed1);
}
function buildPendingMeta(item, small) {
  const reason = item.reason || "";
  if (small) {
    const localLabel = formatBytes(small.local_size);
    const cloudLabel = formatBytes(small.cloud_size);
    const bothInReason = reasonAlreadyContainsSize(reason, localLabel) && reasonAlreadyContainsSize(reason, cloudLabel);
    if (bothInReason) {
      return { meta: void 0, metaIsPath: false };
    }
    return {
      meta: `本地 ${localLabel} · 网盘 ${cloudLabel}`,
      metaIsPath: false
    };
  }
  const parts = [];
  let metaIsPath = false;
  if (item.location && !reason.includes(item.location)) {
    parts.push(item.location);
    metaIsPath = item.location.startsWith("/");
  }
  if (item.size !== null && item.size !== void 0 && item.size > 0) {
    const sizeLabel = formatBytes(item.size);
    if (sizeLabel && !reasonAlreadyContainsSize(reason, sizeLabel)) {
      parts.push(sizeLabel);
    }
  }
  return {
    meta: parts.length > 0 ? parts.join(" · ") : void 0,
    metaIsPath
  };
}
function mapAttentionItem(item, source, smallMap, nowMs) {
  let effectiveSource = source;
  let releaseGroupId;
  let small;
  if (item.item_id.startsWith("release_small:")) {
    effectiveSource = "release_local";
    releaseGroupId = item.item_id.slice("release_small:".length);
    small = smallMap.get(releaseGroupId);
  } else if (item.item_id.startsWith("release_")) {
    effectiveSource = "release_local";
  }
  const { meta, metaIsPath } = buildPendingMeta(item, small);
  return {
    id: item.item_id,
    source: effectiveSource,
    category: item.category,
    group: resolvePendingGroup(effectiveSource, item),
    title: stripPlexmatchTitleSuffix(item.title),
    subtitle: small?.year ? String(small.year) : void 0,
    reason: item.reason,
    meta,
    metaIsPath,
    timeLabel: formatRelativeTime(item.created_at, nowMs),
    retryable: item.retryable,
    createdAt: item.created_at,
    releaseGroupId,
    localSizeLabel: small ? formatBytes(small.local_size) : void 0,
    cloudSizeLabel: small ? formatBytes(small.cloud_size) : void 0
  };
}
function resolveActivityVisualKind(act) {
  if (act.kind === "release_local") return "release";
  if (act.poster) return "poster";
  if (act.item_count > 1) return "batch";
  return "missing";
}
function mapCleanupActivity(act, nowMs) {
  const removed = [];
  for (const file of act.deleted_files) {
    const sizeBytes = file.size ?? (file.freed_size > 0 ? file.freed_size : null);
    const sizeLabel = sizeBytes ? formatBytes(sizeBytes) : void 0;
    const meta = file.storage && file.storage !== "local" ? [file.storage, sizeLabel].filter(Boolean).join(" · ") : sizeLabel;
    removed.push({
      kind: file.storage && file.storage !== "local" ? "cloud" : "file",
      label: file.path || file.name,
      meta
    });
  }
  for (const torrent of act.removed_torrents) {
    removed.push({
      kind: "torrent",
      label: torrent.name || torrent.hash,
      meta: torrent.downloader || void 0
    });
  }
  if (act.deleted_history_count > 0) {
    removed.push({
      kind: "history",
      label: `${act.deleted_history_count} 条整理记录`
    });
  }
  if (act.removed_dirs.length > 0) {
    removed.push({
      kind: "dir",
      label: act.removed_dirs.length === 1 ? `已移走空文件夹 ${act.removed_dirs[0]}` : `已移走 ${act.removed_dirs.length} 个空文件夹`
    });
  }
  const kept = [];
  for (const torrent of act.kept_torrents) {
    kept.push({
      kind: "kept",
      label: torrent.downloader ? `${torrent.name}（${torrent.downloader}）` : torrent.name,
      reason: torrent.reason ?? void 0
    });
  }
  for (const note of act.kept_notes) {
    if (note.trim()) {
      kept.push({
        kind: "kept",
        label: note.trim()
      });
    }
  }
  let detailHeading;
  if (act.kind === "library_new") detailHeading = "入库详情";
  else if (act.kind === "cloud_delete") detailHeading = "已删除网盘文件";
  else if (act.kind === "release_local") detailHeading = "已释放本地";
  const { title, year } = splitTrailingYear(act.title, act.year);
  return {
    id: act.activity_id,
    kind: act.kind,
    dayGroup: formatDayGroup(act.completed_at, nowMs),
    timeLabel: formatClockTime(act.completed_at),
    completedAt: act.completed_at,
    title,
    year,
    mediaType: act.media_type ?? void 0,
    visualKind: resolveActivityVisualKind(act),
    posterUrl: optimizePosterUrl(act.poster),
    backdropUrl: act.backdrop ?? (act.kind === "library_new" ? act.poster ?? void 0 : void 0),
    batchCount: act.item_count > 1 ? act.item_count : void 0,
    freedLabel: act.freed_bytes > 0 ? formatBytes(act.freed_bytes) : void 0,
    summary: act.summary,
    removed,
    kept,
    detailHeading
  };
}
function mapSubscribeActivity(act, nowMs) {
  const removed = [];
  if (act.episodes.length > 0) {
    removed.push({
      kind: "subscribe",
      label: `本次补进第 ${act.episodes.join("、")} 集`,
      meta: `共 ${act.episodes.length} 集`
    });
  }
  return {
    id: act.activity_id,
    kind: "subscribe_backfill",
    dayGroup: formatDayGroup(act.completed_at, nowMs),
    timeLabel: formatClockTime(act.completed_at),
    completedAt: act.completed_at,
    title: act.title,
    mediaType: "tv",
    visualKind: "missing",
    summary: act.summary,
    removed,
    kept: [],
    detailHeading: "订阅集数补齐"
  };
}
function mapNewArrivals(activities, nowMs) {
  const items = [];
  for (const act of activities) {
    if (act.kind !== "library_new") continue;
    const { title, year } = splitTrailingYear(act.title, act.year);
    const rawBackdrop = act.backdrop || act.poster;
    const stageMedia = formatProxiedMediaUrl(rawBackdrop, "stage");
    const cardMedia = formatProxiedMediaUrl(rawBackdrop, "card");
    items.push({
      id: act.activity_id,
      title,
      year,
      mediaType: act.media_type ?? void 0,
      specLabel: extractArrivalSpec(act.summary, act.media_type),
      summary: act.summary,
      timeLabel: formatRelativeTime(act.completed_at, nowMs),
      completedAt: act.completed_at,
      stageBackdropUrl: stageMedia.primary,
      stageBackdropFallbackUrl: stageMedia.fallback,
      cardBackdropUrl: cardMedia.primary,
      cardBackdropFallbackUrl: cardMedia.fallback,
      itemCount: act.item_count > 1 ? act.item_count : void 0
    });
  }
  items.sort((a, b) => b.completedAt - a.completedAt);
  return items;
}
function resolveHeroStats(status, nowMs) {
  if (status.stats) {
    return {
      weekAddedTitles: Math.max(0, status.stats.week_added_titles),
      weekFreedBytes: Math.max(0, status.stats.week_freed_bytes),
      weekCleanedCount: Math.max(0, status.stats.week_cleaned_count),
      totalFreedBytes: Math.max(0, status.stats.total_freed_bytes),
      totalCleanedCount: Math.max(0, status.stats.total_cleaned_count),
      since: status.stats.since ?? null
    };
  }
  const cutoff = nowMs / 1e3 - SEVEN_DAYS_SEC;
  let weekAddedTitles = 0;
  let weekFreedBytes = 0;
  let weekCleanedCount = 0;
  let totalFreedBytes = 0;
  let totalCleanedCount = 0;
  let earliest = null;
  for (const act of status.linked_cleanup.recent_activities) {
    if (earliest === null || act.completed_at < earliest) earliest = act.completed_at;
    const isRecent = act.completed_at >= cutoff;
    if (act.kind === "library_new") {
      if (isRecent) weekAddedTitles += Math.max(1, act.item_count);
    } else {
      totalCleanedCount += 1;
      totalFreedBytes += Math.max(0, act.freed_bytes);
      if (isRecent) {
        weekCleanedCount += 1;
        weekFreedBytes += Math.max(0, act.freed_bytes);
      }
    }
  }
  return {
    weekAddedTitles,
    weekFreedBytes,
    weekCleanedCount,
    totalFreedBytes,
    totalCleanedCount,
    since: earliest
  };
}
function mapCirvelStatusToViewModel(status, nowMs = Date.now()) {
  const smallMap = /* @__PURE__ */ new Map();
  for (const small of status.release_local.small_confirm_items) {
    smallMap.set(small.group_id, small);
  }
  const seenIds = /* @__PURE__ */ new Set();
  const mergedPending = [];
  const sources = [
    ["linked_cleanup", status.linked_cleanup.attention_items],
    ["transfer_refresh", status.transfer_refresh.attention_items],
    ["plexmatch", status.plexmatch.attention_items]
  ];
  for (const [source, list] of sources) {
    for (const item of list) {
      if (seenIds.has(item.item_id)) continue;
      seenIds.add(item.item_id);
      mergedPending.push(mapAttentionItem(item, source, smallMap, nowMs));
    }
  }
  mergedPending.sort((a, b) => b.createdAt - a.createdAt);
  const mergedActivities = [
    ...status.linked_cleanup.recent_activities.map((act) => mapCleanupActivity(act, nowMs)),
    ...status.subscribe_backfill.recent_activities.map((act) => mapSubscribeActivity(act, nowMs))
  ];
  mergedActivities.sort((a, b) => b.completedAt - a.completedAt);
  const serverName = status.connection.last_server_name || status.servers[0]?.name || void 0;
  const lastMessageRelative = status.connection.last_message_at !== null ? formatRelativeTime(status.connection.last_message_at, nowMs) : void 0;
  return {
    enabled: status.enabled,
    hostCompatWarning: !status.host_compat.history_deleted_supported && status.host_compat.message ? status.host_compat.message : void 0,
    connection: {
      connected: status.connection.connected,
      lastMessageRelative,
      serverName,
      pluginKey: status.connection.plugin_key
    },
    stats: resolveHeroStats(status, nowMs),
    newArrivals: mapNewArrivals(status.linked_cleanup.recent_activities, nowMs),
    pendingItems: mergedPending,
    activities: mergedActivities
  };
}
function createEmptyStatusViewModel() {
  return {
    enabled: true,
    connection: {
      connected: false,
      pluginKey: ""
    },
    stats: {
      weekAddedTitles: 0,
      weekFreedBytes: 0,
      weekCleanedCount: 0,
      totalFreedBytes: 0,
      totalCleanedCount: 0,
      since: null
    },
    newArrivals: [],
    pendingItems: [],
    activities: []
  };
}

const {computed,onBeforeUnmount,onMounted,ref} = await importShared('vue');
function useCirvelStatus(getApi, getPluginId, getToast) {
  const cirvelApi = createCirvelApi(getApi, getPluginId);
  const activeScenario = ref("normal");
  const rawStatus = ref(null);
  const snapshot = ref(createEmptyStatusViewModel());
  const isLoading = ref(true);
  const errorMessage = ref(null);
  const refreshing = ref(false);
  const busyIds = ref([]);
  let unsubscribeStatusSync = null;
  function applyStatusData(data) {
    rawStatus.value = data;
    snapshot.value = mapCirvelStatusToViewModel(data);
    errorMessage.value = null;
  }
  async function fetchStatus(options) {
    const silent = Boolean(options?.silent);
    const forceRefresh = Boolean(options?.forceRefresh);
    if (!silent && !rawStatus.value) isLoading.value = true;
    if (forceRefresh) refreshing.value = true;
    try {
      const result = forceRefresh ? await cirvelApi.refreshStatus() : await cirvelApi.getStatus();
      if (result.ok && result.data) {
        applyStatusData(result.data);
        if (forceRefresh) getToast()?.success?.(result.message || "状态已更新");
      } else {
        errorMessage.value = result.message;
        if (forceRefresh) getToast()?.error?.(result.message);
      }
    } finally {
      isLoading.value = false;
      refreshing.value = false;
    }
  }
  onMounted(() => {
    unsubscribeStatusSync = subscribeCirvelStatusChanged(() => {
      void fetchStatus({ silent: true });
    });
    void fetchStatus();
  });
  onBeforeUnmount(() => {
    unsubscribeStatusSync?.();
  });
  const isError = computed(() => Boolean(errorMessage.value));
  const decisionItems = computed(() => snapshot.value.pendingItems.filter((item) => item.group === "decision"));
  const waitingItems = computed(() => snapshot.value.pendingItems.filter((item) => item.group === "waiting"));
  const activeDecisionCount = computed(() => decisionItems.value.length);
  const activeWaitingCount = computed(() => waitingItems.value.length);
  async function refresh() {
    if (refreshing.value) return;
    await fetchStatus({ forceRefresh: true });
  }
  async function silentPoll() {
    if (refreshing.value || isLoading.value) return;
    await fetchStatus({ silent: true });
  }
  function markBusy(id, busy) {
    if (busy) {
      if (!busyIds.value.includes(id)) busyIds.value = [...busyIds.value, id];
    } else {
      busyIds.value = busyIds.value.filter((item) => item !== id);
    }
  }
  async function retryPendingItem(item) {
    if (busyIds.value.includes(item.id)) return;
    markBusy(item.id, true);
    try {
      if (false) ;
      const result = await cirvelApi.retryTask(item.id);
      if (result.data) applyStatusData(result.data);
      if (result.ok) {
        getToast()?.success?.(result.message || "已安排立即重试");
        notifyCirvelStatusChanged();
      } else {
        getToast()?.error?.(result.message);
      }
    } finally {
      markBusy(item.id, false);
    }
  }
  async function ignorePendingItem(item) {
    if (busyIds.value.includes(item.id)) return;
    markBusy(item.id, true);
    try {
      if (false) ;
      const result = await cirvelApi.ignoreTask(item.id);
      if (result.data) applyStatusData(result.data);
      if (result.ok) {
        getToast()?.success?.(result.message || "已忽略该项");
        notifyCirvelStatusChanged();
      } else {
        getToast()?.error?.(result.message);
      }
    } finally {
      markBusy(item.id, false);
    }
  }
  async function decideReleaseSmall(item, action) {
    if (busyIds.value.includes(item.id)) return;
    const groupId = item.releaseGroupId || item.id.replace(/^release_small:/, "");
    markBusy(item.id, true);
    try {
      if (false) ;
      const result = await cirvelApi.decideReleaseSmall(groupId, action);
      if (result.ok) {
        getToast()?.success?.(result.message);
        await fetchStatus({ silent: true });
        notifyCirvelStatusChanged();
      } else {
        getToast()?.error?.(result.message);
      }
    } finally {
      markBusy(item.id, false);
    }
  }
  return {
    activeScenario,
    rawStatus,
    snapshot,
    decisionItems,
    waitingItems,
    activeDecisionCount,
    activeWaitingCount,
    isLoading,
    isError,
    errorMessage,
    refreshing,
    busyIds,
    refresh,
    silentPoll,
    retryPendingItem,
    ignorePendingItem,
    decideReleaseSmall
  };
}

export { MediaPoster as M, createEmptyStatusViewModel as c, useCirvelStatus as u };
