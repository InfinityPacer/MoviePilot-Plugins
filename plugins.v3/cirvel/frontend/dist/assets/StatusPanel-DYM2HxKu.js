import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { _ as _export_sfc, g as getPendingRenderSpec, s as splitBreakablePath, u as useHostBridge, e as ensureSentencePeriod, b as clampTitleBeforeYear } from './layout-BKIS7Bkp.js';
import { u as useCirvelStatus, O as OnboardingGuide, N as NewArrivalsStrip } from './useCirvelState-0HsX2NqK.js';

const {defineComponent:_defineComponent$2} = await importShared('vue');

const {openBlock:_openBlock$2,createElementBlock:_createElementBlock$2,createCommentVNode:_createCommentVNode$2,normalizeClass:_normalizeClass$2,resolveComponent:_resolveComponent$2,createVNode:_createVNode$2,toDisplayString:_toDisplayString$2,createElementVNode:_createElementVNode$2} = await importShared('vue');

const _hoisted_1$2 = {
  key: 0,
  class: "cv-poster-back",
  "aria-hidden": "true"
};
const _hoisted_2$2 = ["aria-label"];
const _hoisted_3$2 = ["src", "alt"];
const _hoisted_4$2 = {
  key: 1,
  class: "cv-poster__placeholder",
  "aria-hidden": "true"
};
const _hoisted_5$2 = {
  key: 2,
  class: "cv-poster__badge cv-num"
};
const {computed: computed$2,ref: ref$1,watch} = await importShared('vue');

const _sfc_main$2 = /* @__PURE__ */ _defineComponent$2({
  __name: "MediaPoster",
  props: {
    kind: {},
    src: { default: void 0 },
    fallbackSrc: { default: void 0 },
    alt: {},
    mediaType: { default: "movie" },
    batchCount: { default: void 0 },
    size: { default: "md" }
  },
  setup(__props) {
    const props = __props;
    const imageState = ref$1("primary");
    const isLandscape = ref$1(false);
    watch(
      () => [props.src, props.fallbackSrc],
      () => {
        imageState.value = "primary";
        isLandscape.value = false;
      }
    );
    const activeSrc = computed$2(
      () => imageState.value === "broken" ? void 0 : imageState.value === "fallback" ? props.fallbackSrc : props.src || props.fallbackSrc
    );
    function handleError() {
      imageState.value = imageState.value === "primary" && props.fallbackSrc && props.fallbackSrc !== props.src ? "fallback" : "broken";
    }
    function handleLoad(event) {
      const img = event.target;
      if (img?.naturalHeight) isLandscape.value = img.naturalWidth > img.naturalHeight * 1.15;
    }
    const showRealPoster = computed$2(
      () => Boolean(activeSrc.value) && imageState.value !== "broken" && props.kind !== "missing" && props.kind !== "alert"
    );
    const isStacked = computed$2(() => Boolean(props.batchCount && props.batchCount > 1));
    const fallbackIcon = computed$2(
      () => props.kind === "alert" ? "mdi-alert-circle-outline" : props.kind === "batch" ? "mdi-filmstrip-box-multiple" : props.kind === "release" ? "mdi-harddisk" : props.mediaType === "tv" ? "mdi-television-classic" : "mdi-filmstrip"
    );
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent$2("VIcon");
      return _openBlock$2(), _createElementBlock$2("div", {
        class: _normalizeClass$2(["cv-poster-wrap", `cv-poster-wrap--${__props.size}`])
      }, [
        isStacked.value ? (_openBlock$2(), _createElementBlock$2("div", _hoisted_1$2)) : _createCommentVNode$2("", true),
        _createElementVNode$2("div", {
          class: _normalizeClass$2(["cv-poster", { "cv-poster--tinted": __props.kind === "batch", "cv-poster--alert": __props.kind === "alert" }]),
          "aria-label": __props.alt
        }, [
          showRealPoster.value ? (_openBlock$2(), _createElementBlock$2("img", {
            key: 0,
            src: activeSrc.value,
            alt: __props.alt,
            class: _normalizeClass$2(["cv-poster__img", { "cv-poster__img--landscape": isLandscape.value }]),
            loading: "lazy",
            onLoad: handleLoad,
            onError: handleError
          }, null, 42, _hoisted_3$2)) : (_openBlock$2(), _createElementBlock$2("div", _hoisted_4$2, [
            _createVNode$2(_component_VIcon, {
              icon: fallbackIcon.value,
              size: __props.size === "sm" ? 16 : __props.size === "lg" ? 22 : 20
            }, null, 8, ["icon", "size"])
          ])),
          isStacked.value && __props.batchCount ? (_openBlock$2(), _createElementBlock$2("span", _hoisted_5$2, _toDisplayString$2(__props.batchCount), 1)) : _createCommentVNode$2("", true)
        ], 10, _hoisted_2$2)
      ], 2);
    };
  }
});

const MediaPoster = /* @__PURE__ */ _export_sfc(_sfc_main$2, [["__scopeId", "data-v-d03cf82d"]]);

const {defineComponent:_defineComponent$1} = await importShared('vue');

const {resolveComponent:_resolveComponent$1,createVNode:_createVNode$1,withCtx:_withCtx$1,toDisplayString:_toDisplayString$1,createElementVNode:_createElementVNode$1,createTextVNode:_createTextVNode$1,Fragment:_Fragment$1,openBlock:_openBlock$1,createElementBlock:_createElementBlock$1,createCommentVNode:_createCommentVNode$1,unref:_unref$1,renderList:_renderList$1,normalizeClass:_normalizeClass$1,createBlock:_createBlock$1} = await importShared('vue');

