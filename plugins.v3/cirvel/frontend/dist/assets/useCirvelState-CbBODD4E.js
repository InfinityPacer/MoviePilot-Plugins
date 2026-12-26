import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { f as formatRelativeTime, e as ensureSentencePeriod, a as formatBytes, b as formatProxiedMediaUrl, c as formatClockTime, d as formatDayGroup, s as subscribeCirvelStatusChanged, r as resolveHostGlobalImageCache, n as notifyCirvelStatusChanged, g as createCirvelApi } from './layout-N7zMtpuK.js';

const WAITING_CATEGORIES = /* @__PURE__ */ new Set([
  "downloader_offline",
  "disk_offline",
  "cloud_rate_limit",
  "torrent_active"
]);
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
function normalizeSeasonSeparator(title) {
  const idx = title.lastIndexOf(" 第 ");
  if (idx <= 0 || !title.endsWith(" 季")) return title;
  const left = title.slice(0, idx).trimEnd();
  if (!left || left.endsWith("·")) return title;
  return `${left} · ${title.slice(idx + 1)}`;
}
function splitTrailingYear(rawTitle, existingYear) {
  const trimmed = rawTitle.trim();
  if (existingYear) return { title: normalizeSeasonSeparator(trimmed), year: existingYear };
  if (trimmed.length > 7 && trimmed.endsWith(")")) {
    const openIdx = trimmed.lastIndexOf("(");
    if (openIdx > 0) {
      const candidate = trimmed.slice(openIdx + 1, -1).trim();
      if (/^(19|20)\d{2}$/.test(candidate)) {
        const cleanTitle = trimmed.slice(0, openIdx).trim();
        if (cleanTitle) return { title: normalizeSeasonSeparator(cleanTitle), year: Number(candidate) };
      }
    }
  }
  return { title: normalizeSeasonSeparator(trimmed) };
}
function normalizeInlineBytePrecision(text) {
  return text.replace(/\b(\d{1,6})\.(\d)0 (KB|MB|GB)\b/g, "$1.$2 $3").replace(/\b(\d{1,6})\.00 (KB|MB|GB)\b/g, "$1 $2");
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
  const stripped = stripPlexmatchTitleSuffix(item.title);
  const { title, year } = splitTrailingYear(stripped, item.year ?? small?.year ?? null);
  return {
    id: item.item_id,
    source: effectiveSource,
    category: item.category,
    group: resolvePendingGroup(effectiveSource, item),
    title,
    subtitle: year ? String(year) : void 0,
    reason: ensureSentencePeriod(normalizeInlineBytePrecision(item.reason)),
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
  if (act.kind === "server_alert") return "alert";
  if (act.poster) return "poster";
  if (act.item_count > 1) return "batch";
  if (act.kind === "release_local") return "release";
  return "missing";
}
function isRedundantKeptNote(note, summary, act) {
  if (act.kept_torrents.length > 0) return false;
  if (summary.includes(note)) return true;
  if (act.kind === "release_local" && note.includes("保持原样") && summary.includes("播放记录")) {
    return true;
  }
  return false;
}
function mapCleanupActivity(act, nowMs, useGlobalImageCache) {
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
  const summary = normalizeInlineBytePrecision(act.summary);
  const kept = [];
  for (const torrent of act.kept_torrents) {
    kept.push({
      kind: "kept",
      label: torrent.downloader ? `${torrent.name}（${torrent.downloader}）` : torrent.name,
      reason: torrent.reason ?? void 0
    });
  }
  for (const note of act.kept_notes) {
    const cleanNote = note.trim();
    if (cleanNote && !isRedundantKeptNote(cleanNote, summary, act)) {
      kept.push({
        kind: "kept",
        label: cleanNote
      });
    }
  }
  let detailHeading;
  if (act.kind === "library_new") detailHeading = "入库详情";
  else if (act.kind === "cloud_delete") detailHeading = "已删除网盘文件";
  else if (act.kind === "release_local") detailHeading = "已释放本地";
  else if (act.kind === "server_alert") detailHeading = "故障说明";
  const { title, year } = splitTrailingYear(act.title, act.year);
  const showBatchCount = act.item_count > 1 && (act.kind === "library_new" || act.media_type === "tv" || !act.poster);
  const posterMedia = formatProxiedMediaUrl(act.poster, "poster", useGlobalImageCache);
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
    posterUrl: posterMedia.primary,
    posterFallbackUrl: posterMedia.fallback,
    backdropUrl: act.backdrop ?? void 0,
    batchCount: showBatchCount ? act.item_count : void 0,
    freedLabel: act.freed_bytes > 0 ? formatBytes(act.freed_bytes) : void 0,
    summary,
    removed,
    kept,
    detailHeading
  };
}
function mapSubscribeActivity(act, nowMs, useGlobalImageCache) {
  const removed = [];
  if (act.episodes.length > 0) {
    removed.push({
      kind: "subscribe",
      label: `本次补进第 ${act.episodes.join("、")} 集`,
      meta: `共 ${act.episodes.length} 集`
    });
  }
  const { title, year } = splitTrailingYear(act.title, act.year ?? null);
  const posterMedia = formatProxiedMediaUrl(act.poster, "poster", useGlobalImageCache);
  return {
    id: act.activity_id,
    kind: "subscribe_backfill",
    dayGroup: formatDayGroup(act.completed_at, nowMs),
    timeLabel: formatClockTime(act.completed_at),
    completedAt: act.completed_at,
    title,
    year,
    mediaType: "tv",
    visualKind: posterMedia.primary ? "poster" : "missing",
    posterUrl: posterMedia.primary,
    posterFallbackUrl: posterMedia.fallback,
    summary: act.summary,
    removed,
    kept: [],
    detailHeading: "订阅集数补齐"
  };
}
function mapNewArrivals(activities, nowMs, useGlobalImageCache) {
  const items = [];
  for (const act of activities) {
    if (act.kind !== "library_new") continue;
    const { title, year } = splitTrailingYear(act.title, act.year);
    const rawBackdrop = act.backdrop ?? void 0;
    const stageMedia = formatProxiedMediaUrl(rawBackdrop, "stage", useGlobalImageCache);
    const cardMedia = formatProxiedMediaUrl(rawBackdrop, "card", useGlobalImageCache);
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
function resolveHeroStats(status) {
  const raw = status.stats;
  if (!raw) {
    return {
      weekAddedTitles: 0,
      weekFreedBytes: 0,
      weekCleanedCount: 0,
      totalFreedBytes: 0,
      totalCleanedCount: 0,
      since: null
    };
  }
  return {
    weekAddedTitles: Math.max(0, raw.week_added_titles),
    weekFreedBytes: Math.max(0, raw.week_freed_bytes),
    weekCleanedCount: Math.max(0, raw.week_cleaned_count),
    totalFreedBytes: Math.max(0, raw.total_freed_bytes),
    totalCleanedCount: Math.max(0, raw.total_cleaned_count),
    since: raw.since && raw.since > 0 ? raw.since : null
  };
}
function buildServerNotices(status) {
  if (!status.servers || status.servers.length === 0) {
    return [
      {
        id: "plex-not-configured",
        tone: "warning",
        title: "还没有配置 Plex",
        message: "请先到 MoviePilot 系统设置添加 Plex 媒体服务器，再配合 Cirvel 同步与清理。"
      }
    ];
  }
  const notices = [];
  for (const srv of status.servers) {
    if (srv.error) {
      notices.push({
        id: `plex-err:${srv.name}`,
        tone: "error",
        title: `无法连接「${srv.name}」`,
        message: `${ensureSentencePeriod(srv.error)}请在 MoviePilot 系统设置检查 Plex 地址与令牌。`,
        canRetry: true
      });
    } else if (srv.libraries_error) {
      notices.push({
        id: `plex-lib:${srv.name}`,
        tone: "error",
        title: `读不到「${srv.name}」的媒体库`,
        message: `${ensureSentencePeriod(srv.libraries_error)}请确认 Plex 在线并有权限访问媒体库。`,
        canRetry: true
      });
    }
  }
  return notices;
}
function mapCirvelStatusToViewModel(status, nowMs = Date.now(), useGlobalImageCache = false) {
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
    ...status.linked_cleanup.recent_activities.map((act) => mapCleanupActivity(act, nowMs, useGlobalImageCache)),
    ...status.subscribe_backfill.recent_activities.map((act) => mapSubscribeActivity(act, nowMs, useGlobalImageCache))
  ];
  mergedActivities.sort((a, b) => b.completedAt - a.completedAt);
  const serverName = status.connection.last_server_name || status.servers[0]?.name || void 0;
  const lastMessageRelative = status.connection.last_message_at !== null ? formatRelativeTime(status.connection.last_message_at, nowMs) : void 0;
  return {
    enabled: status.enabled,
    hostCompatWarning: !status.host_compat.history_deleted_supported && status.host_compat.message ? ensureSentencePeriod(status.host_compat.message) : void 0,
    serverNotices: buildServerNotices(status),
    connection: {
      connected: status.connection.connected,
      lastMessageRelative,
      serverName,
      pluginKey: status.connection.plugin_key
    },
    stats: resolveHeroStats(status),
    keptLocalCount: Math.max(0, status.release_local.kept_local_count ?? 0),
    newArrivals: mapNewArrivals(status.linked_cleanup.recent_activities, nowMs, useGlobalImageCache),
    pendingItems: mergedPending,
    activities: mergedActivities
  };
}
function createEmptyStatusViewModel() {
  return {
    enabled: true,
    serverNotices: [],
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
    keptLocalCount: 0,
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
  let useGlobalImageCache = false;
  let unsubscribeStatusSync = null;
  function applyStatusData(data) {
    rawStatus.value = data;
    snapshot.value = mapCirvelStatusToViewModel(data, Date.now(), useGlobalImageCache);
    errorMessage.value = null;
  }
  async function fetchStatus(options) {
    const silent = Boolean(options?.silent);
    const forceRefresh = Boolean(options?.forceRefresh);
    if (!silent && !rawStatus.value) isLoading.value = true;
    if (forceRefresh) refreshing.value = true;
    try {
      const [globalCache, result] = await Promise.all([
        resolveHostGlobalImageCache(getApi()),
        forceRefresh ? cirvelApi.refreshStatus() : cirvelApi.getStatus()
      ]);
      useGlobalImageCache = globalCache;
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
        getToast()?.success?.(
          result.message || (action === "force_release" ? "已开始释放本地文件" : "已保留本地，不再自动释放")
        );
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

export { createEmptyStatusViewModel as c, useCirvelStatus as u };
