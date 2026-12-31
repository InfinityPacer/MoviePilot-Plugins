import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { _ as _export_sfc, e as ensureSentencePeriod, b as formatBytes, n as notifyCirvelStatusChanged, u as useHostBridge, c as createCirvelApi } from './layout-BSkPcjfi.js';
import { a as cloudMappingsSignature, s as splitBreakablePath, p as parseSkipCollections, b as protectedTagsSignature, d as skipCollectionsPreviewKey, n as normalizeSeedDays, e as normalizeConfigDraft, f as countConfigDiffs, h as cloneConfigDraft, i as skipCollectionsSignature, P as PluginKeyBox, j as parseProtectedTags, k as serializeConfigPayload } from './pendingMeta-UU0JeuA9.js';

const {defineComponent:_defineComponent$7} = await importShared('vue');

const {resolveComponent:_resolveComponent$7,openBlock:_openBlock$7,createBlock:_createBlock$4,createCommentVNode:_createCommentVNode$7,toDisplayString:_toDisplayString$7,createElementVNode:_createElementVNode$7,normalizeClass:_normalizeClass$7,createTextVNode:_createTextVNode$6,withCtx:_withCtx$6,createVNode:_createVNode$7,createElementBlock:_createElementBlock$7,Transition:_Transition} = await importShared('vue');

const _hoisted_1$7 = {
  key: 0,
  class: "d-flex align-center ga-2 ms-auto flex-shrink-0"
};
const {computed: computed$4,onBeforeUnmount: onBeforeUnmount$2,onMounted: onMounted$2,ref: ref$6} = await importShared('vue');

const _sfc_main$7 = /* @__PURE__ */ _defineComponent$7({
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
    const visible = computed$4(() => props.dirtyCount > 0 || Boolean(props.error));
    const keyboardOpen = ref$6(false);
    const statusTone = computed$4(
      () => props.error ? "error" : props.saving ? "saving" : props.dirtyCount > 0 && props.blocked ? "blocked" : "dirty"
    );
    const statusText = computed$4(
      () => props.error ? props.error : props.saving ? "正在保存…" : props.dirtyCount > 0 && props.blocked ? props.blocked : props.dirtyCount > 0 ? `${props.dirtyCount} 项修改尚未保存` : ""
    );
    function updateKeyboard() {
      if (typeof window !== "undefined" && window.visualViewport) {
        keyboardOpen.value = window.innerHeight - window.visualViewport.height > 120;
      }
    }
    onMounted$2(() => {
      updateKeyboard();
      window.visualViewport?.addEventListener("resize", updateKeyboard);
    });
    onBeforeUnmount$2(() => window.visualViewport?.removeEventListener("resize", updateKeyboard));
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent$7("VIcon");
      const _component_VBtn = _resolveComponent$7("VBtn");
      return _openBlock$7(), _createBlock$4(_Transition, { name: "cv-savebar-slide" }, {
        default: _withCtx$6(() => [
          visible.value ? (_openBlock$7(), _createElementBlock$7("div", {
            key: 0,
            class: _normalizeClass$7([
              props.mode === "page" ? "cv-savebar-wrap--page" : "cv-savebar-wrap--dialog",
              { "cv-savebar-wrap--static": keyboardOpen.value }
            ])
          }, [
            _createElementVNode$7("div", {
              class: _normalizeClass$7(["cv-savebar-card", { "cv-savebar-card--dialog": props.mode === "dialog" }]),
              role: "region",
              "aria-label": "保存设置"
            }, [
              _createElementVNode$7("p", {
                class: _normalizeClass$7(["cv-savebar__text cv-num", `cv-savebar__text--${statusTone.value}`]),
                role: "status",
                "aria-live": "polite"
              }, [
                statusTone.value === "error" ? (_openBlock$7(), _createBlock$4(_component_VIcon, {
                  key: 0,
                  icon: "mdi-alert-circle-outline",
                  size: "16",
                  class: "cv-no-shrink",
                  "aria-hidden": "true"
                })) : statusTone.value === "blocked" ? (_openBlock$7(), _createBlock$4(_component_VIcon, {
                  key: 1,
                  icon: "mdi-information-outline",
                  size: "16",
                  class: "cv-no-shrink",
                  "aria-hidden": "true"
                })) : _createCommentVNode$7("", true),
                _createElementVNode$7("span", null, _toDisplayString$7(statusText.value), 1)
              ], 2),
              props.dirtyCount > 0 ? (_openBlock$7(), _createElementBlock$7("div", _hoisted_1$7, [
                _createVNode$7(_component_VBtn, {
                  color: "default",
                  size: "small",
                  variant: "text",
                  disabled: props.saving,
                  onClick: _cache[0] || (_cache[0] = ($event) => emit("discard"))
                }, {
                  default: _withCtx$6(() => [..._cache[2] || (_cache[2] = [
                    _createTextVNode$6("放弃", -1)
                  ])]),
                  _: 1
                }, 8, ["disabled"]),
                _createVNode$7(_component_VBtn, {
                  color: "primary",
                  size: "small",
                  variant: "flat",
                  loading: props.saving,
                  disabled: props.saving || Boolean(props.blocked),
                  onClick: _cache[1] || (_cache[1] = ($event) => emit("save"))
                }, {
                  default: _withCtx$6(() => [
                    _createTextVNode$6(_toDisplayString$7(props.saving ? "保存中" : "保存"), 1)
                  ]),
                  _: 1
                }, 8, ["loading", "disabled"])
              ])) : _createCommentVNode$7("", true)
            ], 2)
          ], 2)) : _createCommentVNode$7("", true)
        ]),
        _: 1
      });
    };
  }
});

const CirvelSaveBar = /* @__PURE__ */ _export_sfc(_sfc_main$7, [["__scopeId", "data-v-05f758ad"]]);

const {defineComponent:_defineComponent$6} = await importShared('vue');

const {resolveComponent:_resolveComponent$6,createVNode:_createVNode$6,createElementVNode:_createElementVNode$6,openBlock:_openBlock$6,createBlock:_createBlock$3,createCommentVNode:_createCommentVNode$6,unref:_unref$3,toDisplayString:_toDisplayString$6,createTextVNode:_createTextVNode$5,withCtx:_withCtx$5,createElementBlock:_createElementBlock$6,renderList:_renderList$4,Fragment:_Fragment$4,withModifiers:_withModifiers,withKeys:_withKeys,normalizeClass:_normalizeClass$6,vShow:_vShow$3,withDirectives:_withDirectives$3} = await importShared('vue');