const _hoisted_1$1 = { class: "cv-pending-row__body" };
const _hoisted_2$1 = { class: "cv-pending-row__title" };
const _hoisted_3$1 = { class: "cv-item-title" };
const _hoisted_4$1 = { class: "cv-meta cv-num" };
const _hoisted_5$1 = { class: "cv-desc mt-1" };
const _hoisted_6$1 = {
  key: 0,
  class: "cv-meta cv-num mt-1"
};
const _hoisted_7$1 = {
  key: 1,
  "aria-hidden": "true"
};
const _hoisted_8$1 = { key: 2 };
const _hoisted_9$1 = {
  key: 0,
  class: "cv-pending-row__actions"
};
const _hoisted_10$1 = {
  key: 0,
  class: "cv-meta cv-no-shrink"
};
const {computed: computed$1} = await importShared('vue');
const _sfc_main$1 = /* @__PURE__ */ _defineComponent$1({
  __name: "PendingRow",
  props: {
    item: {},
    compact: { type: Boolean, default: false },
    busy: { type: Boolean, default: false }
  },
  emits: ["action"],
  setup(__props, { emit: __emit }) {
    const props = __props;
    const emit = __emit;
    const spec = computed$1(() => getPendingRenderSpec(props.item));
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent$1("VIcon");
      const _component_VAvatar = _resolveComponent$1("VAvatar");
      const _component_VBtn = _resolveComponent$1("VBtn");
      return _openBlock$1(), _createElementBlock$1("article", {
        class: _normalizeClass$1(["cv-pending-row", { "cv-pending-row--compact": __props.compact }])
      }, [
        _createVNode$1(_component_VAvatar, {
          color: spec.value.tone,
          variant: "tonal",
          size: "34",
          rounded: "lg",
          class: "mt-1"
        }, {
          default: _withCtx$1(() => [
            _createVNode$1(_component_VIcon, {
              icon: spec.value.icon,
              size: "18"
            }, null, 8, ["icon"])
          ]),
          _: 1
        }, 8, ["color"]),
        _createElementVNode$1("div", _hoisted_1$1, [
          _createElementVNode$1("div", _hoisted_2$1, [
            _createElementVNode$1("span", _hoisted_3$1, _toDisplayString$1(__props.item.title), 1),
            __props.item.subtitle ? (_openBlock$1(), _createElementBlock$1(_Fragment$1, { key: 0 }, [
              _cache[0] || (_cache[0] = _createTextVNode$1(_toDisplayString$1(" "), -1)),
              _createElementVNode$1("span", _hoisted_4$1, _toDisplayString$1(__props.item.subtitle), 1)
            ], 64)) : _createCommentVNode$1("", true)
          ]),
          _createElementVNode$1("div", _hoisted_5$1, _toDisplayString$1(__props.item.reason), 1),
          __props.item.meta || __props.item.timeLabel ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_6$1, [
            __props.item.meta ? (_openBlock$1(), _createElementBlock$1("span", {
              key: 0,
              class: _normalizeClass$1({ "cv-mono": __props.item.metaIsPath })
            }, [
              (_openBlock$1(true), _createElementBlock$1(_Fragment$1, null, _renderList$1(_unref$1(splitBreakablePath)(__props.item.meta), (part, pIdx) => {
                return _openBlock$1(), _createElementBlock$1(_Fragment$1, { key: pIdx }, [
                  _createTextVNode$1(_toDisplayString$1(part), 1),
                  _cache[1] || (_cache[1] = _createElementVNode$1("wbr", null, null, -1))
                ], 64);
              }), 128))
            ], 2)) : _createCommentVNode$1("", true),
            __props.item.meta && __props.item.timeLabel ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_7$1, " · ")) : _createCommentVNode$1("", true),
            __props.item.timeLabel ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_8$1, _toDisplayString$1(__props.item.timeLabel), 1)) : _createCommentVNode$1("", true)
          ])) : _createCommentVNode$1("", true)
        ]),
        spec.value.actions.length > 0 || spec.value.waitingHint ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_9$1, [
          (_openBlock$1(true), _createElementBlock$1(_Fragment$1, null, _renderList$1(spec.value.actions, (action) => {
            return _openBlock$1(), _createBlock$1(_component_VBtn, {
              key: action.id,
              color: action.variant === "tonal" ? "primary" : action.variant === "danger-text" ? "error" : "default",
              variant: action.variant === "tonal" ? "tonal" : "text",
              size: "small",
              loading: __props.busy,
              disabled: __props.busy,
              onClick: ($event) => emit("action", __props.item, action.id)
            }, {
              default: _withCtx$1(() => [
                _createTextVNode$1(_toDisplayString$1(action.label), 1)
              ]),
              _: 2
            }, 1032, ["color", "variant", "loading", "disabled", "onClick"]);
          }), 128)),
          spec.value.actions.length === 0 && spec.value.waitingHint ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_10$1, _toDisplayString$1(spec.value.waitingHint), 1)) : _createCommentVNode$1("", true)
        ])) : _createCommentVNode$1("", true)
      ], 2);
    };
  }
});

const PendingRow = /* @__PURE__ */ _export_sfc(_sfc_main$1, [["__scopeId", "data-v-337962d7"]]);

const {defineComponent:_defineComponent} = await importShared('vue');

const {unref:_unref,renderList:_renderList,Fragment:_Fragment,openBlock:_openBlock,createElementBlock:_createElementBlock,resolveComponent:_resolveComponent,createVNode:_createVNode,createElementVNode:_createElementVNode,normalizeClass:_normalizeClass,withCtx:_withCtx,createBlock:_createBlock,createCommentVNode:_createCommentVNode,toDisplayString:_toDisplayString,createTextVNode:_createTextVNode,vShow:_vShow,withDirectives:_withDirectives,resolveDynamicComponent:_resolveDynamicComponent} = await importShared('vue');

