import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { _ as _export_sfc, e as ensureSentencePeriod, b as formatBytes, n as notifyCirvelStatusChanged, u as useHostBridge, c as createCirvelApi } from './layout-Dj0EERx9.js';
import { c as cloudMappingsSignature, s as splitBreakablePath, p as protectedTagsSignature, n as normalizeSeedDays, a as normalizeConfigDraft, b as countConfigDiffs, d as cloneConfigDraft, P as PluginKeyBox, e as parseProtectedTags, f as serializeConfigPayload } from './pendingMeta-Bz5m-s8J.js';

const {defineComponent:_defineComponent$6} = await importShared('vue');

const {resolveComponent:_resolveComponent$6,openBlock:_openBlock$6,createBlock:_createBlock$3,createCommentVNode:_createCommentVNode$6,toDisplayString:_toDisplayString$6,createElementVNode:_createElementVNode$6,normalizeClass:_normalizeClass$6,createTextVNode:_createTextVNode$5,withCtx:_withCtx$5,createVNode:_createVNode$6,createElementBlock:_createElementBlock$6,Transition:_Transition} = await importShared('vue');

const _hoisted_1$6 = {
  key: 0,
  class: "d-flex align-center ga-2 ms-auto flex-shrink-0"
};
const {computed: computed$3,onBeforeUnmount: onBeforeUnmount$1,onMounted: onMounted$2,ref: ref$5} = await importShared('vue');

const _sfc_main$6 = /* @__PURE__ */ _defineComponent$6({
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
    const visible = computed$3(() => props.dirtyCount > 0 || Boolean(props.error));
    const keyboardOpen = ref$5(false);
    const statusTone = computed$3(
      () => props.error ? "error" : props.saving ? "saving" : props.dirtyCount > 0 && props.blocked ? "blocked" : "dirty"
    );
    const statusText = computed$3(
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
    onBeforeUnmount$1(() => window.visualViewport?.removeEventListener("resize", updateKeyboard));
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent$6("VIcon");
      const _component_VBtn = _resolveComponent$6("VBtn");
      return _openBlock$6(), _createBlock$3(_Transition, { name: "cv-savebar-slide" }, {
        default: _withCtx$5(() => [
          visible.value ? (_openBlock$6(), _createElementBlock$6("div", {
            key: 0,
            class: _normalizeClass$6([
              props.mode === "page" ? "cv-savebar-wrap--page" : "cv-savebar-wrap--dialog",
              { "cv-savebar-wrap--static": keyboardOpen.value }
            ])
          }, [
            _createElementVNode$6("div", {
              class: _normalizeClass$6(["cv-savebar-card", { "cv-savebar-card--dialog": props.mode === "dialog" }]),
              role: "region",
              "aria-label": "保存设置"
            }, [
              _createElementVNode$6("p", {
                class: _normalizeClass$6(["cv-savebar__text cv-num", `cv-savebar__text--${statusTone.value}`]),
                role: "status",
                "aria-live": "polite"
              }, [
                statusTone.value === "error" ? (_openBlock$6(), _createBlock$3(_component_VIcon, {
                  key: 0,
                  icon: "mdi-alert-circle-outline",
                  size: "16",
                  class: "cv-no-shrink",
                  "aria-hidden": "true"
                })) : statusTone.value === "blocked" ? (_openBlock$6(), _createBlock$3(_component_VIcon, {
                  key: 1,
                  icon: "mdi-information-outline",
                  size: "16",
                  class: "cv-no-shrink",
                  "aria-hidden": "true"
                })) : _createCommentVNode$6("", true),
                _createElementVNode$6("span", null, _toDisplayString$6(statusText.value), 1)
              ], 2),
              props.dirtyCount > 0 ? (_openBlock$6(), _createElementBlock$6("div", _hoisted_1$6, [
                _createVNode$6(_component_VBtn, {
                  color: "default",
                  size: "small",
                  variant: "text",
                  disabled: props.saving,
                  onClick: _cache[0] || (_cache[0] = ($event) => emit("discard"))
                }, {
                  default: _withCtx$5(() => [..._cache[2] || (_cache[2] = [
                    _createTextVNode$5("放弃", -1)
                  ])]),
                  _: 1
                }, 8, ["disabled"]),
                _createVNode$6(_component_VBtn, {
                  color: "primary",
                  size: "small",
                  variant: "flat",
                  loading: props.saving,
                  disabled: props.saving || Boolean(props.blocked),
                  onClick: _cache[1] || (_cache[1] = ($event) => emit("save"))
                }, {
                  default: _withCtx$5(() => [
                    _createTextVNode$5(_toDisplayString$6(props.saving ? "保存中" : "保存"), 1)
                  ]),
                  _: 1
                }, 8, ["loading", "disabled"])
              ])) : _createCommentVNode$6("", true)
            ], 2)
          ], 2)) : _createCommentVNode$6("", true)
        ]),
        _: 1
      });
    };
  }
});

const CirvelSaveBar = /* @__PURE__ */ _export_sfc(_sfc_main$6, [["__scopeId", "data-v-05f758ad"]]);

const {defineComponent:_defineComponent$5} = await importShared('vue');

const {resolveComponent:_resolveComponent$5,createVNode:_createVNode$5,createElementVNode:_createElementVNode$5,openBlock:_openBlock$5,createBlock:_createBlock$2,createCommentVNode:_createCommentVNode$5,unref:_unref$2,toDisplayString:_toDisplayString$5,createTextVNode:_createTextVNode$4,withCtx:_withCtx$4,createElementBlock:_createElementBlock$5,renderList:_renderList$3,Fragment:_Fragment$3,mergeProps:_mergeProps,normalizeClass:_normalizeClass$5,vShow:_vShow$2,withDirectives:_withDirectives$2} = await importShared('vue');