const _hoisted_1$6 = { class: "cv-setting-row cv-setting-row--stacked" };
const _hoisted_2$6 = {
  key: 0,
  class: "cv-inline-error",
  role: "alert"
};
const _hoisted_3$6 = { class: "flex-grow-1 cv-desc" };
const _hoisted_4$6 = {
  key: 1,
  class: "d-flex flex-column ga-3"
};
const _hoisted_5$5 = { class: "cv-mapping-mobile-head" };
const _hoisted_6$4 = { class: "cv-meta cv-num" };
const _hoisted_7$4 = { class: "d-flex flex-column ga-1 cv-min-0" };
const _hoisted_8$4 = { class: "cv-field-head" };
const _hoisted_9$4 = ["title"];
const _hoisted_10$4 = { class: "cv-path-field" };
const _hoisted_11$3 = { class: "cv-dir-menu__head" };
const _hoisted_12$3 = ["title"];
const _hoisted_13$3 = {
  key: 1,
  class: "cv-dir-menu__error",
  role: "alert"
};
const _hoisted_14$3 = { class: "cv-meta flex-grow-1" };
const _hoisted_15$3 = ["title", "onClick"];
const _hoisted_16$3 = { class: "cv-dir-option__label" };
const _hoisted_17$3 = ["title"];
const _hoisted_18$2 = { class: "cv-dir-option__lead" };
const _hoisted_19$2 = { class: "cv-dir-option__label" };
const _hoisted_20$2 = {
  key: 0,
  class: "cv-dir-option__badge cv-no-shrink"
};
const _hoisted_21$2 = {
  key: 0,
  class: "cv-dir-menu__empty cv-meta"
};
const _hoisted_22$2 = ["title"];
const _hoisted_23$2 = { class: "cv-dir-option__lead" };
const _hoisted_24$2 = { class: "cv-dir-option__label" };
const _hoisted_25$2 = { class: "cv-dir-option__badge cv-dir-option__badge--primary cv-num cv-no-shrink" };
const _hoisted_26$1 = ["title"];
const _hoisted_27$1 = { class: "cv-dir-option__lead" };
const _hoisted_28$1 = { class: "cv-dir-option__label" };
const _hoisted_29$1 = { class: "cv-dir-option__badge cv-no-shrink" };
const _hoisted_30$1 = {
  key: 3,
  class: "cv-dir-menu__empty cv-meta"
};
const _hoisted_31$1 = {
  class: "cv-mapping-arrow text-medium-emphasis",
  "aria-hidden": "true"
};
const _hoisted_32$1 = { class: "cv-mapping-cloud-pair" };
const _hoisted_33$1 = { class: "d-flex flex-column ga-1 cv-min-0" };
const _hoisted_34$1 = { class: "d-flex flex-column ga-1 cv-min-0" };
const _hoisted_35$1 = { class: "cv-path-field" };
const _hoisted_36$1 = { class: "cv-dir-menu__head" };
const _hoisted_37$1 = ["title"];
const _hoisted_38$1 = { class: "d-flex align-center ga-1 cv-no-shrink" };
const _hoisted_39$1 = {
  key: 1,
  class: "cv-dir-menu__error",
  role: "alert"
};
const _hoisted_40$1 = { class: "cv-meta flex-grow-1" };
const _hoisted_41$1 = ["title", "onClick"];
const _hoisted_42 = { class: "cv-dir-option__label" };
const _hoisted_43 = {
  class: "cv-dir-option__head",
  title: "/"
};
const _hoisted_44 = { class: "cv-dir-option__lead" };
const _hoisted_45 = {
  key: 2,
  class: "cv-dir-menu__empty cv-meta"
};
const _hoisted_46 = { class: "cv-dir-option__head" };
const _hoisted_47 = { class: "cv-dir-option__lead cv-num" };
const _hoisted_48 = { class: "cv-dir-option__label" };
const _hoisted_49 = ["title"];
const _hoisted_50 = { class: "cv-dir-option__lead" };
const _hoisted_51 = { class: "cv-dir-option__label" };
const _hoisted_52 = {
  key: 5,
  class: "cv-dir-menu__empty cv-meta"
};
const _hoisted_53 = { class: "cv-mapping-remove" };
const _hoisted_54 = {
  key: 2,
  class: "cv-meta"
};
const _hoisted_55 = { class: "d-flex flex-wrap align-center ga-2" };
const _hoisted_56 = {
  key: 1,
  class: "cv-meta"
};
const _hoisted_57 = {
  key: 2,
  class: "cv-meta"
};
const _hoisted_58 = {
  key: 0,
  class: "cv-subbox"
};
const _hoisted_59 = { class: "d-flex flex-column ga-3" };
const _hoisted_60 = { class: "d-flex flex-wrap align-center justify-space-between ga-2" };
const _hoisted_61 = { class: "cv-meta cv-mono" };
const _hoisted_62 = {
  key: 1,
  class: "cv-desc mt-2"
};
const _hoisted_63 = {
  key: 2,
  class: "cv-desc mt-2"
};
const _hoisted_64 = {
  key: 3,
  class: "d-flex flex-column ga-3 mt-2 cv-list-reset"
};
const _hoisted_65 = { class: "d-flex align-center ga-2" };
const _hoisted_66 = { class: "cv-desc" };
const _hoisted_67 = {
  key: 0,
  class: "cv-meta cv-num cv-no-shrink"
};
const _hoisted_68 = { class: "d-flex flex-column ga-1 mt-1" };
const _hoisted_69 = { class: "cv-mono cv-meta" };
const _hoisted_70 = { class: "cv-mono cv-meta" };
const _hoisted_71 = { class: "cv-path-badge" };
const {computed: computed$3,nextTick,ref: ref$5,watch: watch$3} = await importShared('vue');
const _sfc_main$6 = /* @__PURE__ */ _defineComponent$6({
  __name: "CloudMappingsSection",
  props: {
    visible: { type: Boolean },
    mappings: {},
    baselineSig: {},
    api: {},
    toast: {}
  },
  emits: ["update:mappings", "validation-change"],
  setup(__props, { expose: __expose, emit: __emit }) {
    const AUX_LEAF_DIR_RE = /^(?:season\s*\d+|s\d{1,3}|specials?|sps?|ova|oad|特别篇|bdmv|stream|video_ts|cd\s*\d+|dis[ck]\s*\d+|dvd\s*\d+|extras?)$/i;
    const props = __props;
    const emit = __emit;
    let rowSeq = 0;
    const candidates = ref$5({
      plex_roots: [],
      plex_subdirs: [],
      plex_error: null,
      storages: [],
      cloud_dirs: [],
      cloud_error: null
    });
    const candidatesLoaded = ref$5(false);
    const loadingCandidates = ref$5(false);
    const loadError = ref$5(null);
    const rows = ref$5([]);
    const previewing = ref$5(false);
    const previews = ref$5(null);
    const checkedSig = ref$5(props.baselineSig);
    const plexSubdirsCache = /* @__PURE__ */ new Map();
    const cloudDirsCache = /* @__PURE__ */ new Map();
    const menuListEls = /* @__PURE__ */ new Map();
    function setMenuListEl(rowId, side, target) {
      const key = `${rowId}:${side}`;
      const el = target instanceof HTMLElement ? target : target && typeof target === "object" && "$el" in target && target.$el instanceof HTMLElement ? target.$el : null;
      if (el) menuListEls.set(key, el);
      else menuListEls.delete(key);
    }
    function resetMenuScroll(rowId, side) {
      void nextTick(() => {
        const el = menuListEls.get(`${rowId}:${side}`);
        if (el) el.scrollTop = 0;
      });
    }
    function normalizePosixPath(raw) {
      const cleaned = raw.trim().replaceAll("\\", "/");
      if (!cleaned) return "";
      const segs = cleaned.split("/").filter(Boolean);
      return segs.length === 0 ? "/" : `/${segs.join("/")}`;
    }
    function splitSegments(p) {
      const norm = normalizePosixPath(p);
      if (!norm || norm === "/") return [];
      return norm.split("/").filter(Boolean);
    }
    function pathBasename(p) {
      const segs = splitSegments(p);
      return segs.length > 0 ? segs[segs.length - 1] : "/";
    }
    function parentPath(p) {
      const norm = normalizePosixPath(p);
      if (!norm || norm === "/") return null;
      const idx = norm.lastIndexOf("/");
      return idx <= 0 ? "/" : norm.slice(0, idx);
    }
    function isSameOrUnder(path, ancestor) {
      const p = normalizePosixPath(path);
      const a = normalizePosixPath(ancestor);
      if (!p || !a) return false;
      if (a === "/") return p.startsWith("/");
      return p === a || p.startsWith(`${a}/`);
    }
    function isStrmRoot(r) {
      return r.path.toLowerCase().includes("strm") || (r.library_title || "").toLowerCase().includes("strm");
    }
    function serverKeyOf(r) {
      return r.server_id || r.server_name || "";
    }
    function libraryIdentity(r) {
      return `${serverKeyOf(r)}::${r.library_id || r.library_title || normalizePosixPath(r.path)}`;
    }
    function hasReleaseYearToken(name) {
      for (let i = 0; i <= name.length - 4; i += 1) {
        const c0 = name.charCodeAt(i);
        const c1 = name.charCodeAt(i + 1);
        const c2 = name.charCodeAt(i + 2);
        const c3 = name.charCodeAt(i + 3);
        const is19Or20 = c0 === 49 && c1 === 57 || c0 === 50 && c1 === 48;
        const isDigits = c2 >= 48 && c2 <= 57 && c3 >= 48 && c3 <= 57;
        if (!is19Or20 || !isDigits) continue;
        const prev = i > 0 ? name.charCodeAt(i - 1) : 0;
        const next = i + 4 < name.length ? name.charCodeAt(i + 4) : 0;
        const prevDigit = prev >= 48 && prev <= 57;
        const nextDigit = next >= 48 && next <= 57;
        if (!prevDigit && !nextDigit) return true;
      }
      return false;
    }
    function isMassMediaLeafList(subdirs) {
      if (subdirs.length > 24) return true;
      if (subdirs.length < 6) return false;
      let leafLike = 0;
      for (const dir of subdirs) {
        const base = pathBasename(dir);
        if (hasReleaseYearToken(base) || AUX_LEAF_DIR_RE.test(base)) leafLike += 1;
      }
      return leafLike * 2 >= subdirs.length;
    }
    const toInputs = (list) => list.map((r) => ({
      plex_prefix: r.plexPrefix.trim(),
      storage: r.storage.trim(),
      cloud_prefix: r.cloudPrefix.trim(),
      server_id: r.serverId
    }));
    function matchRoot(plexPrefix, serverId) {
      const norm = normalizePosixPath(plexPrefix);
      if (!norm) return void 0;
      return candidates.value.plex_roots.filter((r) => {
        if (serverId && r.server_id && r.server_id !== serverId) return false;
        const rn = normalizePosixPath(r.path);
        return Boolean(rn) && isSameOrUnder(norm, rn);
      }).sort((a, b) => normalizePosixPath(b.path).length - normalizePosixPath(a.path).length)[0];
    }
    function resolveServerIdForPath(plexPrefix, currentServerId) {
      const norm = normalizePosixPath(plexPrefix);
      if (!norm) return currentServerId;
      const overlapping = candidates.value.plex_roots.filter((r) => {
        const rn = normalizePosixPath(r.path);
        return Boolean(rn) && (isSameOrUnder(norm, rn) || isSameOrUnder(rn, norm));
      });
      if (currentServerId && overlapping.some((r) => r.server_id === currentServerId)) return currentServerId;
      const serverIds = new Set(overlapping.map((r) => r.server_id).filter((id) => Boolean(id)));
      if (serverIds.size === 1) return [...serverIds][0];
      if (serverIds.size > 1) return null;
      const allServerIds = new Set(
        candidates.value.plex_roots.map((r) => r.server_id).filter((id) => Boolean(id))
      );
      return allServerIds.size === 1 ? [...allServerIds][0] : currentServerId;
    }
    function makeRow(item) {
      rowSeq += 1;
      const root = matchRoot(item.plex_prefix, item.server_id);
      return {
        rowId: `row-${rowSeq}`,
        plexPrefix: item.plex_prefix,
        serverId: item.server_id ?? root?.server_id ?? resolveServerIdForPath(item.plex_prefix, null),
        plexSubdirs: [],
        plexMenuOpen: false,
        loadingPlex: false,
        plexError: null,
        plexReqSeq: 0,
        storage: item.storage,
        cloudPrefix: item.cloud_prefix,
        cloudSubdirs: [],
        cloudMenuOpen: false,
        expandCloudLeafDirs: false,
        loadingCloud: false,
        cloudError: null,
        cloudReqSeq: 0
      };
    }
    function closeAllMenus(except) {
      for (const r of rows.value) {
        if (!except || except.rowId !== r.rowId || except.side !== "plex") r.plexMenuOpen = false;
        if (!except || except.rowId !== r.rowId || except.side !== "cloud") r.cloudMenuOpen = false;
      }
    }
    async function loadPlexSubdirs(row, force = false) {
      const norm = normalizePosixPath(row.plexPrefix);
      const root = matchRoot(norm, row.serverId);
      if (!norm || !root) {
        row.plexReqSeq += 1;
        row.plexSubdirs = [];
        row.plexError = null;
        row.loadingPlex = false;
        return;
      }
      const cacheKey = `${serverKeyOf(root)}::${root.library_id}::${norm}`;
      if (!force && plexSubdirsCache.has(cacheKey)) {
        row.plexReqSeq += 1;
        row.plexSubdirs = plexSubdirsCache.get(cacheKey) ?? [];
        row.plexError = null;
        row.loadingPlex = false;
        return;
      }
      row.plexReqSeq += 1;
      const seq = row.plexReqSeq;
      row.loadingPlex = true;
      row.plexError = null;
      try {
        const res = await props.api.getCloudMappingCandidates({
          plex_server: root.server_name || void 0,
          plex_section_id: root.library_id,
          plex_parent: norm
        });
        if (seq !== row.plexReqSeq) return;
        if (res.ok && res.data) {
          if (res.data.plex_error) {
            row.plexError = res.data.plex_error;
            row.plexSubdirs = [];
          } else {
            row.plexSubdirs = res.data.plex_subdirs;
            plexSubdirsCache.set(cacheKey, res.data.plex_subdirs);
          }
        } else if (!res.ok) {
          row.plexError = res.message;
          row.plexSubdirs = [];
        }
      } finally {
        if (seq === row.plexReqSeq) row.loadingPlex = false;
      }
    }
    async function loadCloudDirs(row, parent, force = false) {
      if (!row.storage) {
        row.cloudReqSeq += 1;
        row.cloudSubdirs = [];
        row.cloudError = null;
        row.loadingCloud = false;
        return;
      }
      const target = normalizePosixPath(parent ?? row.cloudPrefix) || "/";
      const cacheKey = `${row.storage}::${target}`;
      if (!force && cloudDirsCache.has(cacheKey)) {
        row.cloudReqSeq += 1;
        row.cloudSubdirs = cloudDirsCache.get(cacheKey) ?? [];
        row.cloudError = null;
        row.loadingCloud = false;
        return;
      }
      row.cloudReqSeq += 1;
      const seq = row.cloudReqSeq;
      row.loadingCloud = true;
      row.cloudError = null;
      try {
        const res = await props.api.getCloudMappingCandidates({
          storage: row.storage,
          cloud_parent: target
        });
        if (seq !== row.cloudReqSeq) return;
        if (res.ok && res.data) {
          if (res.data.cloud_error) {
            row.cloudError = res.data.cloud_error;
            row.cloudSubdirs = [];
          } else {
            const dirs = res.data.cloud_dirs.map((d) => normalizePosixPath(d.path)).filter(Boolean);
            row.cloudSubdirs = dirs;
            cloudDirsCache.set(cacheKey, dirs);
          }
        } else if (!res.ok) {
          row.cloudError = res.message;
          row.cloudSubdirs = [];
        }
      } finally {
        if (seq === row.cloudReqSeq) row.loadingCloud = false;
      }
    }
    async function loadCandidates(force = false) {
      if (loadingCandidates.value || candidatesLoaded.value && !force) return;
      loadingCandidates.value = true;
      loadError.value = null;
      if (force) {
        plexSubdirsCache.clear();
        cloudDirsCache.clear();
      }
      try {
        const res = await props.api.getCloudMappingCandidates();
        if (res.ok && res.data) {
          candidates.value = res.data;
          candidatesLoaded.value = true;
          for (const r of rows.value) {
            if (!r.serverId && r.plexPrefix) {
              r.serverId = resolveServerIdForPath(r.plexPrefix, null);
            }
          }
        } else if (!res.ok) {
          loadError.value = res.message;
        }
      } finally {
        loadingCandidates.value = false;
      }
    }
    watch$3(
      () => props.mappings,
      (next) => {
        const nextSig = cloudMappingsSignature(next);
        if (nextSig === cloudMappingsSignature(toInputs(rows.value))) return;
        rows.value = next.map(makeRow);
        previews.value = null;
        checkedSig.value = nextSig === props.baselineSig ? props.baselineSig : "";
      },
      { deep: true, immediate: true }
    );
    watch$3(
      () => props.baselineSig,
      (next) => {
        checkedSig.value = next;
        previews.value = null;
      }
    );
    watch$3(
      () => props.visible,
      (vis) => {
        if (vis) void loadCandidates();
        else {
          previews.value = null;
          closeAllMenus();
        }
      },
      { immediate: true }
    );
    const currentInputs = computed$3(() => toInputs(rows.value));
    const currentSig = computed$3(() => cloudMappingsSignature(currentInputs.value));
    const directoryError = computed$3(
      () => loadError.value || candidates.value.plex_error || candidates.value.cloud_error || null
    );
    const hasConfigured = computed$3(
      () => rows.value.some((r) => normalizePosixPath(r.plexPrefix) && r.storage.trim() && normalizePosixPath(r.cloudPrefix))
    );
    const hasIncomplete = computed$3(
      () => rows.value.some((r) => {
        const n = [r.plexPrefix.trim(), r.storage.trim(), r.cloudPrefix.trim()].filter(Boolean).length;
        return n > 0 && n < 3;
      })
    );
    const missingRequired = computed$3(() => props.visible && !hasConfigured.value);
    const needsPreview = computed$3(
      () => props.visible && hasConfigured.value && currentSig.value !== props.baselineSig && checkedSig.value !== currentSig.value
    );
    watch$3(
      [hasConfigured, hasIncomplete, needsPreview, missingRequired],
      ([configured, inc, need, missing]) => emit("validation-change", {
        hasConfigured: configured,
        hasIncomplete: inc,
        needsPreview: need,
        missingRequired: missing
      }),
      { immediate: true }
    );
    const multiPlex = computed$3(() => new Set(candidates.value.plex_roots.map(serverKeyOf)).size > 1);
    const plexCommonAncestors = computed$3(() => {
      const byServer = /* @__PURE__ */ new Map();
      for (const r of candidates.value.plex_roots) {
        const norm = normalizePosixPath(r.path);
        if (!norm || norm === "/") continue;
        const key = serverKeyOf(r);
        const list = byServer.get(key);
        if (list) list.push(r);
        else byServer.set(key, [r]);
      }
      const out = [];
      for (const [serverKey, serverRoots] of byServer.entries()) {
        const stats = /* @__PURE__ */ new Map();
        for (const r of serverRoots) {
          const segs = splitSegments(r.path);
          const lid = libraryIdentity(r);
          const strm = isStrmRoot(r);
          for (let i = 1; i <= segs.length; i += 1) {
            const prefix = `/${segs.slice(0, i).join("/")}`;
            let entry = stats.get(prefix);
            if (!entry) {
              entry = {
                libIds: /* @__PURE__ */ new Set(),
                titles: [],
                strmCount: 0,
                totalRoots: 0,
                hasStrictDescendant: false,
                serverId: r.server_id,
                serverName: r.server_name
              };
              stats.set(prefix, entry);
            }
            entry.libIds.add(lid);
            if (r.library_title && !entry.titles.includes(r.library_title)) entry.titles.push(r.library_title);
            entry.totalRoots += 1;
            if (strm) entry.strmCount += 1;
            if (i < segs.length) entry.hasStrictDescendant = true;
          }
        }
        const candidatesList = [...stats.entries()].filter(([, info]) => info.libIds.size >= 2 && info.hasStrictDescendant);
        for (const [prefix, info] of candidatesList) {
          const hasTighterSameCoverage = candidatesList.some(
            ([otherPath, otherInfo]) => otherPath.length > prefix.length && otherPath.startsWith(`${prefix}/`) && otherInfo.libIds.size === info.libIds.size
          );
          if (hasTighterSameCoverage) continue;
          out.push({
            serverKey,
            serverId: info.serverId,
            serverName: info.serverName,
            path: prefix,
            libraryCount: info.libIds.size,
            libraryTitles: info.titles,
            isStrm: info.strmCount > 0 || prefix.toLowerCase().includes("strm"),
            allStrm: info.strmCount === info.totalRoots && info.totalRoots > 0
          });
        }
      }
      return out.sort((a, b) => {
        if (a.allStrm !== b.allStrm) return Number(b.allStrm) - Number(a.allStrm);
        if (a.isStrm !== b.isStrm) return Number(b.isStrm) - Number(a.isStrm);
        if (a.libraryCount !== b.libraryCount) return b.libraryCount - a.libraryCount;
        const depthDiff = splitSegments(a.path).length - splitSegments(b.path).length;
        if (depthDiff !== 0) return depthDiff;
        return a.path.localeCompare(b.path);
      });
    });
    const groupedPlexRoots = computed$3(() => {
      const map = /* @__PURE__ */ new Map();
      for (const r of candidates.value.plex_roots) {
        const norm = normalizePosixPath(r.path);
        if (!norm) continue;
        const sKey = serverKeyOf(r);
        const key = `${sKey}::${norm}`;
        const existing = map.get(key);
        const strm = isStrmRoot(r);
        if (existing) {
          if (r.library_title && !existing.titles.includes(r.library_title)) existing.titles.push(r.library_title);
          if (strm) existing.isStrm = true;
        } else {
          map.set(key, {
            key,
            serverKey: sKey,
            serverId: r.server_id,
            serverName: r.server_name,
            path: norm,
            titles: r.library_title ? [r.library_title] : [],
            badge: "",
            isStrm: strm
          });
        }
      }
      const out = [...map.values()].map((item) => {
        const primary = item.titles.find((t) => t.toLowerCase().includes("strm")) || [...item.titles].sort((a, b) => a.length - b.length)[0] || "";
        const badge = item.titles.length > 1 ? `${primary} +${item.titles.length - 1}` : primary || "媒体库";
        return { ...item, badge };
      });
      return out.sort((a, b) => Number(b.isStrm) - Number(a.isStrm) || a.path.localeCompare(b.path));
    });
    function coveredLibrariesForRow(row) {
      const norm = normalizePosixPath(row.plexPrefix);
      if (!norm) return [];
      const seen = /* @__PURE__ */ new Set();
      const out = [];
      for (const r of candidates.value.plex_roots) {
        if (row.serverId && r.server_id && r.server_id !== row.serverId) continue;
        const rn = normalizePosixPath(r.path);
        if (!rn || !isSameOrUnder(rn, norm)) continue;
        const id = libraryIdentity(r);
        if (seen.has(id)) continue;
        seen.add(id);
        out.push(r);
      }
      return out;
    }
    function plexCoverageCount(row) {
      return coveredLibrariesForRow(row).length;
    }
    function plexCoverageTooltip(row) {
      const libs = coveredLibrariesForRow(row);
      const names = libs.map((l) => l.library_title).filter(Boolean);
      if (names.length === 0) return `已覆盖 ${libs.length} 个媒体库`;
      const preview = names.slice(0, 8).join("、");
      return names.length > 8 ? `覆盖：${preview} 等 ${libs.length} 个媒体库` : `覆盖：${preview}`;
    }
    function canStepUpPlex(row) {
      return parentPath(row.plexPrefix) !== null;
    }
    function derivePlexChildrenFromRoots(row) {
      const norm = normalizePosixPath(row.plexPrefix);
      if (!norm) return [];
      const scoped = candidates.value.plex_roots.filter((r) => !row.serverId || !r.server_id || r.server_id === row.serverId);
      const source = scoped.length > 0 ? scoped : candidates.value.plex_roots;
      const children = /* @__PURE__ */ new Map();
      for (const r of source) {
        const rn = normalizePosixPath(r.path);
        if (!rn || rn === norm || !isSameOrUnder(rn, norm)) continue;
        const rest = norm === "/" ? rn.slice(1) : rn.slice(norm.length + 1);
        const seg = rest.split("/")[0];
        if (!seg) continue;
        const childPath = norm === "/" ? `/${seg}` : `${norm}/${seg}`;
        let entry = children.get(childPath);
        if (!entry) {
          entry = { name: seg, libIds: /* @__PURE__ */ new Set(), exactTitles: [], isStrm: false };
          children.set(childPath, entry);
        }
        entry.libIds.add(libraryIdentity(r));
        if (rn === childPath && r.library_title && !entry.exactTitles.includes(r.library_title)) {
          entry.exactTitles.push(r.library_title);
        }
        if (isStrmRoot(r)) entry.isStrm = true;
      }
      return [...children.entries()].map(([path, info]) => {
        let badge;
        if (info.libIds.size >= 2) badge = `${info.libIds.size} 个库`;
        else if (info.exactTitles.length > 0) badge = info.exactTitles[0];
        else badge = "下级目录";
        return { path, name: info.name, badge, isStrm: info.isStrm };
      }).sort((a, b) => Number(b.isStrm) - Number(a.isStrm) || a.name.localeCompare(b.name));
    }
    function plexDirectChildren(row) {
      const map = /* @__PURE__ */ new Map();
      for (const child of derivePlexChildrenFromRoots(row)) {
        map.set(child.path, child);
      }
      if (matchRoot(row.plexPrefix, row.serverId)) {
        for (const sub of row.plexSubdirs) {
          const norm = normalizePosixPath(sub);
          if (!norm || map.has(norm)) continue;
          map.set(norm, { path: norm, name: pathBasename(norm), badge: "下级目录", isStrm: false });
        }
      }
      return [...map.values()];
    }
    function plexFallbackRoots(row) {
      const commonKeys = new Set(plexCommonAncestors.value.map((c) => `${c.serverKey}::${c.path}`));
      const childPaths = new Set(plexDirectChildren(row).map((c) => c.path));
      return groupedPlexRoots.value.filter((item) => {
        if (commonKeys.has(item.key)) return false;
        if (row.plexPrefix && childPaths.has(item.path) && (!row.serverId || item.serverId === row.serverId)) return false;
        return true;
      });
    }
    function isSamePlexSelection(row, path, serverId) {
      const norm = normalizePosixPath(row.plexPrefix);
      if (!norm || norm !== normalizePosixPath(path)) return false;
      if (multiPlex.value && row.serverId && serverId && row.serverId !== serverId) return false;
      return true;
    }
    function formatPlexLabel(serverName, path) {
      return multiPlex.value && serverName ? `${serverName} · ${path}` : path;
    }
    function shouldCollapseCloudSubdirs(row) {
      const norm = normalizePosixPath(row.cloudPrefix);
      return Boolean(norm && norm !== "/" && !row.expandCloudLeafDirs && isMassMediaLeafList(row.cloudSubdirs));
    }
    function cloudParentForRow(row) {
      return parentPath(row.cloudPrefix);
    }
    function normalizedCloudDisplay(row) {
      return normalizePosixPath(row.cloudPrefix) || "/";
    }
    function updatePlexInput(row, value) {
      row.plexPrefix = value ?? "";
      row.serverId = resolveServerIdForPath(row.plexPrefix, row.serverId);
      row.plexError = null;
      emit("update:mappings", toInputs(rows.value));
    }
    function commitPlexInput(row) {
      const normalized = normalizePosixPath(row.plexPrefix);
      if (normalized !== row.plexPrefix) {
        row.plexPrefix = normalized;
        row.serverId = resolveServerIdForPath(normalized, row.serverId);
        emit("update:mappings", toInputs(rows.value));
      }
    }
    function selectPlexPath(row, nextPath, nextServerId) {
      const normalized = normalizePosixPath(nextPath);
      row.plexPrefix = normalized;
      row.serverId = nextServerId !== void 0 ? nextServerId : resolveServerIdForPath(normalized, row.serverId);
      row.plexError = null;
      emit("update:mappings", toInputs(rows.value));
      if (row.plexMenuOpen) {
        resetMenuScroll(row.rowId, "plex");
        if (matchRoot(normalized, row.serverId)) void loadPlexSubdirs(row);
        else {
          row.plexReqSeq += 1;
          row.plexSubdirs = [];
          row.loadingPlex = false;
        }
      }
    }
    async function togglePlexMenu(row) {
      if (row.plexMenuOpen) {
        row.plexMenuOpen = false;
        return;
      }
      closeAllMenus({ rowId: row.rowId, side: "plex" });
      row.plexMenuOpen = true;
      resetMenuScroll(row.rowId, "plex");
      if (!candidatesLoaded.value) await loadCandidates();
      const norm = normalizePosixPath(row.plexPrefix);
      if (norm && matchRoot(norm, row.serverId)) {
        void loadPlexSubdirs(row);
      } else {
        row.plexSubdirs = [];
        row.plexError = null;
      }
    }
    function updateCloudInput(row, value) {
      row.cloudPrefix = value ?? "";
      row.expandCloudLeafDirs = false;
      row.cloudError = null;
      emit("update:mappings", toInputs(rows.value));
    }
    function commitCloudInput(row) {
      const normalized = normalizePosixPath(row.cloudPrefix);
      if (normalized !== row.cloudPrefix) {
        row.cloudPrefix = normalized;
        emit("update:mappings", toInputs(rows.value));
      }
    }
    function selectStorage(row, storageId) {
      row.cloudReqSeq += 1;
      row.storage = storageId || "";
      row.cloudPrefix = row.storage ? "/" : "";
      row.cloudSubdirs = [];
      row.cloudError = null;
      row.loadingCloud = false;
      row.expandCloudLeafDirs = false;
      row.cloudMenuOpen = false;
      emit("update:mappings", toInputs(rows.value));
    }
    function selectCloudPath(row, nextPath) {
      const normalized = normalizePosixPath(nextPath) || "/";
      row.cloudPrefix = normalized;
      row.expandCloudLeafDirs = false;
      row.cloudError = null;
      emit("update:mappings", toInputs(rows.value));
      if (row.cloudMenuOpen && row.storage) {
        resetMenuScroll(row.rowId, "cloud");
        void loadCloudDirs(row, normalized);
      }
    }
    async function toggleCloudMenu(row) {
      if (!row.storage) return;
      if (row.cloudMenuOpen) {
        row.cloudMenuOpen = false;
        return;
      }
      closeAllMenus({ rowId: row.rowId, side: "cloud" });
      row.cloudMenuOpen = true;
      row.expandCloudLeafDirs = false;
      resetMenuScroll(row.rowId, "cloud");
      void loadCloudDirs(row, normalizePosixPath(row.cloudPrefix) || "/");
    }
    function pickDefaultPlexTarget() {
      const coveredByExisting = (root) => rows.value.some((row) => {
        const rp = normalizePosixPath(row.plexPrefix);
        if (!rp) return false;
        if (row.serverId && root.server_id && row.serverId !== root.server_id) return false;
        return isSameOrUnder(root.path, rp);
      });
      const uncoveredAll = candidates.value.plex_roots.filter((r) => normalizePosixPath(r.path) && !coveredByExisting(r));
      if (uncoveredAll.length === 0) return { path: "", serverId: null };
      const uncoveredStrm = uncoveredAll.filter(isStrmRoot);
      const pool = uncoveredStrm.length > 0 ? uncoveredStrm : uncoveredAll;
      const groups = /* @__PURE__ */ new Map();
      for (const r of pool) {
        const segs = splitSegments(r.path);
        if (segs.length === 0) continue;
        const groupKey = `${serverKeyOf(r)}::/${segs[0]}`;
        let g = groups.get(groupKey);
        if (!g) {
          g = { serverId: r.server_id, segLists: [], libIds: /* @__PURE__ */ new Set(), strmHits: 0 };
          groups.set(groupKey, g);
        }
        g.segLists.push(segs);
        g.libIds.add(libraryIdentity(r));
        if (isStrmRoot(r)) g.strmHits += 1;
      }
      const ranked = [...groups.values()].map((g) => {
        let commonLen = g.segLists[0].length;
        for (const segs of g.segLists.slice(1)) {
          let i = 0;
          while (i < commonLen && i < segs.length && segs[i] === g.segLists[0][i]) i += 1;
          commonLen = i;
        }
        const path = `/${g.segLists[0].slice(0, Math.max(1, commonLen)).join("/")}`;
        return {
          path,
          serverId: g.serverId,
          libCount: g.libIds.size,
          isStrm: g.strmHits > 0
        };
      }).sort((a, b) => {
        if (a.isStrm !== b.isStrm) return Number(b.isStrm) - Number(a.isStrm);
        if (a.libCount !== b.libCount) return b.libCount - a.libCount;
        return a.path.localeCompare(b.path);
      });
      return ranked[0] ? { path: ranked[0].path, serverId: ranked[0].serverId } : { path: "", serverId: null };
    }
    function addRow() {
      closeAllMenus();
      const defPlex = pickDefaultPlexTarget();
      const defStorage = candidates.value.storages.length === 1 ? candidates.value.storages[0].id : "";
      const row = makeRow({
        plex_prefix: defPlex.path,
        server_id: defPlex.serverId,
        storage: defStorage,
        cloud_prefix: defStorage ? "/" : ""
      });
      rows.value.push(row);
      emit("update:mappings", toInputs(rows.value));
    }
    function removeRow(id) {
      rows.value = rows.value.filter((r) => r.rowId !== id);
      emit("update:mappings", toInputs(rows.value));
    }
    function normalizeAllRows() {
      let changed = false;
      for (const r of rows.value) {
        const np = normalizePosixPath(r.plexPrefix);
        const nc = normalizePosixPath(r.cloudPrefix);
        if (np !== r.plexPrefix) {
          r.plexPrefix = np;
          r.serverId = resolveServerIdForPath(np, r.serverId);
          changed = true;
        }
        if (nc !== r.cloudPrefix) {
          r.cloudPrefix = nc;
          changed = true;
        }
      }
      if (changed) emit("update:mappings", toInputs(rows.value));
    }
    async function runPreview() {
      normalizeAllRows();
      if (hasIncomplete.value || !hasConfigured.value)
        return void props.toast?.warning?.("请把每一条对应的 Plex 目录、网盘存储和网盘目录都填写完整");
      const complete = currentInputs.value.filter((i) => i.plex_prefix && i.storage && i.cloud_prefix);
      if (!complete.length) {
        previews.value = [];
        checkedSig.value = currentSig.value;
        return;
      }
      previewing.value = true;
      try {
        const results = await Promise.all(complete.map((i) => props.api.previewCloudMapping({ ...i, sample_limit: 5 })));
        const err = results.find((r) => !r.ok);
        if (err && !err.ok) return void props.toast?.error?.(err.message);
        previews.value = results.filter((r) => r.ok && r.data).map((r) => r.data);
        checkedSig.value = currentSig.value;
      } finally {
        previewing.value = false;
      }
    }
    const SAMPLE_MSG = {
      matched: "已对上网盘视频",
      missing: "网盘里没有找到对应视频，这一部不会自动删。",
      ambiguous: "网盘里找到多个同名文件，为避免误删不会自动处理。",
      is_dir: "对应位置是文件夹不是视频，不会自动删。"
    };
    const sampleMsg = (s) => SAMPLE_MSG[s.status] ?? ensureSentencePeriod(s.message);
    function resetPreview() {
      previews.value = null;
      checkedSig.value = props.baselineSig;
    }
    __expose({ resetPreview });
    return (_ctx, _cache) => {
      const _component_VDivider = _resolveComponent$6("VDivider");
      const _component_VSkeletonLoader = _resolveComponent$6("VSkeletonLoader");
      const _component_VIcon = _resolveComponent$6("VIcon");
      const _component_VBtn = _resolveComponent$6("VBtn");
      const _component_VTextField = _resolveComponent$6("VTextField");
      const _component_VProgressLinear = _resolveComponent$6("VProgressLinear");
      const _component_VListItem = _resolveComponent$6("VListItem");
      const _component_VList = _resolveComponent$6("VList");
      const _component_VSheet = _resolveComponent$6("VSheet");
      const _component_VMenu = _resolveComponent$6("VMenu");
      const _component_VSelect = _resolveComponent$6("VSelect");
      const _component_VChip = _resolveComponent$6("VChip");
      const _component_VExpandTransition = _resolveComponent$6("VExpandTransition");
      return _openBlock$6(), _createBlock$3(_component_VExpandTransition, null, {
        default: _withCtx$5(() => [
          _withDirectives$3(_createElementVNode$6("div", null, [
            _createVNode$6(_component_VDivider),
            _createElementVNode$6("div", _hoisted_1$6, [
              _cache[25] || (_cache[25] = _createElementVNode$6("div", null, [
                _createElementVNode$6("div", { class: "cv-item-title" }, "网盘目录对应"),
                _createElementVNode$6("div", { class: "cv-desc mt-1" }, " 删除网盘文件与同步移除 STRM 共用这里的目录对应，支持直接输入或点选路径。多个媒体库共用同一上级目录时填一条总目录即可，改动后先试算再保存。 ")
              ], -1)),
              loadingCandidates.value && !candidatesLoaded.value ? (_openBlock$6(), _createBlock$3(_component_VSkeletonLoader, {
                key: 0,
                type: "list-item"
              })) : (_openBlock$6(), _createElementBlock$6(_Fragment$4, { key: 1 }, [
                directoryError.value ? (_openBlock$6(), _createElementBlock$6("div", _hoisted_2$6, [
                  _createVNode$6(_component_VIcon, {
                    icon: "mdi-alert-circle-outline",
                    color: "warning",
                    size: "16",
                    class: "cv-no-shrink"
                  }),
                  _createElementVNode$6("span", _hoisted_3$6, _toDisplayString$6(_unref$3(ensureSentencePeriod)(directoryError.value)), 1),
                  _createVNode$6(_component_VBtn, {
                    color: "default",
                    size: "x-small",
                    variant: "outlined",
                    loading: loadingCandidates.value,
                    onClick: _cache[0] || (_cache[0] = ($event) => loadCandidates(true))
                  }, {
                    default: _withCtx$5(() => [..._cache[3] || (_cache[3] = [
                      _createTextVNode$5("重试", -1)
                    ])]),
                    _: 1
                  }, 8, ["loading"])
                ])) : _createCommentVNode$6("", true),
                rows.value.length > 0 ? (_openBlock$6(), _createElementBlock$6("div", _hoisted_4$6, [
                  (_openBlock$6(true), _createElementBlock$6(_Fragment$4, null, _renderList$4(rows.value, (row, rowIdx) => {
                    return _openBlock$6(), _createElementBlock$6("div", {
                      key: row.rowId,
                      class: "cv-mapping-row"
                    }, [
                      _createElementVNode$6("div", _hoisted_5$5, [
                        _createElementVNode$6("span", _hoisted_6$4, "对应 " + _toDisplayString$6(rowIdx + 1) + " · Plex → 网盘", 1),
                        _createVNode$6(_component_VBtn, {
                          "aria-label": "移除这条目录对应",
                          color: "default",
                          icon: "",
                          size: "x-small",
                          variant: "text",
                          onClick: ($event) => removeRow(row.rowId)
                        }, {
                          default: _withCtx$5(() => [
                            _createVNode$6(_component_VIcon, {
                              icon: "mdi-close",
                              size: "17"
                            })
                          ]),
                          _: 1
                        }, 8, ["onClick"])
                      ]),
                      _createElementVNode$6("div", _hoisted_7$4, [
                        _createElementVNode$6("div", _hoisted_8$4, [
                          _cache[4] || (_cache[4] = _createElementVNode$6("span", { class: "cv-field-label" }, "Plex STRM 目录", -1)),
                          plexCoverageCount(row) >= 1 ? (_openBlock$6(), _createElementBlock$6("span", {
                            key: 0,
                            class: "cv-coverage-pill cv-num",
                            title: plexCoverageTooltip(row)
                          }, " 已覆盖 " + _toDisplayString$6(plexCoverageCount(row)) + " 个媒体库 ", 9, _hoisted_9$4)) : _createCommentVNode$6("", true)
                        ]),
                        _createElementVNode$6("div", _hoisted_10$4, [
                          _createVNode$6(_component_VTextField, {
                            "model-value": row.plexPrefix,
                            title: row.plexPrefix || void 0,
                            "aria-label": "Plex STRM 目录",
                            color: "primary",
                            density: "compact",
                            "hide-details": "",
                            "persistent-placeholder": "",
                            placeholder: "输入或点选，如 /Link",
                            variant: "outlined",
                            class: "cv-path-input",
                            "onUpdate:modelValue": ($event) => updatePlexInput(row, $event),
                            onBlur: ($event) => commitPlexInput(row),
                            onKeydown: _withKeys(_withModifiers(($event) => commitPlexInput(row), ["prevent"]), ["enter"])
                          }, {
                            "append-inner": _withCtx$5(() => [
                              _createVNode$6(_component_VBtn, {
                                "aria-label": row.plexMenuOpen ? "收起 Plex 目录列表" : "浏览 Plex 目录",
                                "aria-expanded": String(row.plexMenuOpen),
                                color: row.plexMenuOpen ? "primary" : "default",
                                loading: row.loadingPlex,
                                class: "cv-picker-trigger",
                                icon: "",
                                variant: "text",
                                onMousedown: _cache[1] || (_cache[1] = _withModifiers(() => {
                                }, ["stop"])),
                                onClick: _withModifiers(($event) => togglePlexMenu(row), ["stop"])
                              }, {
                                default: _withCtx$5(() => [
                                  _createVNode$6(_component_VIcon, {
                                    icon: "mdi-folder-outline",
                                    size: "18"
                                  })
                                ]),
                                _: 1
                              }, 8, ["aria-label", "aria-expanded", "color", "loading", "onClick"])
                            ]),
                            _: 2
                          }, 1032, ["model-value", "title", "onUpdate:modelValue", "onBlur", "onKeydown"]),
                          _createVNode$6(_component_VMenu, {
                            modelValue: row.plexMenuOpen,
                            "onUpdate:modelValue": ($event) => row.plexMenuOpen = $event,
                            activator: "parent",
                            "open-on-click": false,
                            "close-on-content-click": false,
                            location: "bottom start",
                            offset: 4,
                            "max-width": 448
                          }, {
                            default: _withCtx$5(() => [
                              _createVNode$6(_component_VSheet, {
                                class: "cv-dir-menu",
                                elevation: "8",
                                rounded: "lg"
                              }, {
                                default: _withCtx$5(() => [
                                  _createElementVNode$6("div", _hoisted_11$3, [
                                    _createElementVNode$6("span", {
                                      class: "cv-dir-menu__crumb cv-mono",
                                      title: row.plexPrefix || "Plex 目录"
                                    }, _toDisplayString$6(normalizePosixPath(row.plexPrefix) || "选择 Plex 目录"), 9, _hoisted_12$3),
                                    _createVNode$6(_component_VBtn, {
                                      color: "primary",
                                      size: "x-small",
                                      variant: "text",
                                      class: "cv-dir-menu__done cv-no-shrink",
                                      onClick: ($event) => row.plexMenuOpen = false
                                    }, {
                                      default: _withCtx$5(() => [..._cache[5] || (_cache[5] = [
                                        _createTextVNode$5("完成", -1)
                                      ])]),
                                      _: 1
                                    }, 8, ["onClick"])
                                  ]),
                                  row.loadingPlex ? (_openBlock$6(), _createBlock$3(_component_VProgressLinear, {
                                    key: 0,
                                    color: "primary",
                                    indeterminate: "",
                                    height: "2"
                                  })) : _createCommentVNode$6("", true),
                                  row.plexError ? (_openBlock$6(), _createElementBlock$6("div", _hoisted_13$3, [
                                    _createElementVNode$6("span", _hoisted_14$3, _toDisplayString$6(_unref$3(ensureSentencePeriod)(row.plexError)), 1),
                                    _createVNode$6(_component_VBtn, {
                                      color: "default",
                                      size: "x-small",
                                      variant: "outlined",
                                      onClick: ($event) => loadPlexSubdirs(row, true)
                                    }, {
                                      default: _withCtx$5(() => [..._cache[6] || (_cache[6] = [
                                        _createTextVNode$5("重试", -1)
                                      ])]),
                                      _: 1
                                    }, 8, ["onClick"])
                                  ])) : _createCommentVNode$6("", true),
                                  canStepUpPlex(row) ? (_openBlock$6(), _createElementBlock$6("button", {
                                    key: 2,
                                    type: "button",
                                    class: "cv-dir-menu__step-up cv-dir-menu__item",
                                    title: parentPath(row.plexPrefix) || "/",
                                    onClick: ($event) => parentPath(row.plexPrefix) && selectPlexPath(row, parentPath(row.plexPrefix))
                                  }, [
                                    _createVNode$6(_component_VIcon, {
                                      icon: "mdi-arrow-u-left-top",
                                      size: "15",
                                      class: "cv-dir-option__icon"
                                    }),
                                    _createElementVNode$6("span", _hoisted_16$3, "返回上一级（" + _toDisplayString$6(parentPath(row.plexPrefix)) + "）", 1)
                                  ], 8, _hoisted_15$3)) : _createCommentVNode$6("", true),
                                  _createVNode$6(_component_VList, {
                                    ref_for: true,
                                    ref: (el) => setMenuListEl(row.rowId, "plex", el),
                                    density: "compact",
                                    class: "cv-dir-menu__list",
                                    "max-height": "18rem"
                                  }, {
                                    default: _withCtx$5(() => [
                                      normalizePosixPath(row.plexPrefix) ? (_openBlock$6(), _createElementBlock$6(_Fragment$4, { key: 0 }, [
                                        _cache[8] || (_cache[8] = _createElementVNode$6("div", { class: "cv-dir-menu__section" }, "当前目录子项", -1)),
                                        (_openBlock$6(true), _createElementBlock$6(_Fragment$4, null, _renderList$4(plexDirectChildren(row), (child) => {
                                          return _openBlock$6(), _createBlock$3(_component_VListItem, {
                                            key: `child:${child.path}`,
                                            class: "cv-dir-menu__item",
                                            onClick: ($event) => selectPlexPath(row, child.path)
                                          }, {
                                            default: _withCtx$5(() => [
                                              _createElementVNode$6("div", {
                                                class: "cv-dir-option__head",
                                                title: child.path
                                              }, [
                                                _createElementVNode$6("span", _hoisted_18$2, [
                                                  _cache[7] || (_cache[7] = _createElementVNode$6("span", {
                                                    class: "cv-dir-option__arrow",
                                                    "aria-hidden": "true"
                                                  }, "↳", -1)),
                                                  _createElementVNode$6("span", _hoisted_19$2, _toDisplayString$6(child.name), 1)
                                                ]),
                                                child.badge ? (_openBlock$6(), _createElementBlock$6("span", _hoisted_20$2, _toDisplayString$6(child.badge), 1)) : _createCommentVNode$6("", true)
                                              ], 8, _hoisted_17$3)
                                            ]),
                                            _: 2
                                          }, 1032, ["onClick"]);
                                        }), 128)),
                                        !row.loadingPlex && !row.plexError && plexDirectChildren(row).length === 0 ? (_openBlock$6(), _createElementBlock$6("div", _hoisted_21$2, " 当前目录下没有更深的子目录 ")) : _createCommentVNode$6("", true)
                                      ], 64)) : _createCommentVNode$6("", true),
                                      plexCommonAncestors.value.length > 0 ? (_openBlock$6(), _createElementBlock$6(_Fragment$4, { key: 1 }, [
                                        normalizePosixPath(row.plexPrefix) ? (_openBlock$6(), _createBlock$3(_component_VDivider, {
                                          key: 0,
                                          class: "my-1"
                                        })) : _createCommentVNode$6("", true),
                                        _cache[9] || (_cache[9] = _createElementVNode$6("div", { class: "cv-dir-menu__section" }, "公共上级目录", -1)),
                                        (_openBlock$6(true), _createElementBlock$6(_Fragment$4, null, _renderList$4(plexCommonAncestors.value, (item) => {
                                          return _openBlock$6(), _createBlock$3(_component_VListItem, {
                                            key: `common:${item.serverKey}:${item.path}`,
                                            active: isSamePlexSelection(row, item.path, item.serverId),
                                            color: "primary",
                                            class: "cv-dir-menu__item",
                                            onClick: ($event) => selectPlexPath(row, item.path, item.serverId)
                                          }, {
                                            default: _withCtx$5(() => [
                                              _createElementVNode$6("div", {
                                                class: "cv-dir-option__head",
                                                title: item.path
                                              }, [
                                                _createElementVNode$6("span", _hoisted_23$2, [
                                                  _createVNode$6(_component_VIcon, {
                                                    icon: isSamePlexSelection(row, item.path, item.serverId) ? "mdi-check" : "mdi-folder-multiple-outline",
                                                    size: "15",
                                                    class: "cv-dir-option__icon"
                                                  }, null, 8, ["icon"]),
                                                  _createElementVNode$6("span", _hoisted_24$2, _toDisplayString$6(formatPlexLabel(item.serverName, item.path)), 1)
                                                ]),
                                                _createElementVNode$6("span", _hoisted_25$2, " 公共目录 · " + _toDisplayString$6(item.libraryCount) + " 个库 ", 1)
                                              ], 8, _hoisted_22$2)
                                            ]),
                                            _: 2
                                          }, 1032, ["active", "onClick"]);
                                        }), 128))
                                      ], 64)) : _createCommentVNode$6("", true),
                                      plexFallbackRoots(row).length > 0 ? (_openBlock$6(), _createElementBlock$6(_Fragment$4, { key: 2 }, [
                                        plexCommonAncestors.value.length > 0 || normalizePosixPath(row.plexPrefix) ? (_openBlock$6(), _createBlock$3(_component_VDivider, {
                                          key: 0,
                                          class: "my-1"
                                        })) : _createCommentVNode$6("", true),
                                        _cache[10] || (_cache[10] = _createElementVNode$6("div", { class: "cv-dir-menu__section" }, "媒体库目录", -1)),
                                        (_openBlock$6(true), _createElementBlock$6(_Fragment$4, null, _renderList$4(plexFallbackRoots(row), (item) => {
                                          return _openBlock$6(), _createBlock$3(_component_VListItem, {
                                            key: `root:${item.key}`,
                                            active: isSamePlexSelection(row, item.path, item.serverId),
                                            color: "primary",
                                            class: "cv-dir-menu__item",
                                            onClick: ($event) => selectPlexPath(row, item.path, item.serverId)
                                          }, {
                                            default: _withCtx$5(() => [
                                              _createElementVNode$6("div", {
                                                class: "cv-dir-option__head",
                                                title: item.path
                                              }, [
                                                _createElementVNode$6("span", _hoisted_27$1, [
                                                  _createVNode$6(_component_VIcon, {
                                                    icon: isSamePlexSelection(row, item.path, item.serverId) ? "mdi-check" : "mdi-folder-outline",
                                                    size: "15",
                                                    class: "cv-dir-option__icon"
                                                  }, null, 8, ["icon"]),
                                                  _createElementVNode$6("span", _hoisted_28$1, _toDisplayString$6(formatPlexLabel(item.serverName, item.path)), 1)
                                                ]),
                                                _createElementVNode$6("span", _hoisted_29$1, _toDisplayString$6(item.badge), 1)
                                              ], 8, _hoisted_26$1)
                                            ]),
                                            _: 2
                                          }, 1032, ["active", "onClick"]);
                                        }), 128))
                                      ], 64)) : _createCommentVNode$6("", true),
                                      !row.loadingPlex && plexCommonAncestors.value.length === 0 && groupedPlexRoots.value.length === 0 && !normalizePosixPath(row.plexPrefix) ? (_openBlock$6(), _createElementBlock$6("div", _hoisted_30$1, " 未检测到 Plex 媒体库目录，可直接输入路径 ")) : _createCommentVNode$6("", true)
                                    ]),
                                    _: 2
                                  }, 1536)
                                ]),
                                _: 2
                              }, 1024)
                            ]),
                            _: 2
                          }, 1032, ["modelValue", "onUpdate:modelValue"])
                        ])
                      ]),
                      _createElementVNode$6("span", _hoisted_31$1, [
                        _createVNode$6(_component_VIcon, {
                          icon: "mdi-swap-horizontal",
                          size: "18"
                        })
                      ]),
                      _createElementVNode$6("div", _hoisted_32$1, [
                        _createElementVNode$6("div", _hoisted_33$1, [
                          _cache[11] || (_cache[11] = _createElementVNode$6("div", { class: "cv-field-head" }, [
                            _createElementVNode$6("span", { class: "cv-field-label" }, "网盘存储")
                          ], -1)),
                          _createVNode$6(_component_VSelect, {
                            "model-value": row.storage || null,
                            items: candidates.value.storages,
                            "item-title": "name",
                            "item-value": "id",
                            "aria-label": "网盘存储",
                            color: "primary",
                            density: "compact",
                            "hide-details": "",
                            "no-data-text": "未配置非本地网盘存储",
                            "persistent-placeholder": "",
                            placeholder: "选择网盘存储",
                            variant: "outlined",
                            "onUpdate:modelValue": ($event) => selectStorage(row, String($event || ""))
                          }, null, 8, ["model-value", "items", "onUpdate:modelValue"])
                        ]),
                        _createElementVNode$6("div", _hoisted_34$1, [
                          _cache[19] || (_cache[19] = _createElementVNode$6("div", { class: "cv-field-head" }, [
                            _createElementVNode$6("span", { class: "cv-field-label" }, "网盘对应目录")
                          ], -1)),
                          _createElementVNode$6("div", _hoisted_35$1, [
                            _createVNode$6(_component_VTextField, {
                              "model-value": row.cloudPrefix,
                              disabled: !row.storage,
                              title: row.cloudPrefix || void 0,
                              "aria-label": "网盘对应目录",
                              color: "primary",
                              density: "compact",
                              "hide-details": "",
                              "persistent-placeholder": "",
                              placeholder: row.storage ? "输入或点选，如 /Media" : "请先选择网盘存储",
                              variant: "outlined",
                              class: "cv-path-input",
                              "onUpdate:modelValue": ($event) => updateCloudInput(row, $event),
                              onBlur: ($event) => commitCloudInput(row),
                              onKeydown: _withKeys(_withModifiers(($event) => commitCloudInput(row), ["prevent"]), ["enter"])
                            }, {
                              "append-inner": _withCtx$5(() => [
                                _createVNode$6(_component_VBtn, {
                                  "aria-label": row.cloudMenuOpen ? "收起网盘目录列表" : "浏览网盘目录",
                                  "aria-expanded": String(row.cloudMenuOpen),
                                  color: row.cloudMenuOpen ? "primary" : "default",
                                  disabled: !row.storage,
                                  loading: row.loadingCloud,
                                  class: "cv-picker-trigger",
                                  icon: "",
                                  variant: "text",
                                  onMousedown: _cache[2] || (_cache[2] = _withModifiers(() => {
                                  }, ["stop"])),
                                  onClick: _withModifiers(($event) => toggleCloudMenu(row), ["stop"])
                                }, {
                                  default: _withCtx$5(() => [
                                    _createVNode$6(_component_VIcon, {
                                      icon: "mdi-folder-outline",
                                      size: "18"
                                    })
                                  ]),
                                  _: 1
                                }, 8, ["aria-label", "aria-expanded", "color", "disabled", "loading", "onClick"])
                              ]),
                              _: 2
                            }, 1032, ["model-value", "disabled", "title", "placeholder", "onUpdate:modelValue", "onBlur", "onKeydown"]),
                            _createVNode$6(_component_VMenu, {
                              modelValue: row.cloudMenuOpen,
                              "onUpdate:modelValue": ($event) => row.cloudMenuOpen = $event,
                              activator: "parent",
                              "open-on-click": false,
                              "close-on-content-click": false,
                              location: "bottom start",
                              offset: 4,
                              "max-width": 448
                            }, {
                              default: _withCtx$5(() => [
                                _createVNode$6(_component_VSheet, {
                                  class: "cv-dir-menu",
                                  elevation: "8",
                                  rounded: "lg"
                                }, {
                                  default: _withCtx$5(() => [
                                    _createElementVNode$6("div", _hoisted_36$1, [
                                      _createElementVNode$6("span", {
                                        class: "cv-dir-menu__crumb cv-mono",
                                        title: normalizedCloudDisplay(row)
                                      }, _toDisplayString$6(normalizedCloudDisplay(row)), 9, _hoisted_37$1),
                                      _createElementVNode$6("div", _hoisted_38$1, [
                                        _createVNode$6(_component_VBtn, {
                                          "aria-label": "刷新当前网盘目录",
                                          color: "default",
                                          class: "cv-dir-menu__icon-btn",
                                          icon: "",
                                          variant: "text",
                                          loading: row.loadingCloud,
                                          onClick: ($event) => loadCloudDirs(row, normalizedCloudDisplay(row), true)
                                        }, {
                                          default: _withCtx$5(() => [
                                            _createVNode$6(_component_VIcon, {
                                              icon: "mdi-refresh",
                                              size: "15"
                                            })
                                          ]),
                                          _: 1
                                        }, 8, ["loading", "onClick"]),
                                        _createVNode$6(_component_VBtn, {
                                          color: "primary",
                                          size: "x-small",
                                          variant: "text",
                                          class: "cv-dir-menu__done",
                                          onClick: ($event) => row.cloudMenuOpen = false
                                        }, {
                                          default: _withCtx$5(() => [..._cache[12] || (_cache[12] = [
                                            _createTextVNode$5("完成", -1)
                                          ])]),
                                          _: 1
                                        }, 8, ["onClick"])
                                      ])
                                    ]),
                                    row.loadingCloud ? (_openBlock$6(), _createBlock$3(_component_VProgressLinear, {
                                      key: 0,
                                      color: "primary",
                                      indeterminate: "",
                                      height: "2"
                                    })) : _createCommentVNode$6("", true),
                                    row.cloudError ? (_openBlock$6(), _createElementBlock$6("div", _hoisted_39$1, [
                                      _createElementVNode$6("span", _hoisted_40$1, _toDisplayString$6(_unref$3(ensureSentencePeriod)(row.cloudError)), 1),
                                      _createVNode$6(_component_VBtn, {
                                        color: "default",
                                        size: "x-small",
                                        variant: "outlined",
                                        onClick: ($event) => loadCloudDirs(row, normalizedCloudDisplay(row), true)
                                      }, {
                                        default: _withCtx$5(() => [..._cache[13] || (_cache[13] = [
                                          _createTextVNode$5("重试", -1)
                                        ])]),
                                        _: 1
                                      }, 8, ["onClick"])
                                    ])) : _createCommentVNode$6("", true),
                                    cloudParentForRow(row) ? (_openBlock$6(), _createElementBlock$6("button", {
                                      key: 2,
                                      type: "button",
                                      class: "cv-dir-menu__step-up cv-dir-menu__item",
                                      title: cloudParentForRow(row) || "/",
                                      onClick: ($event) => cloudParentForRow(row) && selectCloudPath(row, cloudParentForRow(row))
                                    }, [
                                      _createVNode$6(_component_VIcon, {
                                        icon: "mdi-arrow-u-left-top",
                                        size: "15",
                                        class: "cv-dir-option__icon"
                                      }),
                                      _createElementVNode$6("span", _hoisted_42, "返回上一级（" + _toDisplayString$6(cloudParentForRow(row)) + "）", 1)
                                    ], 8, _hoisted_41$1)) : _createCommentVNode$6("", true),
                                    row.loadingCloud || !row.cloudError || normalizedCloudDisplay(row) !== "/" && cloudParentForRow(row) !== "/" ? (_openBlock$6(), _createBlock$3(_component_VList, {
                                      key: 3,
                                      ref_for: true,
                                      ref: (el) => setMenuListEl(row.rowId, "cloud", el),
                                      density: "compact",
                                      class: "cv-dir-menu__list",
                                      "max-height": "18rem"
                                    }, {
                                      default: _withCtx$5(() => [
                                        normalizedCloudDisplay(row) !== "/" && cloudParentForRow(row) !== "/" ? (_openBlock$6(), _createBlock$3(_component_VListItem, {
                                          key: 0,
                                          class: "cv-dir-menu__item",
                                          onClick: ($event) => selectCloudPath(row, "/")
                                        }, {
                                          default: _withCtx$5(() => [
                                            _createElementVNode$6("div", _hoisted_43, [
                                              _createElementVNode$6("span", _hoisted_44, [
                                                _createVNode$6(_component_VIcon, {
                                                  icon: "mdi-folder-home-outline",
                                                  size: "15",
                                                  class: "cv-dir-option__icon"
                                                }),
                                                _cache[14] || (_cache[14] = _createElementVNode$6("span", { class: "cv-dir-option__label" }, "/", -1))
                                              ]),
                                              _cache[15] || (_cache[15] = _createElementVNode$6("span", { class: "cv-dir-option__badge cv-no-shrink" }, "根目录", -1))
                                            ])
                                          ]),
                                          _: 1
                                        }, 8, ["onClick"])) : _createCommentVNode$6("", true),
                                        normalizedCloudDisplay(row) !== "/" && cloudParentForRow(row) !== "/" ? (_openBlock$6(), _createBlock$3(_component_VDivider, {
                                          key: 1,
                                          class: "my-1"
                                        })) : _createCommentVNode$6("", true),
                                        row.loadingCloud && row.cloudSubdirs.length === 0 ? (_openBlock$6(), _createElementBlock$6("div", _hoisted_45, " 正在读取网盘目录… ")) : shouldCollapseCloudSubdirs(row) ? (_openBlock$6(), _createBlock$3(_component_VListItem, {
                                          key: 3,
                                          class: "cv-dir-menu__item",
                                          onClick: ($event) => row.expandCloudLeafDirs = true
                                        }, {
                                          default: _withCtx$5(() => [
                                            _createElementVNode$6("div", _hoisted_46, [
                                              _createElementVNode$6("span", _hoisted_47, [
                                                _createVNode$6(_component_VIcon, {
                                                  icon: "mdi-unfold-more-horizontal",
                                                  size: "15",
                                                  class: "cv-dir-option__icon"
                                                }),
                                                _createElementVNode$6("span", _hoisted_48, "展开全部 " + _toDisplayString$6(row.cloudSubdirs.length) + " 个子目录", 1)
                                              ]),
                                              _cache[16] || (_cache[16] = _createElementVNode$6("span", { class: "cv-dir-option__badge cv-no-shrink" }, "默认收起", -1))
                                            ])
                                          ]),
                                          _: 2
                                        }, 1032, ["onClick"])) : row.cloudSubdirs.length > 0 ? (_openBlock$6(true), _createElementBlock$6(_Fragment$4, { key: 4 }, _renderList$4(row.cloudSubdirs, (sub) => {
                                          return _openBlock$6(), _createBlock$3(_component_VListItem, {
                                            key: sub,
                                            class: "cv-dir-menu__item",
                                            onClick: ($event) => selectCloudPath(row, sub)
                                          }, {
                                            default: _withCtx$5(() => [
                                              _createElementVNode$6("div", {
                                                class: "cv-dir-option__head",
                                                title: sub
                                              }, [
                                                _createElementVNode$6("span", _hoisted_50, [
                                                  _cache[17] || (_cache[17] = _createElementVNode$6("span", {
                                                    class: "cv-dir-option__arrow",
                                                    "aria-hidden": "true"
                                                  }, "↳", -1)),
                                                  _createElementVNode$6("span", _hoisted_51, _toDisplayString$6(pathBasename(sub)), 1)
                                                ]),
                                                _cache[18] || (_cache[18] = _createElementVNode$6("span", { class: "cv-dir-option__badge cv-no-shrink" }, "下级目录", -1))
                                              ], 8, _hoisted_49)
                                            ]),
                                            _: 2
                                          }, 1032, ["onClick"]);
                                        }), 128)) : !row.cloudError ? (_openBlock$6(), _createElementBlock$6("div", _hoisted_52, "该目录下没有子文件夹")) : _createCommentVNode$6("", true)
                                      ]),
                                      _: 2
                                    }, 1536)) : _createCommentVNode$6("", true)
                                  ]),
                                  _: 2
                                }, 1024)
                              ]),
                              _: 2
                            }, 1032, ["modelValue", "onUpdate:modelValue"])
                          ])
                        ])
                      ]),
                      _createElementVNode$6("div", _hoisted_53, [
                        _createVNode$6(_component_VBtn, {
                          "aria-label": "移除这条目录对应",
                          color: "default",
                          icon: "",
                          size: "small",
                          variant: "text",
                          onClick: ($event) => removeRow(row.rowId)
                        }, {
                          default: _withCtx$5(() => [
                            _createVNode$6(_component_VIcon, {
                              icon: "mdi-close",
                              size: "18"
                            })
                          ]),
                          _: 1
                        }, 8, ["onClick"])
                      ])
                    ]);
                  }), 128))
                ])) : (_openBlock$6(), _createElementBlock$6("div", _hoisted_54, " 还没有配置目录对应，请先点「添加对应」输入或选择 Plex STRM 目录和对应的网盘目录。 ")),
                _createElementVNode$6("div", _hoisted_55, [
                  _createVNode$6(_component_VBtn, {
                    color: "default",
                    size: "small",
                    variant: "tonal",
                    disabled: candidates.value.plex_roots.length === 0 && candidates.value.storages.length === 0,
                    onClick: addRow
                  }, {
                    default: _withCtx$5(() => [
                      _createVNode$6(_component_VIcon, {
                        icon: "mdi-plus",
                        size: "16",
                        start: ""
                      }),
                      _cache[20] || (_cache[20] = _createTextVNode$5("添加对应 ", -1))
                    ]),
                    _: 1
                  }, 8, ["disabled"]),
                  rows.value.length > 0 ? (_openBlock$6(), _createBlock$3(_component_VBtn, {
                    key: 0,
                    color: "primary",
                    size: "small",
                    variant: needsPreview.value ? "flat" : "tonal",
                    loading: previewing.value,
                    onClick: runPreview
                  }, {
                    default: _withCtx$5(() => [
                      _createTextVNode$5(_toDisplayString$6(previews.value ? "重新试算" : "试算对应结果"), 1)
                    ]),
                    _: 1
                  }, 8, ["variant", "loading"])) : _createCommentVNode$6("", true),
                  needsPreview.value ? (_openBlock$6(), _createElementBlock$6("span", _hoisted_56, "改动后先试算核对，看过结果再保存")) : previews.value ? (_openBlock$6(), _createElementBlock$6("span", _hoisted_57, "已试算，确认路径对得上即可保存")) : _createCommentVNode$6("", true)
                ]),
                _createVNode$6(_component_VExpandTransition, null, {
                  default: _withCtx$5(() => [
                    previews.value && previews.value.length > 0 ? (_openBlock$6(), _createElementBlock$6("div", _hoisted_58, [
                      _cache[24] || (_cache[24] = _createElementVNode$6("div", { class: "cv-group-title mb-2" }, "试算结果", -1)),
                      _createElementVNode$6("div", _hoisted_59, [
                        (_openBlock$6(true), _createElementBlock$6(_Fragment$4, null, _renderList$4(previews.value, (group, gIdx) => {
                          return _openBlock$6(), _createElementBlock$6("div", {
                            key: `${group.plex_prefix}-${group.storage}-${group.cloud_prefix}`
                          }, [
                            gIdx > 0 ? (_openBlock$6(), _createBlock$3(_component_VDivider, {
                              key: 0,
                              class: "mb-3"
                            })) : _createCommentVNode$6("", true),
                            _createElementVNode$6("div", _hoisted_60, [
                              _createElementVNode$6("span", _hoisted_61, _toDisplayString$6(group.plex_prefix) + " → " + _toDisplayString$6(group.storage_name || group.storage) + " " + _toDisplayString$6(group.cloud_prefix), 1),
                              _createVNode$6(_component_VChip, {
                                size: "x-small",
                                variant: "tonal",
                                color: group.matched_count > 0 ? "success" : "warning",
                                class: "cv-num cv-no-shrink"
                              }, {
                                default: _withCtx$5(() => [
                                  _createTextVNode$5(" 抽查 " + _toDisplayString$6(group.sample_count) + " 部 · 对上 " + _toDisplayString$6(group.matched_count) + " 部 ", 1)
                                ]),
                                _: 2
                              }, 1032, ["color"])
                            ]),
                            group.plex_error ? (_openBlock$6(), _createElementBlock$6("div", _hoisted_62, _toDisplayString$6(_unref$3(ensureSentencePeriod)(group.plex_error)), 1)) : group.items.length === 0 ? (_openBlock$6(), _createElementBlock$6("div", _hoisted_63, " 这个 Plex 目录里暂时没有找到 STRM 文件，请确认选对了 STRM 目录。 ")) : (_openBlock$6(), _createElementBlock$6("ul", _hoisted_64, [
                              (_openBlock$6(true), _createElementBlock$6(_Fragment$4, null, _renderList$4(group.items, (sample, sIdx) => {
                                return _openBlock$6(), _createElementBlock$6("li", {
                                  key: sIdx,
                                  class: _normalizeClass$6({ "cv-preview-item--sep": sIdx > 0 })
                                }, [
                                  _createElementVNode$6("div", _hoisted_65, [
                                    _createVNode$6(_component_VIcon, {
                                      icon: sample.status === "matched" ? "mdi-check-circle-outline" : sample.status === "missing" ? "mdi-minus-circle-outline" : "mdi-alert-circle-outline",
                                      color: sample.status === "matched" ? "success" : sample.status === "missing" ? "warning" : "error",
                                      size: "16",
                                      class: "cv-no-shrink"
                                    }, null, 8, ["icon", "color"]),
                                    _createElementVNode$6("span", _hoisted_66, _toDisplayString$6(sampleMsg(sample)), 1),
                                    sample.matched_size ? (_openBlock$6(), _createElementBlock$6("span", _hoisted_67, _toDisplayString$6(_unref$3(formatBytes)(sample.matched_size)), 1)) : _createCommentVNode$6("", true)
                                  ]),
                                  _createElementVNode$6("div", _hoisted_68, [
                                    _createElementVNode$6("div", _hoisted_69, [
                                      _cache[22] || (_cache[22] = _createElementVNode$6("span", { class: "cv-path-badge" }, "Plex", -1)),
                                      (_openBlock$6(true), _createElementBlock$6(_Fragment$4, null, _renderList$4(_unref$3(splitBreakablePath)(sample.plex_path), (p, i) => {
                                        return _openBlock$6(), _createElementBlock$6(_Fragment$4, { key: i }, [
                                          _createTextVNode$5(_toDisplayString$6(p), 1),
                                          _cache[21] || (_cache[21] = _createElementVNode$6("wbr", null, null, -1))
                                        ], 64);
                                      }), 128))
                                    ]),
                                    _createElementVNode$6("div", _hoisted_70, [
                                      _createElementVNode$6("span", _hoisted_71, _toDisplayString$6(sample.status === "missing" ? "查找路径" : "网盘"), 1),
                                      (_openBlock$6(true), _createElementBlock$6(_Fragment$4, null, _renderList$4(_unref$3(splitBreakablePath)(sample.matched_path || sample.mapped_cloud_path), (p, i) => {
                                        return _openBlock$6(), _createElementBlock$6(_Fragment$4, { key: i }, [
                                          _createTextVNode$5(_toDisplayString$6(p), 1),
                                          _cache[23] || (_cache[23] = _createElementVNode$6("wbr", null, null, -1))
                                        ], 64);
                                      }), 128))
                                    ])
                                  ])
                                ], 2);
                              }), 128))
                            ]))
                          ]);
                        }), 128))
                      ])
                    ])) : _createCommentVNode$6("", true)
                  ]),
                  _: 1
                })
              ], 64))
            ])
          ], 512), [
            [_vShow$3, __props.visible]
          ])
        ]),
        _: 1
      });
    };
  }
});

