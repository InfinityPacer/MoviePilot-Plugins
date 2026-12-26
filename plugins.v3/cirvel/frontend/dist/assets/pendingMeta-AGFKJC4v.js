function formatMaskedKey(raw, revealed) {
  if (!raw) return "";
  if (revealed) return raw;
  if (raw.length <= 14) return raw;
  return `${raw.slice(0, 8)}••••••${raw.slice(-4)}`;
}
function parseProtectedTags(value) {
  if (Array.isArray(value)) {
    return value.map((item) => String(item).trim()).filter(Boolean);
  }
  if (typeof value === "string") {
    return value.split(/[,，\n]/).map((item) => item.trim()).filter(Boolean);
  }
  return ["H&R"];
}
function normalizeSeedDays(value) {
  const parsed = Number(value);
  if (!Number.isFinite(parsed) || parsed < 0) return 7;
  return Math.min(365, Math.round(parsed));
}
function normalizeConfigDraft(raw) {
  const source = raw && typeof raw === "object" ? raw : {};
  const fallbackKey = "";
  const rawKey = typeof source.plugin_key === "string" ? source.plugin_key.trim() : "";
  const normalizedKey = rawKey || fallbackKey;
  return {
    enabled: typeof source.enabled === "boolean" ? source.enabled : true,
    transferRefreshEnabled: typeof source.transfer_refresh_enabled === "boolean" ? source.transfer_refresh_enabled : true,
    subscribeBackfillEnabled: typeof source.subscribe_backfill_enabled === "boolean" ? source.subscribe_backfill_enabled : true,
    plexmatchEnabled: typeof source.plexmatch_enabled === "boolean" ? source.plexmatch_enabled : false,
    linkedCleanupEnabled: typeof source.linked_cleanup_enabled === "boolean" ? source.linked_cleanup_enabled : false,
    cloudDeleteEnabled: typeof source.cloud_delete_enabled === "boolean" ? source.cloud_delete_enabled : false,
    cloudStrmRemoveEnabled: typeof source.cloud_strm_remove_enabled === "boolean" ? source.cloud_strm_remove_enabled : false,
    releaseLocalEnabled: typeof source.release_local_enabled === "boolean" ? source.release_local_enabled : typeof source.release_local === "boolean" ? source.release_local : false,
    releaseLocalMinDays: normalizeSeedDays(source.release_local_min_days),
    ingestNotifyEnabled: typeof source.ingest_notify_enabled === "boolean" ? source.ingest_notify_enabled : false,
    playNotifyEnabled: typeof source.play_notify_enabled === "boolean" ? source.play_notify_enabled : false,
    alertNotifyEnabled: typeof source.alert_notify_enabled === "boolean" ? source.alert_notify_enabled : false,
    protectedTags: "protected_tags" in source ? parseProtectedTags(source.protected_tags) : ["H&R"],
    pluginKey: normalizedKey
  };
}
function cloneConfigDraft(draft) {
  return {
    ...draft,
    protectedTags: [...draft.protectedTags]
  };
}
function serializeConfigPayload(draft) {
  const payload = {
    enabled: draft.enabled,
    linked_cleanup_enabled: draft.linkedCleanupEnabled,
    cloud_delete_enabled: draft.cloudDeleteEnabled,
    cloud_strm_remove_enabled: draft.cloudStrmRemoveEnabled,
    release_local_enabled: draft.releaseLocalEnabled,
    release_local_min_days: normalizeSeedDays(draft.releaseLocalMinDays),
    transfer_refresh_enabled: draft.transferRefreshEnabled,
    subscribe_backfill_enabled: draft.subscribeBackfillEnabled,
    plexmatch_enabled: draft.plexmatchEnabled,
    ingest_notify_enabled: draft.ingestNotifyEnabled,
    play_notify_enabled: draft.playNotifyEnabled,
    alert_notify_enabled: draft.alertNotifyEnabled,
    protected_tags: draft.protectedTags.join(",")
  };
  if (draft.pluginKey) {
    payload.plugin_key = draft.pluginKey;
  }
  return payload;
}

