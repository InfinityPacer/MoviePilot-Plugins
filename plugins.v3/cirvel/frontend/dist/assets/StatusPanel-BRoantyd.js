import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { _ as _export_sfc, u as useHostBridge, e as ensureSentencePeriod, j as copyToClipboard } from './layout-N7zMtpuK.js';
import { f as formatMaskedKey, g as getPendingRenderSpec, s as splitBreakablePath, c as clampTitleBeforeYear } from './pendingMeta-AGFKJC4v.js';
import { u as useCirvelStatus } from './useCirvelState-CbBODD4E.js';

const {defineComponent:_defineComponent$1} = await importShared('vue');

const {openBlock:_openBlock$1,createElementBlock:_createElementBlock$1,createCommentVNode:_createCommentVNode$1,normalizeClass:_normalizeClass$1,resolveComponent:_resolveComponent$1,createVNode:_createVNode$1,toDisplayString:_toDisplayString$1,createElementVNode:_createElementVNode$1} = await importShared('vue');

const _hoisted_1$1 = {
  key: 0,
  class: "cv-poster-back",
  "aria-hidden": "true"
};
const _hoisted_2$1 = ["aria-label"];
const _hoisted_3$1 = ["src", "alt"];
const _hoisted_4$1 = {
  key: 1,
  class: "cv-poster__placeholder",
  "aria-hidden": "true"
};
const _hoisted_5$1 = {
  key: 2,
  class: "cv-poster__badge cv-num"
};
const {computed: computed$1,ref: ref$1,watch: watch$1} = await importShared('vue');

const _sfc_main$1 = /* @__PURE__ */ _defineComponent$1({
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
    watch$1(
      () => [props.src, props.fallbackSrc],
      () => {
        imageState.value = "primary";
        isLandscape.value = false;
      }
    );
    const activeSrc = computed$1(() => {
      if (imageState.value === "broken") return void 0;
      if (imageState.value === "fallback") return props.fallbackSrc;
      return props.src || props.fallbackSrc;
    });
    function handleImageError() {
      if (imageState.value === "primary" && props.fallbackSrc && props.fallbackSrc !== props.src) {
        imageState.value = "fallback";
      } else {
        imageState.value = "broken";
      }
    }
    function handleImageLoad(event) {
      const img = event.target;
      if (!img || !img.naturalHeight) return;
      isLandscape.value = img.naturalWidth > img.naturalHeight * 1.15;
    }
    const showRealPoster = computed$1(
      () => Boolean(activeSrc.value) && imageState.value !== "broken" && props.kind !== "missing" && props.kind !== "alert"
    );
    const isStackedMulti = computed$1(() => Boolean(props.batchCount && props.batchCount > 1));
    const fallbackIcon = computed$1(() => {
      if (props.kind === "alert") return "mdi-alert-circle-outline";
      if (props.kind === "batch") return "mdi-filmstrip-box-multiple";
      if (props.kind === "release") return "mdi-harddisk";
      return props.mediaType === "tv" ? "mdi-television-classic" : "mdi-filmstrip";
    });
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent$1("VIcon");
      return _openBlock$1(), _createElementBlock$1("div", {
        class: _normalizeClass$1(["cv-poster-wrap", `cv-poster-wrap--${__props.size}`])
      }, [
        isStackedMulti.value ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_1$1)) : _createCommentVNode$1("", true),
        _createElementVNode$1("div", {
          class: _normalizeClass$1(["cv-poster", [
            `cv-poster--${__props.size}`,
            {
              "cv-poster--tinted": __props.kind === "batch",
              "cv-poster--alert": __props.kind === "alert"
            }
          ]]),
          "aria-label": __props.alt
        }, [
          showRealPoster.value ? (_openBlock$1(), _createElementBlock$1("img", {
            key: 0,
            src: activeSrc.value,
            alt: __props.alt,
            class: _normalizeClass$1(["cv-poster__img", { "cv-poster__img--landscape": isLandscape.value }]),
            loading: "lazy",
            onLoad: handleImageLoad,
            onError: handleImageError
          }, null, 42, _hoisted_3$1)) : (_openBlock$1(), _createElementBlock$1("div", _hoisted_4$1, [
            _createVNode$1(_component_VIcon, {
              icon: fallbackIcon.value,
              size: __props.size === "sm" ? 16 : __props.size === "lg" ? 22 : 20
            }, null, 8, ["icon", "size"])
          ])),
          isStackedMulti.value && __props.batchCount ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_5$1, _toDisplayString$1(__props.batchCount), 1)) : _createCommentVNode$1("", true)
        ], 10, _hoisted_2$1)
      ], 2);
    };
  }
});

const MediaPoster = /* @__PURE__ */ _export_sfc(_sfc_main$1, [["__scopeId", "data-v-ed0a0aa0"]]);

const {defineComponent:_defineComponent} = await importShared('vue');

const {unref:_unref,renderList:_renderList,Fragment:_Fragment,openBlock:_openBlock,createElementBlock:_createElementBlock,resolveComponent:_resolveComponent,createVNode:_createVNode,createElementVNode:_createElementVNode,normalizeClass:_normalizeClass,withCtx:_withCtx,createCommentVNode:_createCommentVNode,toDisplayString:_toDisplayString,createTextVNode:_createTextVNode,createBlock:_createBlock,resolveDynamicComponent:_resolveDynamicComponent} = await importShared('vue');