const CloudMappingsSection = /* @__PURE__ */ _export_sfc(_sfc_main$6, [["__scopeId", "data-v-82cbf19b"]]);

const {defineComponent:_defineComponent$5} = await importShared('vue');

const {createElementVNode:_createElementVNode$5,resolveComponent:_resolveComponent$5,createVNode:_createVNode$5,withCtx:_withCtx$4,openBlock:_openBlock$5,createBlock:_createBlock$2,createCommentVNode:_createCommentVNode$5,createElementBlock:_createElementBlock$5,renderList:_renderList$3,Fragment:_Fragment$3,toDisplayString:_toDisplayString$5,createTextVNode:_createTextVNode$4,normalizeClass:_normalizeClass$5} = await importShared('vue');

const _hoisted_1$5 = { class: "cv-setting-row cv-setting-row--stacked" };
const _hoisted_2$5 = { class: "d-flex align-start justify-space-between ga-3" };
const _hoisted_3$5 = {
  key: 1,
  class: "cv-desc"
};
const _hoisted_4$5 = {
  key: 2,
  class: "cv-desc"
};
const _hoisted_5$4 = {
  key: 3,
  class: "cv-dl-list"
};
const _hoisted_6$3 = { class: "d-flex align-center justify-space-between ga-3" };
const _hoisted_7$3 = { class: "d-flex flex-wrap align-center ga-2 cv-min-0" };
const _hoisted_8$3 = { class: "cv-dl-name" };
const _hoisted_9$3 = {
  key: 0,
  class: "cv-meta"
};
const _hoisted_10$3 = {
  key: 0,
  class: "cv-dl-note"
};
const {onMounted: onMounted$1,ref: ref$4} = await importShared('vue');