const _hoisted_1$5 = { class: "cv-setting-row cv-setting-row--stacked" };
const _hoisted_2$5 = {
  key: 0,
  class: "cv-inline-error",
  role: "alert"
};
const _hoisted_3$5 = { class: "flex-grow-1 cv-desc" };
const _hoisted_4$5 = {
  key: 1,
  class: "d-flex flex-column ga-3"
};
const _hoisted_5$4 = { class: "cv-mapping-mobile-head" };
const _hoisted_6$3 = { class: "cv-meta cv-num" };
const _hoisted_7$3 = { class: "d-flex flex-column ga-1 cv-min-0" };
const _hoisted_8$3 = ["title"];
const _hoisted_9$3 = ["title"];
const _hoisted_10$3 = { class: "cv-dir-option__name" };
const _hoisted_11$2 = {
  key: 0,
  class: "cv-dir-option__arrow",
  "aria-hidden": "true"
};
const _hoisted_12$2 = {
  key: 0,
  class: "cv-dir-option__badge cv-no-shrink"
};
const _hoisted_13$2 = { class: "cv-mapping-cloud-pair" };
const _hoisted_14$2 = { class: "d-flex flex-column ga-1 cv-min-0" };
const _hoisted_15$2 = { class: "d-flex flex-column ga-1 cv-min-0" };
const _hoisted_16$2 = ["title"];
const _hoisted_17$2 = ["title"];
const _hoisted_18$1 = { class: "cv-dir-option__name" };
const _hoisted_19$1 = {
  key: 0,
  class: "cv-dir-option__arrow",
  "aria-hidden": "true"
};
const _hoisted_20$1 = {
  key: 0,
  class: "cv-dir-option__badge cv-no-shrink"
};
const _hoisted_21$1 = {
  key: 0,
  class: "d-flex flex-wrap align-center ga-2 mt-1"
};
const _hoisted_22$1 = {
  key: 2,
  class: "cv-meta"
};
const _hoisted_23$1 = { class: "d-flex flex-wrap align-center ga-2" };
const _hoisted_24$1 = {
  key: 1,
  class: "cv-meta"
};
const _hoisted_25$1 = {
  key: 2,
  class: "cv-meta"
};
const _hoisted_26$1 = {
  key: 0,
  class: "cv-subbox"
};
const _hoisted_27$1 = { class: "d-flex flex-column ga-3" };
const _hoisted_28$1 = { class: "d-flex flex-wrap align-center justify-space-between ga-2" };
const _hoisted_29$1 = { class: "cv-meta cv-mono" };
const _hoisted_30$1 = {
  key: 1,
  class: "cv-desc mt-2"
};
const _hoisted_31$1 = {
  key: 2,
  class: "cv-desc mt-2"
};
const _hoisted_32$1 = {
  key: 3,
  class: "d-flex flex-column ga-3 mt-2 cv-list-reset"
};
const _hoisted_33$1 = { class: "d-flex align-center ga-2" };
const _hoisted_34$1 = { class: "cv-desc" };
const _hoisted_35$1 = {
  key: 0,
  class: "cv-meta cv-num cv-no-shrink"
};
const _hoisted_36$1 = { class: "d-flex flex-column ga-1 mt-1" };
const _hoisted_37$1 = { class: "cv-mono cv-meta" };
const _hoisted_38$1 = { class: "cv-mono cv-meta" };
const _hoisted_39$1 = { class: "cv-path-badge" };
const {computed: computed$2,ref: ref$4,watch: watch$2} = await importShared('vue');
const _sfc_main$5 = /* @__PURE__ */ _defineComponent$5({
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
    const candidates = ref$4({
      plex_roots: [],
      plex_subdirs: [],
      plex_error: null,
      storages: [],
      cloud_dirs: [],
      cloud_error: null
    });
    const candidatesLoaded = ref$4(false);
    const loadingCandidates = ref$4(false);
    const loadError = ref$4(null);
    const rows = ref$4([]);
    const previewing = ref$4(false);
    const previews = ref$4(null);
    const checkedSig = ref$4(props.baselineSig);
    function stripSlash(p) {
      let end = p.length;
      while (end > 0 && p[end - 1] === "/") end -= 1;
      return p.slice(0, end);
    }
    function splitSegments(p) {
      const clean = stripSlash(p);
      if (!clean || clean === "/") return [];
      return clean.split("/").filter(Boolean);
    }
    function pathBasename(p) {
      const segs = splitSegments(p);
      return segs.length > 0 ? segs[segs.length - 1] : "/（根目录）";
    }
    function formatCompactPath(p) {
      const segs = splitSegments(p);
      if (segs.length === 0) return "/（根目录）";
      if (segs.length <= 4) return `/${segs.join("/")}`;
      return `/${segs[0]}/…/${segs[segs.length - 2]}/${segs[segs.length - 1]}`;
    }
    function parentPath(p) {
      const t = stripSlash(p);
      if (!t || t === "/") return null;
      const idx = t.lastIndexOf("/");
      return idx <= 0 ? "/" : t.slice(0, idx);
    }
    function ancestorChain(p) {
      const out = [];
      let cur = parentPath(p);
      while (cur) {
        out.push(cur);
        if (cur === "/") break;
        cur = parentPath(cur);
      }
      return out;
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
      const norm = stripSlash(plexPrefix) || "/";
      return candidates.value.plex_roots.filter((r) => {
        if (serverId && r.server_id && r.server_id !== serverId) return false;
        const rn = stripSlash(r.path) || "/";
        return norm === rn || norm.startsWith(`${rn}/`);
      }).sort((a, b) => b.path.length - a.path.length)[0];
    }
    function makeRow(item) {
      rowSeq += 1;
      const root = matchRoot(item.plex_prefix, item.server_id);
      return {
        rowId: `row-${rowSeq}`,
        plexPrefix: item.plex_prefix,
        serverId: item.server_id ?? root?.server_id ?? null,
        plexSubdirs: [],
        loadingPlex: false,
        storage: item.storage,
        cloudPrefix: item.cloud_prefix,
        cloudSubdirs: [],
        expandCloudLeafDirs: false,
        loadingCloud: false
      };
    }
    async function loadPlexSubdirs(row) {
      const root = matchRoot(row.plexPrefix, row.serverId);
      if (!row.plexPrefix || !root) {
        row.plexSubdirs = [];
        return;
      }
      row.loadingPlex = true;
      try {
        const res = await props.api.getCloudMappingCandidates({
          plex_server: root.server_name || void 0,
          plex_section_id: root.library_id,
          plex_parent: row.plexPrefix
        });
        if (res.ok && res.data) row.plexSubdirs = res.data.plex_subdirs;
      } finally {
        row.loadingPlex = false;
      }
    }
    async function loadCloudDirs(row, parent) {
      if (!row.storage) {
        row.cloudSubdirs = [];
        return;
      }
      row.loadingCloud = true;
      try {
        const res = await props.api.getCloudMappingCandidates({
          storage: row.storage,
          cloud_parent: parent || row.cloudPrefix || "/"
        });
        if (res.ok && res.data) {
          row.cloudSubdirs = res.data.cloud_dirs.map((d) => d.path);
          loadError.value = res.data.cloud_error ?? null;
        } else if (!res.ok) {
          loadError.value = res.message;
        }
      } finally {
        row.loadingCloud = false;
      }
    }
    async function loadCandidates(force = false) {
      if (loadingCandidates.value || candidatesLoaded.value && !force) return;
      loadingCandidates.value = true;
      loadError.value = null;
      try {
        const res = await props.api.getCloudMappingCandidates();
        if (res.ok && res.data) {
          candidates.value = res.data;
          candidatesLoaded.value = true;
          await Promise.all(rows.value.map((r) => Promise.all([loadPlexSubdirs(r), loadCloudDirs(r, r.cloudPrefix || "/")])));
        } else if (!res.ok) {
          loadError.value = res.message;
        }
      } finally {
        loadingCandidates.value = false;
      }
    }
    watch$2(
      () => props.mappings,
      (next) => {
        const nextSig = cloudMappingsSignature(next);
        if (nextSig === cloudMappingsSignature(toInputs(rows.value))) return;
        rows.value = next.map(makeRow);
        previews.value = null;
        checkedSig.value = nextSig === props.baselineSig ? props.baselineSig : "";
        for (const r of rows.value) {
          if (r.plexPrefix) void loadPlexSubdirs(r);
          if (r.storage) void loadCloudDirs(r, r.cloudPrefix || "/");
        }
      },
      { deep: true, immediate: true }
    );
    watch$2(
      () => props.baselineSig,
      (next) => {
        checkedSig.value = next;
        previews.value = null;
      }
    );
    watch$2(
      () => props.visible,
      (vis) => vis ? void loadCandidates() : previews.value = null,
      { immediate: true }
    );
    const currentInputs = computed$2(() => toInputs(rows.value));
    const currentSig = computed$2(() => cloudMappingsSignature(currentInputs.value));
    const directoryError = computed$2(
      () => loadError.value || candidates.value.plex_error || candidates.value.cloud_error || null
    );
    const hasConfigured = computed$2(
      () => rows.value.some((r) => r.plexPrefix.trim() && r.storage.trim() && r.cloudPrefix.trim())
    );
    const hasIncomplete = computed$2(
      () => rows.value.some((r) => {
        const n = [r.plexPrefix.trim(), r.storage.trim(), r.cloudPrefix.trim()].filter(Boolean).length;
        return n > 0 && n < 3;
      })
    );
    const missingRequired = computed$2(() => props.visible && !hasConfigured.value);
    const needsPreview = computed$2(
      () => props.visible && hasConfigured.value && currentSig.value !== props.baselineSig && checkedSig.value !== currentSig.value
    );
    watch$2(
      [hasConfigured, hasIncomplete, needsPreview, missingRequired],
      ([configured, inc, need, missing]) => emit("validation-change", {
        hasConfigured: configured,
        hasIncomplete: inc,
        needsPreview: need,
        missingRequired: missing
      }),
      { immediate: true }
    );
    const multiPlex = computed$2(() => new Set(candidates.value.plex_roots.map((r) => r.server_id || r.server_name)).size > 1);
    const encodePlex = (key, path) => key ? `${key}::${path}` : path;
    const rowRoot = (row) => matchRoot(row.plexPrefix, row.serverId);
    const plexValue = (row) => row.plexPrefix ? encodePlex(row.serverId || rowRoot(row)?.server_name || "", row.plexPrefix) : "";
    const canStepUpPlex = (row) => {
      const root = rowRoot(row);
      return Boolean(root) && stripSlash(row.plexPrefix) !== stripSlash(root.path);
    };
    function plexOptions(row) {
      const seen = /* @__PURE__ */ new Set();
      const out = [];
      const curVal = plexValue(row);
      const root = rowRoot(row);
      const serverName = root?.server_name || "";
      const rk = row.serverId || serverName;
      const pushOpt = (opt, front = false) => {
        if (!opt.value || seen.has(opt.value)) return;
        seen.add(opt.value);
        if (front) out.unshift(opt);
        else out.push(opt);
      };
      const groupedRoots = /* @__PURE__ */ new Map();
      for (const r of candidates.value.plex_roots) {
        const val = encodePlex(r.server_id || r.server_name, r.path);
        const existing = groupedRoots.get(val);
        if (existing) {
          if (r.library_title && !existing.titles.includes(r.library_title)) existing.titles.push(r.library_title);
        } else {
          groupedRoots.set(val, {
            server_name: r.server_name,
            path: r.path,
            titles: r.library_title ? [r.library_title] : [],
            isStrmNamed: r.path.toLowerCase().includes("strm") || (r.library_title || "").toLowerCase().includes("strm")
          });
        }
      }
      const sortedRoots = [...groupedRoots.entries()].sort((a, b) => Number(b[1].isStrmNamed) - Number(a[1].isStrmNamed));
      for (const [val, info] of sortedRoots) {
        const srvPrefix2 = multiPlex.value ? `${info.server_name} · ` : "";
        const compact = formatCompactPath(info.path);
        const libLabel = info.titles.join(" / ");
        const primaryTitle = info.titles.find((t) => t.toLowerCase().includes("strm")) || [...info.titles].sort((a, b) => a.length - b.length)[0] || "";
        const compactBadge = info.titles.length > 1 ? `${primaryTitle} +${info.titles.length - 1}` : primaryTitle || "媒体库";
        pushOpt({
          value: val,
          title: libLabel ? `${srvPrefix2}${info.path}（${libLabel}）` : `${srvPrefix2}${info.path}`,
          label: `${srvPrefix2}${compact}`,
          selectionLabel: `${srvPrefix2}${compact}`,
          fullPath: info.path,
          badge: compactBadge
        });
      }
      if (row.plexPrefix) {
        const srvPrefix2 = multiPlex.value && serverName ? `${serverName} · ` : "";
        const compact = formatCompactPath(row.plexPrefix);
        pushOpt(
          {
            value: curVal,
            title: `${srvPrefix2}${row.plexPrefix}`,
            label: `${srvPrefix2}${compact}`,
            selectionLabel: `${srvPrefix2}${compact}`,
            fullPath: row.plexPrefix,
            badge: "当前已选"
          },
          true
        );
        if (root) {
          for (const anc of ancestorChain(row.plexPrefix)) {
            const rootNorm = stripSlash(root.path) || "/";
            const ancNorm = stripSlash(anc) || "/";
            if (ancNorm === rootNorm || !ancNorm.startsWith(`${rootNorm}/`)) break;
            const ancCompact = formatCompactPath(anc);
            pushOpt({
              value: encodePlex(rk, anc),
              title: `${srvPrefix2}${anc}`,
              label: `${srvPrefix2}${ancCompact}`,
              selectionLabel: `${srvPrefix2}${ancCompact}`,
              fullPath: anc,
              badge: "上级目录"
            });
          }
        }
      }
      const srvPrefix = multiPlex.value && serverName ? `${serverName} · ` : "";
      for (const sub of row.plexSubdirs) {
        pushOpt({
          value: encodePlex(rk, sub),
          title: `${srvPrefix}${sub}`,
          label: `${srvPrefix}${pathBasename(sub)}`,
          selectionLabel: `${srvPrefix}${formatCompactPath(sub)}`,
          fullPath: sub,
          badge: "下级目录",
          isChild: true
        });
      }
      return out;
    }
    function shouldCollapseCloudSubdirs(row) {
      return Boolean(
        row.cloudPrefix && row.cloudPrefix !== "/" && !row.expandCloudLeafDirs && isMassMediaLeafList(row.cloudSubdirs)
      );
    }
    function cloudOptions(row) {
      const seen = /* @__PURE__ */ new Set();
      const out = [];
      const pushPath = (p, kind) => {
        if (!p || seen.has(p)) return;
        seen.add(p);
        const isRoot = p === "/";
        const badge = kind === "current" ? "当前已选" : kind === "ancestor" ? "上级目录" : kind === "subdir" ? "下级目录" : isRoot ? "根目录" : void 0;
        const compact = isRoot ? "/（根目录）" : formatCompactPath(p);
        out.push({
          value: p,
          title: isRoot ? "/（根目录）" : p,
          label: kind === "subdir" ? pathBasename(p) : compact,
          selectionLabel: compact,
          fullPath: isRoot ? "/" : p,
          badge,
          isChild: kind === "subdir"
        });
      };
      if (row.cloudPrefix) pushPath(row.cloudPrefix, "current");
      for (const anc of ancestorChain(row.cloudPrefix)) {
        pushPath(anc, anc === "/" ? "root" : "ancestor");
      }
      pushPath("/", "root");
      if (!shouldCollapseCloudSubdirs(row)) {
        for (const sub of row.cloudSubdirs) pushPath(sub, "subdir");
      }
      return out;
    }
    function selectPlex(row, encoded) {
      const sep = encoded.indexOf("::");
      const serverKey = sep < 0 ? "" : encoded.slice(0, sep);
      row.plexPrefix = sep < 0 ? encoded : encoded.slice(sep + 2);
      const matched = matchRoot(row.plexPrefix, serverKey || null) ?? matchRoot(row.plexPrefix, null);
      if (matched) row.serverId = matched.server_id;
      void loadPlexSubdirs(row);
      emit("update:mappings", toInputs(rows.value));
    }
    function selectStorage(row, storageId) {
      row.storage = storageId || "";
      row.cloudPrefix = row.storage ? "/" : "";
      row.cloudSubdirs = [];
      row.expandCloudLeafDirs = false;
      if (row.storage) void loadCloudDirs(row, "/");
      emit("update:mappings", toInputs(rows.value));
    }
    function selectCloud(row, nextPath) {
      row.cloudPrefix = nextPath || "/";
      row.expandCloudLeafDirs = false;
      void loadCloudDirs(row, row.cloudPrefix);
      emit("update:mappings", toInputs(rows.value));
    }
    function addRow() {
      const used = new Set(rows.value.map((r) => r.plexPrefix));
      const defRoot = candidates.value.plex_roots.find((r) => !used.has(r.path) && r.path.toLowerCase().includes("strm"));
      const defStorage = candidates.value.storages.length === 1 ? candidates.value.storages[0].id : "";
      const row = makeRow({
        plex_prefix: defRoot?.path ?? "",
        server_id: defRoot?.server_id ?? null,
        storage: defStorage,
        cloud_prefix: defStorage ? "/" : ""
      });
      rows.value.push(row);
      if (row.plexPrefix) void loadPlexSubdirs(row);
      if (row.storage) void loadCloudDirs(row, "/");
      emit("update:mappings", toInputs(rows.value));
    }
    function removeRow(id) {
      rows.value = rows.value.filter((r) => r.rowId !== id);
      emit("update:mappings", toInputs(rows.value));
    }
    async function runPreview() {
      if (hasIncomplete.value || !hasConfigured.value)
        return void props.toast?.warning?.("请把每一条对应的 Plex 目录、网盘存储和网盘目录都选完整");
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
      const _component_VDivider = _resolveComponent$5("VDivider");
      const _component_VSkeletonLoader = _resolveComponent$5("VSkeletonLoader");
      const _component_VIcon = _resolveComponent$5("VIcon");
      const _component_VBtn = _resolveComponent$5("VBtn");
      const _component_VListItem = _resolveComponent$5("VListItem");
      const _component_VSelect = _resolveComponent$5("VSelect");
      const _component_VChip = _resolveComponent$5("VChip");
      const _component_VExpandTransition = _resolveComponent$5("VExpandTransition");
      return _openBlock$5(), _createBlock$2(_component_VExpandTransition, null, {
        default: _withCtx$4(() => [
          _withDirectives$2(_createElementVNode$5("div", null, [
            _createVNode$5(_component_VDivider),
            _createElementVNode$5("div", _hoisted_1$5, [
              _cache[12] || (_cache[12] = _createElementVNode$5("div", null, [
                _createElementVNode$5("div", { class: "cv-item-title" }, "网盘目录对应"),
                _createElementVNode$5("div", { class: "cv-desc mt-1" }, "删除网盘文件与同步移除 STRM 共用这里的目录对应，改动后先试算再保存。")
              ], -1)),
              loadingCandidates.value && !candidatesLoaded.value ? (_openBlock$5(), _createBlock$2(_component_VSkeletonLoader, {
                key: 0,
                type: "list-item"
              })) : (_openBlock$5(), _createElementBlock$5(_Fragment$3, { key: 1 }, [
                directoryError.value ? (_openBlock$5(), _createElementBlock$5("div", _hoisted_2$5, [
                  _createVNode$5(_component_VIcon, {
                    icon: "mdi-alert-circle-outline",
                    color: "warning",
                    size: "16",
                    class: "cv-no-shrink"
                  }),
                  _createElementVNode$5("span", _hoisted_3$5, _toDisplayString$5(_unref$2(ensureSentencePeriod)(directoryError.value)), 1),
                  _createVNode$5(_component_VBtn, {
                    color: "default",
                    size: "x-small",
                    variant: "outlined",
                    loading: loadingCandidates.value,
                    onClick: _cache[0] || (_cache[0] = ($event) => loadCandidates(true))
                  }, {
                    default: _withCtx$4(() => [..._cache[1] || (_cache[1] = [
                      _createTextVNode$4("重试", -1)
                    ])]),
                    _: 1
                  }, 8, ["loading"])
                ])) : _createCommentVNode$5("", true),
                rows.value.length > 0 ? (_openBlock$5(), _createElementBlock$5("div", _hoisted_4$5, [
                  (_openBlock$5(true), _createElementBlock$5(_Fragment$3, null, _renderList$3(rows.value, (row, rowIdx) => {
                    return _openBlock$5(), _createElementBlock$5("div", {
                      key: row.rowId,
                      class: "cv-mapping-row"
                    }, [
                      _createElementVNode$5("div", _hoisted_5$4, [
                        _createElementVNode$5("span", _hoisted_6$3, "对应 " + _toDisplayString$5(rowIdx + 1) + " · Plex → 网盘", 1),
                        _createVNode$5(_component_VBtn, {
                          "aria-label": "移除这条目录对应",
                          color: "default",
                          icon: "",
                          size: "x-small",
                          variant: "text",
                          onClick: ($event) => removeRow(row.rowId)
                        }, {
                          default: _withCtx$4(() => [
                            _createVNode$5(_component_VIcon, {
                              icon: "mdi-close",
                              size: "17"
                            })
                          ]),
                          _: 1
                        }, 8, ["onClick"])
                      ]),
                      _createElementVNode$5("div", _hoisted_7$3, [
                        _cache[3] || (_cache[3] = _createElementVNode$5("span", { class: "cv-field-label" }, "Plex STRM 目录", -1)),
                        _createVNode$5(_component_VSelect, {
                          "model-value": plexValue(row) || null,
                          items: plexOptions(row),
                          loading: row.loadingPlex,
                          "item-title": "title",
                          "item-value": "value",
                          "aria-label": "Plex STRM 目录",
                          color: "primary",
                          density: "compact",
                          "hide-details": "",
                          "no-data-text": "未检测到 Plex 媒体库目录",
                          "persistent-placeholder": "",
                          placeholder: "选择 Plex 的 STRM 目录",
                          variant: "outlined",
                          "onUpdate:modelValue": ($event) => selectPlex(row, String($event || ""))
                        }, {
                          selection: _withCtx$4(({ item }) => [
                            _createElementVNode$5("span", {
                              class: "cv-dir-selection text-truncate",
                              title: item.raw.fullPath || item.title
                            }, _toDisplayString$5(item.raw.selectionLabel || item.title), 9, _hoisted_8$3)
                          ]),
                          item: _withCtx$4(({ props: itemProps, item }) => [
                            _createVNode$5(_component_VListItem, _mergeProps({ ref_for: true }, itemProps, {
                              title: void 0,
                              "aria-label": item.raw.fullPath
                            }), {
                              default: _withCtx$4(() => [
                                _createElementVNode$5("div", {
                                  class: "cv-dir-option__head",
                                  title: item.raw.fullPath
                                }, [
                                  _createElementVNode$5("span", _hoisted_10$3, [
                                    item.raw.isChild ? (_openBlock$5(), _createElementBlock$5("span", _hoisted_11$2, "↳")) : _createCommentVNode$5("", true),
                                    _createTextVNode$4(" " + _toDisplayString$5(item.raw.label), 1)
                                  ]),
                                  item.raw.badge ? (_openBlock$5(), _createElementBlock$5("span", _hoisted_12$2, _toDisplayString$5(item.raw.badge), 1)) : _createCommentVNode$5("", true)
                                ], 8, _hoisted_9$3)
                              ]),
                              _: 2
                            }, 1040, ["aria-label"])
                          ]),
                          _: 1
                        }, 8, ["model-value", "items", "loading", "onUpdate:modelValue"]),
                        canStepUpPlex(row) ? (_openBlock$5(), _createBlock$2(_component_VBtn, {
                          key: 0,
                          color: "default",
                          size: "x-small",
                          variant: "tonal",
                          "prepend-icon": "mdi-arrow-u-left-top",
                          class: "align-self-start mt-1",
                          onClick: ($event) => parentPath(row.plexPrefix) && selectPlex(
                            row,
                            encodePlex(row.serverId || rowRoot(row)?.server_name || "", parentPath(row.plexPrefix))
                          )
                        }, {
                          default: _withCtx$4(() => [..._cache[2] || (_cache[2] = [
                            _createTextVNode$4("返回上一级 Plex 目录", -1)
                          ])]),
                          _: 1
                        }, 8, ["onClick"])) : _createCommentVNode$5("", true)
                      ]),
                      _createVNode$5(_component_VIcon, {
                        icon: "mdi-swap-horizontal",
                        size: "18",
                        class: "cv-mapping-arrow text-medium-emphasis",
                        "aria-hidden": "true"
                      }),
                      _createElementVNode$5("div", _hoisted_13$2, [
                        _createElementVNode$5("div", _hoisted_14$2, [
                          _cache[4] || (_cache[4] = _createElementVNode$5("span", { class: "cv-field-label" }, "网盘存储", -1)),
                          _createVNode$5(_component_VSelect, {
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
                        _createElementVNode$5("div", _hoisted_15$2, [
                          _cache[6] || (_cache[6] = _createElementVNode$5("span", { class: "cv-field-label" }, "网盘对应目录", -1)),
                          _createVNode$5(_component_VSelect, {
                            "model-value": row.cloudPrefix || null,
                            items: cloudOptions(row),
                            disabled: !row.storage,
                            loading: row.loadingCloud,
                            "item-title": "title",
                            "item-value": "value",
                            "aria-label": "网盘对应目录",
                            color: "primary",
                            density: "compact",
                            "hide-details": "",
                            "no-data-text": "该目录下没有子文件夹",
                            "persistent-placeholder": "",
                            placeholder: row.storage ? "选择网盘目录" : "请先选择网盘存储",
                            variant: "outlined",
                            "onUpdate:modelValue": ($event) => selectCloud(row, String($event || "/"))
                          }, {
                            selection: _withCtx$4(({ item }) => [
                              _createElementVNode$5("span", {
                                class: "cv-dir-selection text-truncate",
                                title: item.raw.fullPath || item.title
                              }, _toDisplayString$5(item.raw.selectionLabel || item.title), 9, _hoisted_16$2)
                            ]),
                            item: _withCtx$4(({ props: itemProps, item }) => [
                              _createVNode$5(_component_VListItem, _mergeProps({ ref_for: true }, itemProps, {
                                title: void 0,
                                "aria-label": item.raw.fullPath
                              }), {
                                default: _withCtx$4(() => [
                                  _createElementVNode$5("div", {
                                    class: "cv-dir-option__head",
                                    title: item.raw.fullPath
                                  }, [
                                    _createElementVNode$5("span", _hoisted_18$1, [
                                      item.raw.isChild ? (_openBlock$5(), _createElementBlock$5("span", _hoisted_19$1, "↳")) : _createCommentVNode$5("", true),
                                      _createTextVNode$4(" " + _toDisplayString$5(item.raw.label), 1)
                                    ]),
                                    item.raw.badge ? (_openBlock$5(), _createElementBlock$5("span", _hoisted_20$1, _toDisplayString$5(item.raw.badge), 1)) : _createCommentVNode$5("", true)
                                  ], 8, _hoisted_17$2)
                                ]),
                                _: 2
                              }, 1040, ["aria-label"])
                            ]),
                            _: 1
                          }, 8, ["model-value", "items", "disabled", "loading", "placeholder", "onUpdate:modelValue"]),
                          row.cloudPrefix && row.cloudPrefix !== "/" || shouldCollapseCloudSubdirs(row) ? (_openBlock$5(), _createElementBlock$5("div", _hoisted_21$1, [
                            row.cloudPrefix && row.cloudPrefix !== "/" ? (_openBlock$5(), _createBlock$2(_component_VBtn, {
                              key: 0,
                              color: "default",
                              size: "x-small",
                              variant: "tonal",
                              "prepend-icon": "mdi-arrow-u-left-top",
                              onClick: ($event) => parentPath(row.cloudPrefix) && selectCloud(row, parentPath(row.cloudPrefix))
                            }, {
                              default: _withCtx$4(() => [..._cache[5] || (_cache[5] = [
                                _createTextVNode$4("返回上一级网盘目录", -1)
                              ])]),
                              _: 1
                            }, 8, ["onClick"])) : _createCommentVNode$5("", true),
                            shouldCollapseCloudSubdirs(row) ? (_openBlock$5(), _createBlock$2(_component_VBtn, {
                              key: 1,
                              color: "default",
                              size: "x-small",
                              variant: "text",
                              class: "cv-num",
                              onClick: ($event) => row.expandCloudLeafDirs = true
                            }, {
                              default: _withCtx$4(() => [
                                _createTextVNode$4("展开 " + _toDisplayString$5(row.cloudSubdirs.length) + " 个下级目录", 1)
                              ]),
                              _: 2
                            }, 1032, ["onClick"])) : _createCommentVNode$5("", true)
                          ])) : _createCommentVNode$5("", true)
                        ])
                      ]),
                      _createVNode$5(_component_VBtn, {
                        "aria-label": "移除这条目录对应",
                        color: "default",
                        icon: "",
                        size: "small",
                        variant: "text",
                        class: "cv-mapping-remove",
                        onClick: ($event) => removeRow(row.rowId)
                      }, {
                        default: _withCtx$4(() => [
                          _createVNode$5(_component_VIcon, {
                            icon: "mdi-close",
                            size: "18"
                          })
                        ]),
                        _: 1
                      }, 8, ["onClick"])
                    ]);
                  }), 128))
                ])) : (_openBlock$5(), _createElementBlock$5("div", _hoisted_22$1, "还没有配置目录对应，请先点「添加对应」选择 Plex STRM 目录和对应的网盘目录。")),
                _createElementVNode$5("div", _hoisted_23$1, [
                  _createVNode$5(_component_VBtn, {
                    color: "default",
                    size: "small",
                    variant: "tonal",
                    disabled: candidates.value.plex_roots.length === 0 && candidates.value.storages.length === 0,
                    onClick: addRow
                  }, {
                    default: _withCtx$4(() => [
                      _createVNode$5(_component_VIcon, {
                        icon: "mdi-plus",
                        size: "16",
                        start: ""
                      }),
                      _cache[7] || (_cache[7] = _createTextVNode$4("添加对应 ", -1))
                    ]),
                    _: 1
                  }, 8, ["disabled"]),
                  rows.value.length > 0 ? (_openBlock$5(), _createBlock$2(_component_VBtn, {
                    key: 0,
                    color: "primary",
                    size: "small",
                    variant: needsPreview.value ? "flat" : "tonal",
                    loading: previewing.value,
                    onClick: runPreview
                  }, {
                    default: _withCtx$4(() => [
                      _createTextVNode$4(_toDisplayString$5(previews.value ? "重新试算" : "试算对应结果"), 1)
                    ]),
                    _: 1
                  }, 8, ["variant", "loading"])) : _createCommentVNode$5("", true),
                  needsPreview.value ? (_openBlock$5(), _createElementBlock$5("span", _hoisted_24$1, "改动后先试算核对，看过结果再保存")) : previews.value ? (_openBlock$5(), _createElementBlock$5("span", _hoisted_25$1, "已试算，确认路径对得上即可保存")) : _createCommentVNode$5("", true)
                ]),
                _createVNode$5(_component_VExpandTransition, null, {
                  default: _withCtx$4(() => [
                    previews.value && previews.value.length > 0 ? (_openBlock$5(), _createElementBlock$5("div", _hoisted_26$1, [
                      _cache[11] || (_cache[11] = _createElementVNode$5("div", { class: "cv-group-title mb-2" }, "试算结果", -1)),
                      _createElementVNode$5("div", _hoisted_27$1, [
                        (_openBlock$5(true), _createElementBlock$5(_Fragment$3, null, _renderList$3(previews.value, (group, gIdx) => {
                          return _openBlock$5(), _createElementBlock$5("div", {
                            key: `${group.plex_prefix}-${group.storage}-${group.cloud_prefix}`
                          }, [
                            gIdx > 0 ? (_openBlock$5(), _createBlock$2(_component_VDivider, {
                              key: 0,
                              class: "mb-3"
                            })) : _createCommentVNode$5("", true),
                            _createElementVNode$5("div", _hoisted_28$1, [
                              _createElementVNode$5("span", _hoisted_29$1, _toDisplayString$5(group.plex_prefix) + " → " + _toDisplayString$5(group.storage_name || group.storage) + " " + _toDisplayString$5(group.cloud_prefix), 1),
                              _createVNode$5(_component_VChip, {
                                size: "x-small",
                                variant: "tonal",
                                color: group.matched_count > 0 ? "success" : "warning",
                                class: "cv-num cv-no-shrink"
                              }, {
                                default: _withCtx$4(() => [
                                  _createTextVNode$4(" 抽查 " + _toDisplayString$5(group.sample_count) + " 部 · 对上 " + _toDisplayString$5(group.matched_count) + " 部 ", 1)
                                ]),
                                _: 2
                              }, 1032, ["color"])
                            ]),
                            group.plex_error ? (_openBlock$5(), _createElementBlock$5("div", _hoisted_30$1, _toDisplayString$5(_unref$2(ensureSentencePeriod)(group.plex_error)), 1)) : group.items.length === 0 ? (_openBlock$5(), _createElementBlock$5("div", _hoisted_31$1, " 这个 Plex 目录里暂时没有找到 STRM 文件，请确认选对了 STRM 目录。 ")) : (_openBlock$5(), _createElementBlock$5("ul", _hoisted_32$1, [
                              (_openBlock$5(true), _createElementBlock$5(_Fragment$3, null, _renderList$3(group.items, (sample, sIdx) => {
                                return _openBlock$5(), _createElementBlock$5("li", {
                                  key: sIdx,
                                  class: _normalizeClass$5({ "cv-preview-item--sep": sIdx > 0 })
                                }, [
                                  _createElementVNode$5("div", _hoisted_33$1, [
                                    _createVNode$5(_component_VIcon, {
                                      icon: sample.status === "matched" ? "mdi-check-circle-outline" : sample.status === "missing" ? "mdi-minus-circle-outline" : "mdi-alert-circle-outline",
                                      color: sample.status === "matched" ? "success" : sample.status === "missing" ? "warning" : "error",
                                      size: "16",
                                      class: "cv-no-shrink"
                                    }, null, 8, ["icon", "color"]),
                                    _createElementVNode$5("span", _hoisted_34$1, _toDisplayString$5(sampleMsg(sample)), 1),
                                    sample.matched_size ? (_openBlock$5(), _createElementBlock$5("span", _hoisted_35$1, _toDisplayString$5(_unref$2(formatBytes)(sample.matched_size)), 1)) : _createCommentVNode$5("", true)
                                  ]),
                                  _createElementVNode$5("div", _hoisted_36$1, [
                                    _createElementVNode$5("div", _hoisted_37$1, [
                                      _cache[9] || (_cache[9] = _createElementVNode$5("span", { class: "cv-path-badge" }, "Plex", -1)),
                                      (_openBlock$5(true), _createElementBlock$5(_Fragment$3, null, _renderList$3(_unref$2(splitBreakablePath)(sample.plex_path), (p, i) => {
                                        return _openBlock$5(), _createElementBlock$5(_Fragment$3, { key: i }, [
                                          _createTextVNode$4(_toDisplayString$5(p), 1),
                                          _cache[8] || (_cache[8] = _createElementVNode$5("wbr", null, null, -1))
                                        ], 64);
                                      }), 128))
                                    ]),
                                    _createElementVNode$5("div", _hoisted_38$1, [
                                      _createElementVNode$5("span", _hoisted_39$1, _toDisplayString$5(sample.status === "missing" ? "查找路径" : "网盘"), 1),
                                      (_openBlock$5(true), _createElementBlock$5(_Fragment$3, null, _renderList$3(_unref$2(splitBreakablePath)(sample.matched_path || sample.mapped_cloud_path), (p, i) => {
                                        return _openBlock$5(), _createElementBlock$5(_Fragment$3, { key: i }, [
                                          _createTextVNode$4(_toDisplayString$5(p), 1),
                                          _cache[10] || (_cache[10] = _createElementVNode$5("wbr", null, null, -1))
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
                    ])) : _createCommentVNode$5("", true)
                  ]),
                  _: 1
                })
              ], 64))
            ])
          ], 512), [
            [_vShow$2, __props.visible]
          ])
        ]),
        _: 1
      });
    };
  }
});

const CloudMappingsSection = /* @__PURE__ */ _export_sfc(_sfc_main$5, [["__scopeId", "data-v-a1cce614"]]);

const {defineComponent:_defineComponent$4} = await importShared('vue');

const {createElementVNode:_createElementVNode$4,resolveComponent:_resolveComponent$4,createVNode:_createVNode$4,withCtx:_withCtx$3,openBlock:_openBlock$4,createBlock:_createBlock$1,createCommentVNode:_createCommentVNode$4,createElementBlock:_createElementBlock$4,renderList:_renderList$2,Fragment:_Fragment$2,toDisplayString:_toDisplayString$4,createTextVNode:_createTextVNode$3,normalizeClass:_normalizeClass$4} = await importShared('vue');

const _hoisted_1$4 = { class: "cv-setting-row cv-setting-row--stacked" };
const _hoisted_2$4 = { class: "d-flex align-start justify-space-between ga-3" };
const _hoisted_3$4 = {
  key: 1,
  class: "cv-desc"
};
const _hoisted_4$4 = {
  key: 2,
  class: "cv-desc"
};
const _hoisted_5$3 = {
  key: 3,
  class: "cv-dl-list"
};
const _hoisted_6$2 = { class: "d-flex align-center justify-space-between ga-3" };
const _hoisted_7$2 = { class: "d-flex flex-wrap align-center ga-2 cv-min-0" };
const _hoisted_8$2 = { class: "cv-dl-name" };
const _hoisted_9$2 = {
  key: 0,
  class: "cv-meta"
};
const _hoisted_10$2 = {
  key: 0,
  class: "cv-dl-note"
};
const {onMounted: onMounted$1,ref: ref$3} = await importShared('vue');

const _sfc_main$4 = /* @__PURE__ */ _defineComponent$4({
  __name: "DownloaderStatusCard",
  props: {
    api: {}
  },
  setup(__props) {
    const props = __props;
    const downloaders = ref$3([]);
    const loading = ref$3(false);
    const loaded = ref$3(false);
    const hasError = ref$3(false);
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
      const _component_VIcon = _resolveComponent$4("VIcon");
      const _component_VBtn = _resolveComponent$4("VBtn");
      const _component_VSkeletonLoader = _resolveComponent$4("VSkeletonLoader");
      return _openBlock$4(), _createElementBlock$4("div", _hoisted_1$4, [
        _createElementVNode$4("div", _hoisted_2$4, [
          _cache[0] || (_cache[0] = _createElementVNode$4("div", { class: "cv-setting-row__copy" }, [
            _createElementVNode$4("div", { class: "cv-item-title" }, "下载器"),
            _createElementVNode$4("div", { class: "cv-desc mt-1" }, "清理和释放本地会处理下面这些下载器里的种子。")
          ], -1)),
          _createVNode$4(_component_VBtn, {
            "aria-label": "刷新下载器状态",
            color: "default",
            icon: "",
            size: "small",
            variant: "text",
            loading: loading.value,
            onClick: loadDownloaders
          }, {
            default: _withCtx$3(() => [
              _createVNode$4(_component_VIcon, {
                icon: "mdi-refresh",
                size: "18"
              })
            ]),
            _: 1
          }, 8, ["loading"])
        ]),
        loading.value && !loaded.value ? (_openBlock$4(), _createBlock$1(_component_VSkeletonLoader, {
          key: 0,
          type: "list-item"
        })) : hasError.value ? (_openBlock$4(), _createElementBlock$4("div", _hoisted_3$4, "暂时读不到下载器状态。")) : loaded.value && downloaders.value.length === 0 ? (_openBlock$4(), _createElementBlock$4("div", _hoisted_4$4, "MoviePilot 里还没有启用下载器。")) : downloaders.value.length > 0 ? (_openBlock$4(), _createElementBlock$4("ul", _hoisted_5$3, [
          (_openBlock$4(true), _createElementBlock$4(_Fragment$2, null, _renderList$2(downloaders.value, (dl) => {
            return _openBlock$4(), _createElementBlock$4("li", {
              key: dl.name,
              class: "cv-dl-item"
            }, [
              _createElementVNode$4("div", _hoisted_6$2, [
                _createElementVNode$4("div", _hoisted_7$2, [
                  _createVNode$4(_component_VIcon, {
                    icon: "mdi-download-box-outline",
                    size: "16",
                    class: "text-medium-emphasis flex-shrink-0"
                  }),
                  _createElementVNode$4("span", _hoisted_8$2, _toDisplayString$4(dl.name), 1),
                  showType(dl) ? (_openBlock$4(), _createElementBlock$4("span", _hoisted_9$2, _toDisplayString$4(formatType(dl.type)), 1)) : _createCommentVNode$4("", true)
                ]),
                _createElementVNode$4("span", {
                  class: _normalizeClass$4(["cv-dl-status", dl.online ? "cv-dl-status--online" : "cv-dl-status--offline"])
                }, [
                  _cache[1] || (_cache[1] = _createElementVNode$4("span", {
                    class: "cv-dl-dot",
                    "aria-hidden": "true"
                  }, null, -1)),
                  _createTextVNode$3(_toDisplayString$4(dl.online ? "在线" : "连不上"), 1)
                ], 2)
              ]),
              !dl.online ? (_openBlock$4(), _createElementBlock$4("div", _hoisted_10$2, "恢复后会自动继续清理。")) : _createCommentVNode$4("", true)
            ]);
          }), 128))
        ])) : _createCommentVNode$4("", true)
      ]);
    };
  }
});

const DownloaderStatusCard = /* @__PURE__ */ _export_sfc(_sfc_main$4, [["__scopeId", "data-v-3f3bf311"]]);

const {defineComponent:_defineComponent$3} = await importShared('vue');

const {toDisplayString:_toDisplayString$3,createElementVNode:_createElementVNode$3,normalizeClass:_normalizeClass$3,openBlock:_openBlock$3,createElementBlock:_createElementBlock$3,createCommentVNode:_createCommentVNode$3,renderSlot:_renderSlot,resolveComponent:_resolveComponent$3,createVNode:_createVNode$3} = await importShared('vue');

const _hoisted_1$3 = { class: "cv-setting-row__copy" };
const _hoisted_2$3 = { class: "d-flex flex-wrap align-center ga-2" };
const _hoisted_3$3 = ["for"];
const _hoisted_4$3 = { class: "cv-desc mt-1" };
const _sfc_main$3 = /* @__PURE__ */ _defineComponent$3({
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
      const _component_VSwitch = _resolveComponent$3("VSwitch");
      return _openBlock$3(), _createElementBlock$3("div", {
        class: _normalizeClass$3(["cv-setting-row", { "cv-setting-row--top": __props.alignTop }])
      }, [
        _createElementVNode$3("div", _hoisted_1$3, [
          _createElementVNode$3("div", _hoisted_2$3, [
            _createElementVNode$3("label", {
              for: __props.id,
              class: "cv-item-title cv-setting-label"
            }, _toDisplayString$3(__props.title), 9, _hoisted_3$3),
            __props.badge ? (_openBlock$3(), _createElementBlock$3("span", {
              key: 0,
              class: _normalizeClass$3(__props.badgeTone === "danger" ? "cv-tag-danger" : "cv-tag-neutral")
            }, _toDisplayString$3(__props.badge), 3)) : _createCommentVNode$3("", true)
          ]),
          _createElementVNode$3("div", _hoisted_4$3, _toDisplayString$3(__props.description), 1),
          _renderSlot(_ctx.$slots, "default", {}, void 0, true)
        ]),
        _createVNode$3(_component_VSwitch, {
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

const SettingToggleRow = /* @__PURE__ */ _export_sfc(_sfc_main$3, [["__scopeId", "data-v-ddd1fd49"]]);

const {defineComponent:_defineComponent$2} = await importShared('vue');

const {createElementVNode:_createElementVNode$2,createVNode:_createVNode$2,resolveComponent:_resolveComponent$2,toDisplayString:_toDisplayString$2,openBlock:_openBlock$2,createElementBlock:_createElementBlock$2,createCommentVNode:_createCommentVNode$2,createTextVNode:_createTextVNode$2,withCtx:_withCtx$2,normalizeClass:_normalizeClass$2} = await importShared('vue');

const _hoisted_1$2 = {
  class: "cv-group",
  "aria-label": "用 MoviePilot 发通知"
};
const _hoisted_2$2 = { class: "cv-reading-liner" };
const _hoisted_3$2 = { class: "cv-setting-row__copy" };
const _hoisted_4$2 = {
  key: 0,
  class: "cv-action-error mt-1",
  role: "alert"
};
const _hoisted_5$2 = {
  key: 1,
  class: "cv-action-hint mt-1"
};
const {ref: ref$2} = await importShared('vue');
const _sfc_main$2 = /* @__PURE__ */ _defineComponent$2({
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
    const sendingTest = ref$2(false);
    const testError = ref$2(null);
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
      const _component_VDivider = _resolveComponent$2("VDivider");
      const _component_VIcon = _resolveComponent$2("VIcon");
      const _component_VBtn = _resolveComponent$2("VBtn");
      const _component_VCard = _resolveComponent$2("VCard");
      return _openBlock$2(), _createElementBlock$2("section", _hoisted_1$2, [
        _cache[6] || (_cache[6] = _createElementVNode$2("div", { class: "cv-group-head" }, [
          _createElementVNode$2("span", { class: "cv-group-title cv-canvas-pill" }, "用 MoviePilot 发通知"),
          _createElementVNode$2("span", { class: "cv-meta cv-canvas-note" }, "和 Cirvel 都开会收到两条")
        ], -1)),
        _createVNode$2(_component_VCard, {
          variant: __props.cardVariant,
          class: _normalizeClass$2(__props.cardClass)
        }, {
          default: _withCtx$2(() => [
            _createElementVNode$2("div", _hoisted_2$2, [
              _createVNode$2(SettingToggleRow, {
                id: "cv-notify-library",
                title: "入库通知",
                description: "新片入库时用 MoviePilot 的渠道发通知，同一季合并成一条。",
                "model-value": __props.ingestEnabled,
                "onUpdate:modelValue": _cache[0] || (_cache[0] = ($event) => emit("update:ingestEnabled", $event))
              }, null, 8, ["model-value"]),
              _createVNode$2(_component_VDivider),
              _createVNode$2(SettingToggleRow, {
                id: "cv-notify-play",
                title: "播放通知",
                description: "有人开始或停止播放时发通知，范围在 Cirvel 面板里设置。",
                "model-value": __props.playEnabled,
                "onUpdate:modelValue": _cache[1] || (_cache[1] = ($event) => emit("update:playEnabled", $event))
              }, null, 8, ["model-value"]),
              _createVNode$2(_component_VDivider),
              _createVNode$2(SettingToggleRow, {
                id: "cv-notify-delete",
                title: "删除通知",
                description: "在 Plex 删片或释放本地完成后发一条汇总通知。",
                "model-value": __props.deleteEnabled,
                "onUpdate:modelValue": _cache[2] || (_cache[2] = ($event) => emit("update:deleteEnabled", $event))
              }, null, 8, ["model-value"]),
              _createVNode$2(_component_VDivider),
              _createVNode$2(SettingToggleRow, {
                id: "cv-notify-alert",
                title: "故障通知",
                description: "网盘受限或媒体库目录读不到时发通知，关闭后状态页仍会记录。",
                "model-value": __props.alertEnabled,
                "onUpdate:modelValue": _cache[3] || (_cache[3] = ($event) => emit("update:alertEnabled", $event))
              }, null, 8, ["model-value"]),
              _createVNode$2(_component_VDivider),
              _createElementVNode$2("div", {
                class: _normalizeClass$2(["cv-setting-row", { "cv-setting-row--top": Boolean(testError.value) }])
              }, [
                _createElementVNode$2("div", _hoisted_3$2, [
                  _cache[4] || (_cache[4] = _createElementVNode$2("div", { class: "cv-desc" }, "向当前已配置的 MoviePilot 通知渠道发一条示例入库通知。", -1)),
                  testError.value ? (_openBlock$2(), _createElementBlock$2("div", _hoisted_4$2, [
                    _createVNode$2(_component_VIcon, {
                      icon: "mdi-alert-circle-outline",
                      size: "15",
                      class: "cv-no-shrink"
                    }),
                    _createElementVNode$2("span", null, _toDisplayString$2(testError.value), 1)
                  ])) : __props.runtimeActionBlockedReason ? (_openBlock$2(), _createElementBlock$2("div", _hoisted_5$2, _toDisplayString$2(__props.runtimeActionBlockedReason), 1)) : _createCommentVNode$2("", true)
                ]),
                _createVNode$2(_component_VBtn, {
                  color: "primary",
                  size: "small",
                  variant: "tonal",
                  class: "cv-no-shrink",
                  disabled: !__props.runtimeActionsEnabled,
                  loading: sendingTest.value,
                  onClick: handleSendTest
                }, {
                  default: _withCtx$2(() => [
                    _createVNode$2(_component_VIcon, {
                      icon: "mdi-bell-ring-outline",
                      size: "16",
                      start: ""
                    }),
                    _cache[5] || (_cache[5] = _createTextVNode$2("发一条测试 ", -1))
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

const NotifySection = /* @__PURE__ */ _export_sfc(_sfc_main$2, [["__scopeId", "data-v-4173fcc3"]]);

const createEmptyPreviewSnapshot = () => ({
  phase: "idle",
  scanned: 0,
  total: 0,
  minSeedingDays: null,
  includeUnseeded: null,
  protectedTagsSig: null,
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
function needsReleaseConfirmation(p) {
  if (!p.enabled) return false;
  if (!p.confirmed) return true;
  if (p.confirmedMinDays !== null && p.draftMinDays < p.confirmedMinDays) return true;
  return !p.confirmedIncludeUnseeded && p.draftIncludeUnseeded;
}
function canKeepConfirmedOnSave(p) {
  if (!p.enabled || !p.confirmed || p.confirmedMinDays === null) return false;
  if (p.nextMinDays < p.confirmedMinDays) return false;
  return p.confirmedIncludeUnseeded || !p.nextIncludeUnseeded;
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
function removeGroupsFromPreview(snapshot, removedUnitKeys) {
  const keySet = new Set(removedUnitKeys);
  if (keySet.size === 0) return snapshot;
  const matches = (group) => group.unit_keys.some((key) => keySet.has(key));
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
  if (params.needsSave) {
    const saved = await deps.saveBeforeConfirm();
    if (!saved.ok) return { ok: false, message: saved.message || "保存配置失败，请稍后重试。" };
  }
  const req = {
    min_seeding_days: params.minSeedingDays,
    include_unseeded: params.includeUnseeded,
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

const {defineComponent:_defineComponent$1} = await importShared('vue');

const {createElementVNode:_createElementVNode$1,createTextVNode:_createTextVNode$1,resolveComponent:_resolveComponent$1,withCtx:_withCtx$1,createVNode:_createVNode$1,openBlock:_openBlock$1,createElementBlock:_createElementBlock$1,createCommentVNode:_createCommentVNode$1,toDisplayString:_toDisplayString$1,createBlock:_createBlock,unref:_unref$1,renderList:_renderList$1,Fragment:_Fragment$1,normalizeClass:_normalizeClass$1,vShow:_vShow$1,withDirectives:_withDirectives$1} = await importShared('vue');

const _hoisted_1$1 = { class: "cv-nested-block" };
const _hoisted_2$1 = { class: "cv-nested-item cv-nested-item--split" };
const _hoisted_3$1 = { class: "cv-setting-row__copy" };
const _hoisted_4$1 = {
  key: 0,
  class: "mt-2"
};
const _hoisted_5$1 = { class: "cv-nested-item cv-nested-item--split" };
const _hoisted_6$1 = {
  key: 0,
  class: "cv-nested-item d-flex flex-column ga-3"
};
const _hoisted_7$1 = { class: "cv-checklist-head" };
const _hoisted_8$1 = { class: "cv-setting-row__copy cv-checklist-head__copy" };
const _hoisted_9$1 = { class: "cv-sub-title" };
const _hoisted_10$1 = { class: "cv-desc mt-1" };
const _hoisted_11$1 = {
  key: 0,
  class: "d-flex flex-wrap align-center ga-2"
};
const _hoisted_12$1 = {
  key: 0,
  class: "cv-stale-notice",
  role: "status"
};
const _hoisted_13$1 = { class: "flex-grow-1 cv-desc" };
const _hoisted_14$1 = { class: "cv-subbox" };
const _hoisted_15$1 = {
  key: 1,
  class: "d-flex flex-column ga-2"
};
const _hoisted_16$1 = { class: "cv-desc cv-num" };
const _hoisted_17$1 = {
  key: 2,
  class: "d-flex flex-wrap align-center ga-2",
  role: "alert"
};
const _hoisted_18 = { class: "cv-desc" };
const _hoisted_19 = {
  key: 0,
  class: "cv-release-search"
};
const _hoisted_20 = {
  key: 0,
  class: "cv-meta cv-num cv-no-shrink"
};
const _hoisted_21 = {
  key: 1,
  class: "cv-release-list",
  role: "list"
};
const _hoisted_22 = { class: "cv-setting-row__copy" };
const _hoisted_23 = { class: "cv-release-row__head" };
const _hoisted_24 = { class: "cv-item-title cv-break-word" };
const _hoisted_25 = {
  key: 0,
  class: "cv-meta cv-num cv-no-shrink"
};
const _hoisted_26 = {
  key: 0,
  class: "cv-meta cv-num mt-1"
};
const _hoisted_27 = { class: "d-flex align-center ga-1 flex-shrink-0" };
const _hoisted_28 = {
  key: 2,
  class: "cv-search-empty"
};
const _hoisted_29 = {
  key: 3,
  class: "cv-desc"
};
const _hoisted_30 = {
  key: 4,
  class: "pt-2 text-center"
};
const _hoisted_31 = {
  key: 1,
  class: "cv-meta cv-num"
};
const _hoisted_32 = {
  key: 2,
  class: "cv-meta cv-pretty"
};
const _hoisted_33 = { class: "d-flex flex-wrap align-center justify-space-between ga-2" };
const _hoisted_34 = { class: "d-flex flex-wrap align-center ga-2" };
const _hoisted_35 = {
  key: 0,
  class: "cv-action-hint"
};
const _hoisted_36 = {
  key: 1,
  class: "cv-meta"
};
const _hoisted_37 = { class: "d-flex flex-wrap align-center ga-2" };
const _hoisted_38 = {
  key: 1,
  class: "cv-nested-item d-flex flex-column ga-2"
};
const _hoisted_39 = {
  key: 0,
  class: "d-flex flex-wrap align-center justify-space-between ga-2"
};
const _hoisted_40 = { class: "cv-desc" };
const _hoisted_41 = {
  key: 1,
  class: "d-flex flex-column ga-2"
};
const _hoisted_42 = { class: "d-flex flex-wrap align-center justify-space-between ga-2" };
const _hoisted_43 = { class: "cv-desc cv-num" };
const _hoisted_44 = { class: "d-flex flex-wrap align-center ga-1 flex-shrink-0" };
const _hoisted_45 = {
  class: "cv-subbox cv-kept-list",
  role: "list"
};
const _hoisted_46 = { class: "cv-setting-row__copy" };
const _hoisted_47 = { class: "cv-release-row__head" };
const _hoisted_48 = { class: "cv-item-title cv-break-word" };
const _hoisted_49 = {
  key: 0,
  class: "cv-meta cv-num cv-no-shrink"
};
const _hoisted_50 = { class: "d-flex align-center ga-2 flex-shrink-0" };
const _hoisted_51 = {
  key: 0,
  class: "cv-meta cv-num cv-no-shrink"
};
const {computed: computed$1,onBeforeUnmount,ref: ref$1,watch: watch$1} = await importShared('vue');
const PREVIEW_PAGE_LIMIT = 500;
const _sfc_main$1 = /* @__PURE__ */ _defineComponent$1({
  __name: "ReleaseLocalSection",
  props: {
    enabled: { type: Boolean },
    minDays: {},
    includeUnseeded: { type: Boolean },
    protectedTags: { default: () => [] },
    confirmed: { type: Boolean },
    confirmedMinDays: {},
    confirmedIncludeUnseeded: { type: Boolean },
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
  emits: ["update:minDays", "update:includeUnseeded", "confirmed", "kept-changed"],
  setup(__props, { emit: __emit }) {
    const props = __props;
    const emit = __emit;
    const preview = ref$1(createEmptyPreviewSnapshot());
    const loadingInitial = ref$1(false);
    const loadingMore = ref$1(false);
    const confirming = ref$1(false);
    const restoringKept = ref$1(false);
    const keepingGroupIds = ref$1([]);
    const restoringItemKey = ref$1(null);
    const searchQuery = ref$1("");
    const keptListExpanded = ref$1(false);
    const manualChecklistOpen = ref$1(false);
    const minDaysInput = ref$1(String(props.minDays));
    let pollTimer;
    let loadSeq = 0;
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
    onBeforeUnmount(stopPolling);
    const requiresConfirm = computed$1(
      () => needsReleaseConfirmation({
        enabled: props.enabled,
        confirmed: props.confirmed,
        confirmedMinDays: props.confirmedMinDays,
        draftMinDays: props.minDays,
        confirmedIncludeUnseeded: props.confirmedIncludeUnseeded,
        draftIncludeUnseeded: props.includeUnseeded
      })
    );
    const currentProtectedTagsSig = computed$1(() => protectedTagsSignature(props.protectedTags));
    const checklistVisible = computed$1(() => props.enabled && (requiresConfirm.value || manualChecklistOpen.value));
    const minDaysChanged = computed$1(
      () => preview.value.phase === "ready" && preview.value.minSeedingDays !== null && preview.value.minSeedingDays !== normalizeSeedDays(props.minDays)
    );
    const includeUnseededChanged = computed$1(
      () => preview.value.phase === "ready" && preview.value.includeUnseeded !== null && preview.value.includeUnseeded !== props.includeUnseeded
    );
    const protectedTagsChanged = computed$1(
      () => preview.value.phase === "ready" && preview.value.protectedTagsSig !== null && preview.value.protectedTagsSig !== currentProtectedTagsSig.value
    );
    const staleNoticeText = computed$1(() => {
      const changed = [];
      if (minDaysChanged.value) changed.push("最少做种天数");
      if (includeUnseededChanged.value) changed.push("释放范围");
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
    const keptItemKey = (item) => `${item.title}:${item.unit_keys.join(",")}`;
    function mergeKeptItem(existing, incoming) {
      const incomingSet = new Set(incoming.unit_keys);
      const filtered = existing.filter((entry) => !entry.unit_keys.some((key) => incomingSet.has(key)));
      return [incoming, ...filtered];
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
      try {
        const res = await props.api.getReleasePreview({
          min_seeding_days: reqDays,
          protected_tags: reqTagsSig,
          include_unseeded: reqIncludeUnseeded,
          cursor: options?.cursor,
          limit: PREVIEW_PAGE_LIMIT
        });
        if (seq !== loadSeq) return;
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
            errorMessage: null,
            isAdminRequired: false
          };
          pollTimer = setTimeout(() => void fetchPreview(), 1e3);
          return;
        }
        preview.value = applyReadyPreview(preview.value, res.data, append, {
          protectedTagsSig: reqTagsSig,
          includeUnseeded: reqIncludeUnseeded
        });
      } finally {
        if (seq === loadSeq) {
          loadingInitial.value = false;
          loadingMore.value = false;
        }
      }
    }
    watch$1(
      [checklistVisible, () => props.includeUnseeded],
      ([vis, nextInclude], [prevVis, prevInclude]) => {
        if (!vis) {
          stopPolling();
          return;
        }
        const opened = !prevVis;
        const scopeChanged = Boolean(prevVis) && nextInclude !== prevInclude;
        if (opened && (preview.value.phase === "idle" || preview.value.minSeedingDays !== normalizeSeedDays(props.minDays) || preview.value.includeUnseeded !== nextInclude || preview.value.protectedTagsSig !== currentProtectedTagsSig.value) || scopeChanged && preview.value.includeUnseeded !== nextInclude) {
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
        const fallbackItems = props.keptItems.filter((entry) => !entry.unit_keys.some((k) => removedSet.has(k)));
        const nextItems = Array.isArray(res.data?.kept_items) ? res.data.kept_items : fallbackItems;
        const nextCount = res.data && typeof res.data.kept_local_count === "number" ? Math.max(0, res.data.kept_local_count) : nextItems.length;
        if (nextItems.length === 0) keptListExpanded.value = false;
        emit("kept-changed", { count: nextCount, items: nextItems });
        props.toast?.success?.(res.message || `已取消保留「${item.title}」`);
        if (checklistVisible.value) void fetchPreview();
        notifyCirvelStatusChanged();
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
        keptListExpanded.value = false;
        emit("kept-changed", {
          count: Math.max(0, res.data?.kept_local_count ?? 0),
          items: Array.isArray(res.data?.kept_items) ? res.data.kept_items : []
        });
        props.toast?.success?.(res.message || "已重新允许这些条目进入自动释放");
        if (checklistVisible.value) void fetchPreview();
        notifyCirvelStatusChanged();
      } finally {
        restoringKept.value = false;
      }
    }
    return (_ctx, _cache) => {
      const _component_VBtn = _resolveComponent$1("VBtn");
      const _component_VTextField = _resolveComponent$1("VTextField");
      const _component_VSwitch = _resolveComponent$1("VSwitch");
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
                _cache[11] || (_cache[11] = _createElementVNode$1("label", {
                  for: "cv-min-seed-days",
                  class: "cv-sub-title cv-setting-label"
                }, "最少做种天数", -1)),
                _cache[12] || (_cache[12] = _createElementVNode$1("div", { class: "cv-desc mt-1" }, "做种满这个天数且网盘版本可用后自动释放本地副本，0 表示不等。", -1)),
                minDaysChanged.value ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_4$1, [
                  _createVNode$1(_component_VBtn, {
                    color: "primary",
                    size: "small",
                    variant: "tonal",
                    loading: loadingInitial.value || preview.value.phase === "building",
                    onClick: _cache[0] || (_cache[0] = ($event) => fetchPreview())
                  }, {
                    default: _withCtx$1(() => [..._cache[10] || (_cache[10] = [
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
              _cache[13] || (_cache[13] = _createElementVNode$1("div", { class: "cv-setting-row__copy" }, [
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
            checklistVisible.value ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_6$1, [
              _createElementVNode$1("div", _hoisted_7$1, [
                _createElementVNode$1("div", _hoisted_8$1, [
                  _createElementVNode$1("div", _hoisted_9$1, _toDisplayString$1(requiresConfirm.value ? "待确认释放清单" : "待释放清单"), 1),
                  _createElementVNode$1("div", _hoisted_10$1, _toDisplayString$1(requiresConfirm.value ? "不想释放的影片点「保留本地」即刻记住，核对无误后再确认开启自动释放。" : "核验通过后才会自动释放，不想释放的影片点「保留本地」即刻记住。"), 1)
                ]),
                preview.value.phase === "ready" ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_11$1, [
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
              protectedTagsChanged.value || includeUnseededChanged.value ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_12$1, [
                _createVNode$1(_component_VIcon, {
                  icon: "mdi-alert-circle-outline",
                  color: "warning",
                  size: "16",
                  class: "cv-no-shrink"
                }),
                _createElementVNode$1("span", _hoisted_13$1, _toDisplayString$1(staleNoticeText.value), 1),
                _createVNode$1(_component_VBtn, {
                  color: "primary",
                  size: "small",
                  variant: "tonal",
                  loading: loadingInitial.value || preview.value.phase === "building",
                  onClick: _cache[2] || (_cache[2] = ($event) => fetchPreview())
                }, {
                  default: _withCtx$1(() => [..._cache[14] || (_cache[14] = [
                    _createTextVNode$1(" 刷新释放清单 ", -1)
                  ])]),
                  _: 1
                }, 8, ["loading"])
              ])) : _createCommentVNode$1("", true),
              _createElementVNode$1("div", _hoisted_14$1, [
                loadingInitial.value ? (_openBlock$1(), _createBlock(_component_VSkeletonLoader, {
                  key: 0,
                  type: "list-item-two-line@3"
                })) : preview.value.phase === "building" ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_15$1, [
                  _createElementVNode$1("div", _hoisted_16$1, _toDisplayString$1(preview.value.total > 0 ? `正在生成只读释放清单，已核对 ${preview.value.scanned} / ${preview.value.total}` : "正在核对媒体库本地与 STRM 副本，生成只读释放清单…"), 1),
                  _createVNode$1(_component_VProgressLinear, {
                    color: "primary",
                    indeterminate: progressPct.value === void 0,
                    "model-value": progressPct.value,
                    rounded: "",
                    height: "6"
                  }, null, 8, ["indeterminate", "model-value"])
                ])) : preview.value.phase === "error" ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_17$1, [
                  _createVNode$1(_component_VIcon, {
                    icon: preview.value.isAdminRequired ? "mdi-shield-key-outline" : "mdi-alert-circle-outline",
                    color: "error",
                    size: "18",
                    class: "cv-no-shrink"
                  }, null, 8, ["icon"]),
                  _createElementVNode$1("span", _hoisted_18, _toDisplayString$1(_unref$1(ensureSentencePeriod)(preview.value.errorMessage || "读取释放清单失败")), 1),
                  _createVNode$1(_component_VBtn, {
                    color: "default",
                    size: "small",
                    variant: "outlined",
                    onClick: _cache[3] || (_cache[3] = ($event) => fetchPreview())
                  }, {
                    default: _withCtx$1(() => [..._cache[15] || (_cache[15] = [
                      _createTextVNode$1("重试", -1)
                    ])]),
                    _: 1
                  })
                ])) : (_openBlock$1(), _createElementBlock$1(_Fragment$1, { key: 3 }, [
                  selection.value.rows.length > 0 ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_19, [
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
                      "onUpdate:modelValue": _cache[4] || (_cache[4] = ($event) => searchQuery.value = $event ?? "")
                    }, null, 8, ["model-value"]),
                    isSearching.value ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_20, " 找到 " + _toDisplayString$1(filteredRows.value.length) + " / " + _toDisplayString$1(selection.value.rows.length) + " 部 ", 1)) : _createCommentVNode$1("", true)
                  ])) : _createCommentVNode$1("", true),
                  filteredRows.value.length > 0 ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_21, [
                    (_openBlock$1(true), _createElementBlock$1(_Fragment$1, null, _renderList$1(filteredRows.value, (item, index) => {
                      return _openBlock$1(), _createElementBlock$1("div", {
                        key: item.group.group_id,
                        role: "listitem",
                        class: _normalizeClass$1(["cv-release-row", { "cv-release-row--bordered": index > 0 }])
                      }, [
                        _createElementVNode$1("div", _hoisted_22, [
                          _createElementVNode$1("div", _hoisted_23, [
                            _createElementVNode$1("span", _hoisted_24, _toDisplayString$1(item.group.title), 1),
                            formatSubtitle(item.group) ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_25, _toDisplayString$1(formatSubtitle(item.group)), 1)) : _createCommentVNode$1("", true),
                            item.seeding ? (_openBlock$1(), _createBlock(_component_VChip, {
                              key: 1,
                              color: "info",
                              size: "x-small",
                              variant: "tonal",
                              class: "cv-no-shrink"
                            }, {
                              default: _withCtx$1(() => [..._cache[16] || (_cache[16] = [
                                _createTextVNode$1(" 仍在做种 ", -1)
                              ])]),
                              _: 1
                            })) : _createCommentVNode$1("", true)
                          ]),
                          formatDaysMeta(item.group, item.seeding) ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_26, _toDisplayString$1(formatDaysMeta(item.group, item.seeding)), 1)) : _createCommentVNode$1("", true)
                        ]),
                        _createElementVNode$1("div", _hoisted_27, [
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
                            default: _withCtx$1(() => [..._cache[17] || (_cache[17] = [
                              _createTextVNode$1(" 保留本地 ", -1)
                            ])]),
                            _: 1
                          }, 8, ["disabled", "loading", "title", "onClick"])
                        ])
                      ], 2);
                    }), 128))
                  ])) : isSearching.value ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_28, [
                    _cache[19] || (_cache[19] = _createElementVNode$1("span", { class: "cv-desc" }, "没有匹配的候选影片", -1)),
                    _createVNode$1(_component_VBtn, {
                      color: "default",
                      size: "small",
                      variant: "text",
                      onClick: _cache[5] || (_cache[5] = ($event) => searchQuery.value = "")
                    }, {
                      default: _withCtx$1(() => [..._cache[18] || (_cache[18] = [
                        _createTextVNode$1("清空搜索", -1)
                      ])]),
                      _: 1
                    })
                  ])) : (_openBlock$1(), _createElementBlock$1("div", _hoisted_29, _toDisplayString$1(preview.value.nextCursor ? "当前已加载条目均已设为保留本地，可继续加载其余候选。" : __props.includeUnseeded ? "当前没有立即释放的影片，确认后会在后续影片满足条件时自动释放，无关联种子时只移除媒体库本地版本。" : `当前没有立即释放的影片，确认后会在后续影片做种满 ${__props.minDays} 天且核验通过时自动释放。`), 1)),
                  preview.value.nextCursor ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_30, [
                    _createVNode$1(_component_VBtn, {
                      color: "default",
                      size: "small",
                      variant: "tonal",
                      loading: loadingMore.value,
                      onClick: _cache[6] || (_cache[6] = ($event) => fetchPreview({ cursor: preview.value.nextCursor }))
                    }, {
                      default: _withCtx$1(() => [
                        _createTextVNode$1(_toDisplayString$1(preview.value.groups.length > 0 ? `加载更多（已显示 ${preview.value.groups.length} / 共 ${preview.value.totalGroups} 部）` : `加载更多（还有 ${preview.value.totalGroups} 部未显示）`), 1)
                      ]),
                      _: 1
                    }, 8, ["loading"])
                  ])) : _createCommentVNode$1("", true)
                ], 64))
              ]),
              selection.value.activeSeedingCount > 0 ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_31, " 其中 " + _toDisplayString$1(selection.value.activeSeedingCount) + " 项仍在做种期内，暂不计入上方数量与容量，满 " + _toDisplayString$1(previewMinDays.value) + " 天且核验通过后自动释放。 ", 1)) : _createCommentVNode$1("", true),
              preview.value.skippedNotes.length > 0 ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_32, _toDisplayString$1(_unref$1(ensureSentencePeriod)(preview.value.skippedNotes.join(" · "))), 1)) : _createCommentVNode$1("", true),
              _createElementVNode$1("div", _hoisted_33, [
                _createElementVNode$1("div", _hoisted_34, [
                  confirmBlockedHint.value ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_35, _toDisplayString$1(confirmBlockedHint.value), 1)) : (_openBlock$1(), _createElementBlock$1("span", _hoisted_36, _toDisplayString$1(requiresConfirm.value ? "未确认前不会自动删除本地文件" : "已开启自动释放"), 1))
                ]),
                _createElementVNode$1("div", _hoisted_37, [
                  !requiresConfirm.value ? (_openBlock$1(), _createBlock(_component_VBtn, {
                    key: 0,
                    color: "default",
                    size: "small",
                    variant: "text",
                    onClick: _cache[7] || (_cache[7] = ($event) => manualChecklistOpen.value = false)
                  }, {
                    default: _withCtx$1(() => [..._cache[20] || (_cache[20] = [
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
            ])) : _createCommentVNode$1("", true),
            !checklistVisible.value && __props.confirmed || displayKeptCount.value > 0 ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_38, [
              !checklistVisible.value && __props.confirmed ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_39, [
                _createElementVNode$1("span", _hoisted_40, _toDisplayString$1(__props.includeUnseeded ? "已开启自动释放（含无做种任务，无关联时只移除媒体库本地版本）。" : "已开启自动释放，满足条件的本地版本会通过 Plex 自动移除。"), 1),
                _createVNode$1(_component_VBtn, {
                  color: "default",
                  size: "x-small",
                  variant: "outlined",
                  class: "cv-no-shrink",
                  onClick: _cache[8] || (_cache[8] = () => {
                    manualChecklistOpen.value = true;
                    void fetchPreview();
                  })
                }, {
                  default: _withCtx$1(() => [..._cache[21] || (_cache[21] = [
                    _createTextVNode$1("重新核对", -1)
                  ])]),
                  _: 1
                })
              ])) : _createCommentVNode$1("", true),
              displayKeptCount.value > 0 ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_41, [
                _createElementVNode$1("div", _hoisted_42, [
                  _createElementVNode$1("span", _hoisted_43, "已保留本地 " + _toDisplayString$1(displayKeptCount.value) + " 项，不会自动释放。", 1),
                  _createElementVNode$1("div", _hoisted_44, [
                    __props.keptItems.length > 0 ? (_openBlock$1(), _createBlock(_component_VBtn, {
                      key: 0,
                      color: "default",
                      size: "x-small",
                      variant: "text",
                      "aria-expanded": keptListExpanded.value,
                      onClick: _cache[9] || (_cache[9] = ($event) => keptListExpanded.value = !keptListExpanded.value)
                    }, {
                      default: _withCtx$1(() => [
                        _createTextVNode$1(_toDisplayString$1(keptListExpanded.value ? "收起" : "展开查看") + " ", 1),
                        _createVNode$1(_component_VIcon, {
                          icon: keptListExpanded.value ? "mdi-chevron-up" : "mdi-chevron-down",
                          size: "15",
                          end: ""
                        }, null, 8, ["icon"])
                      ]),
                      _: 1
                    }, 8, ["aria-expanded"])) : _createCommentVNode$1("", true),
                    _createVNode$1(_component_VBtn, {
                      color: "default",
                      size: "x-small",
                      variant: "outlined",
                      class: "cv-no-shrink",
                      disabled: !__props.runtimeActionsEnabled,
                      loading: restoringKept.value,
                      onClick: handleRestoreAllKept
                    }, {
                      default: _withCtx$1(() => [..._cache[22] || (_cache[22] = [
                        _createTextVNode$1(" 全部重新允许释放 ", -1)
                      ])]),
                      _: 1
                    }, 8, ["disabled", "loading"])
                  ])
                ]),
                _createVNode$1(_component_VExpandTransition, null, {
                  default: _withCtx$1(() => [
                    _withDirectives$1(_createElementVNode$1("div", _hoisted_45, [
                      (_openBlock$1(true), _createElementBlock$1(_Fragment$1, null, _renderList$1(__props.keptItems, (item, idx) => {
                        return _openBlock$1(), _createElementBlock$1("div", {
                          key: keptItemKey(item),
                          role: "listitem",
                          class: _normalizeClass$1(["cv-kept-row", { "cv-kept-row--bordered": idx > 0 }])
                        }, [
                          _createElementVNode$1("div", _hoisted_46, [
                            _createElementVNode$1("div", _hoisted_47, [
                              _createElementVNode$1("span", _hoisted_48, _toDisplayString$1(item.title), 1),
                              formatSubtitle(item) ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_49, _toDisplayString$1(formatSubtitle(item)), 1)) : _createCommentVNode$1("", true)
                            ])
                          ]),
                          _createElementVNode$1("div", _hoisted_50, [
                            item.estimated_freed_bytes && item.estimated_freed_bytes > 0 ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_51, _toDisplayString$1(_unref$1(formatBytes)(item.estimated_freed_bytes)), 1)) : _createCommentVNode$1("", true),
                            _createVNode$1(_component_VBtn, {
                              color: "default",
                              size: "small",
                              variant: "text",
                              disabled: !__props.runtimeActionsEnabled || restoringKept.value || restoringItemKey.value !== null,
                              loading: restoringItemKey.value === keptItemKey(item),
                              onClick: ($event) => handleRestoreKeptItem(item)
                            }, {
                              default: _withCtx$1(() => [..._cache[23] || (_cache[23] = [
                                _createTextVNode$1(" 取消保留 ", -1)
                              ])]),
                              _: 1
                            }, 8, ["disabled", "loading", "onClick"])
                          ])
                        ], 2);
                      }), 128))
                    ], 512), [
                      [_vShow$1, keptListExpanded.value && __props.keptItems.length > 0]
                    ])
                  ]),
                  _: 1
                })
              ])) : _createCommentVNode$1("", true)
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

const ReleaseLocalSection = /* @__PURE__ */ _export_sfc(_sfc_main$1, [["__scopeId", "data-v-55af9f00"]]);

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
  "aria-label": "整理与入库"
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
    const releaseConfirmed = ref(false);
    const releaseConfirmedMinDays = ref(null);
    const releaseConfirmedIncludeUnseeded = ref(false);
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
      () => draft.enabled !== baseline.value.enabled || draft.releaseLocalEnabled !== baseline.value.releaseLocalEnabled || normalizeSeedDays(draft.releaseLocalMinDays) !== normalizeSeedDays(baseline.value.releaseLocalMinDays) || draft.releaseLocalIncludeUnseeded !== baseline.value.releaseLocalIncludeUnseeded || protectedTagsSignature(draft.protectedTags) !== protectedTagsSignature(baseline.value.protectedTags)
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
      const res = await cirvelApi.getStatus();
      if (!res.ok || !res.data) return;
      const rl = res.data.release_local;
      if (rl) {
        releaseConfirmed.value = Boolean(rl.confirmed);
        releaseConfirmedMinDays.value = rl.confirmed_min_days ?? (rl.confirmed ? rl.min_seeding_days : null);
        releaseConfirmedIncludeUnseeded.value = rl.confirmed ? Boolean(rl.include_unseeded) : false;
        keptItems.value = Array.isArray(rl.kept_items) ? rl.kept_items : [];
      }
      keptLocalCount.value = Math.max(0, rl?.kept_local_count ?? res.data.kept_local_count ?? keptItems.value.length);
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
      if (!canKeepConfirmedOnSave({
        enabled: savedDraft.releaseLocalEnabled,
        confirmed: releaseConfirmed.value,
        confirmedMinDays: releaseConfirmedMinDays.value,
        nextMinDays: normalizeSeedDays(savedDraft.releaseLocalMinDays),
        confirmedIncludeUnseeded: releaseConfirmedIncludeUnseeded.value,
        nextIncludeUnseeded: savedDraft.releaseLocalIncludeUnseeded
      })) {
        releaseConfirmed.value = false;
        releaseConfirmedMinDays.value = null;
        releaseConfirmedIncludeUnseeded.value = false;
      } else {
        releaseConfirmedIncludeUnseeded.value = savedDraft.releaseLocalIncludeUnseeded;
      }
    }
    async function saveReleaseConfigBeforeConfirm() {
      const normalizedMinDays = normalizeSeedDays(draft.releaseLocalMinDays);
      const normalizedTags = parseProtectedTags(draft.protectedTags);
      const nextDraft = {
        ...cloneConfigDraft(baseline.value),
        enabled: draft.enabled,
        releaseLocalEnabled: true,
        releaseLocalMinDays: normalizedMinDays,
        releaseLocalIncludeUnseeded: draft.releaseLocalIncludeUnseeded,
        protectedTags: normalizedTags
      };
      const payload = serializeConfigPayload(nextDraft);
      const res = await cirvelApi.savePluginConfig(payload);
      if (!res.ok) return { ok: false, message: res.message };
      syncReleaseConfirmedAfterSave(nextDraft);
      draft.releaseLocalMinDays = normalizedMinDays;
      draft.protectedTags = [...normalizedTags];
      baseline.value = nextDraft;
      emit("saved", payload);
      return { ok: true };
    }
    function handleReleaseConfirmed(status) {
      releaseConfirmed.value = true;
      releaseConfirmedMinDays.value = status?.confirmed_min_days ?? normalizeSeedDays(draft.releaseLocalMinDays);
      releaseConfirmedIncludeUnseeded.value = status?.include_unseeded !== void 0 ? Boolean(status.include_unseeded) : draft.releaseLocalIncludeUnseeded;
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
            _cache[19] || (_cache[19] = _createElementVNode("div", { class: "cv-group-head" }, [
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
            _cache[21] || (_cache[21] = _createElementVNode("div", { class: "cv-group-head" }, [
              _createElementVNode("span", { class: "cv-group-title cv-canvas-pill" }, "连接密钥")
            ], -1)),
            _createVNode(_component_VCard, {
              variant: cardVariant.value,
              class: _normalizeClass(cardClass.value)
            }, {
              default: _withCtx(() => [
                _createElementVNode("div", _hoisted_9, [
                  _createElementVNode("div", _hoisted_10, [
                    _cache[20] || (_cache[20] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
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
            _cache[23] || (_cache[23] = _createElementVNode("div", { class: "cv-group-head" }, [
              _createElementVNode("span", { class: "cv-group-title cv-canvas-pill" }, "整理与入库")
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
                    id: "cv-plexmatch",
                    modelValue: draft.plexmatchEnabled,
                    "onUpdate:modelValue": _cache[5] || (_cache[5] = ($event) => draft.plexmatchEnabled = $event),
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
                          default: _withCtx(() => [..._cache[22] || (_cache[22] = [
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
            _cache[25] || (_cache[25] = _createElementVNode("div", { class: "cv-group-head" }, [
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
                    "onUpdate:modelValue": _cache[6] || (_cache[6] = ($event) => draft.linkedCleanupEnabled = $event),
                    title: "联动清理",
                    badge: "会删文件",
                    description: "在 Plex 里删片时，一起删掉本地源文件、种子和整理记录，无法恢复。"
                  }, null, 8, ["modelValue"]),
                  _createVNode(_component_VDivider),
                  _createVNode(SettingToggleRow, {
                    id: "cv-delete-cloud",
                    modelValue: draft.cloudDeleteEnabled,
                    "onUpdate:modelValue": _cache[7] || (_cache[7] = ($event) => draft.cloudDeleteEnabled = $event),
                    title: "删除网盘文件",
                    badge: "会删文件",
                    description: "在 Plex 里删 STRM 时，一起删掉网盘里对应的视频，无法恢复。"
                  }, null, 8, ["modelValue"]),
                  _createVNode(_component_VDivider),
                  _createVNode(SettingToggleRow, {
                    id: "cv-remove-cloud-strm",
                    modelValue: draft.cloudStrmRemoveEnabled,
                    "onUpdate:modelValue": _cache[8] || (_cache[8] = ($event) => draft.cloudStrmRemoveEnabled = $event),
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
                    "onUpdate:mappings": _cache[9] || (_cache[9] = ($event) => draft.cloudMappings = $event),
                    onValidationChange: _cache[10] || (_cache[10] = ($event) => cloudValidation.value = $event)
                  }, null, 8, ["visible", "mappings", "baseline-sig", "api", "toast"]),
                  _createVNode(_component_VDivider),
                  _createVNode(SettingToggleRow, {
                    id: "cv-release-local",
                    modelValue: draft.releaseLocalEnabled,
                    "onUpdate:modelValue": _cache[11] || (_cache[11] = ($event) => draft.releaseLocalEnabled = $event),
                    title: "释放本地",
                    badge: "会删文件",
                    description: "做种期满且网盘 STRM 可用时自动移除 Plex 本地副本，需开启允许删除媒体。"
                  }, null, 8, ["modelValue"]),
                  _createVNode(ReleaseLocalSection, {
                    enabled: draft.releaseLocalEnabled,
                    "min-days": draft.releaseLocalMinDays,
                    "include-unseeded": draft.releaseLocalIncludeUnseeded,
                    "protected-tags": draft.protectedTags,
                    confirmed: releaseConfirmed.value,
                    "confirmed-min-days": releaseConfirmedMinDays.value,
                    "confirmed-include-unseeded": releaseConfirmedIncludeUnseeded.value,
                    "kept-local-count": keptLocalCount.value,
                    "kept-items": keptItems.value,
                    "runtime-actions-enabled": runtimeActionsEnabled.value,
                    "runtime-action-blocked-reason": runtimeActionBlockedReason.value,
                    "needs-save-before-confirm": needsSaveBeforeReleaseConfirm.value,
                    api: _unref(cirvelApi),
                    toast: _unref(bridge).getToast(),
                    "confirm-dialog": _unref(bridge).confirm,
                    "save-before-confirm": saveReleaseConfigBeforeConfirm,
                    "onUpdate:minDays": _cache[12] || (_cache[12] = ($event) => draft.releaseLocalMinDays = $event),
                    "onUpdate:includeUnseeded": _cache[13] || (_cache[13] = ($event) => draft.releaseLocalIncludeUnseeded = $event),
                    onConfirmed: handleReleaseConfirmed,
                    onKeptChanged: handleKeptChanged
                  }, null, 8, ["enabled", "min-days", "include-unseeded", "protected-tags", "confirmed", "confirmed-min-days", "confirmed-include-unseeded", "kept-local-count", "kept-items", "runtime-actions-enabled", "runtime-action-blocked-reason", "needs-save-before-confirm", "api", "toast", "confirm-dialog"]),
                  _createVNode(_component_VExpandTransition, null, {
                    default: _withCtx(() => [
                      _withDirectives(_createElementVNode("div", null, [
                        _createVNode(_component_VDivider),
                        _createElementVNode("div", _hoisted_17, [
                          _cache[24] || (_cache[24] = _createElementVNode("div", { class: "cv-setting-row__copy" }, [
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
                            "onUpdate:modelValue": _cache[14] || (_cache[14] = ($event) => draft.protectedTags = _unref(parseProtectedTags)($event))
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
            "onUpdate:ingestEnabled": _cache[15] || (_cache[15] = ($event) => draft.ingestNotifyEnabled = $event),
            "play-enabled": draft.playNotifyEnabled,
            "onUpdate:playEnabled": _cache[16] || (_cache[16] = ($event) => draft.playNotifyEnabled = $event),
            "delete-enabled": draft.deleteNotifyEnabled,
            "onUpdate:deleteEnabled": _cache[17] || (_cache[17] = ($event) => draft.deleteNotifyEnabled = $event),
            "alert-enabled": draft.alertNotifyEnabled,
            "onUpdate:alertEnabled": _cache[18] || (_cache[18] = ($event) => draft.alertNotifyEnabled = $event),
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

const SettingsPanel = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-cc851533"]]);

export { CirvelSaveBar as C, SettingsPanel as S };
