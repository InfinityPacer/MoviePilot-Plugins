import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { _ as _export_sfc, u as useHostBridge, a as formatBytes, e as ensureSentencePeriod, n as notifyCirvelStatusChanged, j as copyToClipboard, g as createCirvelApi } from './layout-N7zMtpuK.js';
import { n as normalizeConfigDraft, a as cloneConfigDraft, f as formatMaskedKey, s as splitBreakablePath, b as serializeConfigPayload } from './pendingMeta-AGFKJC4v.js';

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
function buildMockDownloaders() {
  return [];
}
function submitMockReleaseLocalConfirm(_payload) {
}

const {defineComponent:_defineComponent$1} = await importShared('vue');

const {resolveComponent:_resolveComponent$1,openBlock:_openBlock$1,createBlock:_createBlock$1,createCommentVNode:_createCommentVNode$1,toDisplayString:_toDisplayString$1,createElementVNode:_createElementVNode$1,normalizeClass:_normalizeClass$1,createTextVNode:_createTextVNode$1,withCtx:_withCtx$1,createVNode:_createVNode$1,createElementBlock:_createElementBlock$1,normalizeStyle:_normalizeStyle,Transition:_Transition} = await importShared('vue');

const _hoisted_1$1 = {
  key: 0,
  class: "cv-savebar__actions"
};
const {computed: computed$1,onBeforeUnmount: onBeforeUnmount$1,onMounted: onMounted$1,ref: ref$1,watch: watch$1} = await importShared('vue');

const _sfc_main$1 = /* @__PURE__ */ _defineComponent$1({
  __name: "CirvelSaveBar",
  props: {
    dirtyCount: {},
    saving: { type: Boolean, default: false },
    blocked: { default: null },
    error: { default: null },
    mode: { default: "page" }
  },
  emits: ["save", "discard"],
  setup(__props, { emit: __emit }) {
    const props = __props;
    const emit = __emit;
    const visible = computed$1(() => props.dirtyCount > 0 || Boolean(props.error));
    const wrapRef = ref$1(null);
    const bottomClearancePx = ref$1(null);
    const keyboardOpen = ref$1(false);
    let measureRaf = 0;
    let resizeObserver = null;
    let rootObserver = null;
    const statusTone = computed$1(() => {
      if (props.error) return "error";
      if (props.saving) return "saving";
      if (props.dirtyCount > 0 && props.blocked) return "blocked";
      return "dirty";
    });
    const statusText = computed$1(() => {
      if (props.error) return props.error;
      if (props.saving) return "正在保存…";
      if (props.dirtyCount > 0 && props.blocked) return props.blocked;
      if (props.dirtyCount > 0) return `${props.dirtyCount} 项修改尚未保存`;
      return "";
    });
    const pageStyle = computed$1(() => {
      if (props.mode !== "page" || keyboardOpen.value || bottomClearancePx.value === null) {
        return {};
      }
      return { "--cv-savebar-bottom": `${bottomClearancePx.value}px` };
    });
    function isElementVisible(el) {
      if (!el || !el.isConnected) return false;
      if (el.getClientRects().length === 0) return false;
      const style = window.getComputedStyle(el);
      return style.display !== "none" && style.visibility !== "hidden" && Number(style.opacity || "1") > 0;
    }
    function measureBottomEnvironment() {
      measureRaf = 0;
      if (typeof window === "undefined" || typeof document === "undefined") return;
      const vv = window.visualViewport;
      keyboardOpen.value = Boolean(vv && window.innerHeight - vv.height > 120);
      if (props.mode !== "page" || keyboardOpen.value) {
        bottomClearancePx.value = null;
        return;
      }
      const vh = window.innerHeight;
      const isCompact = window.innerWidth <= 960;
      let clearance = 16;
      const footerDock = document.querySelector(".footer-nav-container");
      if (isElementVisible(footerDock)) {
        const dockCard = footerDock.querySelector("[data-footer-nav-role], .footer-nav-card") ?? footerDock;
        const rect = dockCard.getBoundingClientRect();
        if (rect.height > 0 && rect.top < vh) {
          clearance = Math.max(clearance, Math.ceil(vh - rect.top) + 10);
        }
      }
      if (isCompact) {
        const floatingCandidates = Array.from(
          document.querySelectorAll(".compact-fab-stack, .agent-assistant-fab")
        );
        for (const el of floatingCandidates) {
          if (!isElementVisible(el)) continue;
          const rect = el.getBoundingClientRect();
          if (rect.height > 0 && rect.bottom >= vh - 96 && vh - rect.top <= 160) {
            clearance = Math.max(clearance, Math.ceil(vh - rect.top) + 10);
          }
        }
      }
      bottomClearancePx.value = clearance > 16 ? clearance : null;
    }
    function scheduleMeasure() {
      if (typeof window === "undefined" || measureRaf) return;
      measureRaf = window.requestAnimationFrame(measureBottomEnvironment);
    }
    function handleFocusIn(event) {
      if (!visible.value || keyboardOpen.value) return;
      const target = event.target;
      if (!(target instanceof HTMLElement)) return;
      if (!target.matches('input, textarea, select, [contenteditable="true"]')) return;
      window.requestAnimationFrame(() => {
        measureBottomEnvironment();
        if (keyboardOpen.value || !wrapRef.value) return;
        const barRect = wrapRef.value.getBoundingClientRect();
        const inputRect = target.getBoundingClientRect();
        const overlap = inputRect.bottom - (barRect.top - 16);
        if (overlap > 0 && barRect.height > 0) {
          const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
          const scrollParent = props.mode === "dialog" ? wrapRef.value.closest(".v-card-text") : null;
          if (scrollParent instanceof HTMLElement) {
            scrollParent.scrollBy({ top: overlap + 16, behavior: reduced ? "auto" : "smooth" });
          } else {
            window.scrollBy({ top: overlap + 16, behavior: reduced ? "auto" : "smooth" });
          }
        }
      });
    }
    onMounted$1(() => {
      if (typeof window === "undefined") return;
      measureBottomEnvironment();
      window.addEventListener("resize", scheduleMeasure, { passive: true });
      window.visualViewport?.addEventListener("resize", scheduleMeasure);
      window.visualViewport?.addEventListener("scroll", scheduleMeasure);
      document.addEventListener("focusin", handleFocusIn, true);
      if (typeof ResizeObserver !== "undefined") {
        resizeObserver = new ResizeObserver(scheduleMeasure);
        const footerDock = document.querySelector(".footer-nav-container");
        if (footerDock) resizeObserver.observe(footerDock);
      }
      if (typeof MutationObserver !== "undefined") {
        rootObserver = new MutationObserver(scheduleMeasure);
        rootObserver.observe(document.documentElement, {
          attributes: true,
          attributeFilter: ["data-theme-customizer-open", "data-agent-assistant-open", "data-native-chrome"]
        });
      }
    });
    onBeforeUnmount$1(() => {
      if (typeof window === "undefined") return;
      if (measureRaf) window.cancelAnimationFrame(measureRaf);
      window.removeEventListener("resize", scheduleMeasure);
      window.visualViewport?.removeEventListener("resize", scheduleMeasure);
      window.visualViewport?.removeEventListener("scroll", scheduleMeasure);
      document.removeEventListener("focusin", handleFocusIn, true);
      resizeObserver?.disconnect();
      rootObserver?.disconnect();
    });
    watch$1(visible, (next) => {
      if (next) scheduleMeasure();
    });
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent$1("VIcon");
      const _component_VBtn = _resolveComponent$1("VBtn");
      return _openBlock$1(), _createBlock$1(_Transition, { name: "cv-savebar-slide" }, {
        default: _withCtx$1(() => [
          visible.value ? (_openBlock$1(), _createElementBlock$1("div", {
            key: 0,
            ref_key: "wrapRef",
            ref: wrapRef,
            class: _normalizeClass$1(["cv-savebar-wrap", {
              "cv-savebar-wrap--page": props.mode === "page",
              "cv-savebar-wrap--dialog": props.mode === "dialog",
              "cv-savebar-wrap--static": keyboardOpen.value
            }]),
            style: _normalizeStyle(pageStyle.value)
          }, [
            _createElementVNode$1("div", {
              class: _normalizeClass$1(["cv-savebar-card", { "cv-savebar-card--dialog": props.mode === "dialog" }]),
              role: "region",
              "aria-label": "保存设置"
            }, [
              _createElementVNode$1("p", {
                class: _normalizeClass$1(["cv-savebar__text cv-num", {
                  "cv-savebar__text--error": statusTone.value === "error",
                  "cv-savebar__text--blocked": statusTone.value === "blocked"
                }]),
                role: "status",
                "aria-live": "polite"
              }, [
                statusTone.value === "error" ? (_openBlock$1(), _createBlock$1(_component_VIcon, {
                  key: 0,
                  icon: "mdi-alert-circle-outline",
                  size: "16",
                  class: "cv-savebar__icon",
                  "aria-hidden": "true"
                })) : statusTone.value === "blocked" ? (_openBlock$1(), _createBlock$1(_component_VIcon, {
                  key: 1,
                  icon: "mdi-information-outline",
                  size: "16",
                  class: "cv-savebar__icon",
                  "aria-hidden": "true"
                })) : _createCommentVNode$1("", true),
                _createElementVNode$1("span", null, _toDisplayString$1(statusText.value), 1)
              ], 2),
              props.dirtyCount > 0 ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_1$1, [
                _createVNode$1(_component_VBtn, {
                  color: "default",
                  size: "small",
                  variant: "text",
                  disabled: props.saving,
                  onClick: _cache[0] || (_cache[0] = ($event) => emit("discard"))
                }, {
                  default: _withCtx$1(() => [..._cache[2] || (_cache[2] = [
                    _createTextVNode$1(" 放弃 ", -1)
                  ])]),
                  _: 1
                }, 8, ["disabled"]),
                _createVNode$1(_component_VBtn, {
                  color: "primary",
                  size: "small",
                  variant: "flat",
                  loading: props.saving,
                  disabled: props.saving || Boolean(props.blocked),
                  onClick: _cache[1] || (_cache[1] = ($event) => emit("save"))
                }, {
                  default: _withCtx$1(() => [
                    _createTextVNode$1(_toDisplayString$1(props.saving ? "保存中" : "保存"), 1)
                  ]),
                  _: 1
                }, 8, ["loading", "disabled"])
              ])) : _createCommentVNode$1("", true)
            ], 2)
          ], 6)) : _createCommentVNode$1("", true)
        ]),
        _: 1
      });
    };
  }
});