const _sfc_main$5 = /* @__PURE__ */ _defineComponent$5({
  __name: "DownloaderStatusCard",
  props: {
    api: {}
  },
  setup(__props) {
    const props = __props;
    const downloaders = ref$4([]);
    const loading = ref$4(false);
    const loaded = ref$4(false);
    const hasError = ref$4(false);
    const TYPE_LABELS = {
      qbittorrent: "qBittorrent",
      transmission: "Transmission",
      rtorrent: "rTorrent"
    };
    const formatType = (raw) => TYPE_LABELS[raw.trim().toLowerCase()] || raw.trim();
    const showType = (item) => {
      const label = formatType(item.type);
      return Boolean(label) && item.name.trim().toLowerCase() !== label.toLowerCase();
    };
    async function loadDownloaders() {
      if (loading.value) return;
      loading.value = true;
      hasError.value = false;
      try {
        const res = await props.api.getDownloaders();
        if (res.ok && Array.isArray(res.data)) {
          downloaders.value = res.data;
          loaded.value = true;
        } else {
          hasError.value = true;
        }
      } finally {
        loading.value = false;
      }
    }
    onMounted$1(() => void loadDownloaders());
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent$5("VIcon");
      const _component_VBtn = _resolveComponent$5("VBtn");
      const _component_VSkeletonLoader = _resolveComponent$5("VSkeletonLoader");
      return _openBlock$5(), _createElementBlock$5("div", _hoisted_1$5, [
        _createElementVNode$5("div", _hoisted_2$5, [
          _cache[0] || (_cache[0] = _createElementVNode$5("div", { class: "cv-setting-row__copy" }, [
            _createElementVNode$5("div", { class: "cv-item-title" }, "下载器"),
            _createElementVNode$5("div", { class: "cv-desc mt-1" }, "清理和释放本地会处理下面这些下载器里的种子。")
          ], -1)),
          _createVNode$5(_component_VBtn, {
            "aria-label": "刷新下载器状态",
            color: "default",
            icon: "",
            size: "small",
            variant: "text",
            loading: loading.value,
            onClick: loadDownloaders
          }, {
            default: _withCtx$4(() => [
              _createVNode$5(_component_VIcon, {
                icon: "mdi-refresh",
                size: "18"
              })
            ]),
            _: 1
          }, 8, ["loading"])
        ]),
        loading.value && !loaded.value ? (_openBlock$5(), _createBlock$2(_component_VSkeletonLoader, {
          key: 0,
          type: "list-item"
        })) : hasError.value ? (_openBlock$5(), _createElementBlock$5("div", _hoisted_3$5, "暂时读不到下载器状态。")) : loaded.value && downloaders.value.length === 0 ? (_openBlock$5(), _createElementBlock$5("div", _hoisted_4$5, "MoviePilot 里还没有启用下载器。")) : downloaders.value.length > 0 ? (_openBlock$5(), _createElementBlock$5("ul", _hoisted_5$4, [
          (_openBlock$5(true), _createElementBlock$5(_Fragment$3, null, _renderList$3(downloaders.value, (dl) => {
            return _openBlock$5(), _createElementBlock$5("li", {
              key: dl.name,
              class: "cv-dl-item"
            }, [
              _createElementVNode$5("div", _hoisted_6$3, [
                _createElementVNode$5("div", _hoisted_7$3, [
                  _createVNode$5(_component_VIcon, {
                    icon: "mdi-download-box-outline",
                    size: "16",
                    class: "text-medium-emphasis flex-shrink-0"
                  }),
                  _createElementVNode$5("span", _hoisted_8$3, _toDisplayString$5(dl.name), 1),
                  showType(dl) ? (_openBlock$5(), _createElementBlock$5("span", _hoisted_9$3, _toDisplayString$5(formatType(dl.type)), 1)) : _createCommentVNode$5("", true)
                ]),
                _createElementVNode$5("span", {
                  class: _normalizeClass$5(["cv-dl-status", dl.online ? "cv-dl-status--online" : "cv-dl-status--offline"])
                }, [
                  _cache[1] || (_cache[1] = _createElementVNode$5("span", {
                    class: "cv-dl-dot",
                    "aria-hidden": "true"
                  }, null, -1)),
                  _createTextVNode$4(_toDisplayString$5(dl.online ? "在线" : "连不上"), 1)
                ], 2)
              ]),
              !dl.online ? (_openBlock$5(), _createElementBlock$5("div", _hoisted_10$3, "恢复后会自动继续清理。")) : _createCommentVNode$5("", true)
            ]);
          }), 128))
        ])) : _createCommentVNode$5("", true)
      ]);
    };
  }
});

const DownloaderStatusCard = /* @__PURE__ */ _export_sfc(_sfc_main$5, [["__scopeId", "data-v-3f3bf311"]]);

const {defineComponent:_defineComponent$4} = await importShared('vue');

const {toDisplayString:_toDisplayString$4,createElementVNode:_createElementVNode$4,normalizeClass:_normalizeClass$4,openBlock:_openBlock$4,createElementBlock:_createElementBlock$4,createCommentVNode:_createCommentVNode$4,renderSlot:_renderSlot,resolveComponent:_resolveComponent$4,createVNode:_createVNode$4} = await importShared('vue');

const _hoisted_1$4 = { class: "cv-setting-row__copy" };
const _hoisted_2$4 = { class: "d-flex flex-wrap align-center ga-2" };
const _hoisted_3$4 = ["for"];
const _hoisted_4$4 = { class: "cv-desc mt-1" };
const _sfc_main$4 = /* @__PURE__ */ _defineComponent$4({
  __name: "SettingToggleRow",
  props: {
    id: {},
    title: {},
    description: {},
    modelValue: { type: Boolean },
    badge: { default: "" },
    badgeTone: { default: "danger" },
    alignTop: { type: Boolean, default: false }
  },
  emits: ["update:modelValue"],
  setup(__props, { emit: __emit }) {
    const emit = __emit;
    return (_ctx, _cache) => {
      const _component_VSwitch = _resolveComponent$4("VSwitch");
      return _openBlock$4(), _createElementBlock$4("div", {
        class: _normalizeClass$4(["cv-setting-row", { "cv-setting-row--top": __props.alignTop }])
      }, [
        _createElementVNode$4("div", _hoisted_1$4, [
          _createElementVNode$4("div", _hoisted_2$4, [
            _createElementVNode$4("label", {
              for: __props.id,
              class: "cv-item-title cv-setting-label"
            }, _toDisplayString$4(__props.title), 9, _hoisted_3$4),
            __props.badge ? (_openBlock$4(), _createElementBlock$4("span", {
              key: 0,
              class: _normalizeClass$4(__props.badgeTone === "danger" ? "cv-tag-danger" : "cv-tag-neutral")
            }, _toDisplayString$4(__props.badge), 3)) : _createCommentVNode$4("", true)
          ]),
          _createElementVNode$4("div", _hoisted_4$4, _toDisplayString$4(__props.description), 1),
          _renderSlot(_ctx.$slots, "default", {}, void 0, true)
        ]),
        _createVNode$4(_component_VSwitch, {
          id: __props.id,
          "model-value": __props.modelValue,
          color: "primary",
          "hide-details": "",
          "onUpdate:modelValue": _cache[0] || (_cache[0] = ($event) => emit("update:modelValue", Boolean($event)))
        }, null, 8, ["id", "model-value"])
      ], 2);
    };
  }
});

const SettingToggleRow = /* @__PURE__ */ _export_sfc(_sfc_main$4, [["__scopeId", "data-v-ddd1fd49"]]);

const {defineComponent:_defineComponent$3} = await importShared('vue');

const {createElementVNode:_createElementVNode$3,createVNode:_createVNode$3,resolveComponent:_resolveComponent$3,toDisplayString:_toDisplayString$3,openBlock:_openBlock$3,createElementBlock:_createElementBlock$3,createCommentVNode:_createCommentVNode$3,createTextVNode:_createTextVNode$3,withCtx:_withCtx$3,normalizeClass:_normalizeClass$3} = await importShared('vue');

const _hoisted_1$3 = {
  class: "cv-group",
  "aria-label": "用 MoviePilot 发通知"
};
const _hoisted_2$3 = { class: "cv-reading-liner" };
const _hoisted_3$3 = { class: "cv-setting-row__copy" };
const _hoisted_4$3 = {
  key: 0,
  class: "cv-action-error mt-1",
  role: "alert"
};
const _hoisted_5$3 = {
  key: 1,
  class: "cv-action-hint mt-1"
};
const {ref: ref$3} = await importShared('vue');
const _sfc_main$3 = /* @__PURE__ */ _defineComponent$3({
  __name: "NotifySection",
  props: {
    ingestEnabled: { type: Boolean },
    playEnabled: { type: Boolean },
    deleteEnabled: { type: Boolean },
    alertEnabled: { type: Boolean },
    runtimeActionsEnabled: { type: Boolean },
    runtimeActionBlockedReason: {},
    cardVariant: {},
    cardClass: {},
    api: {},
    toast: {}
  },
  emits: ["update:ingestEnabled", "update:playEnabled", "update:deleteEnabled", "update:alertEnabled"],
  setup(__props, { emit: __emit }) {
    const props = __props;
    const emit = __emit;
    const sendingTest = ref$3(false);
    const testError = ref$3(null);
    async function handleSendTest() {
      if (!props.runtimeActionsEnabled || sendingTest.value) return;
      testError.value = null;
      sendingTest.value = true;
      try {
        const res = await props.api.sendTestNotification();
        if (res.ok) props.toast?.success?.(res.message || "已发送测试通知");
        else testError.value = ensureSentencePeriod(res.message);
      } finally {
        sendingTest.value = false;
      }
    }
    return (_ctx, _cache) => {
      const _component_VDivider = _resolveComponent$3("VDivider");
      const _component_VIcon = _resolveComponent$3("VIcon");
      const _component_VBtn = _resolveComponent$3("VBtn");
      const _component_VCard = _resolveComponent$3("VCard");
      return _openBlock$3(), _createElementBlock$3("section", _hoisted_1$3, [
        _cache[6] || (_cache[6] = _createElementVNode$3("div", { class: "cv-group-head" }, [
          _createElementVNode$3("span", { class: "cv-group-title cv-canvas-pill" }, "用 MoviePilot 发通知"),
          _createElementVNode$3("span", { class: "cv-meta cv-canvas-note" }, "和 Cirvel 都开会收到两条")
        ], -1)),
        _createVNode$3(_component_VCard, {
          variant: __props.cardVariant,
          class: _normalizeClass$3(__props.cardClass)
        }, {
          default: _withCtx$3(() => [
            _createElementVNode$3("div", _hoisted_2$3, [
              _createVNode$3(SettingToggleRow, {
                id: "cv-notify-library",
                title: "入库通知",
                description: "新片入库时用 MoviePilot 的渠道发通知，同一季合并成一条。",
                "model-value": __props.ingestEnabled,
                "onUpdate:modelValue": _cache[0] || (_cache[0] = ($event) => emit("update:ingestEnabled", $event))
              }, null, 8, ["model-value"]),
              _createVNode$3(_component_VDivider),
              _createVNode$3(SettingToggleRow, {
                id: "cv-notify-play",
                title: "播放通知",
                description: "有人开始或停止播放时发通知，范围在 Cirvel 面板里设置。",
                "model-value": __props.playEnabled,
                "onUpdate:modelValue": _cache[1] || (_cache[1] = ($event) => emit("update:playEnabled", $event))
              }, null, 8, ["model-value"]),
              _createVNode$3(_component_VDivider),
              _createVNode$3(SettingToggleRow, {
                id: "cv-notify-delete",
                title: "删除通知",
                description: "在 Plex 删片或释放本地完成后发一条汇总通知。",
                "model-value": __props.deleteEnabled,
                "onUpdate:modelValue": _cache[2] || (_cache[2] = ($event) => emit("update:deleteEnabled", $event))
              }, null, 8, ["model-value"]),
              _createVNode$3(_component_VDivider),
              _createVNode$3(SettingToggleRow, {
                id: "cv-notify-alert",
                title: "故障通知",
                description: "网盘受限或媒体库目录读不到时发通知，关闭后状态页仍会记录。",
                "model-value": __props.alertEnabled,
                "onUpdate:modelValue": _cache[3] || (_cache[3] = ($event) => emit("update:alertEnabled", $event))
              }, null, 8, ["model-value"]),
              _createVNode$3(_component_VDivider),
              _createElementVNode$3("div", {
                class: _normalizeClass$3(["cv-setting-row", { "cv-setting-row--top": Boolean(testError.value) }])
              }, [
                _createElementVNode$3("div", _hoisted_3$3, [
                  _cache[4] || (_cache[4] = _createElementVNode$3("div", { class: "cv-desc" }, "向当前已配置的 MoviePilot 通知渠道发一条示例入库通知。", -1)),
                  testError.value ? (_openBlock$3(), _createElementBlock$3("div", _hoisted_4$3, [
                    _createVNode$3(_component_VIcon, {
                      icon: "mdi-alert-circle-outline",
                      size: "15",
                      class: "cv-no-shrink"
                    }),
                    _createElementVNode$3("span", null, _toDisplayString$3(testError.value), 1)
                  ])) : __props.runtimeActionBlockedReason ? (_openBlock$3(), _createElementBlock$3("div", _hoisted_5$3, _toDisplayString$3(__props.runtimeActionBlockedReason), 1)) : _createCommentVNode$3("", true)
                ]),
                _createVNode$3(_component_VBtn, {
                  color: "primary",
                  size: "small",
                  variant: "tonal",
                  class: "cv-no-shrink",
                  disabled: !__props.runtimeActionsEnabled,
                  loading: sendingTest.value,
                  onClick: handleSendTest
                }, {
                  default: _withCtx$3(() => [
                    _createVNode$3(_component_VIcon, {
                      icon: "mdi-bell-ring-outline",
                      size: "16",
                      start: ""
                    }),
                    _cache[5] || (_cache[5] = _createTextVNode$3("发一条测试 ", -1))
                  ]),
                  _: 1
                }, 8, ["disabled", "loading"])
              ], 2)
            ])
          ]),
          _: 1
        }, 8, ["variant", "class"])
      ]);
    };
  }
});

const NotifySection = /* @__PURE__ */ _export_sfc(_sfc_main$3, [["__scopeId", "data-v-4173fcc3"]]);

