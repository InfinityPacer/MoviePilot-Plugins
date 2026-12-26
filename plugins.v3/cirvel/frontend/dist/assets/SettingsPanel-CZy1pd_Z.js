import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { u as useHostBridge, a as formatBytes, n as notifyCirvelStatusChanged, i as copyToClipboard, e as createCirvelApi, _ as _export_sfc } from './layout-CsNon5Zh.js';
import { n as normalizeConfigDraft, c as cloneConfigDraft, f as formatMaskedKey, s as splitBreakablePath, a as serializeConfigPayload } from './pendingMeta-VOTWkCBC.js';

function buildSamplePluginKey(_revision = 0) {
  return "";
}
function buildMockCloudMappings() {
  return { enabled: false, mappings: [] };
}
function buildMockCloudCandidates() {
  return {
    plex_roots: [],
    plex_subdirs: [],
    plex_error: null,
    storages: [],
    cloud_dirs: [],
    cloud_error: null
  };
}
function buildMockCloudPreview(req) {
  return {
    plex_prefix: req.plex_prefix,
    storage: req.storage,
    storage_name: req.storage,
    cloud_prefix: req.cloud_prefix,
    sample_count: 0,
    matched_count: 0,
    items: [],
    plex_error: null
  };
}
function buildMockReleasePreview() {
  return {
    enabled: false,
    confirmed: false,
    min_seeding_days: 7,
    total_groups: 0,
    total_estimated_freed_bytes: 0,
    groups: [],
    skipped_notes: []
  };
}
function submitMockReleaseLocalConfirm(_payload) {
}

const {defineComponent:_defineComponent} = await importShared('vue');

const {resolveComponent:_resolveComponent,createVNode:_createVNode,createElementVNode:_createElementVNode,normalizeClass:_normalizeClass,withCtx:_withCtx,renderList:_renderList,Fragment:_Fragment,openBlock:_openBlock,createElementBlock:_createElementBlock,createCommentVNode:_createCommentVNode,createTextVNode:_createTextVNode,createBlock:_createBlock,toDisplayString:_toDisplayString,unref:_unref,vShow:_vShow,withDirectives:_withDirectives,withModifiers:_withModifiers,withKeys:_withKeys} = await importShared('vue');