const _hoisted_1 = { class: "cv-status-panel cv-min-0" };
const _hoisted_2 = { class: "cv-reading-liner pa-2" };
const _hoisted_3 = { class: "cv-reading-liner pa-8 text-center" };
const _hoisted_4 = { class: "cv-desc mb-5" };
const _hoisted_5 = {
  key: 2,
  class: "d-flex flex-column ga-5"
};
const _hoisted_6 = { class: "cv-reading-liner" };
const _hoisted_7 = { class: "cv-notice-row" };
const _hoisted_8 = { class: "cv-min-0" };
const _hoisted_9 = { class: "cv-item-title" };
const _hoisted_10 = { class: "cv-desc mt-1" };
const _hoisted_11 = {
  key: 0,
  id: "cv-pending-anchor",
  class: "d-flex flex-column ga-3 cv-min-0 cv-area-pending",
  "aria-label": "等你决定"
};
const _hoisted_12 = {
  key: 0,
  class: "d-flex flex-column ga-3"
};
const _hoisted_13 = { class: "cv-section-head" };
const _hoisted_14 = { class: "d-flex align-center ga-2 cv-canvas-pill" };
const _hoisted_15 = {
  key: 0,
  class: "cv-meta cv-canvas-note"
};
const _hoisted_16 = { class: "cv-reading-liner" };
const _hoisted_17 = { class: "pa-2 text-center" };
const _hoisted_18 = {
  key: 1,
  class: "d-flex flex-column ga-3"
};
const _hoisted_19 = {
  key: 0,
  class: "cv-section-head"
};
const _hoisted_20 = { class: "d-flex align-center ga-2 cv-canvas-pill" };
const _hoisted_21 = { class: "cv-reading-liner" };
const _hoisted_22 = ["aria-expanded"];
const _hoisted_23 = { class: "d-flex align-center ga-2" };
const _hoisted_24 = { class: "cv-desc cv-num" };
const _hoisted_25 = { class: "pa-2 text-center" };
const _hoisted_26 = {
  key: 1,
  class: "d-flex flex-column ga-3 cv-min-0 cv-area-activities",
  "aria-label": "替你做的"
};
const _hoisted_27 = { class: "cv-section-head" };
const _hoisted_28 = { class: "d-flex align-center ga-2" };
const _hoisted_29 = {
  key: 0,
  class: "cv-day-pill cv-canvas-pill cv-num"
};
const _hoisted_30 = { class: "cv-reading-liner pa-8 text-center text-medium-emphasis" };
const _hoisted_31 = { class: "cv-desc" };
const _hoisted_32 = {
  key: 1,
  class: "d-flex flex-column ga-5"
};
const _hoisted_33 = {
  key: 0,
  class: "px-1 cv-day-label-wrap"
};
const _hoisted_34 = { class: "cv-day-pill cv-canvas-pill cv-num" };
const _hoisted_35 = { class: "cv-reading-liner" };
const _hoisted_36 = { class: "cv-min-0" };
const _hoisted_37 = { class: "cv-break-word" };
const _hoisted_38 = { class: "cv-item-title" };
const _hoisted_39 = { class: "cv-meta cv-num cv-no-shrink" };
const _hoisted_40 = { class: "cv-desc mt-1" };
const _hoisted_41 = { class: "d-flex align-center ga-2 flex-shrink-0" };
const _hoisted_42 = { class: "d-flex flex-column align-end cv-no-shrink" };
const _hoisted_43 = {
  key: 0,
  class: "cv-activity-freed cv-num"
};
const _hoisted_44 = { class: "cv-meta cv-num" };
const _hoisted_45 = {
  class: "cv-chevron-slot",
  "aria-hidden": "true"
};
const _hoisted_46 = { class: "cv-activity-detail" };
const _hoisted_47 = { class: "cv-group-title" };
const _hoisted_48 = { class: "d-flex flex-column ga-2 cv-list-reset" };
const _hoisted_49 = { class: "flex-grow-1 cv-min-0 cv-break-word" };
const _hoisted_50 = {
  key: 0,
  class: "cv-meta mt-1"
};
const _hoisted_51 = {
  key: 0,
  class: "cv-meta cv-num cv-no-shrink"
};
const _hoisted_52 = {
  key: 0,
  class: "d-flex flex-wrap align-center justify-center ga-2 pt-1"
};
const {computed,ref} = await importShared('vue');