const createEmptyPreviewSnapshot = () => ({
  phase: "idle",
  scanned: 0,
  total: 0,
  minSeedingDays: null,
  includeUnseeded: null,
  protectedTagsSig: null,
  skipFavorites: null,
  skipCollectionsSig: null,
  groups: [],
  seedingGroups: [],
  totalGroups: 0,
  totalEstimatedFreedBytes: 0,
  nextCursor: null,
  skippedNotes: [],
  errorMessage: null,
  isAdminRequired: false
});
const isBuildingPreview = (res) => res.state === "building";
function hasRemovedConfirmedCollection(confirmedCollections, nextCollections) {
  const confirmed = parseSkipCollections(confirmedCollections ?? []).map((item) => item.toLowerCase());
  if (confirmed.length === 0) return false;
  const nextSet = new Set(parseSkipCollections(nextCollections ?? []).map((item) => item.toLowerCase()));
  return confirmed.some((col) => !nextSet.has(col));
}
function needsReleaseConfirmation(p) {
  if (!p.enabled) return false;
  if (!p.confirmed) return true;
  if (p.confirmedMinDays !== null && p.draftMinDays < p.confirmedMinDays) return true;
  if (!p.confirmedIncludeUnseeded && p.draftIncludeUnseeded) return true;
  if (p.confirmedSkipFavorites && !p.draftSkipFavorites) return true;
  return hasRemovedConfirmedCollection(p.confirmedSkipCollections, p.draftSkipCollections);
}
function canKeepConfirmedOnSave(p) {
  if (!p.enabled || !p.confirmed || p.confirmedMinDays === null) return false;
  if (p.nextMinDays < p.confirmedMinDays) return false;
  if (!p.confirmedIncludeUnseeded && p.nextIncludeUnseeded) return false;
  if (p.confirmedSkipFavorites && !p.nextSkipFavorites) return false;
  return !hasRemovedConfirmedCollection(p.confirmedSkipCollections, p.nextSkipCollections);
}
const isAdminRequiredError = (r) => r.code === "admin_required" || r.status === 401 && !r.code;
function mergeUniqueGroups(base, incoming) {
  const seen = new Set(base.map((item) => item.group_id));
  const merged = [...base];
  for (const item of incoming) {
    if (seen.has(item.group_id)) continue;
    seen.add(item.group_id);
    merged.push(item);
  }
  return merged;
}
function applyReadyPreview(current, data, append, options) {
  const incoming = data.groups ?? [];
  const groups = append ? mergeUniqueGroups(current.groups, incoming) : mergeUniqueGroups([], incoming);
  const seedingGroups = data.seeding_groups !== void 0 ? mergeUniqueGroups([], data.seeding_groups) : append ? [...current.seedingGroups] : [];
  const resolvedIncludeUnseeded = data.include_unseeded ?? (options?.includeUnseeded !== void 0 ? options.includeUnseeded : current.includeUnseeded);
  return {
    phase: "ready",
    scanned: data.total_groups,
    total: data.total_groups,
    minSeedingDays: data.min_seeding_days,
    includeUnseeded: resolvedIncludeUnseeded,
    protectedTagsSig: options?.protectedTagsSig !== void 0 ? options.protectedTagsSig : current.protectedTagsSig,
    skipFavorites: options?.skipFavorites !== void 0 ? options.skipFavorites : current.skipFavorites,
    skipCollectionsSig: options?.skipCollectionsSig !== void 0 ? options.skipCollectionsSig : current.skipCollectionsSig,
    groups,
    seedingGroups,
    totalGroups: data.total_groups,
    totalEstimatedFreedBytes: data.total_estimated_freed_bytes,
    nextCursor: data.next_cursor ?? null,
    skippedNotes: data.skipped_notes ?? [],
    errorMessage: null,
    isAdminRequired: false
  };
}
function buildReleasePreviewSelection(snapshot, keepUnitKeys) {
  const keepSet = new Set(keepUnitKeys);
  const isExcluded = (item) => keepSet.size > 0 && item.unit_keys.some((key) => keepSet.has(key));
  const activeReady = [];
  const excludedReady = [];
  for (const group of snapshot.groups) {
    if (isExcluded(group)) excludedReady.push(group);
    else activeReady.push(group);
  }
  const activeSeeding = [];
  const excludedSeeding = [];
  for (const group of snapshot.seedingGroups) {
    if (isExcluded(group)) excludedSeeding.push(group);
    else activeSeeding.push(group);
  }
  const rows = [
    ...activeReady.map((group) => ({ group, seeding: false })),
    ...activeSeeding.map((group) => ({ group, seeding: true }))
  ];
  const loadedReadyBytes = snapshot.groups.reduce((sum, item) => sum + item.estimated_freed_bytes, 0);
  const excludedReadyBytes = excludedReady.reduce((sum, item) => sum + item.estimated_freed_bytes, 0);
  const effectiveReadyCount = Math.max(activeReady.length, snapshot.totalGroups - excludedReady.length);
  const effectiveReadyBytes = Math.max(0, (snapshot.totalEstimatedFreedBytes || loadedReadyBytes) - excludedReadyBytes);
  const matchedKeys = /* @__PURE__ */ new Set();
  for (const group of [...excludedReady, ...excludedSeeding]) {
    for (const key of group.unit_keys) matchedKeys.add(key);
  }
  let unmatchedKeys = 0;
  for (const key of keepSet) {
    if (!matchedKeys.has(key)) unmatchedKeys += 1;
  }
  return {
    rows,
    activeReadyCount: activeReady.length,
    activeSeedingCount: activeSeeding.length,
    excludedCount: excludedReady.length + excludedSeeding.length + unmatchedKeys,
    effectiveReadyCount,
    effectiveReadyBytes
  };
}
function filterReleaseRows(rows, query) {
  const q = query.trim().toLowerCase();
  if (!q) return [...rows];
  return rows.filter(({ group }) => {
    if (group.title.toLowerCase().includes(q)) return true;
    if (group.year !== null && group.year !== void 0 && String(group.year).includes(q)) return true;
    if (group.torrent_names.some((name) => name.toLowerCase().includes(q))) return true;
    if (group.files?.some((file) => file.toLowerCase().includes(q))) return true;
    return false;
  });
}
function isWorkLevelTvKeptItem(item) {
  if (item.media_type !== "tv") return false;
  return item.unit_keys.some(
    (key) => key.startsWith("plex:show:") || key.startsWith("tv:") && key.split(":").length === 3
  );
}
function isWorkTvKey(key) {
  return key.startsWith("tv:") && key.split(":").length === 3;
}
function removeGroupsFromPreview(snapshot, removedUnitKeys) {
  const keySet = new Set(removedUnitKeys);
  if (keySet.size === 0) return snapshot;
  const workTvPrefixes = removedUnitKeys.filter(isWorkTvKey).map((key) => `${key}:`);
  const matches = (group) => group.unit_keys.some((key) => keySet.has(key) || workTvPrefixes.some((prefix) => key.startsWith(prefix)));
  let removedReadyCount = 0;
  let removedReadyBytes = 0;
  const nextGroups = [];
  for (const group of snapshot.groups) {
    if (matches(group)) {
      removedReadyCount += 1;
      removedReadyBytes += group.estimated_freed_bytes;
    } else {
      nextGroups.push(group);
    }
  }
  const nextSeeding = snapshot.seedingGroups.filter((group) => !matches(group));
  const nextTotalGroups = Math.max(nextGroups.length, snapshot.totalGroups - removedReadyCount);
  const loadedReadyBytes = nextGroups.reduce((sum, g) => sum + g.estimated_freed_bytes, 0);
  const nextTotalBytes = Math.max(loadedReadyBytes, snapshot.totalEstimatedFreedBytes - removedReadyBytes);
  return {
    ...snapshot,
    groups: nextGroups,
    seedingGroups: nextSeeding,
    totalGroups: nextTotalGroups,
    totalEstimatedFreedBytes: nextTotalBytes
  };
}
async function executeReleaseConfirmFlow(params, deps) {
  if (params.previewMinDays !== null && params.previewMinDays !== params.minSeedingDays) {
    return { ok: false, conflict: true, message: "最少做种天数已改动，请先刷新清单核对后再确认。" };
  }
  if (params.previewIncludeUnseeded !== null && params.previewIncludeUnseeded !== params.includeUnseeded) {
    return { ok: false, conflict: true, message: "释放范围已改动，请先刷新清单核对后再确认。" };
  }
  if (params.previewProtectedTagsSig !== void 0 && params.previewProtectedTagsSig !== null && params.protectedTagsSig !== void 0 && params.protectedTagsSig !== null && params.previewProtectedTagsSig !== params.protectedTagsSig) {
    return { ok: false, conflict: true, message: "保护标签已改动，请先刷新清单核对后再确认。" };
  }
  if (params.previewSkipFavorites !== void 0 && params.previewSkipFavorites !== null && params.skipFavorites !== void 0 && params.skipFavorites !== null && params.previewSkipFavorites !== params.skipFavorites) {
    return { ok: false, conflict: true, message: "跳过收藏影片已改动，请先刷新清单核对后再确认。" };
  }
  if (params.previewSkipCollectionsSig !== void 0 && params.previewSkipCollectionsSig !== null && params.skipCollectionsSig !== void 0 && params.skipCollectionsSig !== null && params.previewSkipCollectionsSig !== params.skipCollectionsSig) {
    return { ok: false, conflict: true, message: "跳过指定合集已改动，请先刷新清单核对后再确认。" };
  }
  if (params.needsSave) {
    const saved = await deps.saveBeforeConfirm();
    if (!saved.ok) return { ok: false, message: saved.message || "保存配置失败，请稍后重试。" };
  }
  const req = {
    min_seeding_days: params.minSeedingDays,
    include_unseeded: params.includeUnseeded,
    ...params.skipFavorites !== void 0 && params.skipFavorites !== null ? { skip_favorites: Boolean(params.skipFavorites) } : {},
    ...params.skipCollections !== void 0 ? { skip_collections: [...params.skipCollections] } : {},
    ...params.keepLocalUnitKeys.length > 0 ? { keep_local_unit_keys: [...params.keepLocalUnitKeys] } : {}
  };
  const res = await deps.confirmRelease(req);
  if (res.ok) return { ok: true, status: res.data, message: res.message || "已确认释放本地清单" };
  if (res.status === 409) {
    return { ok: false, conflict: true, message: "释放条件与已保存配置不一致，请重新预览清单后再确认。" };
  }
  if (isAdminRequiredError(res)) {
    return {
      ok: false,
      adminRequired: true,
      message: "MoviePilot 里的 Plex 令牌不是服务器管理员令牌，请更换管理员令牌后再试。"
    };
  }
  return { ok: false, message: res.message };
}

const {defineComponent:_defineComponent$2} = await importShared('vue');

const {createElementVNode:_createElementVNode$2,resolveComponent:_resolveComponent$2,createVNode:_createVNode$2,unref:_unref$2,toDisplayString:_toDisplayString$2,createTextVNode:_createTextVNode$2,withCtx:_withCtx$2,openBlock:_openBlock$2,createElementBlock:_createElementBlock$2,createCommentVNode:_createCommentVNode$2,renderList:_renderList$2,Fragment:_Fragment$2,createBlock:_createBlock$1,normalizeClass:_normalizeClass$2,vShow:_vShow$2,withDirectives:_withDirectives$2} = await importShared('vue');

const _hoisted_1$2 = { class: "cv-nested-item d-flex flex-column ga-3" };
const _hoisted_2$2 = {
  key: 0,
  class: "cv-subbox",
  "aria-live": "polite"
};
const _hoisted_3$2 = {
  key: 0,
  class: "d-flex flex-wrap align-center ga-2",
  role: "alert"
};
const _hoisted_4$2 = { class: "cv-desc flex-grow-1" };
const _hoisted_5$2 = {
  key: 1,
  class: "d-flex align-center ga-2 py-1",
  role: "status"
};
const _hoisted_6$2 = {
  key: 2,
  class: "cv-keep-search-list",
  role: "list"
};
const _hoisted_7$2 = { class: "cv-setting-row__copy" };
const _hoisted_8$2 = { class: "cv-keep-row__head" };
const _hoisted_9$2 = { class: "cv-item-title cv-break-word" };
const _hoisted_10$2 = { class: "cv-meta cv-num cv-no-shrink" };
const _hoisted_11$2 = {
  key: 0,
  class: "cv-meta mt-1"
};
const _hoisted_12$2 = { class: "flex-shrink-0" };
const _hoisted_13$2 = {
  key: 0,
  class: "cv-meta pt-2"
};
const _hoisted_14$2 = {
  key: 3,
  class: "cv-desc py-1"
};
const _hoisted_15$2 = {
  key: 1,
  class: "d-flex flex-column ga-2"
};
const _hoisted_16$2 = { class: "d-flex flex-wrap align-center justify-space-between ga-2" };
const _hoisted_17$2 = { class: "cv-desc cv-num" };
const _hoisted_18$1 = { class: "d-flex flex-wrap align-center ga-1 flex-shrink-0" };
const _hoisted_19$1 = {
  class: "cv-subbox cv-kept-list",
  role: "list"
};
const _hoisted_20$1 = { class: "cv-setting-row__copy" };
const _hoisted_21$1 = { class: "cv-keep-row__head" };
const _hoisted_22$1 = { class: "cv-item-title cv-break-word" };
const _hoisted_23$1 = {
  key: 0,
  class: "cv-meta cv-num cv-no-shrink"
};
const _hoisted_24$1 = { class: "d-flex align-center ga-2 flex-shrink-0" };
const _hoisted_25$1 = {
  key: 0,
  class: "cv-meta cv-num cv-no-shrink"
};
const {computed: computed$2,onBeforeUnmount: onBeforeUnmount$1,ref: ref$2,watch: watch$2} = await importShared('vue');
const SEARCH_DEBOUNCE_MS = 280;
const SEARCH_LIMIT = 20;
const _sfc_main$2 = /* @__PURE__ */ _defineComponent$2({
  __name: "ReleaseKeepLocalPanel",
  props: {
    keptLocalCount: {},
    keptItems: { default: () => [] },
    runtimeActionsEnabled: { type: Boolean },
    runtimeActionBlockedReason: {},
    api: {},
    toast: {},
    confirmDialog: {}
  },
  emits: ["kept-changed"],
  setup(__props, { emit: __emit }) {
    const props = __props;
    const emit = __emit;
    const searchKeyword = ref$2("");
    const searching = ref$2(false);
    const searchCompletedQuery = ref$2("");
    const searchError = ref$2(null);
    const searchResults = ref$2([]);
    const keepingKeys = ref$2([]);
    const restoringKept = ref$2(false);
    const restoringItemKey = ref$2(null);
    const keptListExpanded = ref$2(true);
    let debounceTimer;
    let searchSeq = 0;
    function clearDebounce() {
      if (debounceTimer) {
        clearTimeout(debounceTimer);
        debounceTimer = void 0;
      }
    }
    onBeforeUnmount$1(() => {
      searchSeq += 1;
      clearDebounce();
    });
    const trimmedKeyword = computed$2(() => searchKeyword.value.trim());
    const displayKeptCount = computed$2(() => Math.max(props.keptLocalCount, props.keptItems.length));
    const actionDisabledHint = computed$2(
      () => props.runtimeActionsEnabled ? null : props.runtimeActionBlockedReason || "保存启用插件后可操作"
    );
    const keptUnitKeySet = computed$2(() => {
      const keys = /* @__PURE__ */ new Set();
      for (const item of props.keptItems) {
        for (const key of item.unit_keys) keys.add(key);
      }
      return keys;
    });
    const isResultKept = (item) => item.already_kept || keptUnitKeySet.value.has(item.unit_key);
    const keptItemKey = (item) => `${item.title}:${item.unit_keys.join(",")}`;
    const formatSearchSubtitle = (item) => [item.year ? String(item.year) : "", item.media_type === "tv" ? "剧集" : "电影"].filter(Boolean).join(" · ");
    function formatSearchLibrary(item) {
      return [item.server_name.trim(), item.library_title.trim()].filter(Boolean).join(" · ");
    }
    function formatKeptSubtitle(item) {
      const parts = [];
      if (item.year) parts.push(String(item.year));
      if (isWorkLevelTvKeptItem(item)) parts.push("整部剧");
      else if (item.item_count > 1) {
        parts.push(item.media_type === "tv" ? `共 ${item.item_count} 集` : `共 ${item.item_count} 个文件`);
      } else if (item.media_type === "movie" && (!item.estimated_freed_bytes || item.estimated_freed_bytes <= 0)) {
        parts.push("电影");
      }
      return parts.join(" · ");
    }
    function mergeKeptItem(existing, incoming) {
      const incomingSet = new Set(incoming.unit_keys);
      const filtered = existing.filter((entry) => !entry.unit_keys.some((key) => incomingSet.has(key)));
      return [incoming, ...filtered];
    }
    async function runSearch(query) {
      const kw = query.trim();
      clearDebounce();
      searchSeq += 1;
      const seq = searchSeq;
      if (!kw) {
        searching.value = false;
        searchCompletedQuery.value = "";
        searchError.value = null;
        searchResults.value = [];
        return;
      }
      searching.value = true;
      searchError.value = null;
      try {
        const res = await props.api.searchReleaseLocal({ q: kw, limit: SEARCH_LIMIT });
        if (seq !== searchSeq) return;
        if (!res.ok || !Array.isArray(res.data)) {
          searchError.value = res.message || "搜索本地媒体库失败，请稍后重试";
          searchResults.value = [];
          return;
        }
        searchResults.value = res.data;
        searchCompletedQuery.value = kw;
      } finally {
        if (seq === searchSeq) searching.value = false;
      }
    }
    function handleSearchInput(raw) {
      const next = raw ?? "";
      searchKeyword.value = next;
      clearDebounce();
      searchSeq += 1;
      searching.value = false;
      const kw = next.trim();
      if (!kw) {
        searchCompletedQuery.value = "";
        searchError.value = null;
        searchResults.value = [];
        return;
      }
      searchError.value = null;
      debounceTimer = setTimeout(() => {
        void runSearch(kw);
      }, SEARCH_DEBOUNCE_MS);
    }
    watch$2(
      () => props.keptItems.length,
      (nextLen, prevLen) => {
        if (nextLen === 0) keptListExpanded.value = false;
        else if (prevLen === 0) keptListExpanded.value = true;
      }
    );
    async function handleKeepSearchItem(item) {
      if (!props.runtimeActionsEnabled || isResultKept(item) || keepingKeys.value.includes(item.unit_key)) return;
      keepingKeys.value = [...keepingKeys.value, item.unit_key];
      const payloadItem = {
        title: item.title,
        year: item.year ?? null,
        media_type: item.media_type,
        item_count: 1,
        estimated_freed_bytes: 0,
        unit_keys: [item.unit_key]
      };
      try {
        const res = await props.api.keepReleaseLocal({ items: [payloadItem] });
        if (!res.ok) {
          props.toast?.error?.(res.message);
          return;
        }
        searchResults.value = searchResults.value.map(
          (entry) => entry.unit_key === item.unit_key ? { ...entry, already_kept: true } : entry
        );
        const nextItems = Array.isArray(res.data?.kept_items) ? res.data.kept_items : mergeKeptItem(props.keptItems, payloadItem);
        const nextCount = res.data && typeof res.data.kept_local_count === "number" ? Math.max(0, res.data.kept_local_count) : Math.max(props.keptLocalCount + 1, nextItems.length);
        keptListExpanded.value = true;
        emit("kept-changed", { count: nextCount, items: nextItems, keptKeys: [item.unit_key] });
        props.toast?.success?.(res.message || `已将「${item.title}」设为保留本地`);
        notifyCirvelStatusChanged();
      } finally {
        keepingKeys.value = keepingKeys.value.filter((key) => key !== item.unit_key);
      }
    }
    async function handleRestoreKeptItem(item) {
      if (!props.runtimeActionsEnabled || restoringKept.value || restoringItemKey.value !== null) return;
      const key = keptItemKey(item);
      restoringItemKey.value = key;
      try {
        const res = await props.api.restoreKeptReleaseLocal(item.unit_keys);
        if (!res.ok) {
          props.toast?.error?.(res.message);
          return;
        }
        const removedSet = new Set(item.unit_keys);
        let matchedSearchEntry = false;
        let hasKeptSearchEntry = false;
        searchResults.value = searchResults.value.map((entry) => {
          if (removedSet.has(entry.unit_key)) {
            matchedSearchEntry = true;
            return { ...entry, already_kept: false };
          }
          if (entry.already_kept) hasKeptSearchEntry = true;
          return entry;
        });
        const fallbackItems = props.keptItems.filter((entry) => !entry.unit_keys.some((k) => removedSet.has(k)));
        const nextItems = Array.isArray(res.data?.kept_items) ? res.data.kept_items : fallbackItems;
        const nextCount = res.data && typeof res.data.kept_local_count === "number" ? Math.max(0, res.data.kept_local_count) : nextItems.length;
        if (nextItems.length === 0) keptListExpanded.value = false;
        emit("kept-changed", { count: nextCount, items: nextItems, restoredKeys: [...item.unit_keys] });
        props.toast?.success?.(res.message || `已取消保留「${item.title}」`);
        notifyCirvelStatusChanged();
        if (trimmedKeyword.value && !matchedSearchEntry && hasKeptSearchEntry) {
          void runSearch(trimmedKeyword.value);
        }
      } finally {
        restoringItemKey.value = null;
      }
    }
    async function handleRestoreAllKept() {
      if (!props.runtimeActionsEnabled || restoringKept.value) return;
      const accepted = await props.confirmDialog({
        type: "warn",
        title: "重新允许自动释放",
        content: `确定后，这 ${displayKeptCount.value} 项已保留本地的条目会重新进入自动释放候选，满足条件后自动删除本地文件且无法恢复。`,
        confirmText: "重新允许释放",
        cancelText: "取消"
      });
      if (!accepted) return;
      restoringKept.value = true;
      try {
        const res = await props.api.restoreKeptReleaseLocal();
        if (!res.ok) {
          props.toast?.error?.(res.message);
          return;
        }
        searchResults.value = searchResults.value.map((entry) => ({ ...entry, already_kept: false }));
        keptListExpanded.value = false;
        emit("kept-changed", {
          count: Math.max(0, res.data?.kept_local_count ?? 0),
          items: Array.isArray(res.data?.kept_items) ? res.data.kept_items : [],
          restoredAll: true
        });
        props.toast?.success?.(res.message || "已重新允许这些条目进入自动释放");
        notifyCirvelStatusChanged();
      } finally {
        restoringKept.value = false;
      }
    }
    return (_ctx, _cache) => {
      const _component_VTextField = _resolveComponent$2("VTextField");
      const _component_VIcon = _resolveComponent$2("VIcon");
      const _component_VBtn = _resolveComponent$2("VBtn");
      const _component_VProgressCircular = _resolveComponent$2("VProgressCircular");
      const _component_VExpandTransition = _resolveComponent$2("VExpandTransition");
      return _openBlock$2(), _createElementBlock$2("div", _hoisted_1$2, [
        _cache[8] || (_cache[8] = _createElementVNode$2("div", { class: "cv-keep-head" }, [
          _createElementVNode$2("div", { class: "cv-setting-row__copy" }, [
            _createElementVNode$2("label", {
              for: "cv-release-keep-search",
              class: "cv-sub-title cv-setting-label"
            }, "保留本地"),
            _createElementVNode$2("div", { class: "cv-desc mt-1" }, "搜索 Plex 本地库里的电影或剧集提前加入保留，整部剧会自动保护全季与后续新入库集。")
          ])
        ], -1)),
        _createVNode$2(_component_VTextField, {
          id: "cv-release-keep-search",
          "model-value": searchKeyword.value,
          "aria-label": "搜索本地库影片加入保留",
          clearable: "",
          color: "primary",
          density: "compact",
          "hide-details": "",
          placeholder: "搜索本地库电影或剧集",
          "prepend-inner-icon": "mdi-magnify",
          variant: "outlined",
          "onUpdate:modelValue": handleSearchInput
        }, null, 8, ["model-value"]),
        trimmedKeyword.value.length > 0 ? (_openBlock$2(), _createElementBlock$2("div", _hoisted_2$2, [
          searchError.value ? (_openBlock$2(), _createElementBlock$2("div", _hoisted_3$2, [
            _createVNode$2(_component_VIcon, {
              icon: "mdi-alert-circle-outline",
              color: "error",
              size: "16",
              class: "cv-no-shrink"
            }),
            _createElementVNode$2("span", _hoisted_4$2, _toDisplayString$2(_unref$2(ensureSentencePeriod)(searchError.value)), 1),
            _createVNode$2(_component_VBtn, {
              color: "default",
              size: "small",
              variant: "outlined",
              onClick: _cache[0] || (_cache[0] = ($event) => runSearch(trimmedKeyword.value))
            }, {
              default: _withCtx$2(() => [..._cache[2] || (_cache[2] = [
                _createTextVNode$2("重试", -1)
              ])]),
              _: 1
            })
          ])) : searching.value || searchCompletedQuery.value !== trimmedKeyword.value ? (_openBlock$2(), _createElementBlock$2("div", _hoisted_5$2, [
            _createVNode$2(_component_VProgressCircular, {
              color: "primary",
              indeterminate: "",
              size: "16",
              width: "2",
              class: "cv-no-shrink"
            }),
            _cache[3] || (_cache[3] = _createElementVNode$2("span", { class: "cv-desc" }, "正在搜索 Plex 本地库…", -1))
          ])) : searchResults.value.length > 0 ? (_openBlock$2(), _createElementBlock$2("div", _hoisted_6$2, [
            (_openBlock$2(true), _createElementBlock$2(_Fragment$2, null, _renderList$2(searchResults.value, (item, index) => {
              return _openBlock$2(), _createElementBlock$2("div", {
                key: item.unit_key,
                role: "listitem",
                class: _normalizeClass$2(["cv-keep-search-row", { "cv-keep-search-row--bordered": index > 0 }])
              }, [
                _createElementVNode$2("div", _hoisted_7$2, [
                  _createElementVNode$2("div", _hoisted_8$2, [
                    _createElementVNode$2("span", _hoisted_9$2, _toDisplayString$2(item.title), 1),
                    _createElementVNode$2("span", _hoisted_10$2, _toDisplayString$2(formatSearchSubtitle(item)), 1)
                  ]),
                  formatSearchLibrary(item) ? (_openBlock$2(), _createElementBlock$2("div", _hoisted_11$2, _toDisplayString$2(formatSearchLibrary(item)), 1)) : _createCommentVNode$2("", true)
                ]),
                _createElementVNode$2("div", _hoisted_12$2, [
                  isResultKept(item) ? (_openBlock$2(), _createBlock$1(_component_VBtn, {
                    key: 0,
                    color: "default",
                    size: "small",
                    variant: "tonal",
                    disabled: "",
                    class: "cv-kept-state-btn"
                  }, {
                    default: _withCtx$2(() => [..._cache[4] || (_cache[4] = [
                      _createTextVNode$2(" 已保留 ", -1)
                    ])]),
                    _: 1
                  })) : (_openBlock$2(), _createBlock$1(_component_VBtn, {
                    key: 1,
                    color: "primary",
                    size: "small",
                    variant: "tonal",
                    disabled: !__props.runtimeActionsEnabled,
                    loading: keepingKeys.value.includes(item.unit_key),
                    title: actionDisabledHint.value || void 0,
                    onClick: ($event) => handleKeepSearchItem(item)
                  }, {
                    default: _withCtx$2(() => [..._cache[5] || (_cache[5] = [
                      _createTextVNode$2(" 保留本地 ", -1)
                    ])]),
                    _: 1
                  }, 8, ["disabled", "loading", "title", "onClick"]))
                ])
              ], 2);
            }), 128)),
            searchResults.value.length >= SEARCH_LIMIT ? (_openBlock$2(), _createElementBlock$2("div", _hoisted_13$2, " 最多显示 " + _toDisplayString$2(SEARCH_LIMIT) + " 条结果，可输入更完整的片名缩小范围。 ")) : _createCommentVNode$2("", true)
          ])) : (_openBlock$2(), _createElementBlock$2("div", _hoisted_14$2, "没有找到匹配的本地电影或剧集。"))
        ])) : _createCommentVNode$2("", true),
        displayKeptCount.value > 0 ? (_openBlock$2(), _createElementBlock$2("div", _hoisted_15$2, [
          _createElementVNode$2("div", _hoisted_16$2, [
            _createElementVNode$2("span", _hoisted_17$2, "已保留本地 " + _toDisplayString$2(displayKeptCount.value) + " 项，不会自动释放。", 1),
            _createElementVNode$2("div", _hoisted_18$1, [
              __props.keptItems.length > 0 ? (_openBlock$2(), _createBlock$1(_component_VBtn, {
                key: 0,
                color: "default",
                size: "x-small",
                variant: "text",
                "aria-expanded": keptListExpanded.value,
                onClick: _cache[1] || (_cache[1] = ($event) => keptListExpanded.value = !keptListExpanded.value)
              }, {
                default: _withCtx$2(() => [
                  _createTextVNode$2(_toDisplayString$2(keptListExpanded.value ? "收起" : "展开查看") + " ", 1),
                  _createVNode$2(_component_VIcon, {
                    icon: keptListExpanded.value ? "mdi-chevron-up" : "mdi-chevron-down",
                    size: "15",
                    end: ""
                  }, null, 8, ["icon"])
                ]),
                _: 1
              }, 8, ["aria-expanded"])) : _createCommentVNode$2("", true),
              _createVNode$2(_component_VBtn, {
                color: "default",
                size: "x-small",
                variant: "outlined",
                class: "cv-no-shrink",
                disabled: !__props.runtimeActionsEnabled,
                loading: restoringKept.value,
                onClick: handleRestoreAllKept
              }, {
                default: _withCtx$2(() => [..._cache[6] || (_cache[6] = [
                  _createTextVNode$2(" 全部重新允许释放 ", -1)
                ])]),
                _: 1
              }, 8, ["disabled", "loading"])
            ])
          ]),
          _createVNode$2(_component_VExpandTransition, null, {
            default: _withCtx$2(() => [
              _withDirectives$2(_createElementVNode$2("div", _hoisted_19$1, [
                (_openBlock$2(true), _createElementBlock$2(_Fragment$2, null, _renderList$2(__props.keptItems, (item, idx) => {
                  return _openBlock$2(), _createElementBlock$2("div", {
                    key: keptItemKey(item),
                    role: "listitem",
                    class: _normalizeClass$2(["cv-kept-row", { "cv-kept-row--bordered": idx > 0 }])
                  }, [
                    _createElementVNode$2("div", _hoisted_20$1, [
                      _createElementVNode$2("div", _hoisted_21$1, [
                        _createElementVNode$2("span", _hoisted_22$1, _toDisplayString$2(item.title), 1),
                        formatKeptSubtitle(item) ? (_openBlock$2(), _createElementBlock$2("span", _hoisted_23$1, _toDisplayString$2(formatKeptSubtitle(item)), 1)) : _createCommentVNode$2("", true)
                      ])
                    ]),
                    _createElementVNode$2("div", _hoisted_24$1, [
                      item.estimated_freed_bytes && item.estimated_freed_bytes > 0 ? (_openBlock$2(), _createElementBlock$2("span", _hoisted_25$1, _toDisplayString$2(_unref$2(formatBytes)(item.estimated_freed_bytes)), 1)) : _createCommentVNode$2("", true),
                      _createVNode$2(_component_VBtn, {
                        color: "default",
                        size: "small",
                        variant: "text",
                        disabled: !__props.runtimeActionsEnabled || restoringKept.value || restoringItemKey.value !== null,
                        loading: restoringItemKey.value === keptItemKey(item),
                        onClick: ($event) => handleRestoreKeptItem(item)
                      }, {
                        default: _withCtx$2(() => [..._cache[7] || (_cache[7] = [
                          _createTextVNode$2(" 取消保留 ", -1)
                        ])]),
                        _: 1
                      }, 8, ["disabled", "loading", "onClick"])
                    ])
                  ], 2);
                }), 128))
              ], 512), [
                [_vShow$2, keptListExpanded.value && __props.keptItems.length > 0]
              ])
            ]),
            _: 1
          })
        ])) : _createCommentVNode$2("", true)
      ]);
    };
  }
});