function getPendingRenderSpec(item) {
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
  if (item.source === "transfer_refresh") {
    const actions = item.retryable ? [
      { id: "recheck", label: "重新检查", variant: "tonal" },
      { id: "ignore", label: "忽略", variant: "ghost" }
    ] : [{ id: "ignore", label: "忽略", variant: "ghost" }];
    return {
      icon: "mdi-folder-search-outline",
      tone: "warning",
      actions
    };
  }
  if (item.source === "plexmatch") {
    return {
      icon: "mdi-folder-alert-outline",
      tone: "warning",
      actions: [{ id: "ignore", label: "忽略", variant: "ghost" }]
    };
  }
  switch (item.category) {
    case "protected_tag":
      return {
        icon: "mdi-shield-lock-outline",
        tone: "warning",
        actions: item.retryable ? [
          { id: "recheck", label: "重新检查", variant: "tonal" },
          { id: "ignore", label: "忽略", variant: "ghost" }
        ] : [{ id: "ignore", label: "忽略", variant: "ghost" }]
      };
    case "cloud_ambiguous":
      return {
        icon: "mdi-file-multiple",
        tone: "warning",
        actions: [{ id: "ignore", label: "忽略", variant: "ghost" }]
      };
    case "downloader_offline":
      return {
        icon: "mdi-download-network-outline",
        tone: "warning",
        actions: item.retryable ? [
          { id: "retry", label: "立即重试", variant: "tonal" },
          { id: "ignore", label: "忽略", variant: "ghost" }
        ] : [{ id: "ignore", label: "忽略", variant: "ghost" }]
      };
    case "disk_offline":
      return {
        icon: "mdi-folder-alert-outline",
        tone: "error",
        actions: item.retryable ? [
          { id: "retry", label: "立即重试", variant: "tonal" },
          { id: "ignore", label: "忽略", variant: "ghost" }
        ] : [{ id: "ignore", label: "忽略", variant: "ghost" }]
      };
    case "cloud_rate_limit":
      return {
        icon: "mdi-cloud-alert-outline",
        tone: "warning",
        actions: item.retryable ? [
          { id: "retry", label: "立即重试", variant: "tonal" },
          { id: "ignore", label: "忽略", variant: "ghost" }
        ] : [{ id: "ignore", label: "忽略", variant: "ghost" }]
      };
    case "torrent_active":
      return {
        icon: "mdi-download-circle-outline",
        tone: "warning",
        actions: [{ id: "ignore", label: "忽略", variant: "ghost" }]
      };
    case "manual_check":
    default:
      return {
        icon: "mdi-alert-circle-outline",
        tone: "warning",
        actions: item.retryable ? [
          { id: "retry", label: "立即重试", variant: "tonal" },
          { id: "ignore", label: "忽略", variant: "ghost" }
        ] : [{ id: "ignore", label: "忽略", variant: "ghost" }]
      };
  }
}
function splitBreakablePath(path) {
  return path.split(/(?<=[/._])/).filter(Boolean);
}
function clampTitleBeforeYear(title, maxUnits) {
  let units = 0;
  let cutIndex = title.length;
  for (let i = 0; i < title.length; i += 1) {
    const code = title.charCodeAt(i);
    const step = code > 11903 ? 2 : 1;
    if (units + step > maxUnits) {
      cutIndex = i;
      break;
    }
    units += step;
  }
  if (cutIndex >= title.length) return title;
  const sliced = title.slice(0, cutIndex).trimEnd();
  if (/^[A-Za-z0-9]/.test(title[cutIndex] || "")) {
    const lastSpace = sliced.lastIndexOf(" ");
    if (lastSpace > sliced.length * 0.55) {
      return `${sliced.slice(0, lastSpace)}…`;
    }
  }
  return `${sliced}…`;
}

export { cloneConfigDraft as a, serializeConfigPayload as b, clampTitleBeforeYear as c, formatMaskedKey as f, getPendingRenderSpec as g, normalizeConfigDraft as n, splitBreakablePath as s };