const _hoisted_1 = { class: "cv-status-panel" };
const _hoisted_2 = {
  key: 0,
  class: "cv-stack",
  "aria-busy": "true",
  "aria-label": "正在读取插件状态"
};
const _hoisted_3 = { class: "cv-reading-liner pa-2" };
const _hoisted_4 = { class: "cv-reading-liner pa-8 text-center" };
const _hoisted_5 = { class: "cv-desc mb-5" };
const _hoisted_6 = {
  key: 2,
  class: "cv-stack"
};
const _hoisted_7 = { class: "cv-reading-liner" };
const _hoisted_8 = { class: "cv-pending-row" };
const _hoisted_9 = { class: "cv-pending-row__body" };
const _hoisted_10 = { class: "cv-item-title" };
const _hoisted_11 = { class: "cv-desc mt-1" };
const _hoisted_12 = {
  key: 0,
  class: "cv-pending-row__actions"
};
const _hoisted_13 = { class: "cv-reading-liner pa-5" };
const _hoisted_14 = { class: "cv-onboarding-head" };
const _hoisted_15 = { class: "cv-steps" };
const _hoisted_16 = { class: "cv-step" };
const _hoisted_17 = { class: "cv-step__content" };
const _hoisted_18 = { class: "cv-key-box mt-2" };
const _hoisted_19 = { class: "cv-mono cv-key-box__value" };
const _hoisted_20 = { class: "cv-key-box__actions" };
const _hoisted_21 = { class: "cv-step" };
const _hoisted_22 = { class: "cv-step" };
const _hoisted_23 = { class: "cv-onboarding-foot" };
const _hoisted_24 = {
  key: 2,
  class: "cv-section",
  "aria-label": "最近入库"
};
const _hoisted_25 = { class: "cv-section-head" };
const _hoisted_26 = {
  key: 0,
  class: "cv-inline-nav"
};
const _hoisted_27 = { class: "cv-inline-arrival-card__media" };
const _hoisted_28 = ["src", "alt", "onError"];
const _hoisted_29 = {
  key: 1,
  class: "cv-inline-arrival-card__empty",
  "aria-hidden": "true"
};
const _hoisted_30 = {
  key: 2,
  class: "cv-inline-arrival-card__badge cv-num"
};
const _hoisted_31 = {
  key: 3,
  class: "cv-inline-arrival-card__badge"
};
const _hoisted_32 = { class: "cv-inline-arrival-card__overlay" };
const _hoisted_33 = ["title"];
const _hoisted_34 = {
  key: 0,
  class: "cv-inline-arrival-card__year cv-num"
};
const _hoisted_35 = { class: "cv-inline-arrival-card__spec" };
const _hoisted_36 = {
  key: 0,
  id: "cv-pending-anchor",
  class: "cv-section cv-area-pending",
  "aria-label": "等你决定"
};
const _hoisted_37 = {
  key: 0,
  class: "cv-subsection"
};
const _hoisted_38 = { class: "cv-section-head" };
const _hoisted_39 = { class: "cv-section-head__left cv-canvas-pill" };
const _hoisted_40 = {
  key: 0,
  class: "cv-meta cv-canvas-note"
};
const _hoisted_41 = { class: "cv-reading-liner" };
const _hoisted_42 = { class: "cv-pending-row__body" };
const _hoisted_43 = { class: "cv-pending-row__title" };
const _hoisted_44 = { class: "cv-item-title" };
const _hoisted_45 = { class: "cv-meta cv-num" };
const _hoisted_46 = { class: "cv-desc mt-1" };
const _hoisted_47 = { class: "cv-meta cv-num mt-1" };
const _hoisted_48 = {
  key: 1,
  "aria-hidden": "true"
};
const _hoisted_49 = { class: "cv-pending-row__actions" };
const _hoisted_50 = { class: "pa-2 text-center" };
const _hoisted_51 = { class: "cv-reading-liner" };
const _hoisted_52 = ["aria-expanded"];
const _hoisted_53 = { class: "cv-waiting-toggle__left" };
const _hoisted_54 = { class: "cv-desc cv-num" };
const _hoisted_55 = { class: "cv-expand-wrap__inner" };
const _hoisted_56 = { class: "cv-pending-row__body" };
const _hoisted_57 = { class: "cv-pending-row__title" };
const _hoisted_58 = { class: "cv-item-title" };
const _hoisted_59 = { class: "cv-meta cv-num" };
const _hoisted_60 = { class: "cv-desc mt-1" };
const _hoisted_61 = { class: "cv-meta cv-num mt-1" };
const _hoisted_62 = {
  key: 1,
  "aria-hidden": "true"
};
const _hoisted_63 = { class: "cv-pending-row__actions" };
const _hoisted_64 = { class: "pa-2 text-center" };
const _hoisted_65 = ["aria-label"];
const _hoisted_66 = { class: "cv-section-head" };
const _hoisted_67 = { class: "cv-section-title cv-canvas-pill" };
const _hoisted_68 = {
  key: 0,
  class: "cv-meta cv-canvas-note cv-hide-xs"
};
const _hoisted_69 = { class: "cv-reading-liner pa-8 text-center text-medium-emphasis" };
const _hoisted_70 = { class: "cv-desc" };
const _hoisted_71 = {
  key: 1,
  class: "cv-day-groups"
};
const _hoisted_72 = { class: "cv-day-label-wrap" };
const _hoisted_73 = { class: "cv-group-title cv-canvas-pill cv-num" };
const _hoisted_74 = { class: "cv-reading-liner" };
const _hoisted_75 = { class: "cv-activity-copy" };
const _hoisted_76 = { class: "cv-activity-title-line" };
const _hoisted_77 = { class: "cv-item-title" };
const _hoisted_78 = { class: "cv-meta cv-num cv-activity-year" };
const _hoisted_79 = { class: "cv-desc mt-1" };
const _hoisted_80 = { class: "cv-activity-trailing" };
const _hoisted_81 = { class: "cv-activity-metrics" };
const _hoisted_82 = {
  key: 0,
  class: "cv-activity-freed cv-num"
};
const _hoisted_83 = { class: "cv-meta cv-num" };
const _hoisted_84 = {
  class: "cv-activity-chevron-slot",
  "aria-hidden": "true"
};
const _hoisted_85 = { class: "cv-expand-wrap__inner cv-activity-detail" };
const _hoisted_86 = {
  key: 0,
  class: "cv-detail-block"
};
const _hoisted_87 = { class: "cv-group-title" };
const _hoisted_88 = { class: "cv-detail-list" };
const _hoisted_89 = {
  key: 1,
  class: "cv-detail-row__text cv-desc"
};
const _hoisted_90 = {
  key: 2,
  class: "cv-meta cv-num cv-no-shrink"
};
const _hoisted_91 = {
  key: 1,
  class: "cv-detail-block"
};
const _hoisted_92 = { class: "cv-group-title" };
const _hoisted_93 = { class: "cv-detail-list" };
const _hoisted_94 = { class: "cv-detail-row__text" };
const _hoisted_95 = { class: "cv-desc" };
const _hoisted_96 = {
  key: 0,
  class: "cv-meta mt-1"
};
const _hoisted_97 = {
  key: 0,
  class: "cv-activities-more"
};
const {computed,onBeforeUnmount,onMounted,ref,watch} = await importShared('vue');