const _hoisted_1 = { class: "cv-settings-panel" };
const _hoisted_2 = {
  key: 0,
  class: "cv-sections",
  "aria-busy": "true"
};
const _hoisted_3 = { class: "cv-reading-liner pa-3" };
const _hoisted_4 = { class: "cv-reading-liner pa-3" };
const _hoisted_5 = {
  key: 1,
  class: "cv-sections"
};
const _hoisted_6 = {
  class: "cv-group",
  "aria-label": "基础"
};
const _hoisted_7 = { class: "cv-reading-liner" };
const _hoisted_8 = { class: "cv-setting-row" };
const _hoisted_9 = {
  class: "cv-group",
  "aria-label": "整理与入库"
};
const _hoisted_10 = { class: "cv-reading-liner" };
const _hoisted_11 = { class: "cv-setting-row" };
const _hoisted_12 = { class: "cv-setting-row" };
const _hoisted_13 = { class: "cv-setting-row cv-setting-row--top" };
const _hoisted_14 = { class: "cv-setting-row__copy" };
const _hoisted_15 = { class: "mt-2" };
const _hoisted_16 = {
  class: "cv-group",
  "aria-label": "清理与空间释放"
};
const _hoisted_17 = { class: "cv-reading-liner" };
const _hoisted_18 = { class: "cv-setting-row" };
const _hoisted_19 = { class: "cv-setting-row" };
const _hoisted_20 = { class: "cv-dependent-group" };
const _hoisted_21 = { class: "cv-setting-row cv-setting-row--nested cv-setting-row--stacked" };
const _hoisted_22 = {
  key: 1,
  class: "cv-mapping-list"
};
const _hoisted_23 = { class: "cv-mapping-mobile-head" };
const _hoisted_24 = { class: "cv-meta cv-num" };
const _hoisted_25 = { class: "cv-mapping-col" };
const _hoisted_26 = {
  key: 0,
  class: "cv-mapping-sub"
};
const _hoisted_27 = { class: "cv-mapping-cloud-pair" };
const _hoisted_28 = { class: "cv-mapping-col" };
const _hoisted_29 = { class: "cv-mapping-col" };
const _hoisted_30 = {
  key: 0,
  class: "cv-mapping-sub"
};
const _hoisted_31 = {
  key: 2,
  class: "cv-meta"
};
const _hoisted_32 = { class: "cv-inline-actions" };
const _hoisted_33 = {
  key: 1,
  class: "cv-meta"
};
const _hoisted_34 = {
  key: 2,
  class: "cv-meta"
};
const _hoisted_35 = {
  key: 0,
  class: "cv-subbox"
};
const _hoisted_36 = { class: "cv-preview-groups" };
const _hoisted_37 = { class: "cv-preview-group__head" };
const _hoisted_38 = { class: "cv-meta cv-mono" };
const _hoisted_39 = {
  key: 1,
  class: "cv-desc mt-2"
};
const _hoisted_40 = {
  key: 2,
  class: "cv-desc mt-2"
};
const _hoisted_41 = {
  key: 3,
  class: "cv-preview-list mt-2"
};
const _hoisted_42 = { class: "cv-preview-item__head" };
const _hoisted_43 = { class: "cv-desc" };
const _hoisted_44 = {
  key: 0,
  class: "cv-meta cv-num cv-no-shrink"
};
const _hoisted_45 = { class: "cv-preview-paths mt-1" };
const _hoisted_46 = { class: "cv-mono cv-meta" };
const _hoisted_47 = { class: "cv-mono cv-meta" };
const _hoisted_48 = { class: "cv-path-badge" };
const _hoisted_49 = { class: "cv-setting-row" };
const _hoisted_50 = { class: "cv-dependent-group" };
const _hoisted_51 = { class: "cv-setting-row cv-setting-row--nested" };
const _hoisted_52 = { class: "cv-setting-row__copy" };
const _hoisted_53 = {
  key: 0,
  class: "mt-2"
};
const _hoisted_54 = {
  key: 0,
  class: "cv-setting-row cv-setting-row--nested cv-setting-row--stacked"
};
const _hoisted_55 = {
  key: 1,
  class: "cv-setting-row cv-setting-row--nested cv-setting-row--stacked"
};
const _hoisted_56 = { class: "cv-checklist-head" };
const _hoisted_57 = { class: "cv-setting-row__copy" };
const _hoisted_58 = { class: "cv-item-title" };
const _hoisted_59 = { class: "cv-desc mt-1" };
const _hoisted_60 = { class: "cv-subbox" };
const _hoisted_61 = {
  key: 1,
  class: "cv-inline-actions"
};
const _hoisted_62 = { class: "cv-desc" };
const _hoisted_63 = { class: "cv-release-row__copy" };
const _hoisted_64 = { class: "cv-release-row__title-line" };
const _hoisted_65 = { class: "cv-item-title" };
const _hoisted_66 = { class: "cv-meta cv-num" };
const _hoisted_67 = {
  key: 0,
  class: "cv-meta cv-num mt-1"
};
const _hoisted_68 = { class: "cv-release-row__end" };
const _hoisted_69 = { class: "cv-item-title cv-num cv-no-shrink" };
const _hoisted_70 = ["onClick"];
const _hoisted_71 = {
  key: 3,
  class: "cv-desc"
};
const _hoisted_72 = {
  key: 0,
  class: "cv-meta cv-pretty"
};
const _hoisted_73 = { class: "cv-checklist-foot" };
const _hoisted_74 = { class: "cv-inline-actions" };
const _hoisted_75 = { class: "cv-meta" };
const _hoisted_76 = { class: "cv-inline-actions" };
const _hoisted_77 = {
  key: 2,
  class: "cv-setting-row cv-setting-row--nested"
};
const _hoisted_78 = { class: "cv-setting-row__copy" };
const _hoisted_79 = { class: "cv-desc mt-1" };
const _hoisted_80 = { class: "cv-setting-row cv-setting-row--nested" };
const _hoisted_81 = { class: "cv-setting-row__copy" };
const _hoisted_82 = { class: "cv-item-title cv-num" };
const _hoisted_83 = { class: "cv-setting-row cv-setting-row--stacked" };
const _hoisted_84 = {
  key: 0,
  class: "cv-tag-list"
};
const _hoisted_85 = { class: "cv-tag-input-row" };
const _hoisted_86 = {
  class: "cv-group",
  "aria-label": "用 MoviePilot 发通知"
};
const _hoisted_87 = { class: "cv-reading-liner" };
const _hoisted_88 = { class: "cv-setting-row" };
const _hoisted_89 = { class: "cv-setting-row" };
const _hoisted_90 = { class: "cv-setting-row" };
const _hoisted_91 = { class: "cv-setting-row cv-setting-row--top" };
const _hoisted_92 = { class: "cv-setting-row__copy" };
const _hoisted_93 = {
  class: "cv-group",
  "aria-label": "连接密钥"
};
const _hoisted_94 = { class: "cv-reading-liner" };
const _hoisted_95 = { class: "cv-setting-row cv-setting-row--stacked" };
const _hoisted_96 = { class: "cv-key-panel" };
const _hoisted_97 = { class: "cv-mono cv-key-panel__value" };
const _hoisted_98 = { class: "cv-key-panel__actions" };
const {computed,onMounted,reactive,ref,watch} = await importShared('vue');
const _sfc_main = /* @__PURE__ */ _defineComponent({
  __name: "SettingsPanel",
  props: {
    initialConfig: { default: null },
    api: { default: () => ({}) },
    hostSdk: { default: null },
    pluginId: { default: "Cirvel" },
    nestedInDialog: { type: Boolean, default: false },
    loading: { type: Boolean, default: false }
  },
  emits: ["save", "update:dirty"],
  setup(__props, { expose: __expose, emit: __emit }) {
    const props = __props;
    const emit = __emit;
    const bridge = useHostBridge(props);
    const cirvelApi = createCirvelApi(bridge.getApi, bridge.getPluginId);
    const baseline = ref(normalizeConfigDraft(props.initialConfig));
    const draft = reactive(normalizeConfigDraft(props.initialConfig));
    watch(
      () => props.initialConfig,
      (next) => {
        const normalized = normalizeConfigDraft(next);
        baseline.value = cloneConfigDraft(normalized);
        Object.assign(draft, cloneConfigDraft(normalized));
      },
      { deep: true }
    );
    const tagInput = ref("");
    const showKey = ref(false);
    const keyCopied = ref(false);
    const keyRevision = ref(0);
    const rotatingKey = ref(false);
    const backfillingPlexmatch = ref(false);
    const sendingTestNotify = ref(false);
    const testNotifyError = ref(null);
    const savingAll = ref(false);
    let copyTimer;
    let mappingRowSeq = 0;
    const cloudCandidates = ref({
      plex_roots: [],
      plex_subdirs: [],
      plex_error: null,
      storages: [],
      cloud_dirs: [],
      cloud_error: null
    });
    const cloudCandidatesLoaded = ref(false);
    const loadingCloudCandidates = ref(false);
    const cloudLoadError = ref(null);
    const cloudBaselineMappings = ref([]);
    const cloudRows = ref([]);
    const previewingCloud = ref(false);
    const cloudPreviews = ref(null);
    const cloudPreviewCheckedSig = ref("[]");
    const releasePreview = ref(null);
    const loadingReleasePreview = ref(false);
    const releasePreviewError = ref(null);
    const confirmingRelease = ref(false);
    const refreshingSeedDays = ref(false);
    const keptLocalCount = ref(0);
    const restoringKeptLocal = ref(false);
    const keepLocalGroupIds = ref([]);
    const showReleaseChecklist = ref(false);
    const manualChecklistOpen = ref(false);
    function toMappingInputs(rows) {
      return rows.map((row) => ({
        plex_prefix: row.plexPrefix.trim(),
        storage: row.storage.trim(),
        cloud_prefix: row.cloudPrefix.trim(),
        server_id: row.serverId
      }));
    }
    function mappingSig(items) {
      return JSON.stringify(items.map((item) => [item.plex_prefix, item.storage, item.cloud_prefix, item.server_id ?? ""]));
    }
    function stripTrailingSlashes(path) {
      let end = path.length;
      while (end > 0 && path[end - 1] === "/") end -= 1;
      return path.slice(0, end);
    }
    function findMatchingPlexRoot(plexPrefix, serverId, roots) {
      const norm = stripTrailingSlashes(plexPrefix) || "/";
      return roots.filter((root) => {
        if (serverId && root.server_id && root.server_id !== serverId) return false;
        const rootNorm = stripTrailingSlashes(root.path) || "/";
        return norm === rootNorm || norm.startsWith(`${rootNorm}/`);
      }).sort((a, b) => b.path.length - a.path.length)[0];
    }
    function createEditableRowFromMapping(mapping) {
      mappingRowSeq += 1;
      const root = findMatchingPlexRoot(mapping.plex_prefix, mapping.server_id, cloudCandidates.value.plex_roots);
      return {
        rowId: mapping.mapping_id || `row-${mappingRowSeq}`,
        plexPrefix: mapping.plex_prefix,
        serverId: mapping.server_id ?? root?.server_id ?? null,
        plexServerName: root?.server_name ?? "",
        plexSectionId: root?.library_id ?? "",
        plexSubdirs: [],
        loadingPlexSubdirs: false,
        storage: mapping.storage,
        cloudPrefix: mapping.cloud_prefix,
        cloudSubdirs: [],
        loadingCloudDirs: false
      };
    }
    async function loadPlexSubdirsForRow(row) {
      if (!row.plexPrefix || !row.plexSectionId) {
        row.plexSubdirs = [];
        return;
      }
      row.loadingPlexSubdirs = true;
      try {
        const res = await cirvelApi.getCloudMappingCandidates({
          plex_server: row.plexServerName || void 0,
          plex_section_id: row.plexSectionId,
          plex_parent: row.plexPrefix
        });
        if (res.ok && res.data) {
          row.plexSubdirs = res.data.plex_subdirs;
        }
      } finally {
        row.loadingPlexSubdirs = false;
      }
    }
    async function loadCloudDirsForRow(row, parentPath) {
      if (!row.storage) {
        row.cloudSubdirs = [];
        return;
      }
      const parent = parentPath || row.cloudPrefix || "/";
      row.loadingCloudDirs = true;
      try {
        const res = await cirvelApi.getCloudMappingCandidates({
          storage: row.storage,
          cloud_parent: parent
        });
        if (res.ok && res.data) {
          row.cloudSubdirs = res.data.cloud_dirs;
          cloudLoadError.value = res.data.cloud_error ?? null;
        } else if (!res.ok) {
          cloudLoadError.value = res.message;
        }
      } finally {
        row.loadingCloudDirs = false;
      }
    }
    async function loadCloudSectionData(force = false) {
      if (loadingCloudCandidates.value) return;
      if (cloudCandidatesLoaded.value && !force) return;
      loadingCloudCandidates.value = true;
      cloudLoadError.value = null;
      try {
        if (false) ;
        const [candRes, mapRes] = await Promise.all([cirvelApi.getCloudMappingCandidates(), cirvelApi.getCloudMappings()]);
        if (candRes.ok && candRes.data) {
          cloudCandidates.value = candRes.data;
        } else if (!candRes.ok) {
          cloudLoadError.value = candRes.message;
        }
        if (mapRes.ok && mapRes.data) {
          cloudRows.value = mapRes.data.mappings.map(createEditableRowFromMapping);
          cloudBaselineMappings.value = toMappingInputs(cloudRows.value);
          cloudPreviewCheckedSig.value = mappingSig(cloudBaselineMappings.value);
          await Promise.all(
            cloudRows.value.map(
              (row) => Promise.all([loadPlexSubdirsForRow(row), loadCloudDirsForRow(row, row.cloudPrefix || "/")])
            )
          );
        } else if (!mapRes.ok) {
          cloudLoadError.value = mapRes.message;
        }
        cloudCandidatesLoaded.value = true;
      } finally {
        loadingCloudCandidates.value = false;
      }
    }
    async function loadReleasePreviewData(force = false) {
      if (loadingReleasePreview.value) return;
      if (releasePreview.value && !force) return;
      loadingReleasePreview.value = true;
      releasePreviewError.value = null;
      try {
        if (false) ;
        const res = await cirvelApi.getReleasePreview();
        if (res.ok && res.data) {
          releasePreview.value = res.data;
          showReleaseChecklist.value = manualChecklistOpen.value || draft.releaseLocalEnabled && !res.data.confirmed;
        } else {
          releasePreviewError.value = res.message;
        }
      } finally {
        loadingReleasePreview.value = false;
      }
    }
    async function loadKeptLocalStatus() {
      const res = await cirvelApi.getStatus();
      if (res.ok && res.data) {
        keptLocalCount.value = Math.max(0, res.data.release_local.kept_local_count ?? 0);
      }
    }
    const showCloudDirMapping = computed(() => draft.cloudDeleteEnabled);
    const showProtectedTags = computed(
      () => draft.linkedCleanupEnabled || draft.cloudDeleteEnabled || draft.releaseLocalEnabled
    );
    watch(
      showCloudDirMapping,
      (visible) => {
        if (visible) {
          void loadCloudSectionData();
        } else {
          cloudPreviews.value = null;
        }
      },
      { immediate: true }
    );
    watch(
      () => draft.releaseLocalEnabled,
      (enabled) => {
        if (enabled) {
          void loadReleasePreviewData();
          void loadKeptLocalStatus();
          if (releasePreview.value !== null && !releasePreview.value.confirmed) {
            showReleaseChecklist.value = true;
          }
        } else {
          manualChecklistOpen.value = false;
          showReleaseChecklist.value = false;
        }
      },
      { immediate: true }
    );
    onMounted(() => {
      if (draft.cloudDeleteEnabled) void loadCloudSectionData();
      if (draft.releaseLocalEnabled) {
        void loadReleasePreviewData();
        void loadKeptLocalStatus();
      }
    });
    const cardVariant = computed(() => props.nestedInDialog ? "flat" : "elevated");
    const cardClass = computed(() => props.nestedInDialog ? "border cv-glass-card" : "cv-glass-card");
    const configDirty = computed(() => JSON.stringify(draft) !== JSON.stringify(baseline.value));
    const currentMappingInputs = computed(() => toMappingInputs(cloudRows.value));
    const currentMappingSig = computed(() => mappingSig(currentMappingInputs.value));
    const cloudMappingsDirty = computed(
      () => cloudCandidatesLoaded.value && currentMappingSig.value !== mappingSig(cloudBaselineMappings.value)
    );
    const isDirty = computed(() => configDirty.value || cloudMappingsDirty.value);
    const hasConfiguredCloudMapping = computed(
      () => cloudRows.value.some((row) => row.plexPrefix.trim() && row.storage.trim() && row.cloudPrefix.trim())
    );
    const hasIncompleteCloudMapping = computed(
      () => cloudRows.value.some((row) => {
        const filled = [row.plexPrefix.trim(), row.storage.trim(), row.cloudPrefix.trim()].filter(Boolean).length;
        return filled > 0 && filled < 3;
      })
    );
    const needsCloudPreviewReview = computed(
      () => showCloudDirMapping.value && hasConfiguredCloudMapping.value && cloudMappingsDirty.value && cloudPreviewCheckedSig.value !== currentMappingSig.value
    );
    const multiPlexServers = computed(() => {
      const keys = new Set(cloudCandidates.value.plex_roots.map((item) => item.server_id || item.server_name));
      return keys.size > 1;
    });
    function encodePlexOptionValue(serverKey, path) {
      return `${serverKey}::${path}`;
    }
    function decodePlexOptionValue(raw) {
      const sep = raw.indexOf("::");
      if (sep < 0) return { serverKey: "", path: raw };
      return { serverKey: raw.slice(0, sep), path: raw.slice(sep + 2) };
    }
    function plexRowSelectValue(row) {
      if (!row.plexPrefix) return "";
      const serverKey = row.serverId || row.plexServerName;
      return serverKey ? encodePlexOptionValue(serverKey, row.plexPrefix) : row.plexPrefix;
    }
    function buildPlexOptionsForRow(row) {
      const seen = /* @__PURE__ */ new Set();
      const options = [];
      for (const root of cloudCandidates.value.plex_roots) {
        const serverKey = root.server_id || root.server_name;
        const optVal = serverKey ? encodePlexOptionValue(serverKey, root.path) : root.path;
        if (seen.has(optVal)) continue;
        seen.add(optVal);
        const label = multiPlexServers.value ? `${root.server_name} · ${root.path}（${root.library_title}）` : `${root.path}（${root.library_title}）`;
        options.push({ title: label, value: optVal });
      }
      const rowServerKey = row.serverId || row.plexServerName;
      for (const sub of row.plexSubdirs) {
        const optVal = rowServerKey ? encodePlexOptionValue(rowServerKey, sub) : sub;
        if (seen.has(optVal)) continue;
        seen.add(optVal);
        const label = multiPlexServers.value && row.plexServerName ? `${row.plexServerName} · ${sub}` : sub;
        options.push({ title: label, value: optVal });
      }
      const currentVal = plexRowSelectValue(row);
      if (currentVal && !seen.has(currentVal)) {
        const label = multiPlexServers.value && row.plexServerName ? `${row.plexServerName} · ${row.plexPrefix}` : row.plexPrefix;
        options.unshift({ title: label, value: currentVal });
      }
      return options;
    }
    function buildCloudDirOptionsForRow(row) {
      const seen = /* @__PURE__ */ new Set();
      const options = [];
      if (row.cloudPrefix && !seen.has(row.cloudPrefix)) {
        seen.add(row.cloudPrefix);
        options.push({ title: row.cloudPrefix, value: row.cloudPrefix });
      }
      if (!seen.has("/")) {
        seen.add("/");
        options.push({ title: "/（根目录）", value: "/" });
      }
      for (const dir of row.cloudSubdirs) {
        if (seen.has(dir.path)) continue;
        seen.add(dir.path);
        options.push({ title: dir.path, value: dir.path });
      }
      return options;
    }
    function parentPosixPath(path) {
      const trimmed = stripTrailingSlashes(path);
      if (!trimmed || trimmed === "/") return null;
      const idx = trimmed.lastIndexOf("/");
      return idx <= 0 ? "/" : trimmed.slice(0, idx);
    }
    function canStepUpPlex(row) {
      if (!row.plexPrefix) return false;
      const root = findMatchingPlexRoot(row.plexPrefix, row.serverId, cloudCandidates.value.plex_roots);
      if (!root) return false;
      return stripTrailingSlashes(row.plexPrefix) !== stripTrailingSlashes(root.path);
    }
    function handleSelectPlexPath(row, nextEncoded) {
      const { serverKey, path } = decodePlexOptionValue(nextEncoded || "");
      row.plexPrefix = path;
      const matchedRoot = findMatchingPlexRoot(path, serverKey || null, cloudCandidates.value.plex_roots) ?? cloudCandidates.value.plex_roots.find(
        (root) => (root.server_id === serverKey || root.server_name === serverKey) && path.startsWith(root.path)
      ) ?? findMatchingPlexRoot(path, null, cloudCandidates.value.plex_roots);
      if (matchedRoot) {
        row.serverId = matchedRoot.server_id;
        row.plexServerName = matchedRoot.server_name;
        row.plexSectionId = matchedRoot.library_id;
        void loadPlexSubdirsForRow(row);
      }
    }
    function stepUpPlexPath(row) {
      const parent = parentPosixPath(row.plexPrefix);
      if (!parent) return;
      const serverKey = row.serverId || row.plexServerName;
      handleSelectPlexPath(row, serverKey ? encodePlexOptionValue(serverKey, parent) : parent);
    }
    function handleSelectStorage(row, storageId) {
      row.storage = storageId || "";
      row.cloudPrefix = row.storage ? "/" : "";
      row.cloudSubdirs = [];
      if (row.storage) {
        void loadCloudDirsForRow(row, "/");
      }
    }
    function handleSelectCloudPrefix(row, nextPath) {
      row.cloudPrefix = nextPath || "/";
      void loadCloudDirsForRow(row, row.cloudPrefix);
    }
    function stepUpCloudPrefix(row) {
      const parent = parentPosixPath(row.cloudPrefix);
      if (!parent) return;
      handleSelectCloudPrefix(row, parent);
    }
    function addCloudMappingRow() {
      mappingRowSeq += 1;
      const usedPlex = new Set(cloudRows.value.map((item) => item.plexPrefix));
      const defaultRoot = cloudCandidates.value.plex_roots.find(
        (root) => !usedPlex.has(root.path) && root.path.toLowerCase().includes("strm")
      );
      const defaultStorage = cloudCandidates.value.storages.length === 1 ? cloudCandidates.value.storages[0].id : "";
      const row = {
        rowId: `row-new-${mappingRowSeq}`,
        plexPrefix: defaultRoot?.path ?? "",
        serverId: defaultRoot?.server_id ?? null,
        plexServerName: defaultRoot?.server_name ?? "",
        plexSectionId: defaultRoot?.library_id ?? "",
        plexSubdirs: [],
        loadingPlexSubdirs: false,
        storage: defaultStorage,
        cloudPrefix: defaultStorage ? "/" : "",
        cloudSubdirs: [],
        loadingCloudDirs: false
      };
      cloudRows.value.push(row);
      if (row.plexPrefix && row.plexSectionId) void loadPlexSubdirsForRow(row);
      if (row.storage) void loadCloudDirsForRow(row, "/");
    }
    function removeCloudMappingRow(rowId) {
      cloudRows.value = cloudRows.value.filter((item) => item.rowId !== rowId);
    }
    async function runCloudMappingPreview() {
      if (hasIncompleteCloudMapping.value) {
        bridge.getToast()?.warning?.("请把每一条对应的 Plex 目录、网盘存储和网盘目录都选完整");
        return;
      }
      const completeInputs = currentMappingInputs.value.filter(
        (item) => item.plex_prefix && item.storage && item.cloud_prefix
      );
      if (completeInputs.length === 0) {
        cloudPreviews.value = [];
        cloudPreviewCheckedSig.value = currentMappingSig.value;
        return;
      }
      previewingCloud.value = true;
      try {
        if (false) ;
        const results = await Promise.all(
          completeInputs.map((input) => cirvelApi.previewCloudMapping({ ...input, sample_limit: 5 }))
        );
        const firstError = results.find((res) => !res.ok);
        if (firstError && !firstError.ok) {
          bridge.getToast()?.error?.(firstError.message);
          return;
        }
        cloudPreviews.value = results.filter((res) => res.ok && res.data).map((res) => res.data);
        cloudPreviewCheckedSig.value = currentMappingSig.value;
      } finally {
        previewingCloud.value = false;
      }
    }
    const releaseConfirmed = computed(() => Boolean(releasePreview.value?.confirmed));
    const releaseMinDaysMismatch = computed(
      () => releasePreview.value !== null && Number(draft.releaseLocalMinDays) !== Number(releasePreview.value.min_seeding_days)
    );
    const keepLocalGroupIdSet = computed(() => new Set(keepLocalGroupIds.value));
    const allPreviewGroups = computed(() => releasePreview.value?.groups ?? []);
    const activeReleaseItems = computed(() => {
      const kept = keepLocalGroupIdSet.value;
      if (kept.size === 0) return allPreviewGroups.value;
      return allPreviewGroups.value.filter((item) => !kept.has(item.group_id));
    });
    const excludedReleaseCount = computed(() => allPreviewGroups.value.length - activeReleaseItems.value.length);
    const totalReleaseSpaceLabel = computed(() => {
      let sumBytes = 0;
      for (const item of activeReleaseItems.value) {
        sumBytes += item.estimated_freed_bytes;
      }
      return formatBytes(sumBytes) || "0 B";
    });
    function formatReleaseSubtitle(item) {
      const parts = [];
      if (item.year) parts.push(String(item.year));
      if (item.item_count > 1) {
        parts.push(item.media_type === "tv" ? `共 ${item.item_count} 集` : `共 ${item.item_count} 个文件`);
      }
      return parts.join(" · ");
    }
    function formatReleaseDaysMeta(item) {
      if (item.seeding_days === null || item.seeding_days === void 0) return "";
      const days = Math.floor(item.seeding_days);
      return item.torrent_names.length > 0 ? `已做种 ${days} 天` : `整理满 ${days} 天`;
    }
    function normalizeSeedDaysInput() {
      const num = Number(draft.releaseLocalMinDays);
      if (!Number.isFinite(num) || num < 0) {
        draft.releaseLocalMinDays = 7;
        return;
      }
      draft.releaseLocalMinDays = Math.min(365, Math.round(num));
    }
    async function saveDaysAndReloadPreview() {
      normalizeSeedDaysInput();
      refreshingSeedDays.value = true;
      try {
        const payload = serializeConfigPayload({
          ...cloneConfigDraft(baseline.value),
          releaseLocalMinDays: draft.releaseLocalMinDays
        });
        const saveRes = await cirvelApi.savePluginConfig(payload);
        if (!saveRes.ok) {
          bridge.getToast()?.error?.(saveRes.message);
          return;
        }
        baseline.value = {
          ...cloneConfigDraft(baseline.value),
          releaseLocalMinDays: draft.releaseLocalMinDays
        };
        keepLocalGroupIds.value = [];
        await loadReleasePreviewData(true);
      } finally {
        refreshingSeedDays.value = false;
      }
    }
    function excludeReleaseItem(groupId) {
      if (!keepLocalGroupIdSet.value.has(groupId)) {
        keepLocalGroupIds.value = [...keepLocalGroupIds.value, groupId];
      }
    }
    function restoreExcludedReleaseItems() {
      keepLocalGroupIds.value = [];
    }
    function openReleaseChecklist() {
      manualChecklistOpen.value = true;
      showReleaseChecklist.value = true;
      void loadReleasePreviewData(true);
    }
    function closeReleaseChecklist() {
      manualChecklistOpen.value = false;
      showReleaseChecklist.value = false;
    }
    async function handleRestoreKeptLocal() {
      if (restoringKeptLocal.value) return;
      const count = keptLocalCount.value;
      const confirmed = await bridge.confirm({
        type: "warn",
        title: "重新允许自动释放",
        content: `确定后，这 ${count} 部保留本地的作品会重新进入自动释放候选，满足条件后将自动删除本地文件且无法恢复`,
        confirmText: "重新允许释放",
        cancelText: "取消"
      });
      if (!confirmed) return;
      restoringKeptLocal.value = true;
      try {
        if (false) ;
        const res = await cirvelApi.restoreKeptReleaseLocal();
        if (!res.ok) {
          bridge.getToast()?.error?.(res.message);
          return;
        }
        keptLocalCount.value = Math.max(0, res.data?.kept_local_count ?? 0);
        bridge.getToast()?.success?.(res.message || "已重新允许这些作品进入自动释放");
        if (showReleaseChecklist.value) {
          await loadReleasePreviewData(true);
        }
        notifyCirvelStatusChanged();
      } finally {
        restoringKeptLocal.value = false;
      }
    }
    async function confirmEnableReleaseLocal() {
      normalizeSeedDaysInput();
      if (releaseMinDaysMismatch.value && true) {
        bridge.getToast()?.info?.("最少做种天数已改动，请先点「按新天数刷新清单」核对后再确认");
        return;
      }
      const count = activeReleaseItems.value.length;
      const scheduleHint = "Cirvel 每小时检查一次，最晚一小时内开始执行";
      const content = count > 0 ? `确认后会释放清单里的 ${count} 部作品（预计腾出 ${totalReleaseSpaceLabel.value}），并开始按做种满 ${draft.releaseLocalMinDays} 天自动执行。${scheduleHint}，删除后无法恢复` : `当前没有立即释放的作品，确认后会开始按做种满 ${draft.releaseLocalMinDays} 天自动执行。${scheduleHint}，删除后无法恢复`;
      const confirmed = await bridge.confirm({
        type: "warn",
        title: releaseConfirmed.value ? "确认更新释放本地清单" : "确认开始自动释放本地",
        content,
        confirmText: "确认开始",
        cancelText: "取消"
      });
      if (!confirmed) return;
      confirmingRelease.value = true;
      try {
        if (false) ;
        if (draft.releaseLocalEnabled !== baseline.value.releaseLocalEnabled || draft.releaseLocalMinDays !== baseline.value.releaseLocalMinDays) {
          const nextCfg = {
            ...cloneConfigDraft(baseline.value),
            releaseLocalEnabled: true,
            releaseLocalMinDays: draft.releaseLocalMinDays
          };
          const saveRes = await cirvelApi.savePluginConfig(serializeConfigPayload(nextCfg));
          if (!saveRes.ok) {
            bridge.getToast()?.error?.(saveRes.message);
            return;
          }
          baseline.value = nextCfg;
        }
        const res = await cirvelApi.confirmReleaseLocal([...keepLocalGroupIds.value]);
        if (!res.ok) {
          bridge.getToast()?.error?.(res.message);
          return;
        }
        if (releasePreview.value) {
          releasePreview.value = { ...releasePreview.value, confirmed: true, enabled: true };
        }
        if (res.data) {
          keptLocalCount.value = Math.max(0, res.data.kept_local_count ?? keptLocalCount.value);
        }
        manualChecklistOpen.value = false;
        showReleaseChecklist.value = false;
        keepLocalGroupIds.value = [];
        bridge.getToast()?.success?.(res.message || "已确认释放本地清单");
        notifyCirvelStatusChanged();
      } finally {
        confirmingRelease.value = false;
      }
    }
    async function handleBackfillPlexmatch() {
      if (backfillingPlexmatch.value) return;
      backfillingPlexmatch.value = true;
      try {
        if (false) ;
        const res = await cirvelApi.backfillPlexmatch();
        if (!res.ok) {
          bridge.getToast()?.error?.(res.message);
          return;
        }
        const summary = res.data;
        if (summary && summary.failed > 0) {
          bridge.getToast()?.warning?.(`${res.message}，另有 ${summary.failed} 个目录无写入权限，请在状态页查看`);
        } else {
          bridge.getToast()?.success?.(res.message || "已完成 .plexmatch 补全");
        }
        notifyCirvelStatusChanged();
      } finally {
        backfillingPlexmatch.value = false;
      }
    }
    async function handleSendTestNotification() {
      if (sendingTestNotify.value) return;
      testNotifyError.value = null;
      sendingTestNotify.value = true;
      try {
        if (false) ;
        const res = await cirvelApi.sendTestNotification();
        if (res.ok) {
          bridge.getToast()?.success?.(res.message || "已发送测试通知");
        } else {
          testNotifyError.value = res.message;
          bridge.getToast()?.error?.(res.message);
        }
      } finally {
        sendingTestNotify.value = false;
      }
    }
    watch(
      isDirty,
      (dirty) => {
        emit("update:dirty", dirty);
      },
      { immediate: true }
    );
    const displayKey = computed(() => {
      if (!draft.pluginKey) return "启用插件后自动生成密钥";
      return formatMaskedKey(draft.pluginKey, showKey.value);
    });
    function addTagsFromInput() {
      const parts = tagInput.value.split(/[,，\n]/).map((part) => part.trim()).filter(Boolean);
      if (parts.length === 0) return;
      for (const tag of parts) {
        if (!draft.protectedTags.includes(tag)) {
          draft.protectedTags.push(tag);
        }
      }
      tagInput.value = "";
    }
    function removeTag(tag) {
      draft.protectedTags = draft.protectedTags.filter((item) => item !== tag);
    }
    async function handleCopyKey() {
      if (!draft.pluginKey) return;
      const ok = await copyToClipboard(draft.pluginKey);
      if (!ok) {
        bridge.getToast()?.error?.("未能访问剪贴板，请显示后手动复制");
        return;
      }
      keyCopied.value = true;
      if (copyTimer) clearTimeout(copyTimer);
      copyTimer = setTimeout(() => {
        keyCopied.value = false;
      }, 1800);
    }
    async function requestRotateKey() {
      if (rotatingKey.value) return;
      const confirmed = await bridge.confirm({
        type: "warn",
        title: "更换插件密钥",
        content: "旧密钥立即失效，要去 Cirvel 重新填写",
        confirmText: "确认换新",
        cancelText: "取消"
      });
      if (!confirmed) return;
      rotatingKey.value = true;
      try {
        if (false) ;
        const res = await cirvelApi.regenerateKey();
        if (!res.ok || !res.data) {
          bridge.getToast()?.error?.(res.message);
          return;
        }
        const nextKey = res.data.connection.plugin_key;
        draft.pluginKey = nextKey;
        baseline.value = { ...cloneConfigDraft(baseline.value), pluginKey: nextKey };
        showKey.value = true;
        bridge.getToast()?.success?.(res.message || "已生成新密钥，旧密钥立即失效");
        notifyCirvelStatusChanged();
      } finally {
        rotatingKey.value = false;
      }
    }
    async function commitSave() {
      if (savingAll.value) return false;
      if (tagInput.value.trim()) addTagsFromInput();
      normalizeSeedDaysInput();
      if (showCloudDirMapping.value && hasIncompleteCloudMapping.value) {
        bridge.getToast()?.warning?.("网盘目录对应还有未选完整的项，请补齐或删除后再保存");
        return false;
      }
      if (needsCloudPreviewReview.value) {
        await runCloudMappingPreview();
        bridge.getToast()?.info?.("已为你试算网盘目录对应结果，核对无误后再点保存");
        return false;
      }
      savingAll.value = true;
      try {
        if (cloudMappingsDirty.value && true) {
          const completeInputs = currentMappingInputs.value.filter(
            (item) => item.plex_prefix && item.storage && item.cloud_prefix
          );
          const saveMapRes = await cirvelApi.saveCloudMappings(completeInputs);
          if (!saveMapRes.ok) {
            bridge.getToast()?.error?.(saveMapRes.message);
            return false;
          }
          if (saveMapRes.data) {
            cloudRows.value = saveMapRes.data.mappings.map(createEditableRowFromMapping);
            cloudBaselineMappings.value = toMappingInputs(cloudRows.value);
            cloudPreviewCheckedSig.value = mappingSig(cloudBaselineMappings.value);
          }
          if (!configDirty.value) {
            bridge.getToast()?.success?.(saveMapRes.message || "已保存网盘目录对应");
            notifyCirvelStatusChanged();
            return true;
          }
        } else if (cloudMappingsDirty.value && false) ;
        if (configDirty.value) {
          const payload = serializeConfigPayload(draft);
          if (false) ;
          emit("save", payload);
        }
        return true;
      } finally {
        savingAll.value = false;
      }
    }
    function discardChanges() {
      Object.assign(draft, cloneConfigDraft(baseline.value));
      tagInput.value = "";
      if (cloudCandidatesLoaded.value) {
        cloudRows.value = cloudBaselineMappings.value.map(
          (item) => createEditableRowFromMapping({
            mapping_id: "",
            plex_prefix: item.plex_prefix,
            storage: item.storage,
            storage_name: item.storage,
            cloud_prefix: item.cloud_prefix,
            server_id: item.server_id
          })
        );
      }
      cloudPreviews.value = null;
      cloudPreviewCheckedSig.value = mappingSig(cloudBaselineMappings.value);
    }
    async function confirmLeaveIfDirty() {
      if (!isDirty.value) return true;
      const discard = await bridge.confirm({
        type: "warn",
        title: "有未保存的设置",
        content: "直接离开会丢弃刚才修改的内容",
        confirmText: "放弃更改",
        cancelText: "继续编辑"
      });
      if (discard) discardChanges();
      return discard;
    }
    function previewStatusIcon(status) {
      if (status === "matched") return { icon: "mdi-check-circle-outline", color: "success" };
      if (status === "missing") return { icon: "mdi-minus-circle-outline", color: "warning" };
      return { icon: "mdi-alert-circle-outline", color: "error" };
    }
    function formatPreviewSampleMessage(sample) {
      if (sample.status === "matched") return "已对上网盘视频";
      if (sample.status === "missing") return "网盘里没有找到对应视频，这一部不会自动删";
      if (sample.status === "ambiguous") return "网盘里找到多个同名文件，为避免误删不会自动处理";
      if (sample.status === "is_dir") return "对应位置是文件夹不是视频，不会自动删";
      return sample.message;
    }
    __expose({
      isDirty,
      saving: savingAll,
      commitSave,
      discardChanges,
      confirmLeaveIfDirty
    });
    return (_ctx, _cache) => {
      const _component_VSkeletonLoader = _resolveComponent("VSkeletonLoader");
      const _component_VCard = _resolveComponent("VCard");
      const _component_VSwitch = _resolveComponent("VSwitch");
      const _component_VAlert = _resolveComponent("VAlert");
      const _component_VDivider = _resolveComponent("VDivider");
      const _component_VBtn = _resolveComponent("VBtn");
      const _component_VIcon = _resolveComponent("VIcon");
      const _component_VSelect = _resolveComponent("VSelect");
      const _component_VChip = _resolveComponent("VChip");
      const _component_VExpandTransition = _resolveComponent("VExpandTransition");
      const _component_VTextField = _resolveComponent("VTextField");
      const _component_VVirtualScroll = _resolveComponent("VVirtualScroll");
      return _openBlock(), _createElementBlock("div", _hoisted_1, [
        props.loading ? (_openBlock(), _createElementBlock("div", _hoisted_2, [
          _createVNode(_component_VCard, {
            variant: cardVariant.value,
            class: _normalizeClass(cardClass.value)
          }, {
            default: _withCtx(() => [
              _createElementVNode("div", _hoisted_3, [
                _createVNode(_component_VSkeletonLoader, { type: "list-item-two-line" })
              ])
            ]),
            _: 1
          }, 8, ["variant", "class"]),
          _createVNode(_component_VCard, {
            variant: cardVariant.value,
            class: _normalizeClass(cardClass.value)
          }, {
            default: _withCtx(() => [
              _createElementVNode("div", _hoisted_4, [
                (_openBlock(), _createElementBlock(_Fragment, null, _renderList(3, (idx) => {
                  return _createVNode(_component_VSkeletonLoader, {
                    key: idx,
                    type: "list-item-two-line"
                  });
                }), 64))
              ])
            ]),
            _: 1
          }, 8, ["variant", "class"])
        ])) : (_openBlock(), _createElementBlock("div", _hoisted_5, [
          _createElementVNode("section", _hoisted_6, [
            _cache[16] || (_cache[16] = _createElementVNode("div", { class: "cv-group-head" }, [
              _createElementVNode("span", { class: "cv-group-title cv-canvas-pill" }, "基础")
            ], -1)),
            _createVNode(_component_VCard, {
              variant: cardVariant.value,
              class: _normalizeClass(cardClass.value)
            }, {
              default: _withCtx(() => [
                _createElementVNode("div", _hoisted_7, [
                  _createElementVNode("div", _hoisted_8, [
                    _cache[15] || (_cache[15] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                      _createElementVNode("label", {
                        for: "cv-enabled",
                        class: "cv-item-title cv-setting-label"
                      }, "启用 Cirvel 插件"),
                      _createElementVNode("div", { class: "cv-desc mt-1" }, " 插件总开关，关闭后所有同步、清理、释放与通知都会暂停。开启后接收 Cirvel 的消息，并在 MoviePilot 删除本地文件时保住网盘版本与播放记录 ")
                    ], -1)),
                    _createVNode(_component_VSwitch, {
                      id: "cv-enabled",
                      modelValue: draft.enabled,
                      "onUpdate:modelValue": _cache[0] || (_cache[0] = ($event) => draft.enabled = $event),
                      color: "primary",
                      "hide-details": ""
                    }, null, 8, ["modelValue"])
                  ])
                ])
              ]),
              _: 1
            }, 8, ["variant", "class"])
          ]),
          !draft.enabled ? (_openBlock(), _createBlock(_component_VAlert, {
            key: 0,
            variant: "tonal",
            density: "compact",
            icon: "mdi-information-outline",
            class: "text-body-2"
          }, {
            default: _withCtx(() => [..._cache[17] || (_cache[17] = [
              _createTextVNode(" 启用插件后生效 ", -1)
            ])]),
            _: 1
          })) : _createCommentVNode("", true),
          _createElementVNode("div", {
            class: _normalizeClass(["cv-feature-sections", { "cv-feature-sections--dimmed": !draft.enabled }])
          }, [
            _createElementVNode("section", _hoisted_9, [
              _cache[23] || (_cache[23] = _createElementVNode("div", { class: "cv-group-head" }, [
                _createElementVNode("span", { class: "cv-group-title cv-canvas-pill" }, "整理与入库")
              ], -1)),
              _createVNode(_component_VCard, {
                variant: cardVariant.value,
                class: _normalizeClass(cardClass.value)
              }, {
                default: _withCtx(() => [
                  _createElementVNode("div", _hoisted_10, [
                    _createElementVNode("div", _hoisted_11, [
                      _cache[18] || (_cache[18] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                        _createElementVNode("label", {
                          for: "cv-refresh-plex",
                          class: "cv-item-title cv-setting-label"
                        }, "整理后刷新 Plex"),
                        _createElementVNode("div", { class: "cv-desc mt-1" }, " 默认开启。整理完成只刷新新片所在的文件夹，不用全库扫描，装了同类插件可关掉其中一个 ")
                      ], -1)),
                      _createVNode(_component_VSwitch, {
                        id: "cv-refresh-plex",
                        modelValue: draft.transferRefreshEnabled,
                        "onUpdate:modelValue": _cache[1] || (_cache[1] = ($event) => draft.transferRefreshEnabled = $event),
                        color: "primary",
                        "hide-details": ""
                      }, null, 8, ["modelValue"])
                    ]),
                    _createVNode(_component_VDivider),
                    _createElementVNode("div", _hoisted_12, [
                      _cache[19] || (_cache[19] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                        _createElementVNode("label", {
                          for: "cv-backfill-sub",
                          class: "cv-item-title cv-setting-label"
                        }, "已有集数补进订阅"),
                        _createElementVNode("div", { class: "cv-desc mt-1" }, " 默认开启。把 Plex 里已经有的集数补进剧集订阅，不再重复下载，装了同类插件可关掉其中一个 ")
                      ], -1)),
                      _createVNode(_component_VSwitch, {
                        id: "cv-backfill-sub",
                        modelValue: draft.subscribeBackfillEnabled,
                        "onUpdate:modelValue": _cache[2] || (_cache[2] = ($event) => draft.subscribeBackfillEnabled = $event),
                        color: "primary",
                        "hide-details": ""
                      }, null, 8, ["modelValue"])
                    ]),
                    _createVNode(_component_VDivider),
                    _createElementVNode("div", _hoisted_13, [
                      _createElementVNode("div", _hoisted_14, [
                        _cache[21] || (_cache[21] = _createElementVNode("label", {
                          for: "cv-plexmatch",
                          class: "cv-item-title cv-setting-label"
                        }, "生成 .plexmatch", -1)),
                        _cache[22] || (_cache[22] = _createElementVNode("div", { class: "cv-desc mt-1" }, " 剧集整理后在剧的文件夹写入 .plexmatch，帮 Plex 准确识别。打开后可关掉旧的「PlexMatch」插件 ", -1)),
                        _createElementVNode("div", _hoisted_15, [
                          _createVNode(_component_VBtn, {
                            color: "default",
                            size: "small",
                            variant: "tonal",
                            loading: backfillingPlexmatch.value,
                            onClick: handleBackfillPlexmatch
                          }, {
                            default: _withCtx(() => [..._cache[20] || (_cache[20] = [
                              _createTextVNode(" 按整理记录补全一次 ", -1)
                            ])]),
                            _: 1
                          }, 8, ["loading"])
                        ])
                      ]),
                      _createVNode(_component_VSwitch, {
                        id: "cv-plexmatch",
                        modelValue: draft.plexmatchEnabled,
                        "onUpdate:modelValue": _cache[3] || (_cache[3] = ($event) => draft.plexmatchEnabled = $event),
                        color: "primary",
                        "hide-details": ""
                      }, null, 8, ["modelValue"])
                    ])
                  ])
                ]),
                _: 1
              }, 8, ["variant", "class"])
            ]),
            _createElementVNode("section", _hoisted_16, [
              _cache[50] || (_cache[50] = _createElementVNode("div", { class: "cv-group-head" }, [
                _createElementVNode("span", { class: "cv-group-title cv-canvas-pill" }, "清理与空间释放"),
                _createElementVNode("span", { class: "cv-meta cv-canvas-note" }, "开启后会按规则自动删除源文件、种子或网盘视频")
              ], -1)),
              _createVNode(_component_VCard, {
                variant: cardVariant.value,
                class: _normalizeClass(cardClass.value)
              }, {
                default: _withCtx(() => [
                  _createElementVNode("div", _hoisted_17, [
                    _createElementVNode("div", _hoisted_18, [
                      _cache[24] || (_cache[24] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                        _createElementVNode("div", { class: "cv-setting-title-row" }, [
                          _createElementVNode("label", {
                            for: "cv-linked-cleanup",
                            class: "cv-item-title cv-setting-label"
                          }, "联动清理"),
                          _createElementVNode("span", { class: "cv-danger-tag" }, "会删文件")
                        ]),
                        _createElementVNode("div", { class: "cv-desc mt-1" }, "Plex 删片后自动清理本地源文件、关联种子和整理记录，删除后无法恢复")
                      ], -1)),
                      _createVNode(_component_VSwitch, {
                        id: "cv-linked-cleanup",
                        modelValue: draft.linkedCleanupEnabled,
                        "onUpdate:modelValue": _cache[4] || (_cache[4] = ($event) => draft.linkedCleanupEnabled = $event),
                        color: "primary",
                        "hide-details": ""
                      }, null, 8, ["modelValue"])
                    ]),
                    _createVNode(_component_VDivider),
                    _createElementVNode("div", _hoisted_19, [
                      _cache[25] || (_cache[25] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                        _createElementVNode("div", { class: "cv-setting-title-row" }, [
                          _createElementVNode("label", {
                            for: "cv-delete-cloud",
                            class: "cv-item-title cv-setting-label"
                          }, "删除网盘文件"),
                          _createElementVNode("span", { class: "cv-danger-tag" }, "会删文件")
                        ]),
                        _createElementVNode("div", { class: "cv-desc mt-1" }, " 在 Plex 里删掉 STRM 版本时，删除网盘里对应的视频。在 MoviePilot 里删掉网盘文件时，移除 Plex 里对应的 STRM。删除后无法恢复 ")
                      ], -1)),
                      _createVNode(_component_VSwitch, {
                        id: "cv-delete-cloud",
                        modelValue: draft.cloudDeleteEnabled,
                        "onUpdate:modelValue": _cache[5] || (_cache[5] = ($event) => draft.cloudDeleteEnabled = $event),
                        color: "primary",
                        "hide-details": ""
                      }, null, 8, ["modelValue"])
                    ]),
                    _createVNode(_component_VExpandTransition, null, {
                      default: _withCtx(() => [
                        _withDirectives(_createElementVNode("div", _hoisted_20, [
                          _createVNode(_component_VDivider),
                          _createElementVNode("div", _hoisted_21, [
                            _cache[36] || (_cache[36] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                              _createElementVNode("div", { class: "cv-item-title" }, "网盘目录对应"),
                              _createElementVNode("div", { class: "cv-desc mt-1" }, " 想在 MoviePilot 删网盘文件时顺带清掉 STRM（网盘播放链接文件），或它不是由 MoviePilot 生成的，需要配。只在 Plex 里删、且文件是 MoviePilot 直接整理到网盘的，不用配 ")
                            ], -1)),
                            loadingCloudCandidates.value && !cloudCandidatesLoaded.value ? (_openBlock(), _createBlock(_component_VSkeletonLoader, {
                              key: 0,
                              type: "list-item"
                            })) : (_openBlock(), _createElementBlock(_Fragment, { key: 1 }, [
                              cloudLoadError.value || cloudCandidates.value.plex_error || cloudCandidates.value.cloud_error ? (_openBlock(), _createBlock(_component_VAlert, {
                                key: 0,
                                type: "warning",
                                variant: "tonal",
                                density: "compact",
                                class: "text-body-2"
                              }, {
                                default: _withCtx(() => [
                                  _createTextVNode(_toDisplayString(cloudLoadError.value || cloudCandidates.value.plex_error || cloudCandidates.value.cloud_error), 1)
                                ]),
                                _: 1
                              })) : _createCommentVNode("", true),
                              cloudRows.value.length > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_22, [
                                (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(cloudRows.value, (row, rowIdx) => {
                                  return _openBlock(), _createElementBlock("div", {
                                    key: row.rowId,
                                    class: "cv-mapping-row"
                                  }, [
                                    _createElementVNode("div", _hoisted_23, [
                                      _createElementVNode("span", _hoisted_24, "对应 " + _toDisplayString(rowIdx + 1) + " · Plex → 网盘", 1),
                                      _createVNode(_component_VBtn, {
                                        "aria-label": "移除这条目录对应",
                                        color: "default",
                                        icon: "",
                                        size: "x-small",
                                        variant: "text",
                                        onClick: ($event) => removeCloudMappingRow(row.rowId)
                                      }, {
                                        default: _withCtx(() => [
                                          _createVNode(_component_VIcon, {
                                            icon: "mdi-close",
                                            size: "17"
                                          })
                                        ]),
                                        _: 1
                                      }, 8, ["onClick"])
                                    ]),
                                    _createElementVNode("div", _hoisted_25, [
                                      _cache[27] || (_cache[27] = _createElementVNode("span", { class: "cv-mapping-field-label" }, "Plex STRM 目录", -1)),
                                      _createVNode(_component_VSelect, {
                                        "model-value": plexRowSelectValue(row),
                                        items: buildPlexOptionsForRow(row),
                                        loading: row.loadingPlexSubdirs,
                                        "item-title": "title",
                                        "item-value": "value",
                                        "aria-label": "Plex STRM 目录",
                                        color: "primary",
                                        density: "compact",
                                        "hide-details": "",
                                        "no-data-text": "未检测到 Plex 媒体库目录",
                                        placeholder: "选择 Plex 的 STRM 目录",
                                        variant: "outlined",
                                        "onUpdate:modelValue": (val) => handleSelectPlexPath(row, String(val || ""))
                                      }, null, 8, ["model-value", "items", "loading", "onUpdate:modelValue"]),
                                      canStepUpPlex(row) ? (_openBlock(), _createElementBlock("div", _hoisted_26, [
                                        _createVNode(_component_VBtn, {
                                          color: "default",
                                          size: "x-small",
                                          variant: "tonal",
                                          "prepend-icon": "mdi-arrow-u-left-top",
                                          onClick: ($event) => stepUpPlexPath(row)
                                        }, {
                                          default: _withCtx(() => [..._cache[26] || (_cache[26] = [
                                            _createTextVNode(" 返回上一级 Plex 目录 ", -1)
                                          ])]),
                                          _: 1
                                        }, 8, ["onClick"])
                                      ])) : _createCommentVNode("", true)
                                    ]),
                                    _createVNode(_component_VIcon, {
                                      icon: "mdi-swap-horizontal",
                                      size: "18",
                                      class: "cv-mapping-arrow text-medium-emphasis",
                                      "aria-hidden": "true"
                                    }),
                                    _createElementVNode("div", _hoisted_27, [
                                      _createElementVNode("div", _hoisted_28, [
                                        _cache[28] || (_cache[28] = _createElementVNode("span", { class: "cv-mapping-field-label" }, "网盘存储", -1)),
                                        _createVNode(_component_VSelect, {
                                          "model-value": row.storage,
                                          items: cloudCandidates.value.storages,
                                          "item-title": "name",
                                          "item-value": "id",
                                          "aria-label": "网盘存储",
                                          color: "primary",
                                          density: "compact",
                                          "hide-details": "",
                                          "no-data-text": "未配置非本地网盘存储",
                                          placeholder: "选择网盘存储",
                                          variant: "outlined",
                                          class: "cv-storage-select",
                                          "onUpdate:modelValue": (val) => handleSelectStorage(row, String(val || ""))
                                        }, null, 8, ["model-value", "items", "onUpdate:modelValue"])
                                      ]),
                                      _createElementVNode("div", _hoisted_29, [
                                        _cache[30] || (_cache[30] = _createElementVNode("span", { class: "cv-mapping-field-label" }, "网盘对应目录", -1)),
                                        _createVNode(_component_VSelect, {
                                          "model-value": row.cloudPrefix,
                                          items: buildCloudDirOptionsForRow(row),
                                          disabled: !row.storage,
                                          loading: row.loadingCloudDirs,
                                          "item-title": "title",
                                          "item-value": "value",
                                          "aria-label": "网盘对应目录",
                                          color: "primary",
                                          density: "compact",
                                          "hide-details": "",
                                          "no-data-text": "该目录下没有子文件夹",
                                          placeholder: "选择网盘目录",
                                          variant: "outlined",
                                          "onUpdate:modelValue": (val) => handleSelectCloudPrefix(row, String(val || "/"))
                                        }, null, 8, ["model-value", "items", "disabled", "loading", "onUpdate:modelValue"]),
                                        row.cloudPrefix && row.cloudPrefix !== "/" ? (_openBlock(), _createElementBlock("div", _hoisted_30, [
                                          _createVNode(_component_VBtn, {
                                            color: "default",
                                            size: "x-small",
                                            variant: "tonal",
                                            "prepend-icon": "mdi-arrow-u-left-top",
                                            onClick: ($event) => stepUpCloudPrefix(row)
                                          }, {
                                            default: _withCtx(() => [..._cache[29] || (_cache[29] = [
                                              _createTextVNode(" 返回上一级网盘目录 ", -1)
                                            ])]),
                                            _: 1
                                          }, 8, ["onClick"])
                                        ])) : _createCommentVNode("", true)
                                      ])
                                    ]),
                                    _createVNode(_component_VBtn, {
                                      "aria-label": "移除这条目录对应",
                                      color: "default",
                                      icon: "",
                                      size: "small",
                                      variant: "text",
                                      class: "cv-mapping-remove",
                                      onClick: ($event) => removeCloudMappingRow(row.rowId)
                                    }, {
                                      default: _withCtx(() => [
                                        _createVNode(_component_VIcon, {
                                          icon: "mdi-close",
                                          size: "18"
                                        })
                                      ]),
                                      _: 1
                                    }, 8, ["onClick"])
                                  ]);
                                }), 128))
                              ])) : (_openBlock(), _createElementBlock("div", _hoisted_31, "当前没有配置目录对应，MoviePilot 直接整理到网盘的作品会自动匹配")),
                              _createElementVNode("div", _hoisted_32, [
                                _createVNode(_component_VBtn, {
                                  color: "default",
                                  size: "small",
                                  variant: "tonal",
                                  disabled: cloudCandidates.value.plex_roots.length === 0 && cloudCandidates.value.storages.length === 0,
                                  onClick: addCloudMappingRow
                                }, {
                                  default: _withCtx(() => [
                                    _createVNode(_component_VIcon, {
                                      icon: "mdi-plus",
                                      size: "16",
                                      start: ""
                                    }),
                                    _cache[31] || (_cache[31] = _createTextVNode(" 添加对应 ", -1))
                                  ]),
                                  _: 1
                                }, 8, ["disabled"]),
                                cloudRows.value.length > 0 ? (_openBlock(), _createBlock(_component_VBtn, {
                                  key: 0,
                                  color: "primary",
                                  size: "small",
                                  variant: needsCloudPreviewReview.value ? "flat" : "tonal",
                                  loading: previewingCloud.value,
                                  onClick: runCloudMappingPreview
                                }, {
                                  default: _withCtx(() => [
                                    _createTextVNode(_toDisplayString(cloudPreviews.value ? "重新试算" : "试算对应结果"), 1)
                                  ]),
                                  _: 1
                                }, 8, ["variant", "loading"])) : _createCommentVNode("", true),
                                needsCloudPreviewReview.value ? (_openBlock(), _createElementBlock("span", _hoisted_33, "改动后先试算核对，看过结果再保存")) : cloudPreviews.value ? (_openBlock(), _createElementBlock("span", _hoisted_34, "已试算，确认路径对得上即可保存")) : _createCommentVNode("", true)
                              ]),
                              _createVNode(_component_VExpandTransition, null, {
                                default: _withCtx(() => [
                                  cloudPreviews.value && cloudPreviews.value.length > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_35, [
                                    _cache[35] || (_cache[35] = _createElementVNode("div", { class: "cv-group-title mb-2" }, "试算结果", -1)),
                                    _createElementVNode("div", _hoisted_36, [
                                      (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(cloudPreviews.value, (group, gIdx) => {
                                        return _openBlock(), _createElementBlock("div", {
                                          key: `${group.plex_prefix}-${group.storage}-${group.cloud_prefix}`,
                                          class: "cv-preview-group"
                                        }, [
                                          gIdx > 0 ? (_openBlock(), _createBlock(_component_VDivider, {
                                            key: 0,
                                            class: "mb-3"
                                          })) : _createCommentVNode("", true),
                                          _createElementVNode("div", _hoisted_37, [
                                            _createElementVNode("span", _hoisted_38, _toDisplayString(group.plex_prefix) + " → " + _toDisplayString(group.storage_name || group.storage) + " " + _toDisplayString(group.cloud_prefix), 1),
                                            _createVNode(_component_VChip, {
                                              size: "x-small",
                                              variant: "tonal",
                                              color: group.matched_count > 0 ? "success" : "warning",
                                              class: "cv-num cv-no-shrink"
                                            }, {
                                              default: _withCtx(() => [
                                                _createTextVNode(" 抽查 " + _toDisplayString(group.sample_count) + " 部 · 对上 " + _toDisplayString(group.matched_count) + " 部 ", 1)
                                              ]),
                                              _: 2
                                            }, 1032, ["color"])
                                          ]),
                                          group.plex_error ? (_openBlock(), _createElementBlock("div", _hoisted_39, _toDisplayString(group.plex_error), 1)) : group.items.length === 0 ? (_openBlock(), _createElementBlock("div", _hoisted_40, " 这个 Plex 目录里暂时没有找到 STRM 文件，请确认选对了 STRM 目录 ")) : (_openBlock(), _createElementBlock("ul", _hoisted_41, [
                                            (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(group.items, (sample, sIdx) => {
                                              return _openBlock(), _createElementBlock("li", {
                                                key: sIdx,
                                                class: "cv-preview-item"
                                              }, [
                                                _createElementVNode("div", _hoisted_42, [
                                                  _createVNode(_component_VIcon, {
                                                    icon: previewStatusIcon(sample.status).icon,
                                                    color: previewStatusIcon(sample.status).color,
                                                    size: "16",
                                                    class: "cv-no-shrink"
                                                  }, null, 8, ["icon", "color"]),
                                                  _createElementVNode("span", _hoisted_43, _toDisplayString(formatPreviewSampleMessage(sample)), 1),
                                                  sample.matched_size ? (_openBlock(), _createElementBlock("span", _hoisted_44, _toDisplayString(_unref(formatBytes)(sample.matched_size)), 1)) : _createCommentVNode("", true)
                                                ]),
                                                _createElementVNode("div", _hoisted_45, [
                                                  _createElementVNode("div", _hoisted_46, [
                                                    _cache[33] || (_cache[33] = _createElementVNode("span", { class: "cv-path-badge" }, "Plex", -1)),
                                                    (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(_unref(splitBreakablePath)(sample.plex_path), (part, pIdx) => {
                                                      return _openBlock(), _createElementBlock(_Fragment, { key: pIdx }, [
                                                        _createTextVNode(_toDisplayString(part), 1),
                                                        _cache[32] || (_cache[32] = _createElementVNode("wbr", null, null, -1))
                                                      ], 64);
                                                    }), 128))
                                                  ]),
                                                  _createElementVNode("div", _hoisted_47, [
                                                    _createElementVNode("span", _hoisted_48, _toDisplayString(sample.status === "missing" ? "查找路径" : "网盘"), 1),
                                                    (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(_unref(splitBreakablePath)(
                                                      sample.matched_path || sample.mapped_cloud_path
                                                    ), (part, pIdx) => {
                                                      return _openBlock(), _createElementBlock(_Fragment, { key: pIdx }, [
                                                        _createTextVNode(_toDisplayString(part), 1),
                                                        _cache[34] || (_cache[34] = _createElementVNode("wbr", null, null, -1))
                                                      ], 64);
                                                    }), 128))
                                                  ])
                                                ])
                                              ]);
                                            }), 128))
                                          ]))
                                        ]);
                                      }), 128))
                                    ])
                                  ])) : _createCommentVNode("", true)
                                ]),
                                _: 1
                              })
                            ], 64))
                          ])
                        ], 512), [
                          [_vShow, showCloudDirMapping.value]
                        ])
                      ]),
                      _: 1
                    }),
                    _createVNode(_component_VDivider),
                    _createElementVNode("div", _hoisted_49, [
                      _cache[37] || (_cache[37] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                        _createElementVNode("div", { class: "cv-setting-title-row" }, [
                          _createElementVNode("label", {
                            for: "cv-release-local",
                            class: "cv-item-title cv-setting-label"
                          }, "释放本地"),
                          _createElementVNode("span", { class: "cv-danger-tag" }, "会删文件")
                        ]),
                        _createElementVNode("div", { class: "cv-desc mt-1" }, " 只处理同时有本地和网盘版本的作品。网盘版本能播、做种满设定天数后，自动删除本地文件和种子腾出空间，删除后无法恢复，播放记录保留 ")
                      ], -1)),
                      _createVNode(_component_VSwitch, {
                        id: "cv-release-local",
                        modelValue: draft.releaseLocalEnabled,
                        "onUpdate:modelValue": _cache[6] || (_cache[6] = ($event) => draft.releaseLocalEnabled = $event),
                        color: "primary",
                        "hide-details": ""
                      }, null, 8, ["modelValue"])
                    ]),
                    _createVNode(_component_VExpandTransition, null, {
                      default: _withCtx(() => [
                        _withDirectives(_createElementVNode("div", _hoisted_50, [
                          _createVNode(_component_VDivider),
                          _createElementVNode("div", _hoisted_51, [
                            _createElementVNode("div", _hoisted_52, [
                              _cache[39] || (_cache[39] = _createElementVNode("label", {
                                for: "cv-min-seed-days",
                                class: "cv-item-title cv-setting-label"
                              }, "最少做种天数", -1)),
                              _cache[40] || (_cache[40] = _createElementVNode("div", { class: "cv-desc mt-1" }, "满足这个天数且网盘版本可播放时才会释放本地，默认 7 天", -1)),
                              releaseMinDaysMismatch.value ? (_openBlock(), _createElementBlock("div", _hoisted_53, [
                                _createVNode(_component_VBtn, {
                                  color: "primary",
                                  size: "small",
                                  variant: "tonal",
                                  loading: refreshingSeedDays.value,
                                  onClick: saveDaysAndReloadPreview
                                }, {
                                  default: _withCtx(() => [..._cache[38] || (_cache[38] = [
                                    _createTextVNode(" 按新天数刷新清单 ", -1)
                                  ])]),
                                  _: 1
                                }, 8, ["loading"])
                              ])) : _createCommentVNode("", true)
                            ]),
                            _createVNode(_component_VTextField, {
                              id: "cv-min-seed-days",
                              modelValue: draft.releaseLocalMinDays,
                              "onUpdate:modelValue": _cache[7] || (_cache[7] = ($event) => draft.releaseLocalMinDays = $event),
                              modelModifiers: { number: true },
                              class: "cv-days-input cv-num",
                              color: "primary",
                              density: "compact",
                              "hide-details": "",
                              max: "365",
                              min: "0",
                              suffix: "天",
                              type: "number",
                              variant: "outlined",
                              onBlur: normalizeSeedDaysInput
                            }, null, 8, ["modelValue"])
                          ]),
                          _createVNode(_component_VDivider),
                          loadingReleasePreview.value && !releasePreview.value ? (_openBlock(), _createElementBlock("div", _hoisted_54, [
                            _createVNode(_component_VSkeletonLoader, { type: "list-item-two-line" })
                          ])) : releasePreview.value && !releaseConfirmed.value || showReleaseChecklist.value ? (_openBlock(), _createElementBlock("div", _hoisted_55, [
                            _createElementVNode("div", _hoisted_56, [
                              _createElementVNode("div", _hoisted_57, [
                                _createElementVNode("div", _hoisted_58, _toDisplayString(releaseConfirmed.value ? "待释放清单" : "首次释放清单"), 1),
                                _createElementVNode("div", _hoisted_59, _toDisplayString(releaseConfirmed.value ? "当前符合条件、将在后续轮次自动释放的作品，不想释放的可以点「保留本地」" : "第一次打开先核对即将释放的作品，不想释放的可以点「保留本地」。确认后 Cirvel 每小时检查一次，最晚一小时内开始执行"), 1)
                              ]),
                              releasePreview.value ? (_openBlock(), _createBlock(_component_VChip, {
                                key: 0,
                                color: "primary",
                                size: "small",
                                variant: "tonal",
                                class: "cv-num cv-no-shrink"
                              }, {
                                default: _withCtx(() => [
                                  _createTextVNode(_toDisplayString(activeReleaseItems.value.length) + " 部 · 腾出 " + _toDisplayString(totalReleaseSpaceLabel.value), 1)
                                ]),
                                _: 1
                              })) : _createCommentVNode("", true)
                            ]),
                            _createElementVNode("div", _hoisted_60, [
                              loadingReleasePreview.value ? (_openBlock(), _createBlock(_component_VSkeletonLoader, {
                                key: 0,
                                type: "list-item-two-line@3"
                              })) : releasePreviewError.value ? (_openBlock(), _createElementBlock("div", _hoisted_61, [
                                _createElementVNode("span", _hoisted_62, _toDisplayString(releasePreviewError.value), 1),
                                _createVNode(_component_VBtn, {
                                  color: "primary",
                                  size: "small",
                                  variant: "tonal",
                                  onClick: _cache[8] || (_cache[8] = ($event) => loadReleasePreviewData(true))
                                }, {
                                  default: _withCtx(() => [..._cache[41] || (_cache[41] = [
                                    _createTextVNode(" 重试 ", -1)
                                  ])]),
                                  _: 1
                                })
                              ])) : activeReleaseItems.value.length > 0 ? (_openBlock(), _createBlock(_component_VVirtualScroll, {
                                key: 2,
                                items: activeReleaseItems.value,
                                "item-height": 58,
                                "max-height": "380",
                                class: "cv-release-list"
                              }, {
                                default: _withCtx(({ item, index }) => [
                                  _createElementVNode("div", {
                                    class: _normalizeClass(["cv-release-row", { "cv-release-row--bordered": index > 0 }])
                                  }, [
                                    _createElementVNode("div", _hoisted_63, [
                                      _createElementVNode("div", _hoisted_64, [
                                        _createElementVNode("span", _hoisted_65, _toDisplayString(item.title), 1),
                                        formatReleaseSubtitle(item) ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                                          _cache[42] || (_cache[42] = _createTextVNode(_toDisplayString(" "), -1)),
                                          _createElementVNode("span", _hoisted_66, _toDisplayString(formatReleaseSubtitle(item)), 1)
                                        ], 64)) : _createCommentVNode("", true)
                                      ]),
                                      formatReleaseDaysMeta(item) ? (_openBlock(), _createElementBlock("div", _hoisted_67, _toDisplayString(formatReleaseDaysMeta(item)), 1)) : _createCommentVNode("", true)
                                    ]),
                                    _createElementVNode("div", _hoisted_68, [
                                      _createElementVNode("span", _hoisted_69, _toDisplayString(_unref(formatBytes)(item.estimated_freed_bytes)), 1),
                                      _createElementVNode("button", {
                                        type: "button",
                                        class: "cv-release-remove-btn",
                                        onClick: ($event) => excludeReleaseItem(item.group_id)
                                      }, " 保留本地 ", 8, _hoisted_70)
                                    ])
                                  ], 2)
                                ]),
                                _: 1
                              }, 8, ["items"])) : (_openBlock(), _createElementBlock("div", _hoisted_71, " 当前没有立即释放的作品，确认后会在后续作品做种满 " + _toDisplayString(draft.releaseLocalMinDays) + " 天时自动执行 ", 1))
                            ]),
                            releasePreview.value?.skipped_notes && releasePreview.value.skipped_notes.length > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_72, _toDisplayString(releasePreview.value.skipped_notes.join(" · ")), 1)) : _createCommentVNode("", true),
                            _createElementVNode("div", _hoisted_73, [
                              _createElementVNode("div", _hoisted_74, [
                                _createElementVNode("span", _hoisted_75, _toDisplayString(releaseConfirmed.value ? "已在自动执行中" : "未确认前不会自动删除本地文件"), 1),
                                excludedReleaseCount.value > 0 ? (_openBlock(), _createBlock(_component_VBtn, {
                                  key: 0,
                                  color: "default",
                                  size: "small",
                                  variant: "text",
                                  onClick: restoreExcludedReleaseItems
                                }, {
                                  default: _withCtx(() => [
                                    _createTextVNode(" 恢复已保留本地的 " + _toDisplayString(excludedReleaseCount.value) + " 项 ", 1)
                                  ]),
                                  _: 1
                                })) : _createCommentVNode("", true)
                              ]),
                              _createElementVNode("div", _hoisted_76, [
                                releaseConfirmed.value ? (_openBlock(), _createBlock(_component_VBtn, {
                                  key: 0,
                                  color: "default",
                                  size: "small",
                                  variant: "text",
                                  onClick: closeReleaseChecklist
                                }, {
                                  default: _withCtx(() => [..._cache[43] || (_cache[43] = [
                                    _createTextVNode(" 收起 ", -1)
                                  ])]),
                                  _: 1
                                })) : _createCommentVNode("", true),
                                _createVNode(_component_VBtn, {
                                  color: "primary",
                                  size: "small",
                                  variant: "flat",
                                  loading: confirmingRelease.value,
                                  disabled: loadingReleasePreview.value || Boolean(releasePreviewError.value),
                                  onClick: confirmEnableReleaseLocal
                                }, {
                                  default: _withCtx(() => [
                                    _createTextVNode(_toDisplayString(releaseConfirmed.value ? "确认更新清单" : "确认并开始自动释放"), 1)
                                  ]),
                                  _: 1
                                }, 8, ["loading", "disabled"])
                              ])
                            ])
                          ])) : (_openBlock(), _createElementBlock("div", _hoisted_77, [
                            _createElementVNode("div", _hoisted_78, [
                              _cache[44] || (_cache[44] = _createElementVNode("div", { class: "cv-item-title" }, "已开始自动释放", -1)),
                              _createElementVNode("div", _hoisted_79, " 符合条件的作品会在做种满 " + _toDisplayString(draft.releaseLocalMinDays) + " 天后自动释放本地，Cirvel 每小时检查一次 ", 1)
                            ]),
                            _createVNode(_component_VBtn, {
                              color: "default",
                              size: "small",
                              variant: "tonal",
                              onClick: openReleaseChecklist
                            }, {
                              default: _withCtx(() => [..._cache[45] || (_cache[45] = [
                                _createTextVNode("重新核对", -1)
                              ])]),
                              _: 1
                            })
                          ])),
                          keptLocalCount.value > 0 ? (_openBlock(), _createElementBlock(_Fragment, { key: 3 }, [
                            _createVNode(_component_VDivider),
                            _createElementVNode("div", _hoisted_80, [
                              _createElementVNode("div", _hoisted_81, [
                                _createElementVNode("div", _hoisted_82, "已保留本地 " + _toDisplayString(keptLocalCount.value) + " 部", 1),
                                _cache[46] || (_cache[46] = _createElementVNode("div", { class: "cv-desc mt-1" }, " 这些作品当前受保护不会自动释放，重新允许后将在下轮检查进入自动删除候选 ", -1))
                              ]),
                              _createVNode(_component_VBtn, {
                                color: "warning",
                                size: "small",
                                variant: "tonal",
                                loading: restoringKeptLocal.value,
                                onClick: handleRestoreKeptLocal
                              }, {
                                default: _withCtx(() => [..._cache[47] || (_cache[47] = [
                                  _createTextVNode(" 重新允许释放 ", -1)
                                ])]),
                                _: 1
                              }, 8, ["loading"])
                            ])
                          ], 64)) : _createCommentVNode("", true)
                        ], 512), [
                          [_vShow, draft.releaseLocalEnabled]
                        ])
                      ]),
                      _: 1
                    }),
                    _createVNode(_component_VExpandTransition, null, {
                      default: _withCtx(() => [
                        _withDirectives(_createElementVNode("div", null, [
                          _createVNode(_component_VDivider),
                          _createElementVNode("div", _hoisted_83, [
                            _cache[49] || (_cache[49] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                              _createElementVNode("label", {
                                for: "cv-protected-tags",
                                class: "cv-item-title cv-setting-label"
                              }, "保护标签"),
                              _createElementVNode("div", { class: "cv-desc mt-1" }, " 联动清理和释放本地都会跳过带有这些标签的种子与源文件，留空表示不设保护 ")
                            ], -1)),
                            draft.protectedTags.length > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_84, [
                              (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(draft.protectedTags, (tag) => {
                                return _openBlock(), _createBlock(_component_VChip, {
                                  key: tag,
                                  color: "primary",
                                  size: "small",
                                  variant: "tonal",
                                  closable: "",
                                  "onClick:close": ($event) => removeTag(tag)
                                }, {
                                  default: _withCtx(() => [
                                    _createTextVNode(_toDisplayString(tag), 1)
                                  ]),
                                  _: 2
                                }, 1032, ["onClick:close"]);
                              }), 128))
                            ])) : _createCommentVNode("", true),
                            _createElementVNode("div", _hoisted_85, [
                              _createVNode(_component_VTextField, {
                                id: "cv-protected-tags",
                                modelValue: tagInput.value,
                                "onUpdate:modelValue": _cache[9] || (_cache[9] = ($event) => tagInput.value = $event),
                                color: "primary",
                                density: "compact",
                                "hide-details": "",
                                placeholder: "输入标签后按回车添加，例如 H&R、保种",
                                variant: "outlined",
                                onKeydown: _withKeys(_withModifiers(addTagsFromInput, ["prevent"]), ["enter"]),
                                onBlur: addTagsFromInput
                              }, null, 8, ["modelValue", "onKeydown"]),
                              tagInput.value.trim() ? (_openBlock(), _createBlock(_component_VBtn, {
                                key: 0,
                                color: "primary",
                                size: "small",
                                variant: "tonal",
                                onClick: addTagsFromInput
                              }, {
                                default: _withCtx(() => [..._cache[48] || (_cache[48] = [
                                  _createTextVNode(" 添加 ", -1)
                                ])]),
                                _: 1
                              })) : _createCommentVNode("", true)
                            ])
                          ])
                        ], 512), [
                          [_vShow, showProtectedTags.value]
                        ])
                      ]),
                      _: 1
                    })
                  ])
                ]),
                _: 1
              }, 8, ["variant", "class"])
            ]),
            _createElementVNode("section", _hoisted_86, [
              _cache[56] || (_cache[56] = _createElementVNode("div", { class: "cv-group-head" }, [
                _createElementVNode("span", { class: "cv-group-title cv-canvas-pill" }, "用 MoviePilot 发通知"),
                _createElementVNode("span", { class: "cv-meta cv-canvas-note" }, "与 Cirvel 面板通知各自独立")
              ], -1)),
              _createVNode(_component_VCard, {
                variant: cardVariant.value,
                class: _normalizeClass(cardClass.value)
              }, {
                default: _withCtx(() => [
                  _createElementVNode("div", _hoisted_87, [
                    _createElementVNode("div", _hoisted_88, [
                      _cache[51] || (_cache[51] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                        _createElementVNode("label", {
                          for: "cv-notify-library",
                          class: "cv-item-title cv-setting-label"
                        }, "入库通知"),
                        _createElementVNode("div", { class: "cv-desc mt-1" }, " 电影和剧集入库就绪时经 MoviePilot 发通知，同一季多集自动合并。两边都开会收到两条，装了同类插件可关掉其中一个 ")
                      ], -1)),
                      _createVNode(_component_VSwitch, {
                        id: "cv-notify-library",
                        modelValue: draft.ingestNotifyEnabled,
                        "onUpdate:modelValue": _cache[10] || (_cache[10] = ($event) => draft.ingestNotifyEnabled = $event),
                        color: "primary",
                        "hide-details": ""
                      }, null, 8, ["modelValue"])
                    ]),
                    _createVNode(_component_VDivider),
                    _createElementVNode("div", _hoisted_89, [
                      _cache[52] || (_cache[52] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                        _createElementVNode("label", {
                          for: "cv-notify-play",
                          class: "cv-item-title cv-setting-label"
                        }, "播放通知"),
                        _createElementVNode("div", { class: "cv-desc mt-1" }, " 有人在 Plex 开始或停止播放时经 MoviePilot 发通知，媒体库、播放范围与排除人员共用 Cirvel 里的筛选 ")
                      ], -1)),
                      _createVNode(_component_VSwitch, {
                        id: "cv-notify-play",
                        modelValue: draft.playNotifyEnabled,
                        "onUpdate:modelValue": _cache[11] || (_cache[11] = ($event) => draft.playNotifyEnabled = $event),
                        color: "primary",
                        "hide-details": ""
                      }, null, 8, ["modelValue"])
                    ]),
                    _createVNode(_component_VDivider),
                    _createElementVNode("div", _hoisted_90, [
                      _cache[53] || (_cache[53] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                        _createElementVNode("label", {
                          for: "cv-notify-alert",
                          class: "cv-item-title cv-setting-label"
                        }, "故障通知"),
                        _createElementVNode("div", { class: "cv-desc mt-1" }, "网盘持续受限或媒体库目录读不到时经 MoviePilot 发通知")
                      ], -1)),
                      _createVNode(_component_VSwitch, {
                        id: "cv-notify-alert",
                        modelValue: draft.alertNotifyEnabled,
                        "onUpdate:modelValue": _cache[12] || (_cache[12] = ($event) => draft.alertNotifyEnabled = $event),
                        color: "primary",
                        "hide-details": ""
                      }, null, 8, ["modelValue"])
                    ]),
                    _createVNode(_component_VDivider),
                    _createElementVNode("div", _hoisted_91, [
                      _createElementVNode("div", _hoisted_92, [
                        _cache[54] || (_cache[54] = _createElementVNode("div", { class: "cv-desc" }, "向当前已配置的 MoviePilot 通知渠道发一条示例入库通知", -1)),
                        testNotifyError.value ? (_openBlock(), _createBlock(_component_VAlert, {
                          key: 0,
                          type: "error",
                          variant: "tonal",
                          density: "compact",
                          closable: "",
                          class: "text-body-2 mt-2",
                          "onClick:close": _cache[13] || (_cache[13] = ($event) => testNotifyError.value = null)
                        }, {
                          default: _withCtx(() => [
                            _createTextVNode(_toDisplayString(testNotifyError.value), 1)
                          ]),
                          _: 1
                        })) : _createCommentVNode("", true)
                      ]),
                      _createVNode(_component_VBtn, {
                        color: "primary",
                        size: "small",
                        variant: "tonal",
                        loading: sendingTestNotify.value,
                        onClick: handleSendTestNotification
                      }, {
                        default: _withCtx(() => [
                          _createVNode(_component_VIcon, {
                            icon: "mdi-bell-ring-outline",
                            size: "16",
                            start: ""
                          }),
                          _cache[55] || (_cache[55] = _createTextVNode(" 发一条测试 ", -1))
                        ]),
                        _: 1
                      }, 8, ["loading"])
                    ])
                  ])
                ]),
                _: 1
              }, 8, ["variant", "class"])
            ])
          ], 2),
          _createElementVNode("section", _hoisted_93, [
            _cache[59] || (_cache[59] = _createElementVNode("div", { class: "cv-group-head" }, [
              _createElementVNode("span", { class: "cv-group-title cv-canvas-pill" }, "连接密钥")
            ], -1)),
            _createVNode(_component_VCard, {
              variant: cardVariant.value,
              class: _normalizeClass(cardClass.value)
            }, {
              default: _withCtx(() => [
                _createElementVNode("div", _hoisted_94, [
                  _createElementVNode("div", _hoisted_95, [
                    _cache[58] || (_cache[58] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                      _createElementVNode("div", { class: "cv-item-title" }, "插件密钥"),
                      _createElementVNode("div", { class: "cv-desc mt-1" }, "填进 Cirvel 的 MoviePilot 页面建立连接，换新后旧密钥立即失效")
                    ], -1)),
                    _createElementVNode("div", _hoisted_96, [
                      _createElementVNode("code", _hoisted_97, _toDisplayString(displayKey.value), 1),
                      _createElementVNode("div", _hoisted_98, [
                        _createVNode(_component_VBtn, {
                          color: "default",
                          size: "small",
                          variant: "text",
                          disabled: !draft.pluginKey,
                          onClick: _cache[14] || (_cache[14] = ($event) => showKey.value = !showKey.value)
                        }, {
                          default: _withCtx(() => [
                            _createVNode(_component_VIcon, {
                              icon: showKey.value ? "mdi-eye-off-outline" : "mdi-eye-outline",
                              size: "16",
                              start: ""
                            }, null, 8, ["icon"]),
                            _createTextVNode(" " + _toDisplayString(showKey.value ? "隐藏" : "显示"), 1)
                          ]),
                          _: 1
                        }, 8, ["disabled"]),
                        _createVNode(_component_VBtn, {
                          color: "primary",
                          size: "small",
                          variant: "tonal",
                          disabled: !draft.pluginKey,
                          onClick: handleCopyKey
                        }, {
                          default: _withCtx(() => [
                            _createVNode(_component_VIcon, {
                              icon: keyCopied.value ? "mdi-check" : "mdi-content-copy",
                              size: "15",
                              start: ""
                            }, null, 8, ["icon"]),
                            _createTextVNode(" " + _toDisplayString(keyCopied.value ? "已复制" : "复制"), 1)
                          ]),
                          _: 1
                        }, 8, ["disabled"]),
                        _createVNode(_component_VBtn, {
                          color: "default",
                          size: "small",
                          variant: "text",
                          loading: rotatingKey.value,
                          onClick: requestRotateKey
                        }, {
                          default: _withCtx(() => [
                            _createVNode(_component_VIcon, {
                              icon: "mdi-refresh",
                              size: "16",
                              start: ""
                            }),
                            _cache[57] || (_cache[57] = _createTextVNode(" 换新 ", -1))
                          ]),
                          _: 1
                        }, 8, ["loading"])
                      ])
                    ])
                  ])
                ])
              ]),
              _: 1
            }, 8, ["variant", "class"])
          ])
        ]))
      ]);
    };
  }
});

const SettingsPanel = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-184ff58a"]]);

export { SettingsPanel as S };