const {useDisplay} = await importShared('vuetify');
const ACTIVITY_INIT = 8;
const ACTIVITY_STEP = 24;
const WAITING_INIT = 10;
const _sfc_main = /* @__PURE__ */ _defineComponent({
  __name: "StatusPanel",
  props: {
    api: { default: () => ({}) },
    hostSdk: { default: null },
    pluginId: { default: "Cirvel" },
    nestedInDialog: { type: Boolean, default: false },
    showSettingsEntry: { type: Boolean, default: true },
    twoColumn: { type: Boolean, default: false },
    hideNewArrivals: { type: Boolean, default: false },
    hideOnboarding: { type: Boolean, default: false },
    hideErrorState: { type: Boolean, default: false }
  },
  emits: ["openSettings", "refreshed"],
  setup(__props, { expose: __expose, emit: __emit }) {
    const props = __props;
    const emit = __emit;
    const DETAIL_ICONS = {
      file: "mdi-file-remove",
      cloud: "mdi-cloud-off-outline",
      torrent: "mdi-download-outline",
      history: "mdi-history",
      dir: "mdi-folder-remove-outline",
      subscribe: "mdi-playlist-check",
      summary: "mdi-check-circle-outline",
      kept: "mdi-shield-check-outline"
    };
    const display = useDisplay();
    const isNarrow = computed(() => display.smAndDown.value);
    const bridge = useHostBridge(props);
    const {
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
      retryPendingItem,
      ignorePendingItem,
      decideReleaseSmall
    } = useCirvelStatus(bridge.getApi, bridge.getPluginId, bridge.getToast);
    const showAllDecisions = ref(false);
    const waitingExpanded = ref(false);
    const showAllWaiting = ref(false);
    const activityLimit = ref(ACTIVITY_INIT);
    const expandedIds = ref([]);
    const cardVariant = computed(() => props.nestedInDialog ? "flat" : "elevated");
    const cardClass = computed(() => props.nestedInDialog ? "border cv-glass-card" : "cv-glass-card");
    const decisionLimit = computed(() => props.twoColumn ? 3 : 6);
    const visibleDecisions = computed(
      () => showAllDecisions.value || decisionItems.value.length <= decisionLimit.value ? decisionItems.value : decisionItems.value.slice(0, decisionLimit.value)
    );
    const hiddenDecisions = computed(() => Math.max(0, decisionItems.value.length - visibleDecisions.value.length));
    const hasReleaseConfirm = computed(
      () => decisionItems.value.some((i) => i.category === "release_confirm" || i.category === "release_unconfirmed")
    );
    const visibleWaiting = computed(
      () => showAllWaiting.value || waitingItems.value.length <= WAITING_INIT ? waitingItems.value : waitingItems.value.slice(0, WAITING_INIT)
    );
    const hiddenWaiting = computed(() => Math.max(0, waitingItems.value.length - visibleWaiting.value.length));
    const hasAnyPending = computed(() => decisionItems.value.length > 0 || waitingItems.value.length > 0);
    const systemNotices = computed(() => {
      const rows = [];
      if (snapshot.value.hostCompatWarning) {
        rows.push({
          id: "host-compat",
          tone: "warning",
          icon: "mdi-update",
          title: "MoviePilot 版本需要升级",
          message: ensureSentencePeriod(snapshot.value.hostCompatWarning)
        });
      }
      for (const n of snapshot.value.serverNotices) {
        rows.push({
          id: n.id,
          tone: n.tone === "error" ? "error" : "warning",
          icon: n.tone === "error" ? "mdi-server-network-off" : "mdi-alert-outline",
          title: n.title,
          message: ensureSentencePeriod(n.message),
          canRetry: n.canRetry
        });
      }
      return rows;
    });
    const showInlineArrivals = computed(
      () => !props.hideNewArrivals && snapshot.value.connection.connected && snapshot.value.newArrivals.length > 0
    );
    const filteredActivities = computed(() => snapshot.value.activities.filter((i) => i.kind !== "library_new"));
    const visibleActivities = computed(() => filteredActivities.value.slice(0, activityLimit.value));
    const hiddenActivities = computed(() => Math.max(0, filteredActivities.value.length - visibleActivities.value.length));
    const isActivitiesExpanded = computed(() => activityLimit.value > ACTIVITY_INIT);
    const groupedActivities = computed(() => {
      const groups = [];
      const byDay = /* @__PURE__ */ new Map();
      for (const item of visibleActivities.value) {
        let list = byDay.get(item.dayGroup);
        if (!list) {
          list = [];
          byDay.set(item.dayGroup, list);
          groups.push({ day: item.dayGroup, items: list });
        }
        list.push(item);
      }
      return groups;
    });
    const firstActivityDay = computed(() => groupedActivities.value[0]?.day ?? "");
    const posterSize = computed(() => props.twoColumn && !isNarrow.value ? "lg" : "md");
    const formatTitle = (item) => item.year ? clampTitleBeforeYear(item.title, isNarrow.value ? 34 : 76) : item.title;
    const hasDetail = (item) => item.removed.length > 0 || item.kept.length > 0;
    const isExpanded = (id) => expandedIds.value.includes(id);
    const isPathDetail = (kind) => kind === "file" || kind === "cloud" || kind === "dir";
    function detailBlocks(item) {
      const out = [];
      if (item.removed.length) out.push({ heading: item.detailHeading || "已清理", entries: item.removed, kept: false });
      if (item.kept.length)
        out.push({ heading: item.removed.length === 0 ? "未清理原因" : "已保留与原因", entries: item.kept, kept: true });
      return out;
    }
    function toggleActivity(item) {
      if (!hasDetail(item)) return;
      expandedIds.value = isExpanded(item.id) ? expandedIds.value.filter((e) => e !== item.id) : [...expandedIds.value, item.id];
    }
    async function handlePendingAction(item, actionId) {
      if (actionId === "open_settings") return emit("openSettings");
      if (actionId === "retry" || actionId === "recheck") return retryPendingItem(item);
      if (actionId === "keep_local") return decideReleaseSmall(item, "keep_local");
      if (actionId === "ignore") return ignorePendingItem(item);
      const confirmed = await bridge.confirm({
        type: "warn",
        title: "确认释放本地文件",
        content: `确定后会删掉「${item.title}」本地 ${item.localSizeLabel || "本地"} 的文件与关联种子，网盘版本只有 ${item.cloudSizeLabel || "较小版本"}，删除后无法恢复。`,
        confirmText: "仍然释放",
        cancelText: "取消"
      });
      if (confirmed) await decideReleaseSmall(item, "force_release");
    }
    async function triggerRefresh() {
      await refresh();
      emit("refreshed");
    }
    __expose({ refresh: triggerRefresh, refreshing, snapshot, activeDecisionCount, isLoading, isError, errorMessage });
    return (_ctx, _cache) => {
      const _component_VSkeletonLoader = _resolveComponent("VSkeletonLoader");
      const _component_VCard = _resolveComponent("VCard");
      const _component_VIcon = _resolveComponent("VIcon");
      const _component_VAvatar = _resolveComponent("VAvatar");
      const _component_VBtn = _resolveComponent("VBtn");
      const _component_VDivider = _resolveComponent("VDivider");
      const _component_VChip = _resolveComponent("VChip");
      const _component_VExpandTransition = _resolveComponent("VExpandTransition");
      return _openBlock(), _createElementBlock("div", _hoisted_1, [
        _unref(isLoading) ? (_openBlock(), _createBlock(_component_VCard, {
          key: 0,
          variant: cardVariant.value,
          class: _normalizeClass(cardClass.value),
          "aria-busy": "true",
          "aria-label": "正在读取插件状态"
        }, {
          default: _withCtx(() => [
            _createElementVNode("div", _hoisted_2, [
              (_openBlock(), _createElementBlock(_Fragment, null, _renderList(4, (idx) => {
                return _createVNode(_component_VSkeletonLoader, {
                  key: idx,
                  type: "list-item-avatar-two-line"
                });
              }), 64))
            ])
          ]),
          _: 1
        }, 8, ["variant", "class"])) : _unref(isError) && !props.hideErrorState ? (_openBlock(), _createBlock(_component_VCard, {
          key: 1,
          variant: cardVariant.value,
          class: _normalizeClass(cardClass.value),
          role: "alert"
        }, {
          default: _withCtx(() => [
            _createElementVNode("div", _hoisted_3, [
              _createVNode(_component_VAvatar, {
                color: "error",
                variant: "tonal",
                size: "52",
                rounded: "lg",
                class: "mb-4"
              }, {
                default: _withCtx(() => [
                  _createVNode(_component_VIcon, {
                    icon: "mdi-server-network-off",
                    size: "26"
                  })
                ]),
                _: 1
              }),
              _cache[8] || (_cache[8] = _createElementVNode("div", { class: "cv-section-title mb-1" }, "暂时无法读取插件状态", -1)),
              _createElementVNode("div", _hoisted_4, _toDisplayString(_unref(ensureSentencePeriod)(_unref(errorMessage) || "插件服务可能正在重启，或者网络连接暂时中断")), 1),
              _createVNode(_component_VBtn, {
                color: "primary",
                variant: "flat",
                loading: _unref(refreshing),
                onClick: triggerRefresh
              }, {
                default: _withCtx(() => [..._cache[7] || (_cache[7] = [
                  _createTextVNode("重新加载", -1)
                ])]),
                _: 1
              }, 8, ["loading"])
            ])
          ]),
          _: 1
        }, 8, ["variant", "class"])) : !_unref(isError) ? (_openBlock(), _createElementBlock("div", _hoisted_5, [
          systemNotices.value.length > 0 ? (_openBlock(), _createBlock(_component_VCard, {
            key: 0,
            variant: cardVariant.value,
            class: _normalizeClass(cardClass.value),
            role: "alert",
            "aria-label": "运行故障提示"
          }, {
            default: _withCtx(() => [
              _createElementVNode("div", _hoisted_6, [
                (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(systemNotices.value, (notice, idx) => {
                  return _openBlock(), _createElementBlock(_Fragment, {
                    key: notice.id
                  }, [
                    idx > 0 ? (_openBlock(), _createBlock(_component_VDivider, { key: 0 })) : _createCommentVNode("", true),
                    _createElementVNode("article", _hoisted_7, [
                      _createVNode(_component_VAvatar, {
                        color: notice.tone,
                        variant: "tonal",
                        size: "34",
                        rounded: "lg",
                        class: "mt-1"
                      }, {
                        default: _withCtx(() => [
                          _createVNode(_component_VIcon, {
                            icon: notice.icon,
                            size: "18"
                          }, null, 8, ["icon"])
                        ]),
                        _: 2
                      }, 1032, ["color"]),
                      _createElementVNode("div", _hoisted_8, [
                        _createElementVNode("div", _hoisted_9, _toDisplayString(notice.title), 1),
                        _createElementVNode("div", _hoisted_10, _toDisplayString(notice.message), 1)
                      ]),
                      notice.canRetry ? (_openBlock(), _createBlock(_component_VBtn, {
                        key: 0,
                        color: "primary",
                        size: "small",
                        variant: "tonal",
                        class: "cv-notice-action",
                        loading: _unref(refreshing),
                        disabled: _unref(refreshing),
                        onClick: triggerRefresh
                      }, {
                        default: _withCtx(() => [..._cache[9] || (_cache[9] = [
                          _createTextVNode("重新检查", -1)
                        ])]),
                        _: 1
                      }, 8, ["loading", "disabled"])) : _createCommentVNode("", true)
                    ])
                  ], 64);
                }), 128))
              ])
            ]),
            _: 1
          }, 8, ["variant", "class"])) : _createCommentVNode("", true),
          !_unref(snapshot).connection.connected && !props.hideOnboarding ? (_openBlock(), _createBlock(OnboardingGuide, {
            key: 1,
            "plugin-key": _unref(snapshot).connection.pluginKey,
            variant: "card",
            "show-settings-entry": props.showSettingsEntry,
            "card-variant": cardVariant.value,
            "card-class": cardClass.value,
            onOpenSettings: _cache[0] || (_cache[0] = ($event) => emit("openSettings")),
            onCopyFailed: _cache[1] || (_cache[1] = ($event) => _unref(bridge).getToast()?.error?.("未能访问剪贴板，请显示后手动复制"))
          }, null, 8, ["plugin-key", "show-settings-entry", "card-variant", "card-class"])) : _createCommentVNode("", true),
          showInlineArrivals.value ? (_openBlock(), _createBlock(NewArrivalsStrip, {
            key: 2,
            items: _unref(snapshot).newArrivals.slice(0, 8),
            variant: "inline"
          }, null, 8, ["items"])) : _createCommentVNode("", true),
          hasAnyPending.value || _unref(snapshot).connection.connected || filteredActivities.value.length > 0 ? (_openBlock(), _createElementBlock("div", {
            key: 3,
            class: _normalizeClass(["cv-main-grid cv-min-0", { "cv-main-grid--split": props.twoColumn && hasAnyPending.value, "cv-main-grid--two-col": props.twoColumn }])
          }, [
            hasAnyPending.value ? (_openBlock(), _createElementBlock("section", _hoisted_11, [
              _unref(decisionItems).length > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_12, [
                _createElementVNode("div", _hoisted_13, [
                  _createElementVNode("div", _hoisted_14, [
                    _cache[10] || (_cache[10] = _createElementVNode("h2", { class: "cv-section-title" }, "等你决定", -1)),
                    _createVNode(_component_VChip, {
                      size: "x-small",
                      variant: "tonal",
                      color: "warning",
                      class: "cv-num font-weight-bold"
                    }, {
                      default: _withCtx(() => [
                        _createTextVNode(_toDisplayString(_unref(activeDecisionCount)), 1)
                      ]),
                      _: 1
                    })
                  ]),
                  hasReleaseConfirm.value ? (_openBlock(), _createElementBlock("span", _hoisted_15, "确认前不会自动删除文件")) : _createCommentVNode("", true)
                ]),
                _createVNode(_component_VCard, {
                  variant: cardVariant.value,
                  class: _normalizeClass(cardClass.value)
                }, {
                  default: _withCtx(() => [
                    _createElementVNode("div", _hoisted_16, [
                      (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(visibleDecisions.value, (item, idx) => {
                        return _openBlock(), _createElementBlock(_Fragment, {
                          key: item.id
                        }, [
                          idx > 0 ? (_openBlock(), _createBlock(_component_VDivider, { key: 0 })) : _createCommentVNode("", true),
                          _createVNode(PendingRow, {
                            item,
                            compact: props.twoColumn,
                            busy: _unref(busyIds).includes(item.id),
                            onAction: handlePendingAction
                          }, null, 8, ["item", "compact", "busy"])
                        ], 64);
                      }), 128)),
                      hiddenDecisions.value > 0 || showAllDecisions.value ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                        _createVNode(_component_VDivider),
                        _createElementVNode("div", _hoisted_17, [
                          _createVNode(_component_VBtn, {
                            color: "default",
                            variant: "text",
                            size: "small",
                            block: "",
                            onClick: _cache[2] || (_cache[2] = ($event) => showAllDecisions.value = !showAllDecisions.value)
                          }, {
                            default: _withCtx(() => [
                              _createTextVNode(_toDisplayString(showAllDecisions.value ? "收起部分待办" : `展开其余 ${hiddenDecisions.value} 项`) + " ", 1),
                              _createVNode(_component_VIcon, {
                                icon: showAllDecisions.value ? "mdi-chevron-up" : "mdi-chevron-down",
                                size: "16",
                                end: ""
                              }, null, 8, ["icon"])
                            ]),
                            _: 1
                          })
                        ])
                      ], 64)) : _createCommentVNode("", true)
                    ])
                  ]),
                  _: 1
                }, 8, ["variant", "class"])
              ])) : _createCommentVNode("", true),
              _unref(waitingItems).length > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_18, [
                _unref(decisionItems).length === 0 ? (_openBlock(), _createElementBlock("div", _hoisted_19, [
                  _createElementVNode("div", _hoisted_20, [
                    _cache[11] || (_cache[11] = _createElementVNode("h2", { class: "cv-section-title" }, "待继续", -1)),
                    _createVNode(_component_VChip, {
                      size: "x-small",
                      variant: "tonal",
                      color: "default",
                      class: "cv-num font-weight-bold"
                    }, {
                      default: _withCtx(() => [
                        _createTextVNode(_toDisplayString(_unref(activeWaitingCount)), 1)
                      ]),
                      _: 1
                    })
                  ])
                ])) : _createCommentVNode("", true),
                _createVNode(_component_VCard, {
                  variant: cardVariant.value,
                  class: _normalizeClass(cardClass.value)
                }, {
                  default: _withCtx(() => [
                    _createElementVNode("div", _hoisted_21, [
                      _createElementVNode("button", {
                        type: "button",
                        class: "cv-row-btn",
                        "aria-expanded": waitingExpanded.value,
                        onClick: _cache[3] || (_cache[3] = ($event) => waitingExpanded.value = !waitingExpanded.value)
                      }, [
                        _createElementVNode("div", _hoisted_23, [
                          _createVNode(_component_VIcon, {
                            icon: "mdi-clock-outline",
                            size: "18",
                            class: "text-medium-emphasis"
                          }),
                          _createElementVNode("span", _hoisted_24, _toDisplayString(waitingExpanded.value ? `等条件恢复，会自动继续（${_unref(activeWaitingCount)} 项）` : `${_unref(activeWaitingCount)} 项在等，会自动继续`), 1)
                        ]),
                        _createVNode(_component_VIcon, {
                          icon: "mdi-chevron-down",
                          size: "18",
                          class: _normalizeClass(["cv-chevron text-medium-emphasis", { "cv-chevron--open": waitingExpanded.value }])
                        }, null, 8, ["class"])
                      ], 8, _hoisted_22),
                      _createVNode(_component_VExpandTransition, null, {
                        default: _withCtx(() => [
                          _withDirectives(_createElementVNode("div", null, [
                            (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(visibleWaiting.value, (item) => {
                              return _openBlock(), _createElementBlock(_Fragment, {
                                key: item.id
                              }, [
                                _createVNode(_component_VDivider),
                                _createVNode(PendingRow, {
                                  item,
                                  compact: props.twoColumn,
                                  busy: _unref(busyIds).includes(item.id),
                                  onAction: handlePendingAction
                                }, null, 8, ["item", "compact", "busy"])
                              ], 64);
                            }), 128)),
                            hiddenWaiting.value > 0 || showAllWaiting.value ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                              _createVNode(_component_VDivider),
                              _createElementVNode("div", _hoisted_25, [
                                _createVNode(_component_VBtn, {
                                  color: "default",
                                  variant: "text",
                                  size: "small",
                                  block: "",
                                  onClick: _cache[4] || (_cache[4] = ($event) => showAllWaiting.value = !showAllWaiting.value)
                                }, {
                                  default: _withCtx(() => [
                                    _createTextVNode(_toDisplayString(showAllWaiting.value ? "收起到前 10 项" : `展开其余 ${hiddenWaiting.value} 项`) + " ", 1),
                                    _createVNode(_component_VIcon, {
                                      icon: showAllWaiting.value ? "mdi-chevron-up" : "mdi-chevron-down",
                                      size: "16",
                                      end: ""
                                    }, null, 8, ["icon"])
                                  ]),
                                  _: 1
                                })
                              ])
                            ], 64)) : _createCommentVNode("", true)
                          ], 512), [
                            [_vShow, waitingExpanded.value]
                          ])
                        ]),
                        _: 1
                      })
                    ])
                  ]),
                  _: 1
                }, 8, ["variant", "class"])
              ])) : _createCommentVNode("", true)
            ])) : _createCommentVNode("", true),
            _unref(snapshot).connection.connected || filteredActivities.value.length > 0 ? (_openBlock(), _createElementBlock("section", _hoisted_26, [
              _createElementVNode("div", _hoisted_27, [
                _createElementVNode("div", _hoisted_28, [
                  _cache[12] || (_cache[12] = _createElementVNode("h2", { class: "cv-section-title cv-canvas-pill" }, "替你做的", -1)),
                  firstActivityDay.value ? (_openBlock(), _createElementBlock("span", _hoisted_29, _toDisplayString(firstActivityDay.value), 1)) : _createCommentVNode("", true)
                ])
              ]),
              groupedActivities.value.length === 0 ? (_openBlock(), _createBlock(_component_VCard, {
                key: 0,
                variant: cardVariant.value,
                class: _normalizeClass(cardClass.value)
              }, {
                default: _withCtx(() => [
                  _createElementVNode("div", _hoisted_30, [
                    _createVNode(_component_VIcon, {
                      icon: "mdi-history",
                      size: "24",
                      class: "mb-2"
                    }),
                    _createElementVNode("div", _hoisted_31, _toDisplayString(props.hideNewArrivals ? "最近还没有联动清理、释放本地或补订阅记录。" : "最近还没有入库、清理或释放记录。"), 1)
                  ])
                ]),
                _: 1
              }, 8, ["variant", "class"])) : (_openBlock(), _createElementBlock("div", _hoisted_32, [
                (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(groupedActivities.value, (group, gIdx) => {
                  return _openBlock(), _createElementBlock("div", {
                    key: group.day,
                    class: "d-flex flex-column ga-2 cv-day-group"
                  }, [
                    gIdx > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_33, [
                      _createElementVNode("span", _hoisted_34, _toDisplayString(group.day), 1)
                    ])) : _createCommentVNode("", true),
                    _createVNode(_component_VCard, {
                      variant: cardVariant.value,
                      class: _normalizeClass(cardClass.value)
                    }, {
                      default: _withCtx(() => [
                        _createElementVNode("div", _hoisted_35, [
                          (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(group.items, (item, idx) => {
                            return _openBlock(), _createElementBlock(_Fragment, {
                              key: item.id
                            }, [
                              idx > 0 ? (_openBlock(), _createBlock(_component_VDivider, { key: 0 })) : _createCommentVNode("", true),
                              _createElementVNode("div", null, [
                                (_openBlock(), _createBlock(_resolveDynamicComponent(hasDetail(item) ? "button" : "div"), {
                                  type: hasDetail(item) ? "button" : void 0,
                                  class: _normalizeClass(["cv-row-btn cv-activity-grid", { "cv-row-btn--static": !hasDetail(item) }]),
                                  "aria-expanded": hasDetail(item) ? isExpanded(item.id) : void 0,
                                  onClick: ($event) => toggleActivity(item)
                                }, {
                                  default: _withCtx(() => [
                                    _createVNode(MediaPoster, {
                                      kind: item.visualKind,
                                      src: item.posterUrl,
                                      "fallback-src": item.posterFallbackUrl,
                                      alt: item.title,
                                      "media-type": item.mediaType,
                                      "batch-count": item.batchCount,
                                      size: posterSize.value
                                    }, null, 8, ["kind", "src", "fallback-src", "alt", "media-type", "batch-count", "size"]),
                                    _createElementVNode("div", _hoisted_36, [
                                      _createElementVNode("div", _hoisted_37, [
                                        _createElementVNode("span", _hoisted_38, _toDisplayString(formatTitle(item)), 1),
                                        item.year ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                                          _cache[13] || (_cache[13] = _createTextVNode(_toDisplayString(" "), -1)),
                                          _createElementVNode("span", _hoisted_39, _toDisplayString(item.year), 1)
                                        ], 64)) : _createCommentVNode("", true)
                                      ]),
                                      _createElementVNode("div", _hoisted_40, _toDisplayString(item.summary), 1)
                                    ]),
                                    _createElementVNode("div", _hoisted_41, [
                                      _createElementVNode("div", _hoisted_42, [
                                        item.freedLabel ? (_openBlock(), _createElementBlock("span", _hoisted_43, _toDisplayString(item.freedLabel), 1)) : _createCommentVNode("", true),
                                        _createElementVNode("span", _hoisted_44, _toDisplayString(item.timeLabel), 1)
                                      ]),
                                      _createElementVNode("span", _hoisted_45, [
                                        hasDetail(item) ? (_openBlock(), _createBlock(_component_VIcon, {
                                          key: 0,
                                          icon: "mdi-chevron-down",
                                          size: "18",
                                          class: _normalizeClass(["cv-chevron text-medium-emphasis", { "cv-chevron--open": isExpanded(item.id) }])
                                        }, null, 8, ["class"])) : _createCommentVNode("", true)
                                      ])
                                    ])
                                  ]),
                                  _: 2
                                }, 1032, ["type", "class", "aria-expanded", "onClick"])),
                                hasDetail(item) ? (_openBlock(), _createBlock(_component_VExpandTransition, { key: 0 }, {
                                  default: _withCtx(() => [
                                    _withDirectives(_createElementVNode("div", _hoisted_46, [
                                      _createVNode(_component_VDivider),
                                      _createElementVNode("div", {
                                        class: _normalizeClass(["cv-activity-detail__inner", { "cv-activity-detail__inner--lg": posterSize.value === "lg" }])
                                      }, [
                                        (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(detailBlocks(item), (block) => {
                                          return _openBlock(), _createElementBlock("div", {
                                            key: block.heading,
                                            class: "d-flex flex-column ga-2"
                                          }, [
                                            _createElementVNode("div", _hoisted_47, _toDisplayString(block.heading), 1),
                                            _createElementVNode("ul", _hoisted_48, [
                                              (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(block.entries, (entry, eIdx) => {
                                                return _openBlock(), _createElementBlock("li", {
                                                  key: eIdx,
                                                  class: "d-flex align-start ga-2"
                                                }, [
                                                  _createVNode(_component_VIcon, {
                                                    icon: block.kept ? "mdi-shield-check-outline" : DETAIL_ICONS[entry.kind],
                                                    color: block.kept ? "success" : void 0,
                                                    size: "15",
                                                    class: _normalizeClass(["mt-1 flex-shrink-0", { "text-medium-emphasis": !block.kept }])
                                                  }, null, 8, ["icon", "color", "class"]),
                                                  _createElementVNode("div", _hoisted_49, [
                                                    _createElementVNode("div", {
                                                      class: _normalizeClass(!block.kept && isPathDetail(entry.kind) ? "cv-mono cv-meta" : "cv-desc")
                                                    }, [
                                                      block.kept || isPathDetail(entry.kind) || entry.kind === "torrent" ? (_openBlock(true), _createElementBlock(_Fragment, { key: 0 }, _renderList(_unref(splitBreakablePath)(entry.label), (part, pIdx) => {
                                                        return _openBlock(), _createElementBlock(_Fragment, { key: pIdx }, [
                                                          _createTextVNode(_toDisplayString(part), 1),
                                                          _cache[14] || (_cache[14] = _createElementVNode("wbr", null, null, -1))
                                                        ], 64);
                                                      }), 128)) : (_openBlock(), _createElementBlock(_Fragment, { key: 1 }, [
                                                        _createTextVNode(_toDisplayString(entry.label), 1)
                                                      ], 64))
                                                    ], 2),
                                                    entry.reason ? (_openBlock(), _createElementBlock("div", _hoisted_50, _toDisplayString(entry.reason), 1)) : _createCommentVNode("", true)
                                                  ]),
                                                  entry.meta ? (_openBlock(), _createElementBlock("span", _hoisted_51, _toDisplayString(entry.meta), 1)) : _createCommentVNode("", true)
                                                ]);
                                              }), 128))
                                            ])
                                          ]);
                                        }), 128))
                                      ], 2)
                                    ], 512), [
                                      [_vShow, isExpanded(item.id)]
                                    ])
                                  ]),
                                  _: 2
                                }, 1024)) : _createCommentVNode("", true)
                              ])
                            ], 64);
                          }), 128))
                        ])
                      ]),
                      _: 2
                    }, 1032, ["variant", "class"])
                  ]);
                }), 128)),
                hiddenActivities.value > 0 || isActivitiesExpanded.value ? (_openBlock(), _createElementBlock("div", _hoisted_52, [
                  hiddenActivities.value > 0 ? (_openBlock(), _createBlock(_component_VBtn, {
                    key: 0,
                    color: "default",
                    variant: "tonal",
                    size: "small",
                    onClick: _cache[5] || (_cache[5] = ($event) => activityLimit.value = hiddenActivities.value <= ACTIVITY_STEP ? filteredActivities.value.length : activityLimit.value + ACTIVITY_STEP)
                  }, {
                    default: _withCtx(() => [
                      _createTextVNode(" 展开更多动态（还有 " + _toDisplayString(hiddenActivities.value) + " 条）", 1),
                      _createVNode(_component_VIcon, {
                        icon: "mdi-chevron-down",
                        size: "16",
                        end: ""
                      })
                    ]),
                    _: 1
                  })) : _createCommentVNode("", true),
                  isActivitiesExpanded.value ? (_openBlock(), _createBlock(_component_VBtn, {
                    key: 1,
                    color: "default",
                    variant: "text",
                    size: "small",
                    onClick: _cache[6] || (_cache[6] = ($event) => activityLimit.value = ACTIVITY_INIT)
                  }, {
                    default: _withCtx(() => [
                      _createTextVNode(" 收起到最近 " + _toDisplayString(ACTIVITY_INIT) + " 条"),
                      _createVNode(_component_VIcon, {
                        icon: "mdi-chevron-up",
                        size: "16",
                        end: ""
                      })
                    ]),
                    _: 1
                  })) : _createCommentVNode("", true)
                ])) : _createCommentVNode("", true)
              ]))
            ])) : _createCommentVNode("", true)
          ], 2)) : _createCommentVNode("", true)
        ])) : _createCommentVNode("", true)
      ]);
    };
  }
});

const StatusPanel = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-c4197945"]]);

export { StatusPanel as S };
