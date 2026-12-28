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

export { clampTitleBeforeYear as c, getPendingRenderSpec as g, splitBreakablePath as s };