const {useDisplay} = await importShared('vuetify');
const ACTIVITY_INITIAL_LIMIT = 8;
const ACTIVITY_PAGE_STEP = 24;
const WAITING_INITIAL_LIMIT = 10;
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
    const activityLimit = ref(ACTIVITY_INITIAL_LIMIT);
    const expandedActivityIds = ref([]);
    const revealOnboardingKey = ref(false);
    const keyCopied = ref(false);
    let copyTimer;
    const cardVariant = computed(() => props.nestedInDialog ? "flat" : "elevated");
    const cardClass = computed(() => props.nestedInDialog ? "border cv-glass-card" : "cv-glass-card");
    const decisionCollapseLimit = computed(() => props.twoColumn ? 3 : 6);
    const visibleDecisionItems = computed(() => {
      if (showAllDecisions.value || decisionItems.value.length <= decisionCollapseLimit.value) {
        return decisionItems.value;
      }
      return decisionItems.value.slice(0, decisionCollapseLimit.value);
    });
    const hiddenDecisionCount = computed(() => Math.max(0, decisionItems.value.length - visibleDecisionItems.value.length));
    const hasReleaseConfirmDecision = computed(() => decisionItems.value.some((item) => item.category === "release_confirm"));
    const visibleWaitingItems = computed(() => {
      if (showAllWaiting.value || waitingItems.value.length <= WAITING_INITIAL_LIMIT) {
        return waitingItems.value;
      }
      return waitingItems.value.slice(0, WAITING_INITIAL_LIMIT);
    });
    const hiddenWaitingCount = computed(() => Math.max(0, waitingItems.value.length - visibleWaitingItems.value.length));
    const hasAnyPending = computed(() => decisionItems.value.length > 0 || waitingItems.value.length > 0);
    const systemNotices = computed(() => {
      const rows = [];
      if (snapshot.value.hostCompatWarning) {
        rows.push({
          id: "host-compat-warning",
          tone: "warning",
          icon: "mdi-update",
          title: "MoviePilot 版本需要升级",
          message: ensureSentencePeriod(snapshot.value.hostCompatWarning)
        });
      }
      for (const notice of snapshot.value.serverNotices) {
        rows.push({
          id: notice.id,
          tone: notice.tone === "error" ? "error" : "warning",
          icon: notice.tone === "error" ? "mdi-server-network-off" : "mdi-alert-outline",
          title: notice.title,
          message: ensureSentencePeriod(notice.message),
          canRetry: notice.canRetry
        });
      }
      return rows;
    });
    const showInlineArrivals = computed(
      () => !props.hideNewArrivals && snapshot.value.connection.connected && snapshot.value.newArrivals.length > 0
    );
    const inlineArrivals = computed(() => snapshot.value.newArrivals.slice(0, 8));
    const inlineTrackRef = ref(null);
    const inlineCanScrollLeft = ref(false);
    const inlineCanScrollRight = ref(false);
    const inlineCardImgState = ref({});
    function resolveInlineCardSrc(item) {
      const st = inlineCardImgState.value[item.id];
      if (st === "broken") return void 0;
      if (st === "fallback") return item.cardBackdropFallbackUrl;
      return item.cardBackdropUrl || item.cardBackdropFallbackUrl;
    }
    function handleInlineCardImgError(item) {
      const st = inlineCardImgState.value[item.id];
      if (!st && item.cardBackdropFallbackUrl && item.cardBackdropFallbackUrl !== item.cardBackdropUrl) {
        inlineCardImgState.value = { ...inlineCardImgState.value, [item.id]: "fallback" };
      } else {
        inlineCardImgState.value = { ...inlineCardImgState.value, [item.id]: "broken" };
      }
    }
    function updateInlineScrollState() {
      const el = inlineTrackRef.value;
      if (!el) {
        inlineCanScrollLeft.value = false;
        inlineCanScrollRight.value = false;
        return;
      }
      inlineCanScrollLeft.value = el.scrollLeft > 4;
      inlineCanScrollRight.value = el.scrollLeft + el.clientWidth < el.scrollWidth - 4;
    }
    function scrollInlineArrivals(direction) {
      const el = inlineTrackRef.value;
      if (!el) return;
      const reduced = typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
      const delta = Math.max(220, Math.round(el.clientWidth * 0.7)) * direction;
      el.scrollBy({ left: delta, behavior: reduced ? "auto" : "smooth" });
    }
    watch(
      inlineArrivals,
      () => {
        setTimeout(updateInlineScrollState, 50);
      },
      { flush: "post" }
    );
    onMounted(() => {
      setTimeout(updateInlineScrollState, 80);
      if (typeof window !== "undefined") {
        window.addEventListener("resize", updateInlineScrollState, { passive: true });
      }
    });
    onBeforeUnmount(() => {
      if (copyTimer) clearTimeout(copyTimer);
      if (typeof window !== "undefined") {
        window.removeEventListener("resize", updateInlineScrollState);
      }
    });
    const filteredActivities = computed(
      () => snapshot.value.activities.filter((item) => item.kind !== "library_new")
    );
    const visibleActivities = computed(() => filteredActivities.value.slice(0, activityLimit.value));
    const hiddenActivityCount = computed(
      () => Math.max(0, filteredActivities.value.length - visibleActivities.value.length)
    );
    const isActivitiesExpanded = computed(() => activityLimit.value > ACTIVITY_INITIAL_LIMIT);
    const groupedActivities = computed(() => {
      const groups = [];
      const byDay = /* @__PURE__ */ new Map();
      for (const item of visibleActivities.value) {
        let group = byDay.get(item.dayGroup);
        if (!group) {
          group = { day: item.dayGroup, items: [] };
          byDay.set(item.dayGroup, group);
          groups.push(group);
        }
        group.items.push(item);
      }
      return groups;
    });
    const activitiesHeading = computed(() => "替你做的");
    const posterSize = computed(() => props.twoColumn && !isNarrow.value ? "lg" : "md");
    const displayOnboardingKey = computed(() => {
      const raw = snapshot.value.connection.pluginKey;
      if (!raw) return "启用插件后自动生成密钥";
      return formatMaskedKey(raw, revealOnboardingKey.value);
    });
    function formatActivityTitle(item) {
      const limit = isNarrow.value ? 34 : 76;
      return item.year ? clampTitleBeforeYear(item.title, limit) : item.title;
    }
    function hasActivityDetail(item) {
      return item.removed.length > 0 || item.kept.length > 0;
    }
    function isActivityExpanded(id) {
      return expandedActivityIds.value.includes(id);
    }
    function toggleActivity(item) {
      if (!hasActivityDetail(item)) return;
      if (isActivityExpanded(item.id)) {
        expandedActivityIds.value = expandedActivityIds.value.filter((entry) => entry !== item.id);
      } else {
        expandedActivityIds.value = [...expandedActivityIds.value, item.id];
      }
    }
    function showMoreActivities() {
      if (hiddenActivityCount.value <= ACTIVITY_PAGE_STEP) {
        activityLimit.value = filteredActivities.value.length;
      } else {
        activityLimit.value += ACTIVITY_PAGE_STEP;
      }
    }
    function collapseActivities() {
      activityLimit.value = ACTIVITY_INITIAL_LIMIT;
    }
    async function handleCopyOnboardingKey() {
      if (!snapshot.value.connection.pluginKey) return;
      const ok = await copyToClipboard(snapshot.value.connection.pluginKey);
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
    async function handlePendingAction(item, actionId) {
      switch (actionId) {
        case "retry":
        case "recheck":
          await retryPendingItem(item);
          break;
        case "keep_local":
          await decideReleaseSmall(item, "keep_local");
          break;
        case "force_release": {
          const confirmed = await bridge.confirm({
            type: "warn",
            title: "确认释放本地文件",
            content: `确定后会删掉「${item.title}」本地 ${item.localSizeLabel || "本地"} 的文件与关联种子，网盘版本只有 ${item.cloudSizeLabel || "较小版本"}，删除后无法恢复。`,
            confirmText: "仍然释放",
            cancelText: "取消"
          });
          if (confirmed) await decideReleaseSmall(item, "force_release");
          break;
        }
        case "ignore":
          await ignorePendingItem(item);
          break;
      }
    }
    function detailIcon(kind) {
      switch (kind) {
        case "file":
          return "mdi-file-remove";
        case "cloud":
          return "mdi-cloud-off-outline";
        case "torrent":
          return "mdi-download-outline";
        case "history":
          return "mdi-history";
        case "dir":
          return "mdi-folder-remove-outline";
        case "subscribe":
          return "mdi-playlist-check";
        case "summary":
          return "mdi-check-circle-outline";
        case "kept":
          return "mdi-shield-check-outline";
      }
    }
    function isPathLikeDetail(kind) {
      return kind === "file" || kind === "cloud" || kind === "dir";
    }
    async function triggerRefresh() {
      await refresh();
      emit("refreshed");
    }
    __expose({
      refresh: triggerRefresh,
      refreshing,
      snapshot,
      activeDecisionCount,
      isLoading,
      isError,
      errorMessage
    });
    return (_ctx, _cache) => {
      const _component_VSkeletonLoader = _resolveComponent("VSkeletonLoader");
      const _component_VCard = _resolveComponent("VCard");
      const _component_VIcon = _resolveComponent("VIcon");
      const _component_VAvatar = _resolveComponent("VAvatar");
      const _component_VBtn = _resolveComponent("VBtn");
      const _component_VDivider = _resolveComponent("VDivider");
      const _component_VChip = _resolveComponent("VChip");
      return _openBlock(), _createElementBlock("div", _hoisted_1, [
        _unref(isLoading) ? (_openBlock(), _createElementBlock("div", _hoisted_2, [
          _createVNode(_component_VCard, {
            variant: cardVariant.value,
            class: _normalizeClass(cardClass.value)
          }, {
            default: _withCtx(() => [
              _createElementVNode("div", _hoisted_3, [
                (_openBlock(), _createElementBlock(_Fragment, null, _renderList(4, (idx) => {
                  return _createVNode(_component_VSkeletonLoader, {
                    key: idx,
                    type: "list-item-avatar-two-line"
                  });
                }), 64))
              ])
            ]),
            _: 1
          }, 8, ["variant", "class"])
        ])) : _unref(isError) && !props.hideErrorState ? (_openBlock(), _createBlock(_component_VCard, {
          key: 1,
          variant: cardVariant.value,
          class: _normalizeClass(cardClass.value),
          role: "alert"
        }, {
          default: _withCtx(() => [
            _createElementVNode("div", _hoisted_4, [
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
              _createElementVNode("div", _hoisted_5, _toDisplayString(_unref(ensureSentencePeriod)(_unref(errorMessage) || "插件服务可能正在重启，或者网络连接暂时中断")), 1),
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
        }, 8, ["variant", "class"])) : !_unref(isError) ? (_openBlock(), _createElementBlock("div", _hoisted_6, [
          systemNotices.value.length > 0 ? (_openBlock(), _createBlock(_component_VCard, {
            key: 0,
            variant: cardVariant.value,
            class: _normalizeClass(cardClass.value),
            role: "alert",
            "aria-label": "运行故障提示"
          }, {
            default: _withCtx(() => [
              _createElementVNode("div", _hoisted_7, [
                (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(systemNotices.value, (notice, idx) => {
                  return _openBlock(), _createElementBlock(_Fragment, {
                    key: notice.id
                  }, [
                    idx > 0 ? (_openBlock(), _createBlock(_component_VDivider, { key: 0 })) : _createCommentVNode("", true),
                    _createElementVNode("article", _hoisted_8, [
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
                      _createElementVNode("div", _hoisted_9, [
                        _createElementVNode("div", _hoisted_10, _toDisplayString(notice.title), 1),
                        _createElementVNode("div", _hoisted_11, _toDisplayString(notice.message), 1)
                      ]),
                      notice.canRetry ? (_openBlock(), _createElementBlock("div", _hoisted_12, [
                        _createVNode(_component_VBtn, {
                          color: "primary",
                          size: "small",
                          variant: "tonal",
                          loading: _unref(refreshing),
                          disabled: _unref(refreshing),
                          onClick: triggerRefresh
                        }, {
                          default: _withCtx(() => [..._cache[9] || (_cache[9] = [
                            _createTextVNode(" 重新检查 ", -1)
                          ])]),
                          _: 1
                        }, 8, ["loading", "disabled"])
                      ])) : _createCommentVNode("", true)
                    ])
                  ], 64);
                }), 128))
              ])
            ]),
            _: 1
          }, 8, ["variant", "class"])) : _createCommentVNode("", true),
          !_unref(snapshot).connection.connected && !props.hideOnboarding ? (_openBlock(), _createBlock(_component_VCard, {
            key: 1,
            variant: cardVariant.value,
            class: _normalizeClass(cardClass.value),
            "aria-label": "连接 Cirvel 引导"
          }, {
            default: _withCtx(() => [
              _createElementVNode("div", _hoisted_13, [
                _createElementVNode("div", _hoisted_14, [
                  _createVNode(_component_VAvatar, {
                    color: "primary",
                    variant: "tonal",
                    size: "36",
                    rounded: "lg"
                  }, {
                    default: _withCtx(() => [
                      _createVNode(_component_VIcon, {
                        icon: "mdi-link-variant",
                        size: "19"
                      })
                    ]),
                    _: 1
                  }),
                  _cache[10] || (_cache[10] = _createElementVNode("div", null, [
                    _createElementVNode("div", { class: "cv-section-title" }, "还没收到 Cirvel 的消息"),
                    _createElementVNode("div", { class: "cv-desc mt-1" }, "完成下面三步，Plex 里的入库与删片就会自动同步到这里。")
                  ], -1))
                ]),
                _createElementVNode("ol", _hoisted_15, [
                  _createElementVNode("li", _hoisted_16, [
                    _createVNode(_component_VAvatar, {
                      color: "primary",
                      variant: "tonal",
                      size: "26",
                      class: "cv-num text-caption font-weight-bold"
                    }, {
                      default: _withCtx(() => [..._cache[11] || (_cache[11] = [
                        _createTextVNode("1", -1)
                      ])]),
                      _: 1
                    }),
                    _createElementVNode("div", _hoisted_17, [
                      _cache[12] || (_cache[12] = _createElementVNode("div", { class: "cv-item-title" }, "复制插件密钥", -1)),
                      _cache[13] || (_cache[13] = _createElementVNode("div", { class: "cv-desc mt-1" }, "启用插件时已自动生成密钥，点一下即可复制。", -1)),
                      _createElementVNode("div", _hoisted_18, [
                        _createElementVNode("code", _hoisted_19, _toDisplayString(displayOnboardingKey.value), 1),
                        _createElementVNode("div", _hoisted_20, [
                          _unref(snapshot).connection.pluginKey ? (_openBlock(), _createBlock(_component_VBtn, {
                            key: 0,
                            color: "default",
                            size: "small",
                            variant: "text",
                            onClick: _cache[0] || (_cache[0] = ($event) => revealOnboardingKey.value = !revealOnboardingKey.value)
                          }, {
                            default: _withCtx(() => [
                              _createVNode(_component_VIcon, {
                                icon: revealOnboardingKey.value ? "mdi-eye-off-outline" : "mdi-eye-outline",
                                size: "16",
                                start: ""
                              }, null, 8, ["icon"]),
                              _createTextVNode(" " + _toDisplayString(revealOnboardingKey.value ? "隐藏" : "显示"), 1)
                            ]),
                            _: 1
                          })) : _createCommentVNode("", true),
                          _createVNode(_component_VBtn, {
                            color: "primary",
                            size: "small",
                            variant: "tonal",
                            disabled: !_unref(snapshot).connection.pluginKey,
                            onClick: handleCopyOnboardingKey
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
                          }, 8, ["disabled"])
                        ])
                      ])
                    ])
                  ]),
                  _createElementVNode("li", _hoisted_21, [
                    _createVNode(_component_VAvatar, {
                      color: "primary",
                      variant: "tonal",
                      size: "26",
                      class: "cv-num text-caption font-weight-bold"
                    }, {
                      default: _withCtx(() => [..._cache[14] || (_cache[14] = [
                        _createTextVNode("2", -1)
                      ])]),
                      _: 1
                    }),
                    _cache[15] || (_cache[15] = _createElementVNode("div", { class: "cv-step__content" }, [
                      _createElementVNode("div", { class: "cv-item-title" }, "在 Cirvel 填写地址与密钥"),
                      _createElementVNode("div", { class: "cv-desc mt-1" }, " 打开 Cirvel 侧栏的集成，进入 MoviePilot 页面，填入 MoviePilot 的访问地址和上面的密钥。 ")
                    ], -1))
                  ]),
                  _createElementVNode("li", _hoisted_22, [
                    _createVNode(_component_VAvatar, {
                      color: "primary",
                      variant: "tonal",
                      size: "26",
                      class: "cv-num text-caption font-weight-bold"
                    }, {
                      default: _withCtx(() => [..._cache[16] || (_cache[16] = [
                        _createTextVNode("3", -1)
                      ])]),
                      _: 1
                    }),
                    _cache[17] || (_cache[17] = _createElementVNode("div", { class: "cv-step__content" }, [
                      _createElementVNode("div", { class: "cv-item-title" }, "测试连接并按需开启功能"),
                      _createElementVNode("div", { class: "cv-desc mt-1" }, "测试连通后这里会自动更新状态，再回插件设置打开需要的功能。")
                    ], -1))
                  ])
                ]),
                _createVNode(_component_VDivider, { class: "my-4" }),
                _createElementVNode("div", _hoisted_23, [
                  _cache[19] || (_cache[19] = _createElementVNode("span", { class: "cv-meta cv-pretty" }, " 联动清理、删除网盘文件、释放本地和通知默认关闭，没打开前不会删除任何文件。 ", -1)),
                  props.showSettingsEntry ? (_openBlock(), _createBlock(_component_VBtn, {
                    key: 0,
                    color: "primary",
                    size: "small",
                    variant: "tonal",
                    onClick: _cache[1] || (_cache[1] = ($event) => emit("openSettings"))
                  }, {
                    default: _withCtx(() => [..._cache[18] || (_cache[18] = [
                      _createTextVNode(" 前往设置 ", -1)
                    ])]),
                    _: 1
                  })) : _createCommentVNode("", true)
                ])
              ])
            ]),
            _: 1
          }, 8, ["variant", "class"])) : _createCommentVNode("", true),
          showInlineArrivals.value ? (_openBlock(), _createElementBlock("section", _hoisted_24, [
            _createElementVNode("div", _hoisted_25, [
              _cache[20] || (_cache[20] = _createElementVNode("h2", { class: "cv-section-title" }, "最近入库", -1)),
              inlineCanScrollLeft.value || inlineCanScrollRight.value ? (_openBlock(), _createElementBlock("div", _hoisted_26, [
                _createVNode(_component_VBtn, {
                  "aria-label": "向左浏览新片",
                  color: "default",
                  icon: "",
                  size: "x-small",
                  variant: "tonal",
                  disabled: !inlineCanScrollLeft.value,
                  onClick: _cache[2] || (_cache[2] = ($event) => scrollInlineArrivals(-1))
                }, {
                  default: _withCtx(() => [
                    _createVNode(_component_VIcon, {
                      icon: "mdi-chevron-left",
                      size: "18"
                    })
                  ]),
                  _: 1
                }, 8, ["disabled"]),
                _createVNode(_component_VBtn, {
                  "aria-label": "向右浏览新片",
                  color: "default",
                  icon: "",
                  size: "x-small",
                  variant: "tonal",
                  disabled: !inlineCanScrollRight.value,
                  onClick: _cache[3] || (_cache[3] = ($event) => scrollInlineArrivals(1))
                }, {
                  default: _withCtx(() => [
                    _createVNode(_component_VIcon, {
                      icon: "mdi-chevron-right",
                      size: "18"
                    })
                  ]),
                  _: 1
                }, 8, ["disabled"])
              ])) : _createCommentVNode("", true)
            ]),
            _createElementVNode("div", {
              class: _normalizeClass(["cv-inline-arrivals-wrap", {
                "cv-inline-arrivals-wrap--fade-left": inlineCanScrollLeft.value,
                "cv-inline-arrivals-wrap--fade-right": inlineCanScrollRight.value
              }])
            }, [
              _createElementVNode("div", {
                ref_key: "inlineTrackRef",
                ref: inlineTrackRef,
                class: "cv-inline-arrivals",
                onScrollPassive: updateInlineScrollState
              }, [
                (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(inlineArrivals.value, (item) => {
                  return _openBlock(), _createElementBlock("div", {
                    key: item.id,
                    class: "cv-inline-arrival-card"
                  }, [
                    _createElementVNode("div", _hoisted_27, [
                      resolveInlineCardSrc(item) ? (_openBlock(), _createElementBlock("img", {
                        key: 0,
                        src: resolveInlineCardSrc(item),
                        alt: item.title,
                        class: "cv-inline-arrival-card__img",
                        loading: "lazy",
                        onError: ($event) => handleInlineCardImgError(item)
                      }, null, 40, _hoisted_28)) : (_openBlock(), _createElementBlock("div", _hoisted_29, [
                        _createVNode(_component_VIcon, {
                          icon: item.itemCount && item.itemCount > 1 ? "mdi-filmstrip-box-multiple" : item.mediaType === "tv" ? "mdi-television-classic" : "mdi-filmstrip",
                          size: "22"
                        }, null, 8, ["icon"])
                      ])),
                      item.itemCount && item.itemCount > 1 ? (_openBlock(), _createElementBlock("span", _hoisted_30, _toDisplayString(item.itemCount) + " 部 ", 1)) : item.mediaType === "tv" ? (_openBlock(), _createElementBlock("span", _hoisted_31, "剧集")) : _createCommentVNode("", true),
                      _cache[21] || (_cache[21] = _createElementVNode("div", {
                        class: "cv-inline-arrival-card__scrim",
                        "aria-hidden": "true"
                      }, null, -1)),
                      _createElementVNode("div", _hoisted_32, [
                        _createElementVNode("div", {
                          class: "cv-inline-arrival-card__title",
                          title: item.title
                        }, [
                          _createTextVNode(_toDisplayString(item.title), 1),
                          item.year ? (_openBlock(), _createElementBlock("span", _hoisted_34, _toDisplayString(item.year), 1)) : _createCommentVNode("", true)
                        ], 8, _hoisted_33),
                        _createElementVNode("div", _hoisted_35, _toDisplayString(item.specLabel), 1)
                      ])
                    ])
                  ]);
                }), 128))
              ], 544)
            ], 2)
          ])) : _createCommentVNode("", true),
          hasAnyPending.value || _unref(snapshot).connection.connected || filteredActivities.value.length > 0 ? (_openBlock(), _createElementBlock("div", {
            key: 3,
            class: _normalizeClass(["cv-main-grid", {
              "cv-main-grid--split": props.twoColumn && hasAnyPending.value,
              "cv-main-grid--two-col": props.twoColumn
            }])
          }, [
            hasAnyPending.value ? (_openBlock(), _createElementBlock("section", _hoisted_36, [
              _unref(decisionItems).length > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_37, [
                _createElementVNode("div", _hoisted_38, [
                  _createElementVNode("div", _hoisted_39, [
                    _cache[22] || (_cache[22] = _createElementVNode("h2", { class: "cv-section-title" }, "等你决定", -1)),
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
                  hasReleaseConfirmDecision.value ? (_openBlock(), _createElementBlock("span", _hoisted_40, "确认前不会自动删除文件")) : _createCommentVNode("", true)
                ]),
                _createVNode(_component_VCard, {
                  variant: cardVariant.value,
                  class: _normalizeClass(cardClass.value)
                }, {
                  default: _withCtx(() => [
                    _createElementVNode("div", _hoisted_41, [
                      (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(visibleDecisionItems.value, (item, idx) => {
                        return _openBlock(), _createElementBlock(_Fragment, {
                          key: item.id
                        }, [
                          idx > 0 ? (_openBlock(), _createBlock(_component_VDivider, { key: 0 })) : _createCommentVNode("", true),
                          _createElementVNode("article", {
                            class: _normalizeClass(["cv-pending-row", { "cv-pending-row--compact": props.twoColumn }])
                          }, [
                            _createVNode(_component_VAvatar, {
                              color: _unref(getPendingRenderSpec)(item).tone,
                              variant: "tonal",
                              size: "34",
                              rounded: "lg",
                              class: "mt-1"
                            }, {
                              default: _withCtx(() => [
                                _createVNode(_component_VIcon, {
                                  icon: _unref(getPendingRenderSpec)(item).icon,
                                  size: "18"
                                }, null, 8, ["icon"])
                              ]),
                              _: 2
                            }, 1032, ["color"]),
                            _createElementVNode("div", _hoisted_42, [
                              _createElementVNode("div", _hoisted_43, [
                                _createElementVNode("span", _hoisted_44, _toDisplayString(item.title), 1),
                                item.subtitle ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                                  _cache[23] || (_cache[23] = _createTextVNode(_toDisplayString(" "), -1)),
                                  _createElementVNode("span", _hoisted_45, _toDisplayString(item.subtitle), 1)
                                ], 64)) : _createCommentVNode("", true)
                              ]),
                              _createElementVNode("div", _hoisted_46, _toDisplayString(item.reason), 1),
                              _createElementVNode("div", _hoisted_47, [
                                item.meta ? (_openBlock(), _createElementBlock("span", {
                                  key: 0,
                                  class: _normalizeClass({ "cv-mono": item.metaIsPath })
                                }, [
                                  (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(_unref(splitBreakablePath)(item.meta), (part, pIdx) => {
                                    return _openBlock(), _createElementBlock(_Fragment, { key: pIdx }, [
                                      _createTextVNode(_toDisplayString(part), 1),
                                      _cache[24] || (_cache[24] = _createElementVNode("wbr", null, null, -1))
                                    ], 64);
                                  }), 128))
                                ], 2)) : _createCommentVNode("", true),
                                item.meta && item.timeLabel ? (_openBlock(), _createElementBlock("span", _hoisted_48, " · ")) : _createCommentVNode("", true),
                                _createElementVNode("span", null, _toDisplayString(item.timeLabel), 1)
                              ])
                            ]),
                            _createElementVNode("div", _hoisted_49, [
                              (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(_unref(getPendingRenderSpec)(item).actions, (action) => {
                                return _openBlock(), _createBlock(_component_VBtn, {
                                  key: action.id,
                                  color: action.variant === "tonal" ? "primary" : action.variant === "danger-text" ? "error" : "default",
                                  variant: action.variant === "tonal" ? "tonal" : "text",
                                  size: "small",
                                  loading: _unref(busyIds).includes(item.id),
                                  disabled: _unref(busyIds).includes(item.id),
                                  onClick: ($event) => handlePendingAction(item, action.id)
                                }, {
                                  default: _withCtx(() => [
                                    _createTextVNode(_toDisplayString(action.label), 1)
                                  ]),
                                  _: 2
                                }, 1032, ["color", "variant", "loading", "disabled", "onClick"]);
                              }), 128))
                            ])
                          ], 2)
                        ], 64);
                      }), 128)),
                      hiddenDecisionCount.value > 0 || showAllDecisions.value ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                        _createVNode(_component_VDivider),
                        _createElementVNode("div", _hoisted_50, [
                          _createVNode(_component_VBtn, {
                            color: "default",
                            variant: "text",
                            size: "small",
                            block: "",
                            onClick: _cache[4] || (_cache[4] = ($event) => showAllDecisions.value = !showAllDecisions.value)
                          }, {
                            default: _withCtx(() => [
                              _createTextVNode(_toDisplayString(showAllDecisions.value ? "收起部分待办" : `展开其余 ${hiddenDecisionCount.value} 项`) + " ", 1),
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
              _unref(waitingItems).length > 0 ? (_openBlock(), _createBlock(_component_VCard, {
                key: 1,
                variant: cardVariant.value,
                class: _normalizeClass(cardClass.value)
              }, {
                default: _withCtx(() => [
                  _createElementVNode("div", _hoisted_51, [
                    _createElementVNode("button", {
                      type: "button",
                      class: "cv-waiting-toggle",
                      "aria-expanded": waitingExpanded.value,
                      onClick: _cache[5] || (_cache[5] = ($event) => waitingExpanded.value = !waitingExpanded.value)
                    }, [
                      _createElementVNode("div", _hoisted_53, [
                        _createVNode(_component_VIcon, {
                          icon: "mdi-clock-outline",
                          size: "18",
                          class: "text-medium-emphasis"
                        }),
                        _createElementVNode("span", _hoisted_54, _toDisplayString(waitingExpanded.value ? `等条件恢复，会自动继续（${_unref(activeWaitingCount)} 项）` : `${_unref(activeWaitingCount)} 项在等，会自动继续`), 1)
                      ]),
                      _createVNode(_component_VIcon, {
                        icon: "mdi-chevron-down",
                        size: "18",
                        class: _normalizeClass(["cv-chevron text-medium-emphasis", { "cv-chevron--open": waitingExpanded.value }])
                      }, null, 8, ["class"])
                    ], 8, _hoisted_52),
                    _createElementVNode("div", {
                      class: _normalizeClass(["cv-expand-wrap", { "cv-expand-wrap--open": waitingExpanded.value }])
                    }, [
                      _createElementVNode("div", _hoisted_55, [
                        (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(visibleWaitingItems.value, (item) => {
                          return _openBlock(), _createElementBlock(_Fragment, {
                            key: item.id
                          }, [
                            _createVNode(_component_VDivider),
                            _createElementVNode("article", {
                              class: _normalizeClass(["cv-pending-row", { "cv-pending-row--compact": props.twoColumn }])
                            }, [
                              _createVNode(_component_VAvatar, {
                                color: _unref(getPendingRenderSpec)(item).tone,
                                variant: "tonal",
                                size: "34",
                                rounded: "lg",
                                class: "mt-1"
                              }, {
                                default: _withCtx(() => [
                                  _createVNode(_component_VIcon, {
                                    icon: _unref(getPendingRenderSpec)(item).icon,
                                    size: "18"
                                  }, null, 8, ["icon"])
                                ]),
                                _: 2
                              }, 1032, ["color"]),
                              _createElementVNode("div", _hoisted_56, [
                                _createElementVNode("div", _hoisted_57, [
                                  _createElementVNode("span", _hoisted_58, _toDisplayString(item.title), 1),
                                  item.subtitle ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                                    _cache[25] || (_cache[25] = _createTextVNode(_toDisplayString(" "), -1)),
                                    _createElementVNode("span", _hoisted_59, _toDisplayString(item.subtitle), 1)
                                  ], 64)) : _createCommentVNode("", true)
                                ]),
                                _createElementVNode("div", _hoisted_60, _toDisplayString(item.reason), 1),
                                _createElementVNode("div", _hoisted_61, [
                                  item.meta ? (_openBlock(), _createElementBlock("span", {
                                    key: 0,
                                    class: _normalizeClass({ "cv-mono": item.metaIsPath })
                                  }, [
                                    (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(_unref(splitBreakablePath)(item.meta), (part, pIdx) => {
                                      return _openBlock(), _createElementBlock(_Fragment, { key: pIdx }, [
                                        _createTextVNode(_toDisplayString(part), 1),
                                        _cache[26] || (_cache[26] = _createElementVNode("wbr", null, null, -1))
                                      ], 64);
                                    }), 128))
                                  ], 2)) : _createCommentVNode("", true),
                                  item.meta && item.timeLabel ? (_openBlock(), _createElementBlock("span", _hoisted_62, " · ")) : _createCommentVNode("", true),
                                  _createElementVNode("span", null, _toDisplayString(item.timeLabel), 1)
                                ])
                              ]),
                              _createElementVNode("div", _hoisted_63, [
                                (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(_unref(getPendingRenderSpec)(item).actions, (action) => {
                                  return _openBlock(), _createBlock(_component_VBtn, {
                                    key: action.id,
                                    color: action.variant === "tonal" ? "primary" : "default",
                                    variant: action.variant === "tonal" ? "tonal" : "text",
                                    size: "small",
                                    loading: _unref(busyIds).includes(item.id),
                                    disabled: _unref(busyIds).includes(item.id),
                                    onClick: ($event) => handlePendingAction(item, action.id)
                                  }, {
                                    default: _withCtx(() => [
                                      _createTextVNode(_toDisplayString(action.label), 1)
                                    ]),
                                    _: 2
                                  }, 1032, ["color", "variant", "loading", "disabled", "onClick"]);
                                }), 128))
                              ])
                            ], 2)
                          ], 64);
                        }), 128)),
                        hiddenWaitingCount.value > 0 || showAllWaiting.value ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                          _createVNode(_component_VDivider),
                          _createElementVNode("div", _hoisted_64, [
                            _createVNode(_component_VBtn, {
                              color: "default",
                              variant: "text",
                              size: "small",
                              block: "",
                              onClick: _cache[6] || (_cache[6] = ($event) => showAllWaiting.value = !showAllWaiting.value)
                            }, {
                              default: _withCtx(() => [
                                _createTextVNode(_toDisplayString(showAllWaiting.value ? "收起到前 10 项" : `展开其余 ${hiddenWaitingCount.value} 项`) + " ", 1),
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
                      ])
                    ], 2)
                  ])
                ]),
                _: 1
              }, 8, ["variant", "class"])) : _createCommentVNode("", true)
            ])) : _createCommentVNode("", true),
            _unref(snapshot).connection.connected || filteredActivities.value.length > 0 ? (_openBlock(), _createElementBlock("section", {
              key: 1,
              class: "cv-section cv-area-activities",
              "aria-label": activitiesHeading.value
            }, [
              _createElementVNode("div", _hoisted_66, [
                _createElementVNode("h2", _hoisted_67, _toDisplayString(activitiesHeading.value), 1),
                groupedActivities.value.length > 0 ? (_openBlock(), _createElementBlock("span", _hoisted_68, " 有明细的条目可点开查看 ")) : _createCommentVNode("", true)
              ]),
              groupedActivities.value.length === 0 ? (_openBlock(), _createBlock(_component_VCard, {
                key: 0,
                variant: cardVariant.value,
                class: _normalizeClass(cardClass.value)
              }, {
                default: _withCtx(() => [
                  _createElementVNode("div", _hoisted_69, [
                    _createVNode(_component_VIcon, {
                      icon: "mdi-history",
                      size: "24",
                      class: "mb-2"
                    }),
                    _createElementVNode("div", _hoisted_70, _toDisplayString(props.hideNewArrivals ? "最近还没有联动清理、释放本地或补订阅记录。" : "最近还没有入库、清理或释放记录。"), 1)
                  ])
                ]),
                _: 1
              }, 8, ["variant", "class"])) : (_openBlock(), _createElementBlock("div", _hoisted_71, [
                (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(groupedActivities.value, (group) => {
                  return _openBlock(), _createElementBlock("div", {
                    key: group.day,
                    class: "cv-day-group"
                  }, [
                    _createElementVNode("div", _hoisted_72, [
                      _createElementVNode("span", _hoisted_73, _toDisplayString(group.day), 1)
                    ]),
                    _createVNode(_component_VCard, {
                      variant: cardVariant.value,
                      class: _normalizeClass(cardClass.value)
                    }, {
                      default: _withCtx(() => [
                        _createElementVNode("div", _hoisted_74, [
                          (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(group.items, (item, idx) => {
                            return _openBlock(), _createElementBlock(_Fragment, {
                              key: item.id
                            }, [
                              idx > 0 ? (_openBlock(), _createBlock(_component_VDivider, { key: 0 })) : _createCommentVNode("", true),
                              _createElementVNode("div", null, [
                                (_openBlock(), _createBlock(_resolveDynamicComponent(hasActivityDetail(item) ? "button" : "div"), {
                                  type: hasActivityDetail(item) ? "button" : void 0,
                                  class: _normalizeClass(["cv-activity-trigger", { "cv-activity-trigger--static": !hasActivityDetail(item) }]),
                                  "aria-expanded": hasActivityDetail(item) ? isActivityExpanded(item.id) : void 0,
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
                                    _createElementVNode("div", _hoisted_75, [
                                      _createElementVNode("div", _hoisted_76, [
                                        _createElementVNode("span", _hoisted_77, _toDisplayString(formatActivityTitle(item)), 1),
                                        item.year ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                                          _cache[27] || (_cache[27] = _createTextVNode(_toDisplayString(" "), -1)),
                                          _createElementVNode("span", _hoisted_78, _toDisplayString(item.year), 1)
                                        ], 64)) : _createCommentVNode("", true)
                                      ]),
                                      _createElementVNode("div", _hoisted_79, _toDisplayString(item.summary), 1)
                                    ]),
                                    _createElementVNode("div", _hoisted_80, [
                                      _createElementVNode("div", _hoisted_81, [
                                        item.freedLabel ? (_openBlock(), _createElementBlock("span", _hoisted_82, _toDisplayString(item.freedLabel), 1)) : _createCommentVNode("", true),
                                        _createElementVNode("span", _hoisted_83, _toDisplayString(item.timeLabel), 1)
                                      ]),
                                      _createElementVNode("span", _hoisted_84, [
                                        hasActivityDetail(item) ? (_openBlock(), _createBlock(_component_VIcon, {
                                          key: 0,
                                          icon: "mdi-chevron-down",
                                          size: "18",
                                          class: _normalizeClass(["cv-chevron text-medium-emphasis", { "cv-chevron--open": isActivityExpanded(item.id) }])
                                        }, null, 8, ["class"])) : _createCommentVNode("", true)
                                      ])
                                    ])
                                  ]),
                                  _: 2
                                }, 1032, ["type", "class", "aria-expanded", "onClick"])),
                                hasActivityDetail(item) ? (_openBlock(), _createElementBlock("div", {
                                  key: 0,
                                  class: _normalizeClass(["cv-expand-wrap", { "cv-expand-wrap--open": isActivityExpanded(item.id) }])
                                }, [
                                  _createElementVNode("div", _hoisted_85, [
                                    _createVNode(_component_VDivider),
                                    _createElementVNode("div", {
                                      class: _normalizeClass(["cv-activity-detail__inner", { "cv-activity-detail__inner--lg": posterSize.value === "lg" }])
                                    }, [
                                      item.removed.length > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_86, [
                                        _createElementVNode("div", _hoisted_87, _toDisplayString(item.detailHeading || "已清理"), 1),
                                        _createElementVNode("ul", _hoisted_88, [
                                          (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(item.removed, (entry, eIdx) => {
                                            return _openBlock(), _createElementBlock("li", {
                                              key: eIdx,
                                              class: "cv-detail-row"
                                            }, [
                                              _createVNode(_component_VIcon, {
                                                icon: detailIcon(entry.kind),
                                                size: "15",
                                                class: "cv-detail-row__icon text-medium-emphasis"
                                              }, null, 8, ["icon"]),
                                              isPathLikeDetail(entry.kind) || entry.kind === "torrent" ? (_openBlock(), _createElementBlock("span", {
                                                key: 0,
                                                class: _normalizeClass(["cv-detail-row__text", isPathLikeDetail(entry.kind) ? "cv-mono cv-meta" : "cv-desc"])
                                              }, [
                                                (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(_unref(splitBreakablePath)(entry.label), (part, pIdx) => {
                                                  return _openBlock(), _createElementBlock(_Fragment, { key: pIdx }, [
                                                    _createTextVNode(_toDisplayString(part), 1),
                                                    _cache[28] || (_cache[28] = _createElementVNode("wbr", null, null, -1))
                                                  ], 64);
                                                }), 128))
                                              ], 2)) : (_openBlock(), _createElementBlock("span", _hoisted_89, _toDisplayString(entry.label), 1)),
                                              entry.meta ? (_openBlock(), _createElementBlock("span", _hoisted_90, _toDisplayString(entry.meta), 1)) : _createCommentVNode("", true)
                                            ]);
                                          }), 128))
                                        ])
                                      ])) : _createCommentVNode("", true),
                                      item.kept.length > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_91, [
                                        _createElementVNode("div", _hoisted_92, _toDisplayString(item.removed.length === 0 ? "未清理原因" : "已保留与原因"), 1),
                                        _createElementVNode("ul", _hoisted_93, [
                                          (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(item.kept, (entry, kIdx) => {
                                            return _openBlock(), _createElementBlock("li", {
                                              key: kIdx,
                                              class: "cv-detail-row"
                                            }, [
                                              _createVNode(_component_VIcon, {
                                                icon: "mdi-shield-check-outline",
                                                size: "15",
                                                color: "success",
                                                class: "cv-detail-row__icon"
                                              }),
                                              _createElementVNode("div", _hoisted_94, [
                                                _createElementVNode("div", _hoisted_95, [
                                                  (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(_unref(splitBreakablePath)(entry.label), (part, pIdx) => {
                                                    return _openBlock(), _createElementBlock(_Fragment, { key: pIdx }, [
                                                      _createTextVNode(_toDisplayString(part), 1),
                                                      _cache[29] || (_cache[29] = _createElementVNode("wbr", null, null, -1))
                                                    ], 64);
                                                  }), 128))
                                                ]),
                                                entry.reason ? (_openBlock(), _createElementBlock("div", _hoisted_96, _toDisplayString(entry.reason), 1)) : _createCommentVNode("", true)
                                              ])
                                            ]);
                                          }), 128))
                                        ])
                                      ])) : _createCommentVNode("", true)
                                    ], 2)
                                  ])
                                ], 2)) : _createCommentVNode("", true)
                              ])
                            ], 64);
                          }), 128))
                        ])
                      ]),
                      _: 2
                    }, 1032, ["variant", "class"])
                  ]);
                }), 128)),
                hiddenActivityCount.value > 0 || isActivitiesExpanded.value ? (_openBlock(), _createElementBlock("div", _hoisted_97, [
                  hiddenActivityCount.value > 0 ? (_openBlock(), _createBlock(_component_VBtn, {
                    key: 0,
                    color: "default",
                    variant: "tonal",
                    size: "small",
                    onClick: showMoreActivities
                  }, {
                    default: _withCtx(() => [
                      _createTextVNode(" 展开更多动态（还有 " + _toDisplayString(hiddenActivityCount.value) + " 条） ", 1),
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
                    onClick: collapseActivities
                  }, {
                    default: _withCtx(() => [
                      _createTextVNode(" 收起到最近 " + _toDisplayString(ACTIVITY_INITIAL_LIMIT) + " 条 "),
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
            ], 8, _hoisted_65)) : _createCommentVNode("", true)
          ], 2)) : _createCommentVNode("", true)
        ])) : _createCommentVNode("", true)
      ]);
    };
  }
});

const StatusPanel = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-b1f361b9"]]);

export { StatusPanel as S };