const ReleaseKeepLocalPanel = /* @__PURE__ */ _export_sfc(_sfc_main$2, [["__scopeId", "data-v-6942a0f4"]]);

const {defineComponent:_defineComponent$1} = await importShared('vue');

const {createElementVNode:_createElementVNode$1,createTextVNode:_createTextVNode$1,resolveComponent:_resolveComponent$1,withCtx:_withCtx$1,createVNode:_createVNode$1,openBlock:_openBlock$1,createElementBlock:_createElementBlock$1,createCommentVNode:_createCommentVNode$1,unref:_unref$1,toDisplayString:_toDisplayString$1,createBlock:_createBlock,renderList:_renderList$1,Fragment:_Fragment$1,normalizeClass:_normalizeClass$1,vShow:_vShow$1,withDirectives:_withDirectives$1} = await importShared('vue');

const _hoisted_1$1 = { class: "cv-nested-block" };
const _hoisted_2$1 = { class: "cv-nested-item cv-nested-item--split" };
const _hoisted_3$1 = { class: "cv-setting-row__copy" };
const _hoisted_4$1 = {
  key: 0,
  class: "mt-2"
};
const _hoisted_5$1 = { class: "cv-nested-item cv-nested-item--split" };
const _hoisted_6$1 = { class: "cv-nested-item cv-nested-item--split" };
const _hoisted_7$1 = { class: "cv-nested-item d-flex flex-column ga-2" };
const _hoisted_8$1 = {
  key: 0,
  class: "cv-nested-item d-flex flex-column ga-3"
};
const _hoisted_9$1 = { class: "cv-checklist-head" };
const _hoisted_10$1 = { class: "cv-setting-row__copy cv-checklist-head__copy" };
const _hoisted_11$1 = { class: "cv-sub-title" };
const _hoisted_12$1 = { class: "cv-desc mt-1" };
const _hoisted_13$1 = {
  key: 0,
  class: "d-flex flex-wrap align-center ga-2"
};
const _hoisted_14$1 = {
  key: 0,
  class: "cv-stale-notice",
  role: "status"
};
const _hoisted_15$1 = { class: "flex-grow-1 cv-desc" };
const _hoisted_16$1 = { class: "cv-subbox" };
const _hoisted_17$1 = {
  key: 1,
  class: "d-flex flex-column ga-2"
};
const _hoisted_18 = { class: "cv-desc cv-num" };
const _hoisted_19 = {
  key: 2,
  class: "d-flex flex-wrap align-center ga-2",
  role: "alert"
};
const _hoisted_20 = { class: "cv-desc" };
const _hoisted_21 = {
  key: 0,
  class: "cv-release-search"
};
const _hoisted_22 = {
  key: 0,
  class: "cv-meta cv-num cv-no-shrink"
};
const _hoisted_23 = {
  key: 1,
  class: "cv-release-list",
  role: "list"
};
const _hoisted_24 = { class: "cv-setting-row__copy" };
const _hoisted_25 = { class: "cv-release-row__head" };
const _hoisted_26 = { class: "cv-item-title cv-break-word" };
const _hoisted_27 = {
  key: 0,
  class: "cv-meta cv-num cv-no-shrink"
};
const _hoisted_28 = {
  key: 0,
  class: "cv-meta cv-num mt-1"
};
const _hoisted_29 = { class: "d-flex align-center ga-1 flex-shrink-0" };
const _hoisted_30 = {
  key: 2,
  class: "cv-search-empty"
};
const _hoisted_31 = {
  key: 3,
  class: "cv-desc"
};
const _hoisted_32 = {
  key: 4,
  class: "pt-2 text-center"
};
const _hoisted_33 = {
  key: 1,
  class: "cv-meta cv-num"
};
const _hoisted_34 = {
  key: 2,
  class: "cv-meta cv-pretty"
};
const _hoisted_35 = { class: "d-flex flex-wrap align-center justify-space-between ga-2" };
const _hoisted_36 = { class: "d-flex flex-wrap align-center ga-2" };
const _hoisted_37 = {
  key: 0,
  class: "cv-action-hint"
};
const _hoisted_38 = {
  key: 1,
  class: "cv-meta"
};
const _hoisted_39 = { class: "d-flex flex-wrap align-center ga-2" };
const _hoisted_40 = {
  key: 1,
  class: "cv-nested-item d-flex flex-wrap align-center justify-space-between ga-2"
};
const _hoisted_41 = { class: "cv-desc" };
const {computed: computed$1,onBeforeUnmount,ref: ref$1,watch: watch$1} = await importShared('vue');
const PREVIEW_PAGE_LIMIT = 500;
const _sfc_main$1 = /* @__PURE__ */ _defineComponent$1({
  __name: "ReleaseLocalSection",
  props: {
    enabled: { type: Boolean },
    minDays: {},
    includeUnseeded: { type: Boolean },
    skipFavorites: { type: Boolean, default: false },
    skipCollections: { default: () => [] },
    availableCollections: { default: () => [] },
    protectedTags: { default: () => [] },
    confirmed: { type: Boolean },
    confirmedMinDays: {},
    confirmedIncludeUnseeded: { type: Boolean },
    confirmedSkipFavorites: { type: Boolean, default: false },
    confirmedSkipCollections: { default: () => [] },
    statusLoaded: { type: Boolean, default: true },
    keptLocalCount: {},
    keptItems: { default: () => [] },
    runtimeActionsEnabled: { type: Boolean },
    runtimeActionBlockedReason: {},
    needsSaveBeforeConfirm: { type: Boolean },
    api: {},
    toast: {},
    confirmDialog: {},
    saveBeforeConfirm: {}
  },
  emits: ["update:minDays", "update:includeUnseeded", "update:skipFavorites", "update:skipCollections", "confirmed", "kept-changed"],
  setup(__props, { emit: __emit }) {
    const props = __props;
    const emit = __emit;
    const preview = ref$1(createEmptyPreviewSnapshot());
    const loadingInitial = ref$1(false);
    const loadingMore = ref$1(false);
    const confirming = ref$1(false);
    const keepingGroupIds = ref$1([]);
    const searchQuery = ref$1("");
    const manualChecklistOpen = ref$1(false);
    const minDaysInput = ref$1(String(props.minDays));
    let pollTimer;
    let loadSeq = 0;
    let activeRequestKey = null;
    watch$1(
      () => props.minDays,
      (next) => {
        minDaysInput.value = String(next);
      }
    );
    function handleMinDaysInput(raw) {
      const text = raw === null || raw === void 0 ? "" : String(raw);
      minDaysInput.value = text;
      if (text.trim() === "") return;
      emit("update:minDays", normalizeSeedDays(text, props.minDays));
    }
    function handleMinDaysBlur() {
      minDaysInput.value = String(props.minDays);
    }
    function stopPolling() {
      if (pollTimer) {
        clearTimeout(pollTimer);
        pollTimer = void 0;
      }
    }
    onBeforeUnmount(() => {
      loadSeq += 1;
      activeRequestKey = null;
      stopPolling();
    });
    const requiresConfirm = computed$1(
      () => needsReleaseConfirmation({
        enabled: props.enabled,
        confirmed: props.confirmed,
        confirmedMinDays: props.confirmedMinDays,
        draftMinDays: props.minDays,
        confirmedIncludeUnseeded: props.confirmedIncludeUnseeded,
        draftIncludeUnseeded: props.includeUnseeded,
        confirmedSkipFavorites: props.confirmedSkipFavorites,
        draftSkipFavorites: props.skipFavorites,
        confirmedSkipCollections: props.confirmedSkipCollections,
        draftSkipCollections: normalizedSkipCollections.value
      })
    );
    const currentProtectedTagsSig = computed$1(() => protectedTagsSignature(props.protectedTags));
    const normalizedSkipCollections = computed$1(() => parseSkipCollections(props.skipCollections));
    const currentSkipCollectionsKey = computed$1(() => skipCollectionsPreviewKey(normalizedSkipCollections.value));
    const currentRequestKey = computed$1(
      () => buildPreviewRequestKey({
        minDays: normalizeSeedDays(props.minDays),
        includeUnseeded: props.includeUnseeded,
        protectedTagsSig: currentProtectedTagsSig.value,
        skipFavorites: props.skipFavorites,
        skipCollectionsKey: currentSkipCollectionsKey.value
      })
    );
    const checklistVisible = computed$1(
      () => props.enabled && props.statusLoaded && (requiresConfirm.value || manualChecklistOpen.value)
    );
    const minDaysChanged = computed$1(
      () => preview.value.phase === "ready" && preview.value.minSeedingDays !== null && preview.value.minSeedingDays !== normalizeSeedDays(props.minDays)
    );
    const includeUnseededChanged = computed$1(
      () => preview.value.phase === "ready" && preview.value.includeUnseeded !== null && preview.value.includeUnseeded !== props.includeUnseeded
    );
    const protectedTagsChanged = computed$1(
      () => preview.value.phase === "ready" && preview.value.protectedTagsSig !== null && preview.value.protectedTagsSig !== currentProtectedTagsSig.value
    );
    const skipFavoritesChanged = computed$1(
      () => preview.value.phase === "ready" && preview.value.skipFavorites !== null && preview.value.skipFavorites !== props.skipFavorites
    );
    const skipCollectionsChanged = computed$1(
      () => preview.value.phase === "ready" && preview.value.skipCollectionsSig !== null && preview.value.skipCollectionsSig !== currentSkipCollectionsKey.value
    );
    const staleNoticeText = computed$1(() => {
      const changed = [];
      if (minDaysChanged.value) changed.push("最少做种天数");
      if (includeUnseededChanged.value) changed.push("释放范围");
      if (skipFavoritesChanged.value) changed.push("跳过收藏影片");
      if (skipCollectionsChanged.value) changed.push("跳过指定合集");
      if (protectedTagsChanged.value) changed.push("保护标签");
      return changed.length > 0 ? `${changed.join("、")}已改动，请先刷新清单核对后再确认。` : null;
    });
    const selection = computed$1(() => buildReleasePreviewSelection(preview.value, []));
    const filteredRows = computed$1(() => filterReleaseRows(selection.value.rows, searchQuery.value ?? ""));
    const isSearching = computed$1(() => (searchQuery.value ?? "").trim().length > 0);
    const previewMinDays = computed$1(() => preview.value.minSeedingDays ?? normalizeSeedDays(props.minDays));
    const totalSpaceLabel = computed$1(() => formatBytes(selection.value.effectiveReadyBytes) || "0 B");
    const displayKeptCount = computed$1(() => Math.max(props.keptLocalCount, props.keptItems.length));
    const actionDisabledHint = computed$1(
      () => props.runtimeActionsEnabled ? null : props.runtimeActionBlockedReason || "保存启用插件后可操作"
    );
    const confirmBlockedHint = computed$1(() => {
      if (!props.runtimeActionsEnabled) return props.runtimeActionBlockedReason || "保存启用插件后可操作";
      if (loadingInitial.value || preview.value.phase === "building") return "正在生成释放清单，请稍候";
      if (preview.value.phase !== "ready") return "读取释放清单失败，请先重试后再确认";
      return "";
    });
    const progressPct = computed$1(
      () => preview.value.phase === "building" && preview.value.total > 0 ? Math.min(100, Math.round(preview.value.scanned / preview.value.total * 100)) : void 0
    );
    const collectionPlaceholder = computed$1(
      () => props.availableCollections.length > 0 ? "选择或输入 Plex 合集" : "输入合集名，如 4K 珍藏"
    );
    const formatSubtitle = (item) => [
      item.year ? String(item.year) : "",
      item.item_count > 1 ? item.media_type === "tv" ? `共 ${item.item_count} 集` : `共 ${item.item_count} 个文件` : ""
    ].filter(Boolean).join(" · ");
    const formatDaysMeta = (item, seeding) => {
      if (seeding) {
        return item.seeding_days !== null && item.seeding_days !== void 0 ? `已做种 ${Math.floor(item.seeding_days)} 天，满 ${previewMinDays.value} 天后释放` : `做种未满 ${previewMinDays.value} 天，满天后释放`;
      }
      if (item.seeding_days !== null && item.seeding_days !== void 0) {
        return item.torrent_names.length > 0 ? `已做种 ${Math.floor(item.seeding_days)} 天` : `整理满 ${Math.floor(item.seeding_days)} 天 · 仅移除媒体库本地版本`;
      }
      return item.torrent_names.length === 0 ? "无关联种子 · 仅移除媒体库本地版本" : "";
    };
    function mergeKeptItem(existing, incoming) {
      const incomingSet = new Set(incoming.unit_keys);
      const filtered = existing.filter((entry) => !entry.unit_keys.some((key) => incomingSet.has(key)));
      return [incoming, ...filtered];
    }
    function buildPreviewRequestKey(params) {
      return JSON.stringify([
        params.minDays,
        params.includeUnseeded,
        params.protectedTagsSig,
        params.skipFavorites,
        params.skipCollectionsKey
      ]);
    }
    async function fetchPreview(options) {
      stopPolling();
      loadSeq += 1;
      const seq = loadSeq;
      const append = Boolean(options?.cursor);
      if (append) loadingMore.value = true;
      else if (preview.value.phase !== "building") loadingInitial.value = true;
      const reqDays = normalizeSeedDays(props.minDays);
      const reqIncludeUnseeded = props.includeUnseeded;
      const reqTagsSig = currentProtectedTagsSig.value;
      const reqSkipFavorites = props.skipFavorites;
      const reqSkipCollections = normalizedSkipCollections.value;
      const reqSkipCollectionsKey = currentSkipCollectionsKey.value;
      activeRequestKey = buildPreviewRequestKey({
        minDays: reqDays,
        includeUnseeded: reqIncludeUnseeded,
        protectedTagsSig: reqTagsSig,
        skipFavorites: reqSkipFavorites,
        skipCollectionsKey: reqSkipCollectionsKey
      });
      try {
        const res = await props.api.getReleasePreview({
          min_seeding_days: reqDays,
          protected_tags: reqTagsSig,
          include_unseeded: reqIncludeUnseeded,
          skip_favorites: reqSkipFavorites,
          skip_collections: reqSkipCollections,
          cursor: options?.cursor,
          limit: PREVIEW_PAGE_LIMIT
        });
        if (seq !== loadSeq || !checklistVisible.value && !append) return;
        if (!res.ok || !res.data) {
          const adminErr = !res.ok && isAdminRequiredError(res);
          preview.value = {
            ...preview.value,
            phase: "error",
            isAdminRequired: adminErr,
            errorMessage: adminErr ? "MoviePilot 里的 Plex 令牌不是服务器管理员令牌，请更换管理员令牌后再试。" : res.message
          };
          return;
        }
        if (isBuildingPreview(res.data)) {
          preview.value = {
            ...preview.value,
            phase: "building",
            scanned: res.data.scanned,
            total: res.data.total,
            minSeedingDays: res.data.min_seeding_days ?? reqDays,
            includeUnseeded: res.data.include_unseeded ?? reqIncludeUnseeded,
            protectedTagsSig: reqTagsSig,
            skipFavorites: reqSkipFavorites,
            skipCollectionsSig: reqSkipCollectionsKey,
            errorMessage: null,
            isAdminRequired: false
          };
          pollTimer = setTimeout(() => void fetchPreview(), 1e3);
          return;
        }
        preview.value = applyReadyPreview(preview.value, res.data, append, {
          protectedTagsSig: reqTagsSig,
          includeUnseeded: reqIncludeUnseeded,
          skipFavorites: reqSkipFavorites,
          skipCollectionsSig: reqSkipCollectionsKey
        });
      } finally {
        if (seq === loadSeq) {
          loadingInitial.value = false;
          loadingMore.value = false;
        }
      }
    }
    watch$1(
      [checklistVisible, () => props.includeUnseeded, () => props.skipFavorites, currentSkipCollectionsKey],
      ([vis, nextInclude, nextSkipFav, nextSkipColsKey], prev) => {
        const [prevVis, prevInclude, prevSkipFav, prevSkipColsKey] = prev ?? [false, false, false, ""];
        if (!vis) {
          loadSeq += 1;
          activeRequestKey = null;
          loadingInitial.value = false;
          loadingMore.value = false;
          stopPolling();
          return;
        }
        const opened = !prevVis;
        const filterChanged = Boolean(prevVis) && (nextInclude !== prevInclude || nextSkipFav !== prevSkipFav || nextSkipColsKey !== prevSkipColsKey);
        const snapshotOutdated = preview.value.phase === "idle" || preview.value.phase === "error" || preview.value.minSeedingDays !== normalizeSeedDays(props.minDays) || preview.value.includeUnseeded !== nextInclude || preview.value.protectedTagsSig !== currentProtectedTagsSig.value || preview.value.skipFavorites !== nextSkipFav || preview.value.skipCollectionsSig !== nextSkipColsKey;
        if (opened && snapshotOutdated && activeRequestKey !== currentRequestKey.value || filterChanged && (snapshotOutdated || activeRequestKey !== currentRequestKey.value)) {
          void fetchPreview();
        }
      },
      { immediate: true }
    );
    watch$1(
      () => props.enabled,
      (en) => {
        if (!en) {
          manualChecklistOpen.value = false;
          loadSeq += 1;
          activeRequestKey = null;
          loadingInitial.value = false;
          loadingMore.value = false;
          stopPolling();
        }
      }
    );
    async function handleKeepItem(item) {
      if (!props.runtimeActionsEnabled || keepingGroupIds.value.includes(item.group_id)) return;
      keepingGroupIds.value = [...keepingGroupIds.value, item.group_id];
      const payloadItem = {
        title: item.title,
        year: item.year,
        media_type: item.media_type,
        item_count: item.item_count,
        estimated_freed_bytes: item.estimated_freed_bytes,
        unit_keys: [...item.unit_keys]
      };
      try {
        const res = await props.api.keepReleaseLocal({ items: [payloadItem] });
        if (!res.ok) {
          props.toast?.error?.(res.message);
          return;
        }
        preview.value = removeGroupsFromPreview(preview.value, item.unit_keys);
        const nextItems = Array.isArray(res.data?.kept_items) ? res.data.kept_items : mergeKeptItem(props.keptItems, payloadItem);
        const nextCount = res.data && typeof res.data.kept_local_count === "number" ? Math.max(0, res.data.kept_local_count) : Math.max(props.keptLocalCount + 1, nextItems.length);
        emit("kept-changed", { count: nextCount, items: nextItems });
        props.toast?.success?.(res.message || `已将「${item.title}」设为保留本地`);
        notifyCirvelStatusChanged();
      } finally {
        keepingGroupIds.value = keepingGroupIds.value.filter((id) => id !== item.group_id);
      }
    }
    function handlePanelKeptChanged(payload) {
      if (payload.keptKeys?.length) {
        preview.value = removeGroupsFromPreview(preview.value, payload.keptKeys);
        if (checklistVisible.value && preview.value.phase === "ready") void fetchPreview();
      } else if ((payload.restoredKeys?.length || payload.restoredAll) && checklistVisible.value) {
        void fetchPreview();
      }
      emit("kept-changed", { count: payload.count, items: payload.items });
    }
    async function handleConfirm() {
      if (!props.runtimeActionsEnabled || confirming.value) return;
      if (staleNoticeText.value) {
        props.toast?.info?.(staleNoticeText.value);
        return;
      }
      const count = selection.value.effectiveReadyCount;
      const seedingCount = selection.value.activeSeedingCount;
      const unseededHint = props.includeUnseeded ? "（含无做种任务，无关联时只移除媒体库本地版本）" : "";
      const accepted = await props.confirmDialog({
        type: "warn",
        title: requiresConfirm.value ? "确认开始自动释放本地" : "确认更新释放本地清单",
        content: count > 0 ? `确认后先核验清单里的 ${count} 部影片（预计腾出 ${totalSpaceLabel.value}）。现在和今后符合条件的本地版本${unseededHint}都会通过 Plex 自动删除，无法恢复。STRM 无法打开或文件大小不一致时会跳过。` : seedingCount > 0 ? `当前没有立即释放的候选影片，另有 ${seedingCount} 项仍在做种期内。确认后，今后满足条件的本地版本${unseededHint}会通过 Plex 自动删除，无法恢复。` : `当前没有候选影片。确认后，今后符合条件的本地版本${unseededHint}会通过 Plex 自动删除，无法恢复。`,
        confirmText: requiresConfirm.value ? "确认开始" : "确认更新",
        cancelText: "取消"
      });
      if (!accepted) return;
      confirming.value = true;
      try {
        const outcome = await executeReleaseConfirmFlow(
          {
            minSeedingDays: normalizeSeedDays(props.minDays),
            previewMinDays: preview.value.minSeedingDays,
            includeUnseeded: props.includeUnseeded,
            previewIncludeUnseeded: preview.value.includeUnseeded,
            protectedTagsSig: currentProtectedTagsSig.value,
            previewProtectedTagsSig: preview.value.protectedTagsSig,
            skipFavorites: props.skipFavorites,
            previewSkipFavorites: preview.value.skipFavorites,
            skipCollections: normalizedSkipCollections.value,
            skipCollectionsSig: currentSkipCollectionsKey.value,
            previewSkipCollectionsSig: preview.value.skipCollectionsSig,
            keepLocalUnitKeys: [],
            needsSave: props.needsSaveBeforeConfirm
          },
          { saveBeforeConfirm: props.saveBeforeConfirm, confirmRelease: (req) => props.api.confirmReleaseLocal(req) }
        );
        if (!outcome.ok) {
          if (outcome.conflict) {
            props.toast?.warning?.(outcome.message);
            await fetchPreview();
          } else props.toast?.error?.(outcome.message);
          return;
        }
        manualChecklistOpen.value = false;
        props.toast?.success?.(outcome.message);
        emit("confirmed", outcome.status ?? null);
        notifyCirvelStatusChanged();
      } finally {
        confirming.value = false;
      }
    }
    return (_ctx, _cache) => {
      const _component_VBtn = _resolveComponent$1("VBtn");
      const _component_VTextField = _resolveComponent$1("VTextField");
      const _component_VSwitch = _resolveComponent$1("VSwitch");
      const _component_VCombobox = _resolveComponent$1("VCombobox");
      const _component_VChip = _resolveComponent$1("VChip");
      const _component_VIcon = _resolveComponent$1("VIcon");
      const _component_VSkeletonLoader = _resolveComponent$1("VSkeletonLoader");
      const _component_VProgressLinear = _resolveComponent$1("VProgressLinear");
      const _component_VExpandTransition = _resolveComponent$1("VExpandTransition");
      return _openBlock$1(), _createBlock(_component_VExpandTransition, null, {
        default: _withCtx$1(() => [
          _withDirectives$1(_createElementVNode$1("div", _hoisted_1$1, [
            _createElementVNode$1("div", _hoisted_2$1, [
              _createElementVNode$1("div", _hoisted_3$1, [
                _cache[12] || (_cache[12] = _createElementVNode$1("label", {
                  for: "cv-min-seed-days",
                  class: "cv-sub-title cv-setting-label"
                }, "最少做种天数", -1)),
                _cache[13] || (_cache[13] = _createElementVNode$1("div", { class: "cv-desc mt-1" }, "做种满这个天数且网盘版本可用后自动释放本地副本，0 表示不等。", -1)),
                minDaysChanged.value ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_4$1, [
                  _createVNode$1(_component_VBtn, {
                    color: "primary",
                    size: "small",
                    variant: "tonal",
                    loading: loadingInitial.value || preview.value.phase === "building",
                    onClick: _cache[0] || (_cache[0] = ($event) => fetchPreview())
                  }, {
                    default: _withCtx$1(() => [..._cache[11] || (_cache[11] = [
                      _createTextVNode$1(" 按新天数刷新清单 ", -1)
                    ])]),
                    _: 1
                  }, 8, ["loading"])
                ])) : _createCommentVNode$1("", true)
              ]),
              _createVNode$1(_component_VTextField, {
                id: "cv-min-seed-days",
                "model-value": minDaysInput.value,
                class: "cv-days-input cv-num",
                color: "primary",
                density: "compact",
                "hide-details": "",
                max: "365",
                min: "0",
                suffix: "天",
                type: "number",
                variant: "outlined",
                "onUpdate:modelValue": handleMinDaysInput,
                onBlur: handleMinDaysBlur
              }, null, 8, ["model-value"])
            ]),
            _createElementVNode$1("div", _hoisted_5$1, [
              _cache[14] || (_cache[14] = _createElementVNode$1("div", { class: "cv-setting-row__copy" }, [
                _createElementVNode$1("label", {
                  for: "cv-release-include-unseeded",
                  class: "cv-sub-title cv-setting-label"
                }, " 同时释放没有做种任务的本地文件 "),
                _createElementVNode$1("div", { class: "cv-desc mt-1" }, "无关联做种任务时只移除 Plex 媒体库本地版本，不动下载源和种子。")
              ], -1)),
              _createVNode$1(_component_VSwitch, {
                id: "cv-release-include-unseeded",
                "model-value": __props.includeUnseeded,
                color: "primary",
                "hide-details": "",
                "onUpdate:modelValue": _cache[1] || (_cache[1] = ($event) => emit("update:includeUnseeded", Boolean($event)))
              }, null, 8, ["model-value"])
            ]),
            _createElementVNode$1("div", _hoisted_6$1, [
              _cache[15] || (_cache[15] = _createElementVNode$1("div", { class: "cv-setting-row__copy" }, [
                _createElementVNode$1("label", {
                  for: "cv-release-skip-favorites",
                  class: "cv-sub-title cv-setting-label"
                }, "跳过收藏影片"),
                _createElementVNode$1("div", { class: "cv-desc mt-1" }, " 按 MoviePilot 所连 Plex 账号的五星收藏跳过（对应 Infuse 收藏），剧集按整部剧或单集核对。 ")
              ], -1)),
              _createVNode$1(_component_VSwitch, {
                id: "cv-release-skip-favorites",
                "model-value": __props.skipFavorites,
                color: "primary",
                "hide-details": "",
                "onUpdate:modelValue": _cache[2] || (_cache[2] = ($event) => emit("update:skipFavorites", Boolean($event)))
              }, null, 8, ["model-value"])
            ]),
            _createElementVNode$1("div", _hoisted_7$1, [
              _cache[16] || (_cache[16] = _createElementVNode$1("div", { class: "cv-setting-row__copy" }, [
                _createElementVNode$1("label", {
                  for: "cv-release-skip-collections",
                  class: "cv-sub-title cv-setting-label"
                }, "跳过指定合集"),
                _createElementVNode$1("div", { class: "cv-desc mt-1" }, " 属于这些 Plex 合集的电影或整部剧不会被自动释放，可直接点选或输入合集名按回车添加。 ")
              ], -1)),
              _createVNode$1(_component_VCombobox, {
                id: "cv-release-skip-collections",
                items: __props.availableCollections,
                "model-value": __props.skipCollections,
                "aria-label": "跳过指定合集",
                chips: "",
                "closable-chips": "",
                color: "primary",
                density: "compact",
                "hide-details": "",
                "hide-no-data": "",
                multiple: "",
                placeholder: collectionPlaceholder.value,
                variant: "outlined",
                "onUpdate:modelValue": _cache[3] || (_cache[3] = ($event) => emit("update:skipCollections", _unref$1(parseSkipCollections)($event)))
              }, null, 8, ["items", "model-value", "placeholder"])
            ]),
            _createVNode$1(ReleaseKeepLocalPanel, {
              "kept-local-count": __props.keptLocalCount,
              "kept-items": __props.keptItems,
              "runtime-actions-enabled": __props.runtimeActionsEnabled,
              "runtime-action-blocked-reason": __props.runtimeActionBlockedReason,
              api: __props.api,
              toast: __props.toast,
              "confirm-dialog": __props.confirmDialog,
              onKeptChanged: handlePanelKeptChanged
            }, null, 8, ["kept-local-count", "kept-items", "runtime-actions-enabled", "runtime-action-blocked-reason", "api", "toast", "confirm-dialog"]),
            checklistVisible.value ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_8$1, [
              _createElementVNode$1("div", _hoisted_9$1, [
                _createElementVNode$1("div", _hoisted_10$1, [
                  _createElementVNode$1("div", _hoisted_11$1, _toDisplayString$1(requiresConfirm.value ? "待确认释放清单" : "待释放清单"), 1),
                  _createElementVNode$1("div", _hoisted_12$1, _toDisplayString$1(requiresConfirm.value ? "不想释放的影片点「保留本地」即刻记住，核对无误后再确认开启自动释放。" : "核验通过后才会自动释放，不想释放的影片点「保留本地」即刻记住。"), 1)
                ]),
                preview.value.phase === "ready" ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_13$1, [
                  _createVNode$1(_component_VChip, {
                    color: "primary",
                    size: "small",
                    variant: "tonal",
                    class: "cv-num cv-no-shrink"
                  }, {
                    default: _withCtx$1(() => [
                      _createTextVNode$1(" 将释放 " + _toDisplayString$1(selection.value.effectiveReadyCount) + " 部 · 预计腾出 " + _toDisplayString$1(totalSpaceLabel.value), 1)
                    ]),
                    _: 1
                  }),
                  displayKeptCount.value > 0 ? (_openBlock$1(), _createBlock(_component_VChip, {
                    key: 0,
                    color: "default",
                    size: "small",
                    variant: "tonal",
                    class: "cv-num cv-no-shrink"
                  }, {
                    default: _withCtx$1(() => [
                      _createTextVNode$1(" 已保留 " + _toDisplayString$1(displayKeptCount.value) + " 项 ", 1)
                    ]),
                    _: 1
                  })) : _createCommentVNode$1("", true)
                ])) : _createCommentVNode$1("", true)
              ]),
              protectedTagsChanged.value || includeUnseededChanged.value || skipFavoritesChanged.value || skipCollectionsChanged.value ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_14$1, [
                _createVNode$1(_component_VIcon, {
                  icon: "mdi-alert-circle-outline",
                  color: "warning",
                  size: "16",
                  class: "cv-no-shrink"
                }),
                _createElementVNode$1("span", _hoisted_15$1, _toDisplayString$1(staleNoticeText.value), 1),
                _createVNode$1(_component_VBtn, {
                  color: "primary",
                  size: "small",
                  variant: "tonal",
                  loading: loadingInitial.value || preview.value.phase === "building",
                  onClick: _cache[4] || (_cache[4] = ($event) => fetchPreview())
                }, {
                  default: _withCtx$1(() => [..._cache[17] || (_cache[17] = [
                    _createTextVNode$1(" 刷新释放清单 ", -1)
                  ])]),
                  _: 1
                }, 8, ["loading"])
              ])) : _createCommentVNode$1("", true),
              _createElementVNode$1("div", _hoisted_16$1, [
                loadingInitial.value ? (_openBlock$1(), _createBlock(_component_VSkeletonLoader, {
                  key: 0,
                  type: "list-item-two-line@3"
                })) : preview.value.phase === "building" ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_17$1, [
                  _createElementVNode$1("div", _hoisted_18, _toDisplayString$1(preview.value.total > 0 ? `正在生成只读释放清单，已核对 ${preview.value.scanned} / ${preview.value.total}` : "正在核对媒体库本地与 STRM 副本，生成只读释放清单…"), 1),
                  _createVNode$1(_component_VProgressLinear, {
                    color: "primary",
                    indeterminate: progressPct.value === void 0,
                    "model-value": progressPct.value,
                    rounded: "",
                    height: "6"
                  }, null, 8, ["indeterminate", "model-value"])
                ])) : preview.value.phase === "error" ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_19, [
                  _createVNode$1(_component_VIcon, {
                    icon: preview.value.isAdminRequired ? "mdi-shield-key-outline" : "mdi-alert-circle-outline",
                    color: "error",
                    size: "18",
                    class: "cv-no-shrink"
                  }, null, 8, ["icon"]),
                  _createElementVNode$1("span", _hoisted_20, _toDisplayString$1(_unref$1(ensureSentencePeriod)(preview.value.errorMessage || "读取释放清单失败")), 1),
                  _createVNode$1(_component_VBtn, {
                    color: "default",
                    size: "small",
                    variant: "outlined",
                    onClick: _cache[5] || (_cache[5] = ($event) => fetchPreview())
                  }, {
                    default: _withCtx$1(() => [..._cache[18] || (_cache[18] = [
                      _createTextVNode$1("重试", -1)
                    ])]),
                    _: 1
                  })
                ])) : (_openBlock$1(), _createElementBlock$1(_Fragment$1, { key: 3 }, [
                  selection.value.rows.length > 0 ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_21, [
                    _createVNode$1(_component_VTextField, {
                      "model-value": searchQuery.value,
                      "aria-label": "搜索候选影片",
                      clearable: "",
                      color: "primary",
                      density: "compact",
                      "hide-details": "",
                      placeholder: "搜索片名、年份或种子名",
                      "prepend-inner-icon": "mdi-magnify",
                      variant: "outlined",
                      "onUpdate:modelValue": _cache[6] || (_cache[6] = ($event) => searchQuery.value = $event ?? "")
                    }, null, 8, ["model-value"]),
                    isSearching.value ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_22, " 找到 " + _toDisplayString$1(filteredRows.value.length) + " / " + _toDisplayString$1(selection.value.rows.length) + " 部 ", 1)) : _createCommentVNode$1("", true)
                  ])) : _createCommentVNode$1("", true),
                  filteredRows.value.length > 0 ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_23, [
                    (_openBlock$1(true), _createElementBlock$1(_Fragment$1, null, _renderList$1(filteredRows.value, (item, index) => {
                      return _openBlock$1(), _createElementBlock$1("div", {
                        key: item.group.group_id,
                        role: "listitem",
                        class: _normalizeClass$1(["cv-release-row", { "cv-release-row--bordered": index > 0 }])
                      }, [
                        _createElementVNode$1("div", _hoisted_24, [
                          _createElementVNode$1("div", _hoisted_25, [
                            _createElementVNode$1("span", _hoisted_26, _toDisplayString$1(item.group.title), 1),
                            formatSubtitle(item.group) ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_27, _toDisplayString$1(formatSubtitle(item.group)), 1)) : _createCommentVNode$1("", true),
                            item.seeding ? (_openBlock$1(), _createBlock(_component_VChip, {
                              key: 1,
                              color: "info",
                              size: "x-small",
                              variant: "tonal",
                              class: "cv-no-shrink"
                            }, {
                              default: _withCtx$1(() => [..._cache[19] || (_cache[19] = [
                                _createTextVNode$1(" 仍在做种 ", -1)
                              ])]),
                              _: 1
                            })) : _createCommentVNode$1("", true)
                          ]),
                          formatDaysMeta(item.group, item.seeding) ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_28, _toDisplayString$1(formatDaysMeta(item.group, item.seeding)), 1)) : _createCommentVNode$1("", true)
                        ]),
                        _createElementVNode$1("div", _hoisted_29, [
                          _createElementVNode$1("span", {
                            class: _normalizeClass$1([item.seeding ? "cv-meta" : "cv-item-title", "cv-num cv-no-shrink"])
                          }, _toDisplayString$1(_unref$1(formatBytes)(item.group.estimated_freed_bytes)), 3),
                          _createVNode$1(_component_VBtn, {
                            color: "default",
                            size: "small",
                            variant: "text",
                            disabled: !__props.runtimeActionsEnabled,
                            loading: keepingGroupIds.value.includes(item.group.group_id),
                            title: actionDisabledHint.value || void 0,
                            onClick: ($event) => handleKeepItem(item.group)
                          }, {
                            default: _withCtx$1(() => [..._cache[20] || (_cache[20] = [
                              _createTextVNode$1(" 保留本地 ", -1)
                            ])]),
                            _: 1
                          }, 8, ["disabled", "loading", "title", "onClick"])
                        ])
                      ], 2);
                    }), 128))
                  ])) : isSearching.value ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_30, [
                    _cache[22] || (_cache[22] = _createElementVNode$1("span", { class: "cv-desc" }, "没有匹配的候选影片", -1)),
                    _createVNode$1(_component_VBtn, {
                      color: "default",
                      size: "small",
                      variant: "text",
                      onClick: _cache[7] || (_cache[7] = ($event) => searchQuery.value = "")
                    }, {
                      default: _withCtx$1(() => [..._cache[21] || (_cache[21] = [
                        _createTextVNode$1("清空搜索", -1)
                      ])]),
                      _: 1
                    })
                  ])) : (_openBlock$1(), _createElementBlock$1("div", _hoisted_31, _toDisplayString$1(preview.value.nextCursor ? "当前已加载条目均已设为保留本地，可继续加载其余候选。" : __props.includeUnseeded ? "当前没有立即释放的影片，确认后会在后续影片满足条件时自动释放，无关联种子时只移除媒体库本地版本。" : `当前没有立即释放的影片，确认后会在后续影片做种满 ${__props.minDays} 天且核验通过时自动释放。`), 1)),
                  preview.value.nextCursor ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_32, [
                    _createVNode$1(_component_VBtn, {
                      color: "default",
                      size: "small",
                      variant: "tonal",
                      loading: loadingMore.value,
                      onClick: _cache[8] || (_cache[8] = ($event) => fetchPreview({ cursor: preview.value.nextCursor }))
                    }, {
                      default: _withCtx$1(() => [
                        _createTextVNode$1(_toDisplayString$1(preview.value.groups.length > 0 ? `加载更多（已显示 ${preview.value.groups.length} / 共 ${preview.value.totalGroups} 部）` : `加载更多（还有 ${preview.value.totalGroups} 部未显示）`), 1)
                      ]),
                      _: 1
                    }, 8, ["loading"])
                  ])) : _createCommentVNode$1("", true)
                ], 64))
              ]),
              selection.value.activeSeedingCount > 0 ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_33, " 其中 " + _toDisplayString$1(selection.value.activeSeedingCount) + " 项仍在做种期内，暂不计入上方数量与容量，满 " + _toDisplayString$1(previewMinDays.value) + " 天且核验通过后自动释放。 ", 1)) : _createCommentVNode$1("", true),
              preview.value.skippedNotes.length > 0 ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_34, _toDisplayString$1(_unref$1(ensureSentencePeriod)(preview.value.skippedNotes.join(" · "))), 1)) : _createCommentVNode$1("", true),
              _createElementVNode$1("div", _hoisted_35, [
                _createElementVNode$1("div", _hoisted_36, [
                  confirmBlockedHint.value ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_37, _toDisplayString$1(confirmBlockedHint.value), 1)) : (_openBlock$1(), _createElementBlock$1("span", _hoisted_38, _toDisplayString$1(requiresConfirm.value ? "未确认前不会自动删除本地文件" : "已开启自动释放"), 1))
                ]),
                _createElementVNode$1("div", _hoisted_39, [
                  !requiresConfirm.value ? (_openBlock$1(), _createBlock(_component_VBtn, {
                    key: 0,
                    color: "default",
                    size: "small",
                    variant: "text",
                    onClick: _cache[9] || (_cache[9] = ($event) => manualChecklistOpen.value = false)
                  }, {
                    default: _withCtx$1(() => [..._cache[23] || (_cache[23] = [
                      _createTextVNode$1("收起", -1)
                    ])]),
                    _: 1
                  })) : _createCommentVNode$1("", true),
                  _createVNode$1(_component_VBtn, {
                    color: "primary",
                    size: "small",
                    variant: "flat",
                    class: "cv-confirm-release-btn",
                    loading: confirming.value,
                    disabled: !__props.runtimeActionsEnabled || loadingInitial.value || preview.value.phase !== "ready",
                    title: confirmBlockedHint.value || void 0,
                    onClick: handleConfirm
                  }, {
                    default: _withCtx$1(() => [
                      _createTextVNode$1(_toDisplayString$1(requiresConfirm.value ? "确认释放清单" : "确认更新清单"), 1)
                    ]),
                    _: 1
                  }, 8, ["loading", "disabled", "title"])
                ])
              ])
            ])) : __props.confirmed ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_40, [
              _createElementVNode$1("span", _hoisted_41, _toDisplayString$1(__props.includeUnseeded ? "已开启自动释放（含无做种任务，无关联时只移除媒体库本地版本）。" : "已开启自动释放，满足条件的本地版本会通过 Plex 自动移除。"), 1),
              _createVNode$1(_component_VBtn, {
                color: "default",
                size: "x-small",
                variant: "outlined",
                class: "cv-no-shrink",
                onClick: _cache[10] || (_cache[10] = () => {
                  manualChecklistOpen.value = true;
                  void fetchPreview();
                })
              }, {
                default: _withCtx$1(() => [..._cache[24] || (_cache[24] = [
                  _createTextVNode$1("重新核对", -1)
                ])]),
                _: 1
              })
            ])) : _createCommentVNode$1("", true)
          ], 512), [
            [_vShow$1, __props.enabled]
          ])
        ]),
        _: 1
      });
    };
  }
});