const CirvelSaveBar = /* @__PURE__ */ _export_sfc(_sfc_main$1, [["__scopeId", "data-v-6b7ec18a"]]);

const {defineComponent:_defineComponent} = await importShared('vue');

const {resolveComponent:_resolveComponent,createVNode:_createVNode,createElementVNode:_createElementVNode,normalizeClass:_normalizeClass,withCtx:_withCtx,renderList:_renderList,Fragment:_Fragment,openBlock:_openBlock,createElementBlock:_createElementBlock,createCommentVNode:_createCommentVNode,toDisplayString:_toDisplayString,createTextVNode:_createTextVNode,createBlock:_createBlock,unref:_unref,vShow:_vShow,withDirectives:_withDirectives,withModifiers:_withModifiers,withKeys:_withKeys} = await importShared('vue');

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
const _hoisted_9 = { class: "cv-setting-row__copy" };
const _hoisted_10 = { class: "cv-setting-title-row" };
const _hoisted_11 = {
  key: 0,
  class: "cv-state-tag"
};
const _hoisted_12 = { class: "cv-desc mt-1" };
const _hoisted_13 = {
  class: "cv-group",
  "aria-label": "整理与入库"
};
const _hoisted_14 = { class: "cv-reading-liner" };
const _hoisted_15 = { class: "cv-setting-row" };
const _hoisted_16 = { class: "cv-setting-row" };
const _hoisted_17 = { class: "cv-setting-row cv-setting-row--top" };
const _hoisted_18 = { class: "cv-setting-row__copy" };
const _hoisted_19 = { class: "cv-inline-actions mt-2" };
const _hoisted_20 = {
  key: 0,
  class: "cv-action-hint"
};
const _hoisted_21 = {
  class: "cv-group",
  "aria-label": "清理与空间释放"
};
const _hoisted_22 = { class: "cv-reading-liner" };
const _hoisted_23 = { class: "cv-setting-row cv-setting-row--stacked" };
const _hoisted_24 = { class: "cv-downloader-head" };
const _hoisted_25 = {
  key: 1,
  class: "cv-desc"
};
const _hoisted_26 = {
  key: 2,
  class: "cv-desc"
};
const _hoisted_27 = {
  key: 3,
  class: "cv-downloader-list"
};
const _hoisted_28 = { class: "cv-downloader-item__main" };
const _hoisted_29 = { class: "cv-downloader-item__left" };
const _hoisted_30 = { class: "cv-downloader-item__name" };
const _hoisted_31 = {
  key: 0,
  class: "cv-meta"
};
const _hoisted_32 = {
  key: 0,
  class: "cv-downloader-item__note"
};
const _hoisted_33 = { class: "cv-setting-row" };
const _hoisted_34 = { class: "cv-setting-row" };
const _hoisted_35 = { class: "cv-setting-row" };
const _hoisted_36 = { class: "cv-setting-row cv-setting-row--stacked" };
const _hoisted_37 = {
  key: 0,
  class: "cv-inline-error-row",
  role: "alert"
};
const _hoisted_38 = { class: "cv-inline-error-row__text" };
const _hoisted_39 = {
  key: 1,
  class: "cv-mapping-list"
};
const _hoisted_40 = { class: "cv-mapping-mobile-head" };
const _hoisted_41 = { class: "cv-meta cv-num" };
const _hoisted_42 = { class: "cv-mapping-col" };
const _hoisted_43 = {
  key: 0,
  class: "cv-mapping-sub"
};
const _hoisted_44 = { class: "cv-mapping-cloud-pair" };
const _hoisted_45 = { class: "cv-mapping-col" };
const _hoisted_46 = { class: "cv-mapping-col" };
const _hoisted_47 = {
  key: 0,
  class: "cv-mapping-sub"
};
const _hoisted_48 = {
  key: 2,
  class: "cv-meta"
};
const _hoisted_49 = { class: "cv-inline-actions" };
const _hoisted_50 = {
  key: 1,
  class: "cv-action-hint"
};
const _hoisted_51 = {
  key: 2,
  class: "cv-meta"
};
const _hoisted_52 = {
  key: 3,
  class: "cv-meta"
};
const _hoisted_53 = {
  key: 0,
  class: "cv-subbox"
};
const _hoisted_54 = { class: "cv-preview-groups" };
const _hoisted_55 = { class: "cv-preview-group__head" };
const _hoisted_56 = { class: "cv-meta cv-mono" };
const _hoisted_57 = {
  key: 1,
  class: "cv-desc mt-2"
};
const _hoisted_58 = {
  key: 2,
  class: "cv-desc mt-2"
};
const _hoisted_59 = {
  key: 3,
  class: "cv-preview-list mt-2"
};
const _hoisted_60 = { class: "cv-preview-item__head" };
const _hoisted_61 = { class: "cv-desc" };
const _hoisted_62 = {
  key: 0,
  class: "cv-meta cv-num cv-no-shrink"
};
const _hoisted_63 = { class: "cv-preview-paths mt-1" };
const _hoisted_64 = { class: "cv-mono cv-meta" };
const _hoisted_65 = { class: "cv-mono cv-meta" };
const _hoisted_66 = { class: "cv-path-badge" };
const _hoisted_67 = { class: "cv-setting-row" };
const _hoisted_68 = { class: "cv-nested-block" };
const _hoisted_69 = { class: "cv-nested-item cv-nested-item--split" };
const _hoisted_70 = { class: "cv-setting-row__copy" };
const _hoisted_71 = {
  key: 0,
  class: "cv-inline-actions mt-2"
};
const _hoisted_72 = {
  key: 0,
  class: "cv-action-hint"
};
const _hoisted_73 = {
  key: 0,
  class: "cv-nested-item cv-nested-item--stacked"
};
const _hoisted_74 = {
  key: 1,
  class: "cv-nested-item cv-nested-item--stacked"
};
const _hoisted_75 = { class: "cv-checklist-head" };
const _hoisted_76 = { class: "cv-setting-row__copy" };
const _hoisted_77 = { class: "cv-sub-title" };
const _hoisted_78 = { class: "cv-desc mt-1" };
const _hoisted_79 = { class: "cv-subbox" };
const _hoisted_80 = {
  key: 1,
  class: "cv-inline-actions"
};
const _hoisted_81 = { class: "cv-desc" };
const _hoisted_82 = { class: "cv-release-row__copy" };
const _hoisted_83 = { class: "cv-release-row__title-line" };
const _hoisted_84 = { class: "cv-item-title" };
const _hoisted_85 = { class: "cv-meta cv-num" };
const _hoisted_86 = {
  key: 0,
  class: "cv-meta cv-num mt-1"
};
const _hoisted_87 = { class: "cv-release-row__end" };
const _hoisted_88 = { class: "cv-item-title cv-num cv-no-shrink" };
const _hoisted_89 = ["onClick"];
const _hoisted_90 = {
  key: 3,
  class: "cv-desc"
};
const _hoisted_91 = {
  key: 0,
  class: "cv-meta cv-pretty"
};
const _hoisted_92 = { class: "cv-checklist-foot" };
const _hoisted_93 = { class: "cv-inline-actions" };
const _hoisted_94 = {
  key: 0,
  class: "cv-action-hint"
};
const _hoisted_95 = {
  key: 1,
  class: "cv-meta"
};
const _hoisted_96 = { class: "cv-inline-actions" };
const _hoisted_97 = {
  key: 2,
  class: "cv-nested-item cv-release-status-block"
};
const _hoisted_98 = {
  key: 0,
  class: "cv-release-status-row"
};
const _hoisted_99 = { class: "cv-release-status-row__copy" };
const _hoisted_100 = {
  key: 0,
  class: "cv-action-hint"
};
const _hoisted_101 = {
  key: 1,
  class: "cv-release-status-row"
};
const _hoisted_102 = { class: "cv-release-status-row__copy" };
const _hoisted_103 = { class: "cv-desc cv-num" };
const _hoisted_104 = {
  key: 0,
  class: "cv-action-hint"
};
const _hoisted_105 = { class: "cv-setting-row cv-setting-row--stacked" };
const _hoisted_106 = {
  key: 0,
  class: "cv-tag-list"
};
const _hoisted_107 = { class: "cv-tag-input-row" };
const _hoisted_108 = {
  class: "cv-group",
  "aria-label": "用 MoviePilot 发通知"
};
const _hoisted_109 = { class: "cv-reading-liner" };
const _hoisted_110 = { class: "cv-setting-row" };
const _hoisted_111 = { class: "cv-setting-row" };
const _hoisted_112 = { class: "cv-setting-row" };
const _hoisted_113 = { class: "cv-setting-row__copy" };
const _hoisted_114 = {
  key: 0,
  class: "cv-action-error mt-1",
  role: "alert"
};
const _hoisted_115 = {
  key: 1,
  class: "cv-action-hint mt-1"
};
const _hoisted_116 = {
  class: "cv-group",
  "aria-label": "连接密钥"
};
const _hoisted_117 = { class: "cv-reading-liner" };
const _hoisted_118 = { class: "cv-setting-row cv-setting-row--stacked" };
const _hoisted_119 = { class: "cv-key-panel" };
const _hoisted_120 = { class: "cv-mono cv-key-panel__value" };
const _hoisted_121 = { class: "cv-key-panel__actions" };
const _hoisted_122 = {
  key: 0,
  class: "cv-action-hint"
};
const {computed,onBeforeUnmount,onMounted,reactive,ref,watch} = await importShared('vue');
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
  emits: ["saved", "update:dirty", "update:save-state"],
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
        saveError.value = null;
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
    const saveError = ref(null);
    let copyTimer;
    let mappingRowSeq = 0;
    const downloaders = ref([]);
    const loadingDownloaders = ref(false);
    const downloadersLoaded = ref(false);
    const downloadersError = ref(false);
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
    const runtimeActionsEnabled = computed(() => draft.enabled && baseline.value.enabled);
    const runtimeActionBlockedReason = computed(() => {
      if (!draft.enabled) return "启用插件后可用";
      if (!baseline.value.enabled) return "保存启用后可用";
      return null;
    });
    function formatDownloaderType(rawType) {
      const lower = rawType.trim().toLowerCase();
      if (lower === "qbittorrent") return "qBittorrent";
      if (lower === "transmission") return "Transmission";
      if (lower === "rtorrent") return "rTorrent";
      return rawType.trim();
    }
    function shouldShowDownloaderType(item) {
      const label = formatDownloaderType(item.type);
      if (!label) return false;
      return item.name.trim().toLowerCase() !== label.toLowerCase();
    }
    async function loadDownloaders() {
      if (loadingDownloaders.value) return;
      loadingDownloaders.value = true;
      downloadersError.value = false;
      try {
        if (false) ;
        const res = await cirvelApi.getDownloaders();
        if (res.ok && Array.isArray(res.data)) {
          downloaders.value = res.data;
          downloadersLoaded.value = true;
        } else {
          downloadersError.value = true;
        }
      } finally {
        loadingDownloaders.value = false;
      }
    }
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
    const showCloudDirMapping = computed(() => draft.cloudDeleteEnabled || draft.cloudStrmRemoveEnabled);
    const showProtectedTags = computed(
      () => draft.linkedCleanupEnabled || draft.cloudDeleteEnabled || draft.releaseLocalEnabled
    );
    const cloudDirectoryError = computed(
      () => cloudLoadError.value || cloudCandidates.value.plex_error || cloudCandidates.value.cloud_error || null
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
      void loadDownloaders();
      if (showCloudDirMapping.value) void loadCloudSectionData();
      if (draft.releaseLocalEnabled) {
        void loadReleasePreviewData();
        void loadKeptLocalStatus();
      }
    });
    onBeforeUnmount(() => {
      if (copyTimer) clearTimeout(copyTimer);
    });
    const cardVariant = computed(() => props.nestedInDialog ? "flat" : "elevated");
    const cardClass = computed(() => props.nestedInDialog ? "border cv-glass-card" : "cv-glass-card");
    const configDirtyCount = computed(() => {
      const base = baseline.value;
      let count = 0;
      if (draft.enabled !== base.enabled) count += 1;
      if (draft.transferRefreshEnabled !== base.transferRefreshEnabled) count += 1;
      if (draft.subscribeBackfillEnabled !== base.subscribeBackfillEnabled) count += 1;
      if (draft.plexmatchEnabled !== base.plexmatchEnabled) count += 1;
      if (draft.linkedCleanupEnabled !== base.linkedCleanupEnabled) count += 1;
      if (draft.cloudDeleteEnabled !== base.cloudDeleteEnabled) count += 1;
      if (draft.cloudStrmRemoveEnabled !== base.cloudStrmRemoveEnabled) count += 1;
      if (draft.releaseLocalEnabled !== base.releaseLocalEnabled) count += 1;
      if (Number(draft.releaseLocalMinDays) !== Number(base.releaseLocalMinDays)) count += 1;
      if (draft.ingestNotifyEnabled !== base.ingestNotifyEnabled) count += 1;
      if (draft.playNotifyEnabled !== base.playNotifyEnabled) count += 1;
      if (draft.alertNotifyEnabled !== base.alertNotifyEnabled) count += 1;
      if (draft.protectedTags.join("\0") !== base.protectedTags.join("\0")) count += 1;
      return count;
    });
    const configDirty = computed(() => configDirtyCount.value > 0);
    const currentMappingInputs = computed(() => toMappingInputs(cloudRows.value));
    const currentMappingSig = computed(() => mappingSig(currentMappingInputs.value));
    const cloudMappingsDirty = computed(
      () => cloudCandidatesLoaded.value && currentMappingSig.value !== mappingSig(cloudBaselineMappings.value)
    );
    const dirtyCount = computed(() => configDirtyCount.value + (cloudMappingsDirty.value ? 1 : 0));
    const isDirty = computed(() => dirtyCount.value > 0);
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
    const saveBlockedReason = computed(() => {
      if (dirtyCount.value === 0) return null;
      if (showCloudDirMapping.value && hasIncompleteCloudMapping.value) {
        return "网盘目录对应还有未选完整的项，请补齐或移除";
      }
      if (needsCloudPreviewReview.value) {
        if (!runtimeActionsEnabled.value) {
          return "启用插件并试算网盘目录对应后才能保存";
        }
        return "请先点「试算对应结果」核对后再保存";
      }
      return null;
    });
    watch([() => JSON.stringify(draft), currentMappingSig], () => {
      if (saveError.value) saveError.value = null;
    });
    const saveBarState = computed(() => ({
      dirtyCount: dirtyCount.value,
      saving: savingAll.value,
      blockedReason: saveBlockedReason.value,
      saveError: saveError.value
    }));
    watch(
      isDirty,
      (dirty) => {
        emit("update:dirty", dirty);
      },
      { immediate: true }
    );
    watch(
      saveBarState,
      (state) => {
        emit("update:save-state", state);
      },
      { immediate: true }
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
      if (!runtimeActionsEnabled.value) return;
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
      if (!runtimeActionsEnabled.value) return;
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
      if (!runtimeActionsEnabled.value) return;
      manualChecklistOpen.value = true;
      showReleaseChecklist.value = true;
      void loadReleasePreviewData(true);
    }
    function closeReleaseChecklist() {
      manualChecklistOpen.value = false;
      showReleaseChecklist.value = false;
    }
    async function handleRestoreKeptLocal() {
      if (!runtimeActionsEnabled.value || restoringKeptLocal.value) return;
      const count = keptLocalCount.value;
      const confirmed = await bridge.confirm({
        type: "warn",
        title: "重新允许自动释放",
        content: `确定后，这 ${count} 部保留本地的影片会重新进入自动释放候选，满足条件后将自动删除本地文件且无法恢复。`,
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
        bridge.getToast()?.success?.(res.message || "已重新允许这些影片进入自动释放");
        if (showReleaseChecklist.value) {
          await loadReleasePreviewData(true);
        }
        notifyCirvelStatusChanged();
      } finally {
        restoringKeptLocal.value = false;
      }
    }
    async function confirmEnableReleaseLocal() {
      if (!runtimeActionsEnabled.value) return;
      normalizeSeedDaysInput();
      if (releaseMinDaysMismatch.value && true) {
        bridge.getToast()?.info?.("最少做种天数已改动，请先点「按新天数刷新清单」核对后再确认");
        return;
      }
      const count = activeReleaseItems.value.length;
      const scheduleHint = "Cirvel 每小时检查一次，最晚一小时内开始执行";
      const content = count > 0 ? `确认后会释放清单里的 ${count} 部影片（预计腾出 ${totalReleaseSpaceLabel.value}），并开始按做种满 ${draft.releaseLocalMinDays} 天自动执行。${scheduleHint}，删除后无法恢复。` : `当前没有立即释放的影片，确认后会开始按做种满 ${draft.releaseLocalMinDays} 天自动执行。${scheduleHint}，删除后无法恢复。`;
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
      if (!runtimeActionsEnabled.value || backfillingPlexmatch.value) return;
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
      if (!runtimeActionsEnabled.value || sendingTestNotify.value) return;
      testNotifyError.value = null;
      sendingTestNotify.value = true;
      try {
        if (false) ;
        const res = await cirvelApi.sendTestNotification();
        if (res.ok) {
          bridge.getToast()?.success?.(res.message || "已发送测试通知");
        } else {
          testNotifyError.value = ensureSentencePeriod(res.message);
        }
      } finally {
        sendingTestNotify.value = false;
      }
    }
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
      if (!runtimeActionsEnabled.value || rotatingKey.value) return;
      const confirmed = await bridge.confirm({
        type: "warn",
        title: "更换插件密钥",
        content: "旧密钥立即失效，要去 Cirvel 重新填写。",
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
      if (saveBlockedReason.value) return false;
      savingAll.value = true;
      saveError.value = null;
      try {
        if (cloudMappingsDirty.value && true) {
          const completeInputs = currentMappingInputs.value.filter(
            (item) => item.plex_prefix && item.storage && item.cloud_prefix
          );
          const saveMapRes = await cirvelApi.saveCloudMappings(completeInputs);
          if (!saveMapRes.ok) {
            saveError.value = saveMapRes.message;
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
          if (true) {
            const res = await cirvelApi.savePluginConfig(payload);
            if (!res.ok) {
              saveError.value = res.message;
              return false;
            }
          }
          baseline.value = cloneConfigDraft(draft);
          bridge.getToast()?.success?.("Cirvel 设置已保存");
          notifyCirvelStatusChanged();
          emit("saved", payload);
        }
        return true;
      } finally {
        savingAll.value = false;
      }
    }
    function discardChanges() {
      Object.assign(draft, cloneConfigDraft(baseline.value));
      tagInput.value = "";
      saveError.value = null;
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
        content: "直接离开会丢弃刚才修改的内容。",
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
      if (sample.status === "missing") return "网盘里没有找到对应视频，这一部不会自动删。";
      if (sample.status === "ambiguous") return "网盘里找到多个同名文件，为避免误删不会自动处理。";
      if (sample.status === "is_dir") return "对应位置是文件夹不是视频，不会自动删。";
      return ensureSentencePeriod(sample.message);
    }
    __expose({
      isDirty,
      dirtyCount,
      saving: savingAll,
      saveError,
      saveBlockedReason,
      saveBarState,
      commitSave,
      discardChanges,
      confirmLeaveIfDirty
    });
    return (_ctx, _cache) => {
      const _component_VSkeletonLoader = _resolveComponent("VSkeletonLoader");
      const _component_VCard = _resolveComponent("VCard");
      const _component_VSwitch = _resolveComponent("VSwitch");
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
            _cache[17] || (_cache[17] = _createElementVNode("div", { class: "cv-group-head" }, [
              _createElementVNode("span", { class: "cv-group-title cv-canvas-pill" }, "基础")
            ], -1)),
            _createVNode(_component_VCard, {
              variant: cardVariant.value,
              class: _normalizeClass(cardClass.value)
            }, {
              default: _withCtx(() => [
                _createElementVNode("div", _hoisted_7, [
                  _createElementVNode("div", _hoisted_8, [
                    _createElementVNode("div", _hoisted_9, [
                      _createElementVNode("div", _hoisted_10, [
                        _cache[16] || (_cache[16] = _createElementVNode("label", {
                          for: "cv-enabled",
                          class: "cv-item-title cv-setting-label"
                        }, "启用 Cirvel 插件", -1)),
                        !draft.enabled ? (_openBlock(), _createElementBlock("span", _hoisted_11, "已停用")) : _createCommentVNode("", true)
                      ]),
                      _createElementVNode("div", _hoisted_12, _toDisplayString(draft.enabled ? "接收 Cirvel 的消息，在 MoviePilot 删本地文件时保住 STRM。" : "下面可以先设好，打开后才生效。"), 1)
                    ]),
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
          _createElementVNode("section", _hoisted_13, [
            _cache[23] || (_cache[23] = _createElementVNode("div", { class: "cv-group-head" }, [
              _createElementVNode("span", { class: "cv-group-title cv-canvas-pill" }, "整理与入库")
            ], -1)),
            _createVNode(_component_VCard, {
              variant: cardVariant.value,
              class: _normalizeClass(cardClass.value)
            }, {
              default: _withCtx(() => [
                _createElementVNode("div", _hoisted_14, [
                  _createElementVNode("div", _hoisted_15, [
                    _cache[18] || (_cache[18] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                      _createElementVNode("label", {
                        for: "cv-refresh-plex",
                        class: "cv-item-title cv-setting-label"
                      }, "整理后刷新 Plex"),
                      _createElementVNode("div", { class: "cv-desc mt-1" }, "整理完成后只刷新新片所在的文件夹，不用全库扫描。")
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
                  _createElementVNode("div", _hoisted_16, [
                    _cache[19] || (_cache[19] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                      _createElementVNode("label", {
                        for: "cv-backfill-sub",
                        class: "cv-item-title cv-setting-label"
                      }, "已有集数补进订阅"),
                      _createElementVNode("div", { class: "cv-desc mt-1" }, "Plex 里已有的集数算进订阅进度，不会重复下载。")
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
                  _createElementVNode("div", _hoisted_17, [
                    _createElementVNode("div", _hoisted_18, [
                      _cache[21] || (_cache[21] = _createElementVNode("label", {
                        for: "cv-plexmatch",
                        class: "cv-item-title cv-setting-label"
                      }, "生成 .plexmatch", -1)),
                      _cache[22] || (_cache[22] = _createElementVNode("div", { class: "cv-desc mt-1" }, "整理剧集时写入识别文件，帮 Plex 准确认出剧集。", -1)),
                      _createElementVNode("div", _hoisted_19, [
                        _createVNode(_component_VBtn, {
                          color: "default",
                          size: "small",
                          variant: "tonal",
                          disabled: !runtimeActionsEnabled.value,
                          loading: backfillingPlexmatch.value,
                          onClick: handleBackfillPlexmatch
                        }, {
                          default: _withCtx(() => [..._cache[20] || (_cache[20] = [
                            _createTextVNode(" 按整理记录补全一次 ", -1)
                          ])]),
                          _: 1
                        }, 8, ["disabled", "loading"]),
                        runtimeActionBlockedReason.value ? (_openBlock(), _createElementBlock("span", _hoisted_20, _toDisplayString(runtimeActionBlockedReason.value), 1)) : _createCommentVNode("", true)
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
          _createElementVNode("section", _hoisted_21, [
            _cache[53] || (_cache[53] = _createElementVNode("div", { class: "cv-group-head" }, [
              _createElementVNode("span", { class: "cv-group-title cv-canvas-pill" }, "清理与空间释放")
            ], -1)),
            _createVNode(_component_VCard, {
              variant: cardVariant.value,
              class: _normalizeClass(cardClass.value)
            }, {
              default: _withCtx(() => [
                _createElementVNode("div", _hoisted_22, [
                  _createElementVNode("div", _hoisted_23, [
                    _createElementVNode("div", _hoisted_24, [
                      _cache[24] || (_cache[24] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                        _createElementVNode("div", { class: "cv-item-title" }, "下载器"),
                        _createElementVNode("div", { class: "cv-desc mt-1" }, "清理和释放本地会处理下面这些下载器里的种子。")
                      ], -1)),
                      _createVNode(_component_VBtn, {
                        "aria-label": "刷新下载器状态",
                        color: "default",
                        icon: "",
                        size: "small",
                        variant: "text",
                        loading: loadingDownloaders.value,
                        onClick: loadDownloaders
                      }, {
                        default: _withCtx(() => [
                          _createVNode(_component_VIcon, {
                            icon: "mdi-refresh",
                            size: "18"
                          })
                        ]),
                        _: 1
                      }, 8, ["loading"])
                    ]),
                    loadingDownloaders.value && !downloadersLoaded.value ? (_openBlock(), _createBlock(_component_VSkeletonLoader, {
                      key: 0,
                      type: "list-item"
                    })) : downloadersError.value ? (_openBlock(), _createElementBlock("div", _hoisted_25, "暂时读不到下载器状态。")) : downloadersLoaded.value && downloaders.value.length === 0 ? (_openBlock(), _createElementBlock("div", _hoisted_26, " MoviePilot 里还没有启用下载器。 ")) : downloaders.value.length > 0 ? (_openBlock(), _createElementBlock("ul", _hoisted_27, [
                      (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(downloaders.value, (dl) => {
                        return _openBlock(), _createElementBlock("li", {
                          key: dl.name,
                          class: "cv-downloader-item"
                        }, [
                          _createElementVNode("div", _hoisted_28, [
                            _createElementVNode("div", _hoisted_29, [
                              _createVNode(_component_VIcon, {
                                icon: "mdi-download-box-outline",
                                size: "16",
                                class: "cv-downloader-item__icon"
                              }),
                              _createElementVNode("span", _hoisted_30, _toDisplayString(dl.name), 1),
                              shouldShowDownloaderType(dl) ? (_openBlock(), _createElementBlock("span", _hoisted_31, _toDisplayString(formatDownloaderType(dl.type)), 1)) : _createCommentVNode("", true)
                            ]),
                            _createElementVNode("span", {
                              class: _normalizeClass(["cv-downloader-status", dl.online ? "cv-downloader-status--online" : "cv-downloader-status--offline"])
                            }, [
                              _cache[25] || (_cache[25] = _createElementVNode("span", {
                                class: "cv-downloader-status__dot",
                                "aria-hidden": "true"
                              }, null, -1)),
                              _createElementVNode("span", null, _toDisplayString(dl.online ? "在线" : "连不上"), 1)
                            ], 2)
                          ]),
                          !dl.online ? (_openBlock(), _createElementBlock("div", _hoisted_32, "恢复后会自动继续清理。")) : _createCommentVNode("", true)
                        ]);
                      }), 128))
                    ])) : _createCommentVNode("", true)
                  ]),
                  _createVNode(_component_VDivider),
                  _createElementVNode("div", _hoisted_33, [
                    _cache[26] || (_cache[26] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                      _createElementVNode("div", { class: "cv-setting-title-row" }, [
                        _createElementVNode("label", {
                          for: "cv-linked-cleanup",
                          class: "cv-item-title cv-setting-label"
                        }, "联动清理"),
                        _createElementVNode("span", { class: "cv-danger-tag" }, "会删文件")
                      ]),
                      _createElementVNode("div", { class: "cv-desc mt-1" }, "在 Plex 里删片时，一起删掉本地源文件、种子和整理记录，无法恢复。")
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
                  _createElementVNode("div", _hoisted_34, [
                    _cache[27] || (_cache[27] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                      _createElementVNode("div", { class: "cv-setting-title-row" }, [
                        _createElementVNode("label", {
                          for: "cv-delete-cloud",
                          class: "cv-item-title cv-setting-label"
                        }, "删除网盘文件"),
                        _createElementVNode("span", { class: "cv-danger-tag" }, "会删文件")
                      ]),
                      _createElementVNode("div", { class: "cv-desc mt-1" }, "在 Plex 里删 STRM 时，一起删掉网盘里对应的视频，无法恢复。")
                    ], -1)),
                    _createVNode(_component_VSwitch, {
                      id: "cv-delete-cloud",
                      modelValue: draft.cloudDeleteEnabled,
                      "onUpdate:modelValue": _cache[5] || (_cache[5] = ($event) => draft.cloudDeleteEnabled = $event),
                      color: "primary",
                      "hide-details": ""
                    }, null, 8, ["modelValue"])
                  ]),
                  _createVNode(_component_VDivider),
                  _createElementVNode("div", _hoisted_35, [
                    _cache[28] || (_cache[28] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                      _createElementVNode("label", {
                        for: "cv-remove-cloud-strm",
                        class: "cv-item-title cv-setting-label"
                      }, "同步移除 STRM"),
                      _createElementVNode("div", { class: "cv-desc mt-1" }, "在 MoviePilot 删网盘文件后，移除 Plex 里对应的 STRM。")
                    ], -1)),
                    _createVNode(_component_VSwitch, {
                      id: "cv-remove-cloud-strm",
                      modelValue: draft.cloudStrmRemoveEnabled,
                      "onUpdate:modelValue": _cache[6] || (_cache[6] = ($event) => draft.cloudStrmRemoveEnabled = $event),
                      color: "primary",
                      "hide-details": ""
                    }, null, 8, ["modelValue"])
                  ]),
                  _createVNode(_component_VExpandTransition, null, {
                    default: _withCtx(() => [
                      _withDirectives(_createElementVNode("div", null, [
                        _createVNode(_component_VDivider),
                        _createElementVNode("div", _hoisted_36, [
                          _cache[40] || (_cache[40] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                            _createElementVNode("div", { class: "cv-item-title" }, "网盘目录对应"),
                            _createElementVNode("div", { class: "cv-desc mt-1" }, "同步移除 STRM 需要填这里，网盘文件不是 MoviePilot 整理的也要填。")
                          ], -1)),
                          loadingCloudCandidates.value && !cloudCandidatesLoaded.value ? (_openBlock(), _createBlock(_component_VSkeletonLoader, {
                            key: 0,
                            type: "list-item"
                          })) : (_openBlock(), _createElementBlock(_Fragment, { key: 1 }, [
                            cloudDirectoryError.value ? (_openBlock(), _createElementBlock("div", _hoisted_37, [
                              _createVNode(_component_VIcon, {
                                icon: "mdi-alert-circle-outline",
                                color: "warning",
                                size: "16",
                                class: "cv-no-shrink"
                              }),
                              _createElementVNode("span", _hoisted_38, _toDisplayString(_unref(ensureSentencePeriod)(cloudDirectoryError.value)), 1),
                              _createVNode(_component_VBtn, {
                                color: "default",
                                size: "x-small",
                                variant: "outlined",
                                loading: loadingCloudCandidates.value,
                                onClick: _cache[7] || (_cache[7] = ($event) => loadCloudSectionData(true))
                              }, {
                                default: _withCtx(() => [..._cache[29] || (_cache[29] = [
                                  _createTextVNode(" 重试 ", -1)
                                ])]),
                                _: 1
                              }, 8, ["loading"])
                            ])) : _createCommentVNode("", true),
                            cloudRows.value.length > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_39, [
                              (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(cloudRows.value, (row, rowIdx) => {
                                return _openBlock(), _createElementBlock("div", {
                                  key: row.rowId,
                                  class: "cv-mapping-row"
                                }, [
                                  _createElementVNode("div", _hoisted_40, [
                                    _createElementVNode("span", _hoisted_41, "对应 " + _toDisplayString(rowIdx + 1) + " · Plex → 网盘", 1),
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
                                  _createElementVNode("div", _hoisted_42, [
                                    _cache[31] || (_cache[31] = _createElementVNode("span", { class: "cv-mapping-field-label" }, "Plex STRM 目录", -1)),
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
                                    canStepUpPlex(row) ? (_openBlock(), _createElementBlock("div", _hoisted_43, [
                                      _createVNode(_component_VBtn, {
                                        color: "default",
                                        size: "x-small",
                                        variant: "tonal",
                                        "prepend-icon": "mdi-arrow-u-left-top",
                                        onClick: ($event) => stepUpPlexPath(row)
                                      }, {
                                        default: _withCtx(() => [..._cache[30] || (_cache[30] = [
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
                                  _createElementVNode("div", _hoisted_44, [
                                    _createElementVNode("div", _hoisted_45, [
                                      _cache[32] || (_cache[32] = _createElementVNode("span", { class: "cv-mapping-field-label" }, "网盘存储", -1)),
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
                                    _createElementVNode("div", _hoisted_46, [
                                      _cache[34] || (_cache[34] = _createElementVNode("span", { class: "cv-mapping-field-label" }, "网盘对应目录", -1)),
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
                                      row.cloudPrefix && row.cloudPrefix !== "/" ? (_openBlock(), _createElementBlock("div", _hoisted_47, [
                                        _createVNode(_component_VBtn, {
                                          color: "default",
                                          size: "x-small",
                                          variant: "tonal",
                                          "prepend-icon": "mdi-arrow-u-left-top",
                                          onClick: ($event) => stepUpCloudPrefix(row)
                                        }, {
                                          default: _withCtx(() => [..._cache[33] || (_cache[33] = [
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
                            ])) : (_openBlock(), _createElementBlock("div", _hoisted_48, "当前没有配置目录对应，MoviePilot 直接整理到网盘的影片会自动匹配。")),
                            _createElementVNode("div", _hoisted_49, [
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
                                  _cache[35] || (_cache[35] = _createTextVNode(" 添加对应 ", -1))
                                ]),
                                _: 1
                              }, 8, ["disabled"]),
                              cloudRows.value.length > 0 ? (_openBlock(), _createBlock(_component_VBtn, {
                                key: 0,
                                color: "primary",
                                size: "small",
                                variant: needsCloudPreviewReview.value && runtimeActionsEnabled.value ? "flat" : "tonal",
                                disabled: !runtimeActionsEnabled.value,
                                loading: previewingCloud.value,
                                onClick: runCloudMappingPreview
                              }, {
                                default: _withCtx(() => [
                                  _createTextVNode(_toDisplayString(cloudPreviews.value ? "重新试算" : "试算对应结果"), 1)
                                ]),
                                _: 1
                              }, 8, ["variant", "disabled", "loading"])) : _createCommentVNode("", true),
                              cloudRows.value.length > 0 && runtimeActionBlockedReason.value ? (_openBlock(), _createElementBlock("span", _hoisted_50, _toDisplayString(runtimeActionBlockedReason.value), 1)) : needsCloudPreviewReview.value ? (_openBlock(), _createElementBlock("span", _hoisted_51, "改动后先试算核对，看过结果再保存")) : cloudPreviews.value ? (_openBlock(), _createElementBlock("span", _hoisted_52, "已试算，确认路径对得上即可保存")) : _createCommentVNode("", true)
                            ]),
                            _createVNode(_component_VExpandTransition, null, {
                              default: _withCtx(() => [
                                cloudPreviews.value && cloudPreviews.value.length > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_53, [
                                  _cache[39] || (_cache[39] = _createElementVNode("div", { class: "cv-group-title mb-2" }, "试算结果", -1)),
                                  _createElementVNode("div", _hoisted_54, [
                                    (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(cloudPreviews.value, (group, gIdx) => {
                                      return _openBlock(), _createElementBlock("div", {
                                        key: `${group.plex_prefix}-${group.storage}-${group.cloud_prefix}`,
                                        class: "cv-preview-group"
                                      }, [
                                        gIdx > 0 ? (_openBlock(), _createBlock(_component_VDivider, {
                                          key: 0,
                                          class: "mb-3"
                                        })) : _createCommentVNode("", true),
                                        _createElementVNode("div", _hoisted_55, [
                                          _createElementVNode("span", _hoisted_56, _toDisplayString(group.plex_prefix) + " → " + _toDisplayString(group.storage_name || group.storage) + " " + _toDisplayString(group.cloud_prefix), 1),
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
                                        group.plex_error ? (_openBlock(), _createElementBlock("div", _hoisted_57, _toDisplayString(_unref(ensureSentencePeriod)(group.plex_error)), 1)) : group.items.length === 0 ? (_openBlock(), _createElementBlock("div", _hoisted_58, " 这个 Plex 目录里暂时没有找到 STRM 文件，请确认选对了 STRM 目录。 ")) : (_openBlock(), _createElementBlock("ul", _hoisted_59, [
                                          (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(group.items, (sample, sIdx) => {
                                            return _openBlock(), _createElementBlock("li", {
                                              key: sIdx,
                                              class: "cv-preview-item"
                                            }, [
                                              _createElementVNode("div", _hoisted_60, [
                                                _createVNode(_component_VIcon, {
                                                  icon: previewStatusIcon(sample.status).icon,
                                                  color: previewStatusIcon(sample.status).color,
                                                  size: "16",
                                                  class: "cv-no-shrink"
                                                }, null, 8, ["icon", "color"]),
                                                _createElementVNode("span", _hoisted_61, _toDisplayString(formatPreviewSampleMessage(sample)), 1),
                                                sample.matched_size ? (_openBlock(), _createElementBlock("span", _hoisted_62, _toDisplayString(_unref(formatBytes)(sample.matched_size)), 1)) : _createCommentVNode("", true)
                                              ]),
                                              _createElementVNode("div", _hoisted_63, [
                                                _createElementVNode("div", _hoisted_64, [
                                                  _cache[37] || (_cache[37] = _createElementVNode("span", { class: "cv-path-badge" }, "Plex", -1)),
                                                  (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(_unref(splitBreakablePath)(sample.plex_path), (part, pIdx) => {
                                                    return _openBlock(), _createElementBlock(_Fragment, { key: pIdx }, [
                                                      _createTextVNode(_toDisplayString(part), 1),
                                                      _cache[36] || (_cache[36] = _createElementVNode("wbr", null, null, -1))
                                                    ], 64);
                                                  }), 128))
                                                ]),
                                                _createElementVNode("div", _hoisted_65, [
                                                  _createElementVNode("span", _hoisted_66, _toDisplayString(sample.status === "missing" ? "查找路径" : "网盘"), 1),
                                                  (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(_unref(splitBreakablePath)(
                                                    sample.matched_path || sample.mapped_cloud_path
                                                  ), (part, pIdx) => {
                                                    return _openBlock(), _createElementBlock(_Fragment, { key: pIdx }, [
                                                      _createTextVNode(_toDisplayString(part), 1),
                                                      _cache[38] || (_cache[38] = _createElementVNode("wbr", null, null, -1))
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
                  _createElementVNode("div", _hoisted_67, [
                    _cache[41] || (_cache[41] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                      _createElementVNode("div", { class: "cv-setting-title-row" }, [
                        _createElementVNode("label", {
                          for: "cv-release-local",
                          class: "cv-item-title cv-setting-label"
                        }, "释放本地"),
                        _createElementVNode("span", { class: "cv-danger-tag" }, "会删文件")
                      ]),
                      _createElementVNode("div", { class: "cv-desc mt-1" }, "本地和 STRM 都有的影片，做种满天数后删掉本地文件和种子，只留 STRM。")
                    ], -1)),
                    _createVNode(_component_VSwitch, {
                      id: "cv-release-local",
                      modelValue: draft.releaseLocalEnabled,
                      "onUpdate:modelValue": _cache[8] || (_cache[8] = ($event) => draft.releaseLocalEnabled = $event),
                      color: "primary",
                      "hide-details": ""
                    }, null, 8, ["modelValue"])
                  ]),
                  _createVNode(_component_VExpandTransition, null, {
                    default: _withCtx(() => [
                      _withDirectives(_createElementVNode("div", _hoisted_68, [
                        _createElementVNode("div", _hoisted_69, [
                          _createElementVNode("div", _hoisted_70, [
                            _cache[43] || (_cache[43] = _createElementVNode("label", {
                              for: "cv-min-seed-days",
                              class: "cv-sub-title cv-setting-label"
                            }, "最少做种天数", -1)),
                            _cache[44] || (_cache[44] = _createElementVNode("div", { class: "cv-desc mt-1" }, "做种满这么多天才会释放本地。", -1)),
                            releaseMinDaysMismatch.value ? (_openBlock(), _createElementBlock("div", _hoisted_71, [
                              _createVNode(_component_VBtn, {
                                color: "primary",
                                size: "small",
                                variant: "tonal",
                                disabled: !runtimeActionsEnabled.value,
                                loading: refreshingSeedDays.value,
                                onClick: saveDaysAndReloadPreview
                              }, {
                                default: _withCtx(() => [..._cache[42] || (_cache[42] = [
                                  _createTextVNode(" 按新天数刷新清单 ", -1)
                                ])]),
                                _: 1
                              }, 8, ["disabled", "loading"]),
                              runtimeActionBlockedReason.value ? (_openBlock(), _createElementBlock("span", _hoisted_72, _toDisplayString(runtimeActionBlockedReason.value), 1)) : _createCommentVNode("", true)
                            ])) : _createCommentVNode("", true)
                          ]),
                          _createVNode(_component_VTextField, {
                            id: "cv-min-seed-days",
                            modelValue: draft.releaseLocalMinDays,
                            "onUpdate:modelValue": _cache[9] || (_cache[9] = ($event) => draft.releaseLocalMinDays = $event),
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
                        loadingReleasePreview.value && !releasePreview.value ? (_openBlock(), _createElementBlock("div", _hoisted_73, [
                          _createVNode(_component_VSkeletonLoader, { type: "list-item-two-line" })
                        ])) : releasePreview.value && !releaseConfirmed.value || showReleaseChecklist.value ? (_openBlock(), _createElementBlock("div", _hoisted_74, [
                          _createElementVNode("div", _hoisted_75, [
                            _createElementVNode("div", _hoisted_76, [
                              _createElementVNode("div", _hoisted_77, _toDisplayString(releaseConfirmed.value ? "待释放清单" : "首次释放清单"), 1),
                              _createElementVNode("div", _hoisted_78, _toDisplayString(releaseConfirmed.value ? "接下来会自动释放的影片，不想释放的点「保留本地」。" : "第一次打开先核对清单，不想释放的点「保留本地」，确认后才会开始。"), 1)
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
                          _createElementVNode("div", _hoisted_79, [
                            loadingReleasePreview.value ? (_openBlock(), _createBlock(_component_VSkeletonLoader, {
                              key: 0,
                              type: "list-item-two-line@3"
                            })) : releasePreviewError.value ? (_openBlock(), _createElementBlock("div", _hoisted_80, [
                              _createElementVNode("span", _hoisted_81, _toDisplayString(_unref(ensureSentencePeriod)(releasePreviewError.value)), 1),
                              _createVNode(_component_VBtn, {
                                color: "default",
                                size: "small",
                                variant: "outlined",
                                onClick: _cache[10] || (_cache[10] = ($event) => loadReleasePreviewData(true))
                              }, {
                                default: _withCtx(() => [..._cache[45] || (_cache[45] = [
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
                                  _createElementVNode("div", _hoisted_82, [
                                    _createElementVNode("div", _hoisted_83, [
                                      _createElementVNode("span", _hoisted_84, _toDisplayString(item.title), 1),
                                      formatReleaseSubtitle(item) ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                                        _cache[46] || (_cache[46] = _createTextVNode(_toDisplayString(" "), -1)),
                                        _createElementVNode("span", _hoisted_85, _toDisplayString(formatReleaseSubtitle(item)), 1)
                                      ], 64)) : _createCommentVNode("", true)
                                    ]),
                                    formatReleaseDaysMeta(item) ? (_openBlock(), _createElementBlock("div", _hoisted_86, _toDisplayString(formatReleaseDaysMeta(item)), 1)) : _createCommentVNode("", true)
                                  ]),
                                  _createElementVNode("div", _hoisted_87, [
                                    _createElementVNode("span", _hoisted_88, _toDisplayString(_unref(formatBytes)(item.estimated_freed_bytes)), 1),
                                    _createElementVNode("button", {
                                      type: "button",
                                      class: "cv-release-remove-btn",
                                      onClick: ($event) => excludeReleaseItem(item.group_id)
                                    }, " 保留本地 ", 8, _hoisted_89)
                                  ])
                                ], 2)
                              ]),
                              _: 1
                            }, 8, ["items"])) : (_openBlock(), _createElementBlock("div", _hoisted_90, " 当前没有立即释放的影片，确认后会在后续影片做种满 " + _toDisplayString(draft.releaseLocalMinDays) + " 天时自动执行。 ", 1))
                          ]),
                          releasePreview.value?.skipped_notes && releasePreview.value.skipped_notes.length > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_91, _toDisplayString(_unref(ensureSentencePeriod)(releasePreview.value.skipped_notes.join(" · "))), 1)) : _createCommentVNode("", true),
                          _createElementVNode("div", _hoisted_92, [
                            _createElementVNode("div", _hoisted_93, [
                              runtimeActionBlockedReason.value ? (_openBlock(), _createElementBlock("span", _hoisted_94, _toDisplayString(runtimeActionBlockedReason.value), 1)) : (_openBlock(), _createElementBlock("span", _hoisted_95, _toDisplayString(releaseConfirmed.value ? "已在自动执行中" : "未确认前不会自动删除本地文件"), 1)),
                              excludedReleaseCount.value > 0 ? (_openBlock(), _createBlock(_component_VBtn, {
                                key: 2,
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
                            _createElementVNode("div", _hoisted_96, [
                              releaseConfirmed.value ? (_openBlock(), _createBlock(_component_VBtn, {
                                key: 0,
                                color: "default",
                                size: "small",
                                variant: "text",
                                onClick: closeReleaseChecklist
                              }, {
                                default: _withCtx(() => [..._cache[47] || (_cache[47] = [
                                  _createTextVNode(" 收起 ", -1)
                                ])]),
                                _: 1
                              })) : _createCommentVNode("", true),
                              _createVNode(_component_VBtn, {
                                color: "primary",
                                size: "small",
                                variant: "flat",
                                loading: confirmingRelease.value,
                                disabled: !runtimeActionsEnabled.value || loadingReleasePreview.value || Boolean(releasePreviewError.value),
                                onClick: confirmEnableReleaseLocal
                              }, {
                                default: _withCtx(() => [
                                  _createTextVNode(_toDisplayString(releaseConfirmed.value ? "确认更新清单" : "确认并开始自动释放"), 1)
                                ]),
                                _: 1
                              }, 8, ["loading", "disabled"])
                            ])
                          ])
                        ])) : _createCommentVNode("", true),
                        !showReleaseChecklist.value && releaseConfirmed.value || keptLocalCount.value > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_97, [
                          !showReleaseChecklist.value && releaseConfirmed.value ? (_openBlock(), _createElementBlock("div", _hoisted_98, [
                            _createElementVNode("div", _hoisted_99, [
                              _cache[48] || (_cache[48] = _createElementVNode("span", { class: "cv-desc" }, "已开始自动释放，每小时检查一次。", -1)),
                              runtimeActionBlockedReason.value ? (_openBlock(), _createElementBlock("span", _hoisted_100, _toDisplayString(runtimeActionBlockedReason.value), 1)) : _createCommentVNode("", true)
                            ]),
                            _createVNode(_component_VBtn, {
                              color: "default",
                              size: "x-small",
                              variant: "outlined",
                              class: "cv-no-shrink",
                              disabled: !runtimeActionsEnabled.value,
                              onClick: openReleaseChecklist
                            }, {
                              default: _withCtx(() => [..._cache[49] || (_cache[49] = [
                                _createTextVNode(" 重新核对 ", -1)
                              ])]),
                              _: 1
                            }, 8, ["disabled"])
                          ])) : _createCommentVNode("", true),
                          keptLocalCount.value > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_101, [
                            _createElementVNode("div", _hoisted_102, [
                              _createElementVNode("span", _hoisted_103, "已保留 " + _toDisplayString(keptLocalCount.value) + " 部本地影片，不会自动释放。", 1),
                              runtimeActionBlockedReason.value && showReleaseChecklist.value ? (_openBlock(), _createElementBlock("span", _hoisted_104, _toDisplayString(runtimeActionBlockedReason.value), 1)) : _createCommentVNode("", true)
                            ]),
                            _createVNode(_component_VBtn, {
                              color: "default",
                              size: "x-small",
                              variant: "outlined",
                              class: "cv-no-shrink",
                              disabled: !runtimeActionsEnabled.value,
                              loading: restoringKeptLocal.value,
                              onClick: handleRestoreKeptLocal
                            }, {
                              default: _withCtx(() => [..._cache[50] || (_cache[50] = [
                                _createTextVNode(" 重新允许释放 ", -1)
                              ])]),
                              _: 1
                            }, 8, ["disabled", "loading"])
                          ])) : _createCommentVNode("", true)
                        ])) : _createCommentVNode("", true)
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
                        _createElementVNode("div", _hoisted_105, [
                          _cache[52] || (_cache[52] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                            _createElementVNode("label", {
                              for: "cv-protected-tags",
                              class: "cv-item-title cv-setting-label"
                            }, "保护标签"),
                            _createElementVNode("div", { class: "cv-desc mt-1" }, "带这些标签的种子和源文件不会被清理。")
                          ], -1)),
                          draft.protectedTags.length > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_106, [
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
                          _createElementVNode("div", _hoisted_107, [
                            _createVNode(_component_VTextField, {
                              id: "cv-protected-tags",
                              modelValue: tagInput.value,
                              "onUpdate:modelValue": _cache[11] || (_cache[11] = ($event) => tagInput.value = $event),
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
                              default: _withCtx(() => [..._cache[51] || (_cache[51] = [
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
          _createElementVNode("section", _hoisted_108, [
            _cache[59] || (_cache[59] = _createElementVNode("div", { class: "cv-group-head" }, [
              _createElementVNode("span", { class: "cv-group-title cv-canvas-pill" }, "用 MoviePilot 发通知"),
              _createElementVNode("span", { class: "cv-meta cv-canvas-note" }, "和 Cirvel 都开会收到两条")
            ], -1)),
            _createVNode(_component_VCard, {
              variant: cardVariant.value,
              class: _normalizeClass(cardClass.value)
            }, {
              default: _withCtx(() => [
                _createElementVNode("div", _hoisted_109, [
                  _createElementVNode("div", _hoisted_110, [
                    _cache[54] || (_cache[54] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                      _createElementVNode("label", {
                        for: "cv-notify-library",
                        class: "cv-item-title cv-setting-label"
                      }, "入库通知"),
                      _createElementVNode("div", { class: "cv-desc mt-1" }, "新片入库时用 MoviePilot 的渠道发通知，同一季合并成一条。")
                    ], -1)),
                    _createVNode(_component_VSwitch, {
                      id: "cv-notify-library",
                      modelValue: draft.ingestNotifyEnabled,
                      "onUpdate:modelValue": _cache[12] || (_cache[12] = ($event) => draft.ingestNotifyEnabled = $event),
                      color: "primary",
                      "hide-details": ""
                    }, null, 8, ["modelValue"])
                  ]),
                  _createVNode(_component_VDivider),
                  _createElementVNode("div", _hoisted_111, [
                    _cache[55] || (_cache[55] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                      _createElementVNode("label", {
                        for: "cv-notify-play",
                        class: "cv-item-title cv-setting-label"
                      }, "播放通知"),
                      _createElementVNode("div", { class: "cv-desc mt-1" }, "有人开始或停止播放时发通知，范围在 Cirvel 面板的「通知」里设。")
                    ], -1)),
                    _createVNode(_component_VSwitch, {
                      id: "cv-notify-play",
                      modelValue: draft.playNotifyEnabled,
                      "onUpdate:modelValue": _cache[13] || (_cache[13] = ($event) => draft.playNotifyEnabled = $event),
                      color: "primary",
                      "hide-details": ""
                    }, null, 8, ["modelValue"])
                  ]),
                  _createVNode(_component_VDivider),
                  _createElementVNode("div", _hoisted_112, [
                    _cache[56] || (_cache[56] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                      _createElementVNode("label", {
                        for: "cv-notify-alert",
                        class: "cv-item-title cv-setting-label"
                      }, "故障通知"),
                      _createElementVNode("div", { class: "cv-desc mt-1" }, "网盘受限或媒体库目录读不到时发通知。")
                    ], -1)),
                    _createVNode(_component_VSwitch, {
                      id: "cv-notify-alert",
                      modelValue: draft.alertNotifyEnabled,
                      "onUpdate:modelValue": _cache[14] || (_cache[14] = ($event) => draft.alertNotifyEnabled = $event),
                      color: "primary",
                      "hide-details": ""
                    }, null, 8, ["modelValue"])
                  ]),
                  _createVNode(_component_VDivider),
                  _createElementVNode("div", {
                    class: _normalizeClass(["cv-setting-row", { "cv-setting-row--top": Boolean(testNotifyError.value) }])
                  }, [
                    _createElementVNode("div", _hoisted_113, [
                      _cache[57] || (_cache[57] = _createElementVNode("div", { class: "cv-desc" }, "向当前已配置的 MoviePilot 通知渠道发一条示例入库通知。", -1)),
                      testNotifyError.value ? (_openBlock(), _createElementBlock("div", _hoisted_114, [
                        _createVNode(_component_VIcon, {
                          icon: "mdi-alert-circle-outline",
                          size: "15",
                          class: "cv-no-shrink"
                        }),
                        _createElementVNode("span", null, _toDisplayString(testNotifyError.value), 1)
                      ])) : runtimeActionBlockedReason.value ? (_openBlock(), _createElementBlock("div", _hoisted_115, _toDisplayString(runtimeActionBlockedReason.value), 1)) : _createCommentVNode("", true)
                    ]),
                    _createVNode(_component_VBtn, {
                      color: "primary",
                      size: "small",
                      variant: "tonal",
                      class: "cv-no-shrink",
                      disabled: !runtimeActionsEnabled.value,
                      loading: sendingTestNotify.value,
                      onClick: handleSendTestNotification
                    }, {
                      default: _withCtx(() => [
                        _createVNode(_component_VIcon, {
                          icon: "mdi-bell-ring-outline",
                          size: "16",
                          start: ""
                        }),
                        _cache[58] || (_cache[58] = _createTextVNode(" 发一条测试 ", -1))
                      ]),
                      _: 1
                    }, 8, ["disabled", "loading"])
                  ], 2)
                ])
              ]),
              _: 1
            }, 8, ["variant", "class"])
          ]),
          _createElementVNode("section", _hoisted_116, [
            _cache[62] || (_cache[62] = _createElementVNode("div", { class: "cv-group-head" }, [
              _createElementVNode("span", { class: "cv-group-title cv-canvas-pill" }, "连接密钥")
            ], -1)),
            _createVNode(_component_VCard, {
              variant: cardVariant.value,
              class: _normalizeClass(cardClass.value)
            }, {
              default: _withCtx(() => [
                _createElementVNode("div", _hoisted_117, [
                  _createElementVNode("div", _hoisted_118, [
                    _cache[61] || (_cache[61] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                      _createElementVNode("div", { class: "cv-item-title" }, "插件密钥"),
                      _createElementVNode("div", { class: "cv-desc mt-1" }, "填进 Cirvel 面板的「MoviePilot」页，换新后旧密钥立即失效。")
                    ], -1)),
                    _createElementVNode("div", _hoisted_119, [
                      _createElementVNode("code", _hoisted_120, _toDisplayString(displayKey.value), 1),
                      _createElementVNode("div", _hoisted_121, [
                        _createVNode(_component_VBtn, {
                          color: "default",
                          size: "small",
                          variant: "text",
                          disabled: !draft.pluginKey,
                          onClick: _cache[15] || (_cache[15] = ($event) => showKey.value = !showKey.value)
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
                          disabled: !runtimeActionsEnabled.value,
                          loading: rotatingKey.value,
                          onClick: requestRotateKey
                        }, {
                          default: _withCtx(() => [
                            _createVNode(_component_VIcon, {
                              icon: "mdi-refresh",
                              size: "16",
                              start: ""
                            }),
                            _cache[60] || (_cache[60] = _createTextVNode(" 换新 ", -1))
                          ]),
                          _: 1
                        }, 8, ["disabled", "loading"])
                      ])
                    ]),
                    runtimeActionBlockedReason.value ? (_openBlock(), _createElementBlock("div", _hoisted_122, _toDisplayString(draft.enabled ? "保存启用后才能换新密钥" : "启用插件后才能换新密钥"), 1)) : _createCommentVNode("", true)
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

const SettingsPanel = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-2cdae873"]]);

export { CirvelSaveBar as C, SettingsPanel as S };