const ReleaseLocalSection = /* @__PURE__ */ _export_sfc(_sfc_main$1, [["__scopeId", "data-v-e5d19056"]]);

const {defineComponent:_defineComponent} = await importShared('vue');

const {resolveComponent:_resolveComponent,createVNode:_createVNode,createElementVNode:_createElementVNode,normalizeClass:_normalizeClass,withCtx:_withCtx,renderList:_renderList,Fragment:_Fragment,openBlock:_openBlock,createElementBlock:_createElementBlock,createCommentVNode:_createCommentVNode,unref:_unref,createTextVNode:_createTextVNode,toDisplayString:_toDisplayString,vShow:_vShow,withDirectives:_withDirectives} = await importShared('vue');

const _hoisted_1 = { class: "cv-settings-panel" };
const _hoisted_2 = {
  key: 0,
  class: "d-flex flex-column ga-5",
  "aria-busy": "true"
};
const _hoisted_3 = { class: "cv-reading-liner pa-3" };
const _hoisted_4 = { class: "cv-reading-liner pa-3" };
const _hoisted_5 = {
  key: 1,
  class: "d-flex flex-column ga-5"
};
const _hoisted_6 = {
  class: "cv-group",
  "aria-label": "基础"
};
const _hoisted_7 = { class: "cv-reading-liner" };
const _hoisted_8 = {
  class: "cv-group",
  "aria-label": "连接密钥"
};
const _hoisted_9 = { class: "cv-reading-liner" };
const _hoisted_10 = { class: "cv-setting-row cv-setting-row--stacked" };
const _hoisted_11 = {
  class: "cv-group",
  "aria-label": "入库与订阅"
};
const _hoisted_12 = { class: "cv-reading-liner" };
const _hoisted_13 = {
  key: 0,
  class: "d-flex flex-wrap align-center ga-2 mt-2"
};
const _hoisted_14 = {
  key: 0,
  class: "cv-action-hint"
};
const _hoisted_15 = {
  class: "cv-group",
  "aria-label": "清理与空间释放"
};
const _hoisted_16 = { class: "cv-reading-liner" };
const _hoisted_17 = { class: "cv-setting-row cv-setting-row--stacked" };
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
        if (countConfigDiffs(normalized, baseline.value) === 0 && normalized.pluginKey === baseline.value.pluginKey) {
          return;
        }
        baseline.value = cloneConfigDraft(normalized);
        Object.assign(draft, cloneConfigDraft(normalized));
        saveError.value = null;
      },
      { deep: true }
    );
    const rotatingKey = ref(false);
    const backfillingPlexmatch = ref(false);
    const savingAll = ref(false);
    const saveError = ref(null);
    const cloudValidation = ref({
      hasConfigured: false,
      hasIncomplete: false,
      needsPreview: false,
      missingRequired: false
    });
    const statusLoaded = ref(false);
    const releaseConfirmed = ref(false);
    const releaseConfirmedMinDays = ref(null);
    const releaseConfirmedIncludeUnseeded = ref(false);
    const releaseConfirmedSkipFavorites = ref(false);
    const releaseConfirmedSkipCollections = ref([]);
    const availableCollections = ref([]);
    const keptLocalCount = ref(0);
    const keptItems = ref([]);
    const cloudSectionRef = ref(null);
    const cardVariant = computed(() => props.nestedInDialog ? "flat" : "elevated");
    const cardClass = computed(() => props.nestedInDialog ? "border cv-glass-card" : "cv-glass-card");
    const runtimeActionsEnabled = computed(() => draft.enabled && baseline.value.enabled);
    const runtimeActionBlockedReason = computed(
      () => !draft.enabled ? "启用插件后可用" : !baseline.value.enabled ? "保存启用后可用" : null
    );
    const showCloudDirMapping = computed(() => draft.cloudDeleteEnabled || draft.cloudStrmRemoveEnabled);
    const showProtectedTags = computed(() => draft.linkedCleanupEnabled || draft.releaseLocalEnabled);
    const baselineMappingsSig = computed(() => cloudMappingsSignature(baseline.value.cloudMappings));
    const dirtyCount = computed(() => countConfigDiffs(draft, baseline.value));
    const isDirty = computed(() => dirtyCount.value > 0);
    const saveBlockedReason = computed(() => {
      if (dirtyCount.value === 0) return null;
      if (showCloudDirMapping.value && cloudValidation.value.hasIncomplete)
        return "网盘目录对应还有未选完整的项，请补齐或移除";
      if (showCloudDirMapping.value && (!cloudValidation.value.hasConfigured || cloudValidation.value.missingRequired))
        return "请先添加并试算至少一条「网盘目录对应」";
      if (cloudValidation.value.needsPreview) return "请先点「试算对应结果」核对后再保存";
      return null;
    });
    const needsSaveBeforeReleaseConfirm = computed(
      () => draft.enabled !== baseline.value.enabled || draft.releaseLocalEnabled !== baseline.value.releaseLocalEnabled || normalizeSeedDays(draft.releaseLocalMinDays) !== normalizeSeedDays(baseline.value.releaseLocalMinDays) || draft.releaseLocalIncludeUnseeded !== baseline.value.releaseLocalIncludeUnseeded || draft.releaseLocalSkipFavorites !== baseline.value.releaseLocalSkipFavorites || skipCollectionsSignature(draft.releaseLocalSkipCollections) !== skipCollectionsSignature(baseline.value.releaseLocalSkipCollections) || protectedTagsSignature(draft.protectedTags) !== protectedTagsSignature(baseline.value.protectedTags)
    );
    watch(
      () => JSON.stringify(draft),
      () => saveError.value && (saveError.value = null)
    );
    const saveBarState = computed(() => ({
      dirtyCount: dirtyCount.value,
      saving: savingAll.value,
      blockedReason: saveBlockedReason.value,
      saveError: saveError.value
    }));
    watch(isDirty, (dirty) => emit("update:dirty", dirty), { immediate: true });
    watch(saveBarState, (state) => emit("update:save-state", state), { immediate: true });
    onMounted(async () => {
      try {
        const res = await cirvelApi.getStatus();
        if (!res.ok || !res.data) return;
        const rl = res.data.release_local;
        if (rl) {
          releaseConfirmed.value = Boolean(rl.confirmed);
          releaseConfirmedMinDays.value = rl.confirmed_min_days ?? (rl.confirmed ? rl.min_seeding_days : null);
          releaseConfirmedIncludeUnseeded.value = rl.confirmed ? Boolean(rl.include_unseeded) : false;
          releaseConfirmedSkipFavorites.value = rl.confirmed ? Boolean(rl.confirmed_skip_favorites ?? rl.skip_favorites) : false;
          releaseConfirmedSkipCollections.value = rl.confirmed ? parseSkipCollections(rl.confirmed_skip_collections ?? rl.skip_collections ?? []) : [];
          availableCollections.value = Array.isArray(rl.available_collections) ? rl.available_collections : [];
          keptItems.value = Array.isArray(rl.kept_items) ? rl.kept_items : [];
        }
        keptLocalCount.value = Math.max(0, rl?.kept_local_count ?? res.data.kept_local_count ?? keptItems.value.length);
      } finally {
        statusLoaded.value = true;
      }
    });
    async function requestRotateKey() {
      if (!runtimeActionsEnabled.value || rotatingKey.value) return;
      if (!await bridge.confirm({
        type: "warn",
        title: "更换插件密钥",
        content: "旧密钥立即失效，要去 Cirvel 重新填写。",
        confirmText: "确认换新",
        cancelText: "取消"
      }))
        return;
      rotatingKey.value = true;
      try {
        const res = await cirvelApi.regenerateKey();
        if (!res.ok || !res.data) return void bridge.getToast()?.error?.(res.message);
        const nextKey = res.data.connection.plugin_key;
        draft.pluginKey = nextKey;
        baseline.value = { ...cloneConfigDraft(baseline.value), pluginKey: nextKey };
        bridge.getToast()?.success?.(res.message || "已生成新密钥，旧密钥立即失效");
        notifyCirvelStatusChanged();
      } finally {
        rotatingKey.value = false;
      }
    }
    async function handleBackfillPlexmatch() {
      if (!runtimeActionsEnabled.value || backfillingPlexmatch.value) return;
      if (!await bridge.confirm({
        type: "warn",
        title: "按整理记录补全 .plexmatch",
        content: "仅适配默认重命名目录结构。将按本地剧集整理记录批量写入 .plexmatch（保留多行自定义规则，更新单行 TMDB 编号），可能触发 Plex 重新匹配已入库剧集并重新扫描片头片尾，确定继续吗？",
        confirmText: "确认补全",
        cancelText: "取消"
      }))
        return;
      backfillingPlexmatch.value = true;
      try {
        const res = await cirvelApi.backfillPlexmatch();
        if (!res.ok) return void bridge.getToast()?.error?.(res.message);
        if (res.data && res.data.failed > 0)
          bridge.getToast()?.warning?.(`${res.message}，另有 ${res.data.failed} 个目录无写入权限，请在状态页查看`);
        else bridge.getToast()?.success?.(res.message || "已完成 .plexmatch 补全");
        notifyCirvelStatusChanged();
      } finally {
        backfillingPlexmatch.value = false;
      }
    }
    function syncReleaseConfirmedAfterSave(savedDraft) {
      const nextCollections = parseSkipCollections(savedDraft.releaseLocalSkipCollections);
      if (!canKeepConfirmedOnSave({
        enabled: savedDraft.releaseLocalEnabled,
        confirmed: releaseConfirmed.value,
        confirmedMinDays: releaseConfirmedMinDays.value,
        nextMinDays: normalizeSeedDays(savedDraft.releaseLocalMinDays),
        confirmedIncludeUnseeded: releaseConfirmedIncludeUnseeded.value,
        nextIncludeUnseeded: savedDraft.releaseLocalIncludeUnseeded,
        confirmedSkipFavorites: releaseConfirmedSkipFavorites.value,
        nextSkipFavorites: savedDraft.releaseLocalSkipFavorites,
        confirmedSkipCollections: releaseConfirmedSkipCollections.value,
        nextSkipCollections: nextCollections
      })) {
        releaseConfirmed.value = false;
        releaseConfirmedMinDays.value = null;
        releaseConfirmedIncludeUnseeded.value = false;
        releaseConfirmedSkipFavorites.value = false;
        releaseConfirmedSkipCollections.value = [];
      } else {
        releaseConfirmedIncludeUnseeded.value = savedDraft.releaseLocalIncludeUnseeded;
        releaseConfirmedSkipFavorites.value = savedDraft.releaseLocalSkipFavorites;
        releaseConfirmedSkipCollections.value = nextCollections;
      }
    }
    async function saveReleaseConfigBeforeConfirm() {
      const normalizedMinDays = normalizeSeedDays(draft.releaseLocalMinDays);
      const normalizedTags = parseProtectedTags(draft.protectedTags);
      const normalizedCollections = parseSkipCollections(draft.releaseLocalSkipCollections);
      const nextDraft = {
        ...cloneConfigDraft(baseline.value),
        enabled: draft.enabled,
        releaseLocalEnabled: true,
        releaseLocalMinDays: normalizedMinDays,
        releaseLocalIncludeUnseeded: draft.releaseLocalIncludeUnseeded,
        releaseLocalSkipFavorites: draft.releaseLocalSkipFavorites,
        releaseLocalSkipCollections: normalizedCollections,
        protectedTags: normalizedTags
      };
      const payload = serializeConfigPayload(nextDraft);
      const res = await cirvelApi.savePluginConfig(payload);
      if (!res.ok) return { ok: false, message: res.message };
      syncReleaseConfirmedAfterSave(nextDraft);
      draft.releaseLocalMinDays = normalizedMinDays;
      draft.releaseLocalSkipCollections = [...normalizedCollections];
      draft.protectedTags = [...normalizedTags];
      baseline.value = nextDraft;
      emit("saved", payload);
      return { ok: true };
    }
    function handleReleaseConfirmed(status) {
      releaseConfirmed.value = true;
      releaseConfirmedMinDays.value = status?.confirmed_min_days ?? normalizeSeedDays(draft.releaseLocalMinDays);
      releaseConfirmedIncludeUnseeded.value = status?.include_unseeded !== void 0 ? Boolean(status.include_unseeded) : draft.releaseLocalIncludeUnseeded;
      releaseConfirmedSkipFavorites.value = status?.confirmed_skip_favorites !== void 0 && status.confirmed_skip_favorites !== null ? Boolean(status.confirmed_skip_favorites) : status?.skip_favorites !== void 0 ? Boolean(status.skip_favorites) : draft.releaseLocalSkipFavorites;
      releaseConfirmedSkipCollections.value = Array.isArray(status?.confirmed_skip_collections) ? parseSkipCollections(status.confirmed_skip_collections) : Array.isArray(status?.skip_collections) ? parseSkipCollections(status.skip_collections) : parseSkipCollections(draft.releaseLocalSkipCollections);
      if (status) {
        keptLocalCount.value = Math.max(0, status.kept_local_count ?? keptLocalCount.value);
        if (Array.isArray(status.kept_items)) keptItems.value = status.kept_items;
      }
    }
    function handleKeptChanged(payload) {
      keptLocalCount.value = Math.max(0, payload.count);
      keptItems.value = payload.items;
    }
    async function commitSave() {
      if (savingAll.value || saveBlockedReason.value || dirtyCount.value === 0) return false;
      draft.releaseLocalMinDays = normalizeSeedDays(draft.releaseLocalMinDays);
      draft.releaseLocalSkipCollections = parseSkipCollections(draft.releaseLocalSkipCollections);
      draft.protectedTags = parseProtectedTags(draft.protectedTags);
      savingAll.value = true;
      saveError.value = null;
      try {
        const payload = serializeConfigPayload(draft);
        const res = await cirvelApi.savePluginConfig(payload);
        if (!res.ok) {
          saveError.value = res.message;
          return false;
        }
        syncReleaseConfirmedAfterSave(draft);
        if (draft.enabled && !draft.pluginKey.trim()) {
          const statusRes = await cirvelApi.getStatus();
          const generatedKey = statusRes.ok ? statusRes.data?.connection?.plugin_key?.trim() : "";
          if (generatedKey) {
            draft.pluginKey = generatedKey;
            payload.plugin_key = generatedKey;
          }
        }
        baseline.value = cloneConfigDraft(draft);
        bridge.getToast()?.success?.("Cirvel 设置已保存");
        notifyCirvelStatusChanged();
        emit("saved", payload);
        return true;
      } finally {
        savingAll.value = false;
      }
    }
    function discardChanges() {
      Object.assign(draft, cloneConfigDraft(baseline.value));
      cloudSectionRef.value?.resetPreview();
      saveError.value = null;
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
      const _component_VDivider = _resolveComponent("VDivider");
      const _component_VBtn = _resolveComponent("VBtn");
      const _component_VCombobox = _resolveComponent("VCombobox");
      const _component_VExpandTransition = _resolveComponent("VExpandTransition");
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
            _cache[22] || (_cache[22] = _createElementVNode("div", { class: "cv-group-head" }, [
              _createElementVNode("span", { class: "cv-group-title cv-canvas-pill" }, "基础")
            ], -1)),
            _createVNode(_component_VCard, {
              variant: cardVariant.value,
              class: _normalizeClass(cardClass.value)
            }, {
              default: _withCtx(() => [
                _createElementVNode("div", _hoisted_7, [
                  _createVNode(SettingToggleRow, {
                    id: "cv-enabled",
                    modelValue: draft.enabled,
                    "onUpdate:modelValue": _cache[0] || (_cache[0] = ($event) => draft.enabled = $event),
                    title: "启用 Cirvel 插件",
                    badge: draft.enabled ? "" : "已停用",
                    "badge-tone": "neutral",
                    description: draft.enabled ? "接收 Cirvel 的消息，在 MoviePilot 删本地文件时保住 STRM。" : "下面可以先设好，打开后才生效。"
                  }, null, 8, ["modelValue", "badge", "description"]),
                  _createVNode(_component_VDivider),
                  _createVNode(SettingToggleRow, {
                    id: "cv-sidebar-nav",
                    modelValue: draft.sidebarNavEnabled,
                    "onUpdate:modelValue": _cache[1] || (_cache[1] = ($event) => draft.sidebarNavEnabled = $event),
                    title: "在侧边栏显示入口",
                    description: "关闭后收起左侧导航栏的 Cirvel 入口，仍可从「系统 → 插件」打开弹窗查看状态与设置。"
                  }, null, 8, ["modelValue"])
                ])
              ]),
              _: 1
            }, 8, ["variant", "class"])
          ]),
          _createElementVNode("section", _hoisted_8, [
            _cache[24] || (_cache[24] = _createElementVNode("div", { class: "cv-group-head" }, [
              _createElementVNode("span", { class: "cv-group-title cv-canvas-pill" }, "连接密钥")
            ], -1)),
            _createVNode(_component_VCard, {
              variant: cardVariant.value,
              class: _normalizeClass(cardClass.value)
            }, {
              default: _withCtx(() => [
                _createElementVNode("div", _hoisted_9, [
                  _createElementVNode("div", _hoisted_10, [
                    _cache[23] || (_cache[23] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                      _createElementVNode("div", { class: "cv-item-title" }, "插件密钥"),
                      _createElementVNode("div", { class: "cv-desc mt-1" }, "填进 Cirvel 面板的「MoviePilot」页，换新后旧密钥立即失效。")
                    ], -1)),
                    _createVNode(PluginKeyBox, {
                      "plugin-key": draft.pluginKey,
                      tone: "surface",
                      "can-rotate": "",
                      "auto-reveal-on-change": "",
                      rotating: rotatingKey.value,
                      "rotate-disabled": !runtimeActionsEnabled.value,
                      "rotate-hint": runtimeActionBlockedReason.value ? draft.enabled ? "保存启用后才能换新密钥" : "启用插件后才能换新密钥" : null,
                      onRotate: requestRotateKey,
                      onCopyFailed: _cache[2] || (_cache[2] = ($event) => _unref(bridge).getToast()?.error?.("未能访问剪贴板，请显示后手动复制"))
                    }, null, 8, ["plugin-key", "rotating", "rotate-disabled", "rotate-hint"])
                  ])
                ])
              ]),
              _: 1
            }, 8, ["variant", "class"])
          ]),
          _createElementVNode("section", _hoisted_11, [
            _cache[26] || (_cache[26] = _createElementVNode("div", { class: "cv-group-head" }, [
              _createElementVNode("span", { class: "cv-group-title cv-canvas-pill" }, "入库与订阅")
            ], -1)),
            _createVNode(_component_VCard, {
              variant: cardVariant.value,
              class: _normalizeClass(cardClass.value)
            }, {
              default: _withCtx(() => [
                _createElementVNode("div", _hoisted_12, [
                  _createVNode(SettingToggleRow, {
                    id: "cv-refresh-plex",
                    modelValue: draft.transferRefreshEnabled,
                    "onUpdate:modelValue": _cache[3] || (_cache[3] = ($event) => draft.transferRefreshEnabled = $event),
                    title: "整理后刷新 Plex",
                    description: "整理完成后只刷新新片所在的文件夹，不用全库扫描。"
                  }, null, 8, ["modelValue"]),
                  _createVNode(_component_VDivider),
                  _createVNode(SettingToggleRow, {
                    id: "cv-backfill-sub",
                    modelValue: draft.subscribeBackfillEnabled,
                    "onUpdate:modelValue": _cache[4] || (_cache[4] = ($event) => draft.subscribeBackfillEnabled = $event),
                    title: "同步在库剧集到订阅进度",
                    description: "把 Plex 已有但订阅漏记的集数标为已下载，防止手动下载或外部入库后又被订阅重下。"
                  }, null, 8, ["modelValue"]),
                  _createVNode(_component_VDivider),
                  _createVNode(SettingToggleRow, {
                    id: "cv-delete-cancel-sub",
                    modelValue: draft.deleteCancelSubscribeEnabled,
                    "onUpdate:modelValue": _cache[5] || (_cache[5] = ($event) => draft.deleteCancelSubscribeEnabled = $event),
                    title: "删片后取消订阅",
                    description: "在 Plex 删空整部电影或剧集某一季（含边看边删把当季删空）后自动取消对应订阅并发送提醒，整理历史中删除文件不触发。"
                  }, null, 8, ["modelValue"]),
                  _createVNode(_component_VDivider),
                  _createVNode(SettingToggleRow, {
                    id: "cv-plexmatch",
                    modelValue: draft.plexmatchEnabled,
                    "onUpdate:modelValue": _cache[6] || (_cache[6] = ($event) => draft.plexmatchEnabled = $event),
                    title: "生成 .plexmatch",
                    description: "整理剧集时写入识别文件，帮 Plex 准确认出剧集。",
                    "align-top": draft.plexmatchEnabled
                  }, {
                    default: _withCtx(() => [
                      draft.plexmatchEnabled ? (_openBlock(), _createElementBlock("div", _hoisted_13, [
                        _createVNode(_component_VBtn, {
                          color: "default",
                          size: "small",
                          variant: "tonal",
                          disabled: !runtimeActionsEnabled.value,
                          loading: backfillingPlexmatch.value,
                          onClick: handleBackfillPlexmatch
                        }, {
                          default: _withCtx(() => [..._cache[25] || (_cache[25] = [
                            _createTextVNode("按整理记录补全一次", -1)
                          ])]),
                          _: 1
                        }, 8, ["disabled", "loading"]),
                        runtimeActionBlockedReason.value ? (_openBlock(), _createElementBlock("span", _hoisted_14, _toDisplayString(runtimeActionBlockedReason.value), 1)) : _createCommentVNode("", true)
                      ])) : _createCommentVNode("", true)
                    ]),
                    _: 1
                  }, 8, ["modelValue", "align-top"])
                ])
              ]),
              _: 1
            }, 8, ["variant", "class"])
          ]),
          _createElementVNode("section", _hoisted_15, [
            _cache[28] || (_cache[28] = _createElementVNode("div", { class: "cv-group-head" }, [
              _createElementVNode("span", { class: "cv-group-title cv-canvas-pill" }, "清理与空间释放")
            ], -1)),
            _createVNode(_component_VCard, {
              variant: cardVariant.value,
              class: _normalizeClass(cardClass.value)
            }, {
              default: _withCtx(() => [
                _createElementVNode("div", _hoisted_16, [
                  _createVNode(DownloaderStatusCard, { api: _unref(cirvelApi) }, null, 8, ["api"]),
                  _createVNode(_component_VDivider),
                  _createVNode(SettingToggleRow, {
                    id: "cv-linked-cleanup",
                    modelValue: draft.linkedCleanupEnabled,
                    "onUpdate:modelValue": _cache[7] || (_cache[7] = ($event) => draft.linkedCleanupEnabled = $event),
                    title: "联动清理",
                    badge: "会删文件",
                    description: "在 Plex 里删片时，一起删掉本地源文件、种子和整理记录，无法恢复。"
                  }, null, 8, ["modelValue"]),
                  _createVNode(_component_VDivider),
                  _createVNode(SettingToggleRow, {
                    id: "cv-delete-cloud",
                    modelValue: draft.cloudDeleteEnabled,
                    "onUpdate:modelValue": _cache[8] || (_cache[8] = ($event) => draft.cloudDeleteEnabled = $event),
                    title: "删除网盘文件",
                    badge: "会删文件",
                    description: "在 Plex 里删 STRM 时，一起删掉网盘里对应的视频、附属文件和变空的影片文件夹，无法恢复。"
                  }, null, 8, ["modelValue"]),
                  _createVNode(_component_VDivider),
                  _createVNode(SettingToggleRow, {
                    id: "cv-remove-cloud-strm",
                    modelValue: draft.cloudStrmRemoveEnabled,
                    "onUpdate:modelValue": _cache[9] || (_cache[9] = ($event) => draft.cloudStrmRemoveEnabled = $event),
                    title: "同步移除 STRM",
                    description: "在 MoviePilot 整理历史里删网盘文件时，同步移除 Plex 里对应的 STRM，不碰网盘视频。"
                  }, null, 8, ["modelValue"]),
                  _createVNode(CloudMappingsSection, {
                    ref_key: "cloudSectionRef",
                    ref: cloudSectionRef,
                    visible: showCloudDirMapping.value,
                    mappings: draft.cloudMappings,
                    "baseline-sig": baselineMappingsSig.value,
                    api: _unref(cirvelApi),
                    toast: _unref(bridge).getToast(),
                    "onUpdate:mappings": _cache[10] || (_cache[10] = ($event) => draft.cloudMappings = $event),
                    onValidationChange: _cache[11] || (_cache[11] = ($event) => cloudValidation.value = $event)
                  }, null, 8, ["visible", "mappings", "baseline-sig", "api", "toast"]),
                  _createVNode(_component_VDivider),
                  _createVNode(SettingToggleRow, {
                    id: "cv-release-local",
                    modelValue: draft.releaseLocalEnabled,
                    "onUpdate:modelValue": _cache[12] || (_cache[12] = ($event) => draft.releaseLocalEnabled = $event),
                    title: "释放本地",
                    badge: "会删文件",
                    description: "做种期满且网盘 STRM 可用时自动移除 Plex 本地副本，需开启允许删除媒体。"
                  }, null, 8, ["modelValue"]),
                  _createVNode(ReleaseLocalSection, {
                    enabled: draft.releaseLocalEnabled,
                    "min-days": draft.releaseLocalMinDays,
                    "include-unseeded": draft.releaseLocalIncludeUnseeded,
                    "skip-favorites": draft.releaseLocalSkipFavorites,
                    "skip-collections": draft.releaseLocalSkipCollections,
                    "available-collections": availableCollections.value,
                    "protected-tags": draft.protectedTags,
                    confirmed: releaseConfirmed.value,
                    "confirmed-min-days": releaseConfirmedMinDays.value,
                    "confirmed-include-unseeded": releaseConfirmedIncludeUnseeded.value,
                    "confirmed-skip-favorites": releaseConfirmedSkipFavorites.value,
                    "confirmed-skip-collections": releaseConfirmedSkipCollections.value,
                    "status-loaded": statusLoaded.value,
                    "kept-local-count": keptLocalCount.value,
                    "kept-items": keptItems.value,
                    "runtime-actions-enabled": runtimeActionsEnabled.value,
                    "runtime-action-blocked-reason": runtimeActionBlockedReason.value,
                    "needs-save-before-confirm": needsSaveBeforeReleaseConfirm.value,
                    api: _unref(cirvelApi),
                    toast: _unref(bridge).getToast(),
                    "confirm-dialog": _unref(bridge).confirm,
                    "save-before-confirm": saveReleaseConfigBeforeConfirm,
                    "onUpdate:minDays": _cache[13] || (_cache[13] = ($event) => draft.releaseLocalMinDays = $event),
                    "onUpdate:includeUnseeded": _cache[14] || (_cache[14] = ($event) => draft.releaseLocalIncludeUnseeded = $event),
                    "onUpdate:skipFavorites": _cache[15] || (_cache[15] = ($event) => draft.releaseLocalSkipFavorites = $event),
                    "onUpdate:skipCollections": _cache[16] || (_cache[16] = ($event) => draft.releaseLocalSkipCollections = $event),
                    onConfirmed: handleReleaseConfirmed,
                    onKeptChanged: handleKeptChanged
                  }, null, 8, ["enabled", "min-days", "include-unseeded", "skip-favorites", "skip-collections", "available-collections", "protected-tags", "confirmed", "confirmed-min-days", "confirmed-include-unseeded", "confirmed-skip-favorites", "confirmed-skip-collections", "status-loaded", "kept-local-count", "kept-items", "runtime-actions-enabled", "runtime-action-blocked-reason", "needs-save-before-confirm", "api", "toast", "confirm-dialog"]),
                  _createVNode(_component_VExpandTransition, null, {
                    default: _withCtx(() => [
                      _withDirectives(_createElementVNode("div", null, [
                        _createVNode(_component_VDivider),
                        _createElementVNode("div", _hoisted_17, [
                          _cache[27] || (_cache[27] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
                            _createElementVNode("label", {
                              for: "cv-protected-tags",
                              class: "cv-item-title cv-setting-label"
                            }, "保护标签"),
                            _createElementVNode("div", { class: "cv-desc mt-1" }, "带这些标签的种子和源文件不会被清理。")
                          ], -1)),
                          _createVNode(_component_VCombobox, {
                            id: "cv-protected-tags",
                            "model-value": draft.protectedTags,
                            "aria-label": "保护标签",
                            chips: "",
                            "closable-chips": "",
                            color: "primary",
                            density: "compact",
                            "hide-details": "",
                            "hide-no-data": "",
                            multiple: "",
                            placeholder: "输入标签后按回车添加，例如 H&R、保种",
                            variant: "outlined",
                            "onUpdate:modelValue": _cache[17] || (_cache[17] = ($event) => draft.protectedTags = _unref(parseProtectedTags)($event))
                          }, null, 8, ["model-value"])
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
          _createVNode(NotifySection, {
            "ingest-enabled": draft.ingestNotifyEnabled,
            "onUpdate:ingestEnabled": _cache[18] || (_cache[18] = ($event) => draft.ingestNotifyEnabled = $event),
            "play-enabled": draft.playNotifyEnabled,
            "onUpdate:playEnabled": _cache[19] || (_cache[19] = ($event) => draft.playNotifyEnabled = $event),
            "delete-enabled": draft.deleteNotifyEnabled,
            "onUpdate:deleteEnabled": _cache[20] || (_cache[20] = ($event) => draft.deleteNotifyEnabled = $event),
            "alert-enabled": draft.alertNotifyEnabled,
            "onUpdate:alertEnabled": _cache[21] || (_cache[21] = ($event) => draft.alertNotifyEnabled = $event),
            "runtime-actions-enabled": runtimeActionsEnabled.value,
            "runtime-action-blocked-reason": runtimeActionBlockedReason.value,
            "card-variant": cardVariant.value,
            "card-class": cardClass.value,
            api: _unref(cirvelApi),
            toast: _unref(bridge).getToast()
          }, null, 8, ["ingest-enabled", "play-enabled", "delete-enabled", "alert-enabled", "runtime-actions-enabled", "runtime-action-blocked-reason", "card-variant", "card-class", "api", "toast"])
        ]))
      ]);
    };
  }
});

const SettingsPanel = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-db5720fa"]]);

export { CirvelSaveBar as C, SettingsPanel as S };
