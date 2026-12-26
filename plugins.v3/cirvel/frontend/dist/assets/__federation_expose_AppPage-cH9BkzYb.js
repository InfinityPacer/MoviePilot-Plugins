import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { e as ensureSentencePeriod, a as formatBytes, i as formatLastMessageText, C as CirvelMark, h as CirvelWordmark, k as formatTrimmedNumber, j as copyToClipboard, l as splitBytesValue, _ as _export_sfc, u as useHostBridge, g as createCirvelApi } from './layout-N7zMtpuK.js';
import { f as formatMaskedKey } from './pendingMeta-AGFKJC4v.js';
import { S as SettingsPanel, C as CirvelSaveBar } from './SettingsPanel-C4IN8TJ9.js';
import { S as StatusPanel } from './StatusPanel-BRoantyd.js';
import { c as createEmptyStatusViewModel } from './useCirvelState-CbBODD4E.js';

const {defineComponent:_defineComponent$1} = await importShared('vue');

const {openBlock:_openBlock$1,createElementBlock:_createElementBlock$1,createCommentVNode:_createCommentVNode$1,Transition:_Transition,withCtx:_withCtx$1,createVNode:_createVNode$1,createElementVNode:_createElementVNode$1,normalizeClass:_normalizeClass$1,toDisplayString:_toDisplayString,Fragment:_Fragment,resolveComponent:_resolveComponent$1,createTextVNode:_createTextVNode$1,renderList:_renderList,createStaticVNode:_createStaticVNode} = await importShared('vue');

const _hoisted_1$1 = {
  class: "cv-stage__bg",
  "aria-hidden": "true"
};
const _hoisted_2$1 = ["src"];
const _hoisted_3$1 = ["src"];
const _hoisted_4$1 = {
  key: 0,
  viewBox: "0 0 64 64",
  class: "cv-stage__emblem",
  "aria-hidden": "true"
};
const _hoisted_5$1 = { class: "cv-stage__brand" };
const _hoisted_6$1 = { class: "cv-stage__bar-right" };
const _hoisted_7$1 = ["aria-label"];
const _hoisted_8$1 = { class: "cv-stage__conn-primary" };
const _hoisted_9$1 = { class: "cv-stage__conn-state" };
const _hoisted_10$1 = ["title"];
const _hoisted_11 = { class: "cv-stage__conn-time cv-hide-sm" };
const _hoisted_12 = {
  key: 1,
  class: "cv-stage__controls"
};
const _hoisted_13 = {
  class: "cv-stage__seg",
  role: "tablist",
  "aria-label": "Cirvel 页面视图"
};
const _hoisted_14 = ["aria-selected"];
const _hoisted_15 = ["aria-selected"];
const _hoisted_16 = {
  href: "https://cirvel.tidewren.com",
  target: "_blank",
  rel: "noopener noreferrer",
  class: "cv-stage__icon-link",
  "aria-label": "打开 Cirvel 教程"
};
const _hoisted_17 = ["disabled"];
const _hoisted_18 = { class: "cv-stage__main" };
const _hoisted_19 = {
  key: 0,
  class: "cv-stage__skeleton",
  "aria-busy": "true",
  "aria-label": "正在读取插件状态"
};
const _hoisted_20 = {
  key: 1,
  class: "cv-stage__copy"
};
const _hoisted_21 = {
  key: 0,
  class: "cv-stage__eyebrow"
};
const _hoisted_22 = { class: "cv-stage__title cv-num" };
const _hoisted_23 = { class: "cv-stage__line-1" };
const _hoisted_24 = {
  key: 1,
  class: "cv-stage__accent"
};
const _hoisted_25 = { class: "cv-stage__line-2" };
const _hoisted_26 = {
  key: 1,
  class: "cv-stage__accent"
};
const _hoisted_27 = { class: "cv-stage__subline cv-num" };
const _hoisted_28 = {
  key: 1,
  class: "cv-stage__meta-row"
};
const _hoisted_29 = ["disabled"];
const _hoisted_30 = {
  key: 2,
  class: "cv-stage__meta-row"
};
const _hoisted_31 = { class: "cv-num" };
const _hoisted_32 = {
  key: 0,
  class: "cv-stage__lower",
  "aria-label": "最近入库影片"
};
const _hoisted_33 = {
  key: 0,
  class: "cv-solo-bar"
};
const _hoisted_34 = { class: "cv-solo-bar__left" };
const _hoisted_35 = { class: "cv-solo-bar__title" };
const _hoisted_36 = {
  key: 0,
  class: "cv-solo-bar__year cv-num"
};
const _hoisted_37 = {
  key: 1,
  class: "cv-solo-bar__badge cv-num"
};
const _hoisted_38 = { class: "cv-solo-bar__right" };
const _hoisted_39 = { class: "cv-solo-bar__spec" };
const _hoisted_40 = { class: "cv-solo-bar__time cv-num" };
const _hoisted_41 = { class: "cv-stage__strip-head" };
const _hoisted_42 = {
  key: 0,
  class: "cv-stage__strip-nav cv-hide-xs"
};
const _hoisted_43 = ["disabled"];
const _hoisted_44 = ["disabled"];
const _hoisted_45 = ["aria-pressed", "onMouseenter", "onFocus", "onClick"];
const _hoisted_46 = { class: "cv-arrival-card__media" };
const _hoisted_47 = ["src", "alt", "onError"];
const _hoisted_48 = {
  key: 1,
  class: "cv-arrival-card__empty",
  "aria-hidden": "true"
};
const _hoisted_49 = {
  key: 2,
  class: "cv-arrival-card__count cv-num"
};
const _hoisted_50 = { class: "cv-arrival-card__overlay" };
const _hoisted_51 = ["title"];
const _hoisted_52 = {
  key: 0,
  class: "cv-arrival-card__year cv-num"
};
const _hoisted_53 = { class: "cv-arrival-card__spec" };
const _hoisted_54 = {
  key: 1,
  class: "cv-stage__lower",
  "aria-label": "连接 Cirvel 三步引导"
};
const _hoisted_55 = { class: "cv-onboard-grid" };
const _hoisted_56 = { class: "cv-onboard-card" };
const _hoisted_57 = { class: "cv-onboard-key" };
const _hoisted_58 = { class: "cv-mono cv-onboard-key__val" };
const _hoisted_59 = { class: "cv-onboard-key__actions" };
const _hoisted_60 = ["disabled"];
const _hoisted_61 = { class: "cv-onboard-card" };
const _hoisted_62 = {
  key: 0,
  class: "cv-onboard-card__foot"
};
const {computed: computed$1,onBeforeUnmount,onMounted: onMounted$1,ref: ref$1,watch: watch$1} = await importShared('vue');
const _sfc_main$1 = /* @__PURE__ */ _defineComponent$1({
  __name: "CirvelHeroStage",
  props: {
    activeTab: {},
    enabled: { type: Boolean, default: true },
    connected: { type: Boolean },
    lastMessageRelative: { default: void 0 },
    serverName: { default: void 0 },
    pluginKey: { default: "" },
    stats: {},
    newArrivals: {},
    pendingDecisionCount: {},
    showSettingsEntry: { type: Boolean, default: true },
    hideHeaderControls: { type: Boolean, default: false },
    loading: { type: Boolean, default: false },
    error: { type: Boolean, default: false },
    errorMessage: { default: null },
    refreshing: { type: Boolean, default: false }
  },
  emits: ["update:activeTab", "refresh", "jumpToPending", "openSettings", "copyFailed"],
  setup(__props, { emit: __emit }) {
    const props = __props;
    const emit = __emit;
    const activeArrivalId = ref$1(null);
    const failedStageUrls = ref$1({});
    const failedCardUrls = ref$1({});
    const arrivalTrackRef = ref$1(null);
    const canScrollLeft = ref$1(false);
    const canScrollRight = ref$1(false);
    const entered = ref$1(false);
    const prefersReducedMotion = ref$1(false);
    const revealKey = ref$1(false);
    const keyCopied = ref$1(false);
    let copyTimer;
    const animProgress = ref$1(1);
    let animRaf;
    let hasPlayedIntro = false;
    function runCountUpOnce() {
      if (hasPlayedIntro) {
        animProgress.value = 1;
        return;
      }
      hasPlayedIntro = true;
      if (prefersReducedMotion.value || typeof requestAnimationFrame === "undefined") {
        animProgress.value = 1;
        entered.value = true;
        return;
      }
      entered.value = true;
      animProgress.value = 0;
      const start = performance.now();
      const duration = 520;
      const step = (now) => {
        const t = Math.min(1, (now - start) / duration);
        animProgress.value = 1 - (1 - t) ** 3;
        if (t < 1) {
          animRaf = requestAnimationFrame(step);
        } else {
          animProgress.value = 1;
          animRaf = void 0;
        }
      };
      animRaf = requestAnimationFrame(step);
    }
    onMounted$1(() => {
      if (typeof window !== "undefined" && window.matchMedia) {
        prefersReducedMotion.value = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      }
      if (!props.loading) runCountUpOnce();
      updateTrackScrollState();
      if (typeof window !== "undefined") {
        window.addEventListener("resize", updateTrackScrollState, { passive: true });
      }
    });
    onBeforeUnmount(() => {
      if (animRaf !== void 0) cancelAnimationFrame(animRaf);
      if (copyTimer) clearTimeout(copyTimer);
      if (typeof window !== "undefined") {
        window.removeEventListener("resize", updateTrackScrollState);
      }
    });
    watch$1(
      () => props.loading,
      (loading) => {
        if (!loading) runCountUpOnce();
      }
    );
    const visibleArrivals = computed$1(() => props.newArrivals.slice(0, 12));
    const showArrivalsStrip = computed$1(
      () => props.connected && !props.loading && !props.error && visibleArrivals.value.length > 0
    );
    const isSoloArrival = computed$1(() => showArrivalsStrip.value && visibleArrivals.value.length === 1);
    const showOnboardingStrip = computed$1(() => !props.connected && !props.loading && !props.error);
    const activeArrival = computed$1(() => {
      if (visibleArrivals.value.length === 0) return null;
      if (activeArrivalId.value) {
        const found = visibleArrivals.value.find((item) => item.id === activeArrivalId.value);
        if (found) return found;
      }
      return visibleArrivals.value[0];
    });
    function resolveStageSrc(item) {
      if (!item) return void 0;
      const state = failedStageUrls.value[item.id];
      if (state === "broken") return void 0;
      if (state === "fallback") return item.stageBackdropFallbackUrl;
      return item.stageBackdropUrl || item.stageBackdropFallbackUrl;
    }
    function handleStageImgError(item) {
      if (!item) return;
      const current = failedStageUrls.value[item.id];
      if (!current && item.stageBackdropFallbackUrl && item.stageBackdropFallbackUrl !== item.stageBackdropUrl) {
        failedStageUrls.value = { ...failedStageUrls.value, [item.id]: "fallback" };
      } else {
        failedStageUrls.value = { ...failedStageUrls.value, [item.id]: "broken" };
      }
    }
    function resolveCardSrc(item) {
      const state = failedCardUrls.value[item.id];
      if (state === "broken") return void 0;
      if (state === "fallback") return item.cardBackdropFallbackUrl;
      return item.cardBackdropUrl || item.cardBackdropFallbackUrl;
    }
    function handleCardImgError(item) {
      const current = failedCardUrls.value[item.id];
      if (!current && item.cardBackdropFallbackUrl && item.cardBackdropFallbackUrl !== item.cardBackdropUrl) {
        failedCardUrls.value = { ...failedCardUrls.value, [item.id]: "fallback" };
      } else {
        failedCardUrls.value = { ...failedCardUrls.value, [item.id]: "broken" };
      }
    }
    const activeStageSrc = computed$1(() => resolveStageSrc(activeArrival.value));
    const activeStageKey = computed$1(() => `${activeArrival.value?.id ?? "none"}:${activeStageSrc.value ?? "empty"}`);
    const displayedStageSrc = ref$1(void 0);
    const displayedStageKey = ref$1("none:empty");
    let stageLoadSeq = 0;
    function commitStageBackdrop(src, key) {
      displayedStageSrc.value = src;
      displayedStageKey.value = key;
    }
    function loadStageBackdrop(targetSrc, targetKey, fallbackItem) {
      stageLoadSeq += 1;
      const seq = stageLoadSeq;
      if (!targetSrc) {
        commitStageBackdrop(void 0, "none:empty");
        return;
      }
      if (targetSrc === displayedStageSrc.value) {
        displayedStageKey.value = targetKey;
        return;
      }
      if (typeof Image === "undefined") {
        commitStageBackdrop(targetSrc, targetKey);
        return;
      }
      const loader = new Image();
      const finish = () => {
        if (seq !== stageLoadSeq) return;
        commitStageBackdrop(targetSrc, targetKey);
      };
      loader.onload = () => {
        if (typeof loader.decode === "function") {
          loader.decode().then(finish, finish);
        } else {
          finish();
        }
      };
      loader.onerror = () => {
        if (seq !== stageLoadSeq) return;
        handleStageImgError(fallbackItem);
      };
      loader.src = targetSrc;
      if (loader.complete && loader.naturalWidth > 0) {
        finish();
      }
    }
    watch$1(
      [() => props.connected, () => props.error, activeStageSrc, activeStageKey],
      ([connected, error, src, key]) => {
        if (!connected || error) {
          stageLoadSeq += 1;
          commitStageBackdrop(void 0, "none:empty");
          return;
        }
        loadStageBackdrop(src, key, activeArrival.value);
      },
      { immediate: true }
    );
    const hasStageBackdrop = computed$1(() => props.connected && !props.error && Boolean(displayedStageSrc.value));
    function formatAnimatedBytes(targetBytes) {
      const split = splitBytesValue(targetBytes);
      const current = split.value * animProgress.value;
      const formatted = split.decimals === 0 ? Math.round(current).toString() : animProgress.value < 1 ? current.toFixed(split.decimals) : formatTrimmedNumber(current, split.decimals);
      return `${formatted} ${split.unit}`;
    }
    function formatAnimatedInt(target) {
      return String(Math.round(target * animProgress.value));
    }
    const headline = computed$1(() => {
      if (props.error) {
        return {
          eyebrow: "连接中断",
          line1: { prefix: "暂时连不上插件" },
          line2: { prefix: "刷新后再试一次" }
        };
      }
      if (!props.connected) {
        return {
          eyebrow: "首次连接",
          line1: { prefix: "连上 ", accent: "Cirvel" },
          line2: { prefix: "入库与删片自动同步" }
        };
      }
      const { weekAddedTitles, weekFreedBytes, totalFreedBytes } = props.stats;
      const hasAdded = weekAddedTitles > 0;
      const hasWeekFreed = weekFreedBytes > 0;
      const hasTotalFreed = totalFreedBytes > 0;
      if (hasAdded && hasWeekFreed) {
        return {
          line1: { prefix: "新增 ", accent: formatAnimatedInt(weekAddedTitles), suffix: " 部影片" },
          line2: { prefix: "腾出 ", accent: formatAnimatedBytes(weekFreedBytes) }
        };
      }
      if (hasAdded) {
        return {
          line1: { prefix: "新增 ", accent: formatAnimatedInt(weekAddedTitles), suffix: " 部影片" },
          line2: { prefix: "Plex 里随时能看" }
        };
      }
      if (hasWeekFreed) {
        return {
          line1: { prefix: "本地更轻了" },
          line2: { prefix: "腾出 ", accent: formatAnimatedBytes(weekFreedBytes) }
        };
      }
      if (hasTotalFreed) {
        return {
          line1: { prefix: "媒体库一切就绪" },
          line2: { prefix: "累计腾出 ", accent: formatAnimatedBytes(totalFreedBytes) }
        };
      }
      return {
        line1: { prefix: "媒体库一切就绪" },
        line2: { prefix: "有新片会出现在这里" }
      };
    });
    const statsSubline = computed$1(() => {
      if (props.error) {
        return ensureSentencePeriod(props.errorMessage || "插件服务可能正在重启，或者网络连接暂时中断");
      }
      if (!props.connected) {
        return "完成下面三步，Plex 里的入库与删片就会自动同步到这里。";
      }
      if (props.stats.totalFreedBytes > 0) {
        return `近 7 天 · 累计已腾出 ${formatBytes(props.stats.totalFreedBytes)}`;
      }
      return "近 7 天";
    });
    const connectionHintText = computed$1(() => formatLastMessageText(props.lastMessageRelative));
    const displayPluginKey = computed$1(() => {
      if (!props.pluginKey) return "启用插件后自动生成密钥";
      return formatMaskedKey(props.pluginKey, revealKey.value);
    });
    function selectArrival(id) {
      activeArrivalId.value = id;
    }
    function arrivalEmptyIcon(item) {
      if (item.itemCount && item.itemCount > 1) return "mdi-filmstrip-box-multiple";
      return item.mediaType === "tv" ? "mdi-television-classic" : "mdi-filmstrip";
    }
    function arrivalBadgeText(item) {
      if (item.itemCount && item.itemCount > 1) return `${item.itemCount} 部`;
      if (item.mediaType === "tv") return "剧集";
      return null;
    }
    function updateTrackScrollState() {
      const el = arrivalTrackRef.value;
      if (!el) {
        canScrollLeft.value = false;
        canScrollRight.value = false;
        return;
      }
      canScrollLeft.value = el.scrollLeft > 4;
      canScrollRight.value = el.scrollLeft + el.clientWidth < el.scrollWidth - 4;
    }
    function scrollArrivals(direction) {
      const el = arrivalTrackRef.value;
      if (!el) return;
      const delta = Math.max(260, Math.round(el.clientWidth * 0.72)) * direction;
      el.scrollBy({ left: delta, behavior: prefersReducedMotion.value ? "auto" : "smooth" });
    }
    async function handleCopyKey() {
      if (!props.pluginKey) return;
      const ok = await copyToClipboard(props.pluginKey);
      if (!ok) {
        emit("copyFailed");
        return;
      }
      keyCopied.value = true;
      if (copyTimer) clearTimeout(copyTimer);
      copyTimer = setTimeout(() => {
        keyCopied.value = false;
      }, 1800);
    }
    watch$1(
      visibleArrivals,
      () => {
        setTimeout(updateTrackScrollState, 50);
      },
      { flush: "post" }
    );
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent$1("VIcon");
      return _openBlock$1(), _createElementBlock$1("section", {
        class: _normalizeClass$1(["cv-hero-wrap", { "cv-hero-wrap--entered": entered.value }]),
        "aria-label": "Cirvel 首屏舞台"
      }, [
        _createElementVNode$1("div", {
          class: _normalizeClass$1(["cv-stage", {
            "cv-stage--has-backdrop": hasStageBackdrop.value,
            "cv-stage--with-strip": showArrivalsStrip.value || showOnboardingStrip.value
          }])
        }, [
          _createElementVNode$1("div", _hoisted_1$1, [
            _createVNode$1(_Transition, { name: "cv-backdrop-fade" }, {
              default: _withCtx$1(() => [
                hasStageBackdrop.value ? (_openBlock$1(), _createElementBlock$1("img", {
                  key: `amb:${displayedStageKey.value}`,
                  src: displayedStageSrc.value,
                  alt: "",
                  class: "cv-stage__ambient"
                }, null, 8, _hoisted_2$1)) : _createCommentVNode$1("", true)
              ]),
              _: 1
            }),
            _createVNode$1(_Transition, { name: "cv-backdrop-fade" }, {
              default: _withCtx$1(() => [
                hasStageBackdrop.value ? (_openBlock$1(), _createElementBlock$1("img", {
                  key: `fg:${displayedStageKey.value}`,
                  src: displayedStageSrc.value,
                  alt: "",
                  class: "cv-stage__backdrop",
                  onError: _cache[0] || (_cache[0] = ($event) => handleStageImgError(activeArrival.value))
                }, null, 40, _hoisted_3$1)) : _createCommentVNode$1("", true)
              ]),
              _: 1
            }),
            !hasStageBackdrop.value ? (_openBlock$1(), _createElementBlock$1("svg", _hoisted_4$1, [..._cache[11] || (_cache[11] = [
              _createElementVNode$1("path", {
                d: "M44 22a14 14 0 1 0 0 20",
                fill: "none",
                stroke: "currentColor",
                "stroke-width": "2.4",
                "stroke-linecap": "round"
              }, null, -1),
              _createElementVNode$1("circle", {
                cx: "46",
                cy: "32",
                r: "2.2",
                fill: "#7fd6c8"
              }, null, -1)
            ])])) : _createCommentVNode$1("", true),
            _cache[12] || (_cache[12] = _createElementVNode$1("div", { class: "cv-stage__scrim" }, null, -1))
          ]),
          _createElementVNode$1("header", {
            class: _normalizeClass$1(["cv-stage__bar", { "cv-stage__bar--minimal": __props.hideHeaderControls }])
          }, [
            _createElementVNode$1("div", _hoisted_5$1, [
              _createVNode$1(CirvelMark, {
                size: 30,
                class: "cv-brand-mark"
              }),
              _createVNode$1(CirvelWordmark, {
                height: 16,
                tone: "light"
              })
            ]),
            _createElementVNode$1("div", _hoisted_6$1, [
              !__props.loading && !__props.error ? (_openBlock$1(), _createElementBlock$1("div", {
                key: 0,
                class: "cv-stage__conn",
                "aria-label": !__props.enabled ? "插件未启用" : __props.connected ? "已连接 Cirvel" : "等待连接"
              }, [
                _createElementVNode$1("span", _hoisted_8$1, [
                  _createElementVNode$1("span", {
                    class: _normalizeClass$1(["cv-stage__conn-dot", {
                      "cv-stage__conn-dot--disabled": !__props.enabled,
                      "cv-stage__conn-dot--idle": __props.enabled && !__props.connected
                    }]),
                    "aria-hidden": "true"
                  }, null, 2),
                  _createElementVNode$1("span", _hoisted_9$1, _toDisplayString(!__props.enabled ? "插件未启用" : __props.connected ? "已连接" : "未连接"), 1)
                ]),
                !__props.enabled && __props.showSettingsEntry ? (_openBlock$1(), _createElementBlock$1(_Fragment, { key: 0 }, [
                  _cache[13] || (_cache[13] = _createElementVNode$1("span", {
                    class: "cv-stage__conn-sep",
                    "aria-hidden": "true"
                  }, "·", -1)),
                  _createElementVNode$1("button", {
                    type: "button",
                    class: "cv-stage__conn-action",
                    onClick: _cache[1] || (_cache[1] = ($event) => emit("openSettings"))
                  }, "去设置")
                ], 64)) : __props.enabled && __props.connected && __props.serverName ? (_openBlock$1(), _createElementBlock$1(_Fragment, { key: 1 }, [
                  _cache[14] || (_cache[14] = _createElementVNode$1("span", {
                    class: "cv-stage__conn-sep",
                    "aria-hidden": "true"
                  }, "·", -1)),
                  _createElementVNode$1("span", {
                    class: "cv-stage__conn-server",
                    title: __props.serverName
                  }, _toDisplayString(__props.serverName), 9, _hoisted_10$1)
                ], 64)) : _createCommentVNode$1("", true),
                __props.enabled && __props.connected && connectionHintText.value ? (_openBlock$1(), _createElementBlock$1(_Fragment, { key: 2 }, [
                  _cache[15] || (_cache[15] = _createElementVNode$1("span", {
                    class: "cv-stage__conn-sep cv-hide-sm",
                    "aria-hidden": "true"
                  }, "·", -1)),
                  _createElementVNode$1("span", _hoisted_11, _toDisplayString(connectionHintText.value), 1)
                ], 64)) : _createCommentVNode$1("", true)
              ], 8, _hoisted_7$1)) : _createCommentVNode$1("", true),
              !__props.hideHeaderControls ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_12, [
                _createElementVNode$1("div", _hoisted_13, [
                  _createElementVNode$1("button", {
                    type: "button",
                    role: "tab",
                    class: _normalizeClass$1(["cv-stage__seg-btn", { "cv-stage__seg-btn--active": __props.activeTab === "status" }]),
                    "aria-selected": __props.activeTab === "status",
                    onClick: _cache[2] || (_cache[2] = ($event) => emit("update:activeTab", "status"))
                  }, " 状态 ", 10, _hoisted_14),
                  _createElementVNode$1("button", {
                    type: "button",
                    role: "tab",
                    class: _normalizeClass$1(["cv-stage__seg-btn", { "cv-stage__seg-btn--active": __props.activeTab === "settings" }]),
                    "aria-selected": __props.activeTab === "settings",
                    onClick: _cache[3] || (_cache[3] = ($event) => emit("update:activeTab", "settings"))
                  }, " 设置 ", 10, _hoisted_15)
                ]),
                _createElementVNode$1("a", _hoisted_16, [
                  _createVNode$1(_component_VIcon, {
                    icon: "mdi-book-open-page-variant-outline",
                    size: "16"
                  }),
                  _cache[16] || (_cache[16] = _createElementVNode$1("span", { class: "cv-hide-xs" }, "教程", -1))
                ]),
                _createElementVNode$1("button", {
                  type: "button",
                  class: "cv-stage__icon-btn",
                  "aria-label": "刷新状态",
                  disabled: __props.refreshing,
                  onClick: _cache[4] || (_cache[4] = ($event) => emit("refresh"))
                }, [
                  _createVNode$1(_component_VIcon, {
                    icon: "mdi-refresh",
                    size: "18",
                    class: _normalizeClass$1({ "cv-spin": __props.refreshing })
                  }, null, 8, ["class"])
                ], 8, _hoisted_17)
              ])) : _createCommentVNode$1("", true)
            ])
          ], 2),
          _createElementVNode$1("div", _hoisted_18, [
            __props.loading ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_19, [..._cache[17] || (_cache[17] = [
              _createElementVNode$1("div", { class: "cv-skel-bar cv-skel-bar--h1" }, null, -1),
              _createElementVNode$1("div", { class: "cv-skel-bar cv-skel-bar--h2" }, null, -1),
              _createElementVNode$1("div", { class: "cv-skel-bar cv-skel-bar--sub" }, null, -1)
            ])])) : (_openBlock$1(), _createElementBlock$1("div", _hoisted_20, [
              headline.value.eyebrow ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_21, _toDisplayString(headline.value.eyebrow), 1)) : _createCommentVNode$1("", true),
              _createElementVNode$1("h1", _hoisted_22, [
                _createElementVNode$1("span", _hoisted_23, [
                  headline.value.line1.prefix ? (_openBlock$1(), _createElementBlock$1(_Fragment, { key: 0 }, [
                    _createTextVNode$1(_toDisplayString(headline.value.line1.prefix), 1)
                  ], 64)) : _createCommentVNode$1("", true),
                  headline.value.line1.accent ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_24, _toDisplayString(headline.value.line1.accent), 1)) : _createCommentVNode$1("", true),
                  headline.value.line1.suffix ? (_openBlock$1(), _createElementBlock$1(_Fragment, { key: 2 }, [
                    _createTextVNode$1(_toDisplayString(headline.value.line1.suffix), 1)
                  ], 64)) : _createCommentVNode$1("", true)
                ]),
                _cache[18] || (_cache[18] = _createElementVNode$1("br", null, null, -1)),
                _createElementVNode$1("span", _hoisted_25, [
                  headline.value.line2.prefix ? (_openBlock$1(), _createElementBlock$1(_Fragment, { key: 0 }, [
                    _createTextVNode$1(_toDisplayString(headline.value.line2.prefix), 1)
                  ], 64)) : _createCommentVNode$1("", true),
                  headline.value.line2.accent ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_26, _toDisplayString(headline.value.line2.accent), 1)) : _createCommentVNode$1("", true),
                  headline.value.line2.suffix ? (_openBlock$1(), _createElementBlock$1(_Fragment, { key: 2 }, [
                    _createTextVNode$1(_toDisplayString(headline.value.line2.suffix), 1)
                  ], 64)) : _createCommentVNode$1("", true)
                ])
              ]),
              _createElementVNode$1("p", _hoisted_27, _toDisplayString(statsSubline.value), 1),
              __props.error ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_28, [
                _createElementVNode$1("button", {
                  type: "button",
                  class: "cv-stage__retry-pill",
                  disabled: __props.refreshing,
                  onClick: _cache[5] || (_cache[5] = ($event) => emit("refresh"))
                }, [
                  _createVNode$1(_component_VIcon, {
                    icon: "mdi-refresh",
                    size: "16",
                    class: _normalizeClass$1({ "cv-spin": __props.refreshing })
                  }, null, 8, ["class"]),
                  _cache[19] || (_cache[19] = _createElementVNode$1("span", null, "重新加载", -1))
                ], 8, _hoisted_29)
              ])) : __props.connected && __props.pendingDecisionCount > 0 ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_30, [
                _createElementVNode$1("button", {
                  type: "button",
                  class: "cv-stage__pending-pill",
                  onClick: _cache[6] || (_cache[6] = ($event) => emit("jumpToPending"))
                }, [
                  _cache[20] || (_cache[20] = _createElementVNode$1("span", {
                    class: "cv-stage__pending-dot",
                    "aria-hidden": "true"
                  }, null, -1)),
                  _createElementVNode$1("span", _hoisted_31, _toDisplayString(__props.pendingDecisionCount) + " 件事等你决定", 1),
                  _createVNode$1(_component_VIcon, {
                    icon: "mdi-arrow-down",
                    size: "15"
                  })
                ])
              ])) : _createCommentVNode$1("", true)
            ]))
          ]),
          showArrivalsStrip.value ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_32, [
            isSoloArrival.value ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_33, [
              _createElementVNode$1("div", _hoisted_34, [
                _cache[21] || (_cache[21] = _createElementVNode$1("span", { class: "cv-solo-bar__kicker" }, "最近入库", -1)),
                _cache[22] || (_cache[22] = _createElementVNode$1("span", {
                  class: "cv-solo-bar__sep",
                  "aria-hidden": "true"
                }, "·", -1)),
                _createElementVNode$1("span", _hoisted_35, _toDisplayString(visibleArrivals.value[0].title), 1),
                visibleArrivals.value[0].year ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_36, _toDisplayString(visibleArrivals.value[0].year), 1)) : _createCommentVNode$1("", true),
                arrivalBadgeText(visibleArrivals.value[0]) ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_37, _toDisplayString(arrivalBadgeText(visibleArrivals.value[0])), 1)) : _createCommentVNode$1("", true)
              ]),
              _createElementVNode$1("div", _hoisted_38, [
                _createElementVNode$1("span", _hoisted_39, _toDisplayString(visibleArrivals.value[0].specLabel), 1),
                _cache[23] || (_cache[23] = _createElementVNode$1("span", {
                  class: "cv-solo-bar__sep",
                  "aria-hidden": "true"
                }, "·", -1)),
                _createElementVNode$1("span", _hoisted_40, _toDisplayString(visibleArrivals.value[0].timeLabel), 1)
              ])
            ])) : (_openBlock$1(), _createElementBlock$1(_Fragment, { key: 1 }, [
              _createElementVNode$1("div", _hoisted_41, [
                _cache[24] || (_cache[24] = _createElementVNode$1("span", { class: "cv-stage__strip-label" }, "最近入库", -1)),
                canScrollLeft.value || canScrollRight.value ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_42, [
                  _createElementVNode$1("button", {
                    type: "button",
                    class: "cv-stage__nav-btn",
                    "aria-label": "向左浏览新片",
                    disabled: !canScrollLeft.value,
                    onClick: _cache[7] || (_cache[7] = ($event) => scrollArrivals(-1))
                  }, [
                    _createVNode$1(_component_VIcon, {
                      icon: "mdi-chevron-left",
                      size: "18"
                    })
                  ], 8, _hoisted_43),
                  _createElementVNode$1("button", {
                    type: "button",
                    class: "cv-stage__nav-btn",
                    "aria-label": "向右浏览新片",
                    disabled: !canScrollRight.value,
                    onClick: _cache[8] || (_cache[8] = ($event) => scrollArrivals(1))
                  }, [
                    _createVNode$1(_component_VIcon, {
                      icon: "mdi-chevron-right",
                      size: "18"
                    })
                  ], 8, _hoisted_44)
                ])) : _createCommentVNode$1("", true)
              ]),
              _createElementVNode$1("div", {
                class: _normalizeClass$1(["cv-arrivals-viewport", {
                  "cv-arrivals-viewport--fade-left": canScrollLeft.value,
                  "cv-arrivals-viewport--fade-right": canScrollRight.value
                }])
              }, [
                _createElementVNode$1("div", {
                  ref_key: "arrivalTrackRef",
                  ref: arrivalTrackRef,
                  class: _normalizeClass$1(["cv-arrivals-track", { "cv-arrivals-track--pair": visibleArrivals.value.length === 2 }]),
                  onScrollPassive: updateTrackScrollState
                }, [
                  (_openBlock$1(true), _createElementBlock$1(_Fragment, null, _renderList(visibleArrivals.value, (item) => {
                    return _openBlock$1(), _createElementBlock$1("button", {
                      key: item.id,
                      type: "button",
                      class: _normalizeClass$1(["cv-arrival-card", { "cv-arrival-card--active": activeArrival.value?.id === item.id }]),
                      "aria-pressed": activeArrival.value?.id === item.id,
                      onMouseenter: ($event) => selectArrival(item.id),
                      onFocus: ($event) => selectArrival(item.id),
                      onClick: ($event) => selectArrival(item.id)
                    }, [
                      _createElementVNode$1("div", _hoisted_46, [
                        resolveCardSrc(item) ? (_openBlock$1(), _createElementBlock$1("img", {
                          key: 0,
                          src: resolveCardSrc(item),
                          alt: item.title,
                          class: "cv-arrival-card__img",
                          loading: "lazy",
                          onError: ($event) => handleCardImgError(item)
                        }, null, 40, _hoisted_47)) : (_openBlock$1(), _createElementBlock$1("div", _hoisted_48, [
                          _createVNode$1(_component_VIcon, {
                            icon: arrivalEmptyIcon(item),
                            size: "28"
                          }, null, 8, ["icon"])
                        ])),
                        arrivalBadgeText(item) ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_49, _toDisplayString(arrivalBadgeText(item)), 1)) : _createCommentVNode$1("", true),
                        _cache[25] || (_cache[25] = _createElementVNode$1("div", {
                          class: "cv-arrival-card__scrim",
                          "aria-hidden": "true"
                        }, null, -1)),
                        _createElementVNode$1("div", _hoisted_50, [
                          _createElementVNode$1("div", {
                            class: "cv-arrival-card__title",
                            title: item.title
                          }, [
                            _createTextVNode$1(_toDisplayString(item.title), 1),
                            item.year ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_52, _toDisplayString(item.year), 1)) : _createCommentVNode$1("", true)
                          ], 8, _hoisted_51),
                          _createElementVNode$1("div", _hoisted_53, _toDisplayString(item.specLabel), 1)
                        ])
                      ])
                    ], 42, _hoisted_45);
                  }), 128))
                ], 34)
              ], 2)
            ], 64))
          ])) : showOnboardingStrip.value ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_54, [
            _cache[32] || (_cache[32] = _createElementVNode$1("div", { class: "cv-stage__strip-head" }, [
              _createElementVNode$1("span", { class: "cv-stage__strip-label" }, "三步完成连接")
            ], -1)),
            _createElementVNode$1("div", _hoisted_55, [
              _createElementVNode$1("div", _hoisted_56, [
                _cache[26] || (_cache[26] = _createElementVNode$1("div", { class: "cv-onboard-card__head" }, [
                  _createElementVNode$1("span", { class: "cv-onboard-num cv-num" }, "1"),
                  _createElementVNode$1("span", { class: "cv-onboard-title" }, "复制插件密钥")
                ], -1)),
                _cache[27] || (_cache[27] = _createElementVNode$1("p", { class: "cv-onboard-desc" }, "启用插件时已自动生成密钥，复制后填进 Cirvel。", -1)),
                _createElementVNode$1("div", _hoisted_57, [
                  _createElementVNode$1("code", _hoisted_58, _toDisplayString(displayPluginKey.value), 1),
                  _createElementVNode$1("div", _hoisted_59, [
                    __props.pluginKey ? (_openBlock$1(), _createElementBlock$1("button", {
                      key: 0,
                      type: "button",
                      class: "cv-onboard-btn cv-onboard-btn--ghost",
                      onClick: _cache[9] || (_cache[9] = ($event) => revealKey.value = !revealKey.value)
                    }, [
                      _createVNode$1(_component_VIcon, {
                        icon: revealKey.value ? "mdi-eye-off-outline" : "mdi-eye-outline",
                        size: "15"
                      }, null, 8, ["icon"]),
                      _createElementVNode$1("span", null, _toDisplayString(revealKey.value ? "隐藏" : "显示"), 1)
                    ])) : _createCommentVNode$1("", true),
                    _createElementVNode$1("button", {
                      type: "button",
                      class: "cv-onboard-btn cv-onboard-btn--primary",
                      disabled: !__props.pluginKey,
                      onClick: handleCopyKey
                    }, [
                      _createVNode$1(_component_VIcon, {
                        icon: keyCopied.value ? "mdi-check" : "mdi-content-copy",
                        size: "14"
                      }, null, 8, ["icon"]),
                      _createElementVNode$1("span", null, _toDisplayString(keyCopied.value ? "已复制" : "复制"), 1)
                    ], 8, _hoisted_60)
                  ])
                ])
              ]),
              _cache[31] || (_cache[31] = _createStaticVNode('<div class="cv-onboard-card" data-v-2819c058><div class="cv-onboard-card__head" data-v-2819c058><span class="cv-onboard-num cv-num" data-v-2819c058>2</span><span class="cv-onboard-title" data-v-2819c058>在 Cirvel 填写地址与密钥</span></div><p class="cv-onboard-desc" data-v-2819c058> 打开 Cirvel 侧栏的集成，进入 MoviePilot 页面，填入 MoviePilot 的访问地址和上面的密钥。 </p></div>', 1)),
              _createElementVNode$1("div", _hoisted_61, [
                _cache[29] || (_cache[29] = _createElementVNode$1("div", { class: "cv-onboard-card__head" }, [
                  _createElementVNode$1("span", { class: "cv-onboard-num cv-num" }, "3"),
                  _createElementVNode$1("span", { class: "cv-onboard-title" }, "测试连接并按需开启功能")
                ], -1)),
                _cache[30] || (_cache[30] = _createElementVNode$1("p", { class: "cv-onboard-desc" }, " 测试连通后这里会自动更新状态，联动清理、删网盘与释放本地默认关闭，没打开前不会删文件。 ", -1)),
                __props.showSettingsEntry ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_62, [
                  _createElementVNode$1("button", {
                    type: "button",
                    class: "cv-onboard-btn cv-onboard-btn--ghost",
                    onClick: _cache[10] || (_cache[10] = ($event) => emit("openSettings"))
                  }, [
                    _cache[28] || (_cache[28] = _createElementVNode$1("span", null, "前往设置", -1)),
                    _createVNode$1(_component_VIcon, {
                      icon: "mdi-chevron-right",
                      size: "16"
                    })
                  ])
                ])) : _createCommentVNode$1("", true)
              ])
            ])
          ])) : _createCommentVNode$1("", true)
        ], 2)
      ], 2);
    };
  }
});

const CirvelHeroStage = /* @__PURE__ */ _export_sfc(_sfc_main$1, [["__scopeId", "data-v-2819c058"]]);

const {inject,onActivated,onBeforeMount,onDeactivated,onUnmounted,watch} = await importShared('vue');

function getWindowBridge() {
  return typeof window !== "undefined" ? window : null;
}
function useHostDynamicHeaderTab(options) {
  const injectedRegister = inject("registerDynamicHeaderTab", void 0);
  const injectedUnregister = inject("unregisterDynamicHeaderTab", void 0);
  const resolveRegister = () => injectedRegister ?? getWindowBridge()?.__VUE_INJECT_DYNAMIC_HEADER_TAB__;
  const resolveUnregister = () => injectedUnregister ?? getWindowBridge()?.__VUE_UNINJECT_DYNAMIC_HEADER_TAB__;
  const hasHostHeaderTab = Boolean(resolveRegister());
  const ownerId = `cirvel-header:${globalThis.crypto?.randomUUID?.() ?? `${Date.now()}:${Math.random().toString(36).slice(2)}`}`;
  let active = false;
  let boundRoutePath;
  function publish() {
    if (!active) return;
    const register = resolveRegister();
    if (!register) return;
    const config = {
      ownerId,
      items: options.items,
      modelValue: options.modelValue.value,
      appendButtons: options.appendButtons,
      routePath: boundRoutePath,
      onUpdateModelValue: (next) => {
        void options.onSelectTab(next);
      }
    };
    register(config);
    if (config.routePath) {
      boundRoutePath = config.routePath;
    }
  }
  function registerNow() {
    active = true;
    boundRoutePath = void 0;
    publish();
  }
  function unregisterNow() {
    active = false;
    const unregister = resolveUnregister();
    unregister?.(boundRoutePath, ownerId);
  }
  watch(options.modelValue, () => {
    publish();
  });
  onBeforeMount(registerNow);
  onActivated(registerNow);
  onDeactivated(unregisterNow);
  onUnmounted(unregisterNow);
  return {
    hasHostHeaderTab,
    syncHeaderTab: publish
  };
}

const {defineComponent:_defineComponent} = await importShared('vue');

const {unref:_unref,createVNode:_createVNode,createElementVNode:_createElementVNode,openBlock:_openBlock,createElementBlock:_createElementBlock,createCommentVNode:_createCommentVNode,resolveComponent:_resolveComponent,createTextVNode:_createTextVNode,withCtx:_withCtx,normalizeClass:_normalizeClass} = await importShared('vue');

const _hoisted_1 = { class: "cv-app-page" };
const _hoisted_2 = {
  key: 0,
  class: "cv-app-page__full"
};
const _hoisted_3 = { class: "cv-app-lower" };
const _hoisted_4 = {
  key: 1,
  class: "cv-app-page__settings"
};
const _hoisted_5 = {
  key: 0,
  class: "cv-settings-fallback"
};
const _hoisted_6 = { class: "cv-settings-head" };
const _hoisted_7 = { class: "cv-settings-head__left" };
const _hoisted_8 = { class: "cv-settings-head__brand" };
const _hoisted_9 = {
  class: "cv-settings-seg",
  role: "tablist",
  "aria-label": "Cirvel 页面视图"
};
const _hoisted_10 = { class: "cv-settings-head__actions" };
const {computed,onMounted,ref} = await importShared('vue');
const _sfc_main = /* @__PURE__ */ _defineComponent({
  __name: "AppPage",
  props: {
    api: { default: () => ({}) },
    hostSdk: { default: null },
    navKey: { default: "main" },
    pluginId: { default: "Cirvel" },
    sourcePluginId: { default: "" },
    nativeSubscribe: { type: [Function, null], default: null }
  },
  emits: ["action"],
  setup(__props, { emit: __emit }) {
    const props = __props;
    const emit = __emit;
    const bridge = useHostBridge(props);
    const cirvelApi = createCirvelApi(bridge.getApi, bridge.getPluginId);
    const activeTab = ref("status");
    const statusRef = ref(null);
    const settingsRef = ref(null);
    const loadedConfig = ref(null);
    const loadingConfig = ref(false);
    const saveBarState = ref({
      dirtyCount: 0,
      saving: false,
      blockedReason: null,
      saveError: null
    });
    const heroSnapshot = computed(() => statusRef.value?.snapshot ?? createEmptyStatusViewModel());
    const heroPendingCount = computed(() => statusRef.value?.activeDecisionCount ?? 0);
    const heroLoading = computed(() => statusRef.value?.isLoading ?? true);
    const heroError = computed(() => statusRef.value?.isError ?? false);
    const heroErrorMessage = computed(() => statusRef.value?.errorMessage ?? null);
    function openDocs() {
      if (typeof window !== "undefined") {
        window.open("https://cirvel.tidewren.com", "_blank", "noopener,noreferrer");
      }
    }
    const { hasHostHeaderTab, syncHeaderTab } = useHostDynamicHeaderTab({
      items: [
        { title: "状态", tab: "status", icon: "mdi-pulse" },
        { title: "设置", tab: "settings", icon: "mdi-cog-outline" }
      ],
      modelValue: activeTab,
      appendButtons: [
        {
          title: "刷新状态",
          icon: "mdi-refresh",
          variant: "text",
          show: computed(() => activeTab.value === "status"),
          loading: computed(() => Boolean(statusRef.value?.refreshing)),
          action: () => {
            statusRef.value?.refresh();
          }
        },
        {
          title: "Cirvel 教程",
          icon: "mdi-book-open-page-variant-outline",
          variant: "text",
          action: openDocs
        }
      ],
      onSelectTab: (next) => switchTab(next)
    });
    async function loadPluginConfig() {
      loadingConfig.value = true;
      try {
        const res = await cirvelApi.getPluginConfig();
        if (res.ok && res.data) {
          loadedConfig.value = res.data;
        }
      } finally {
        loadingConfig.value = false;
      }
    }
    async function switchTab(next) {
      if (next === activeTab.value) return;
      if (activeTab.value === "settings" && saveBarState.value.dirtyCount > 0) {
        const canLeave = await settingsRef.value?.confirmLeaveIfDirty() ?? true;
        if (!canLeave) {
          syncHeaderTab();
          return;
        }
      }
      activeTab.value = next;
      if (next === "settings") {
        void loadPluginConfig();
      } else {
        saveBarState.value = { dirtyCount: 0, saving: false, blockedReason: null, saveError: null };
      }
    }
    function handleConfigSaved(payload) {
      loadedConfig.value = { ...payload };
      emit("action");
    }
    function handleCopyFailed() {
      bridge.getToast()?.error?.("未能访问剪贴板，请显示后手动复制");
    }
    function scrollToPendingSection() {
      if (typeof document === "undefined" || typeof window === "undefined") return;
      const target = document.getElementById("cv-pending-anchor");
      if (!target) return;
      const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
      const top = Math.max(0, window.scrollY + target.getBoundingClientRect().top - 108);
      window.scrollTo({ top, behavior: reduced ? "auto" : "smooth" });
    }
    onMounted(() => {
      void loadPluginConfig();
    });
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent("VIcon");
      const _component_VBtn = _resolveComponent("VBtn");
      return _openBlock(), _createElementBlock("section", _hoisted_1, [
        activeTab.value === "status" ? (_openBlock(), _createElementBlock("div", _hoisted_2, [
          _createVNode(CirvelHeroStage, {
            "active-tab": activeTab.value,
            enabled: heroSnapshot.value.enabled,
            connected: heroSnapshot.value.connection.connected,
            "last-message-relative": heroSnapshot.value.connection.lastMessageRelative,
            "server-name": heroSnapshot.value.connection.serverName,
            "plugin-key": heroSnapshot.value.connection.pluginKey,
            stats: heroSnapshot.value.stats,
            "new-arrivals": heroSnapshot.value.newArrivals,
            "pending-decision-count": heroPendingCount.value,
            "show-settings-entry": true,
            "hide-header-controls": _unref(hasHostHeaderTab),
            loading: heroLoading.value,
            error: heroError.value,
            "error-message": heroErrorMessage.value,
            refreshing: Boolean(statusRef.value?.refreshing),
            "onUpdate:activeTab": switchTab,
            onRefresh: _cache[0] || (_cache[0] = ($event) => statusRef.value?.refresh()),
            onJumpToPending: scrollToPendingSection,
            onOpenSettings: _cache[1] || (_cache[1] = ($event) => switchTab("settings")),
            onCopyFailed: handleCopyFailed
          }, null, 8, ["active-tab", "enabled", "connected", "last-message-relative", "server-name", "plugin-key", "stats", "new-arrivals", "pending-decision-count", "hide-header-controls", "loading", "error", "error-message", "refreshing"]),
          _createElementVNode("div", _hoisted_3, [
            _createVNode(StatusPanel, {
              ref_key: "statusRef",
              ref: statusRef,
              api: props.api,
              "host-sdk": props.hostSdk,
              "plugin-id": props.pluginId,
              "show-settings-entry": true,
              "two-column": "",
              "hide-new-arrivals": "",
              "hide-onboarding": "",
              "hide-error-state": "",
              onOpenSettings: _cache[2] || (_cache[2] = ($event) => switchTab("settings")),
              onRefreshed: _cache[3] || (_cache[3] = ($event) => emit("action"))
            }, null, 8, ["api", "host-sdk", "plugin-id"])
          ])
        ])) : (_openBlock(), _createElementBlock("div", _hoisted_4, [
          !_unref(hasHostHeaderTab) ? (_openBlock(), _createElementBlock("header", _hoisted_5, [
            _createElementVNode("div", _hoisted_6, [
              _createElementVNode("div", _hoisted_7, [
                _createElementVNode("div", _hoisted_8, [
                  _createVNode(CirvelMark, { size: 30 }),
                  _createVNode(CirvelWordmark, { height: 16 })
                ]),
                _createElementVNode("div", _hoisted_9, [
                  _createElementVNode("button", {
                    type: "button",
                    role: "tab",
                    class: "cv-settings-seg__btn",
                    "aria-selected": false,
                    onClick: _cache[4] || (_cache[4] = ($event) => switchTab("status"))
                  }, " 状态 "),
                  _createElementVNode("button", {
                    type: "button",
                    role: "tab",
                    class: "cv-settings-seg__btn cv-settings-seg__btn--active",
                    "aria-selected": true,
                    onClick: _cache[5] || (_cache[5] = ($event) => switchTab("settings"))
                  }, " 设置 ")
                ])
              ]),
              _createElementVNode("div", _hoisted_10, [
                _createVNode(_component_VBtn, {
                  color: "default",
                  href: "https://cirvel.tidewren.com",
                  rel: "noopener noreferrer",
                  size: "small",
                  target: "_blank",
                  variant: "text",
                  class: "cv-docs-link"
                }, {
                  default: _withCtx(() => [
                    _createVNode(_component_VIcon, {
                      icon: "mdi-book-open-page-variant-outline",
                      size: "16",
                      start: ""
                    }),
                    _cache[9] || (_cache[9] = _createTextVNode(" 教程 ", -1))
                  ]),
                  _: 1
                })
              ])
            ])
          ])) : _createCommentVNode("", true),
          _createElementVNode("div", {
            class: _normalizeClass(["cv-app-body", { "cv-app-body--flush": _unref(hasHostHeaderTab) }])
          }, [
            _createVNode(SettingsPanel, {
              ref_key: "settingsRef",
              ref: settingsRef,
              "initial-config": loadedConfig.value,
              api: props.api,
              "host-sdk": props.hostSdk,
              "plugin-id": props.pluginId,
              loading: loadingConfig.value,
              onSaved: handleConfigSaved,
              "onUpdate:saveState": _cache[6] || (_cache[6] = ($event) => saveBarState.value = $event)
            }, null, 8, ["initial-config", "api", "host-sdk", "plugin-id", "loading"])
          ], 2),
          _createVNode(CirvelSaveBar, {
            mode: "page",
            "dirty-count": saveBarState.value.dirtyCount,
            saving: saveBarState.value.saving,
            blocked: saveBarState.value.blockedReason,
            error: saveBarState.value.saveError,
            onSave: _cache[7] || (_cache[7] = ($event) => settingsRef.value?.commitSave()),
            onDiscard: _cache[8] || (_cache[8] = ($event) => settingsRef.value?.discardChanges())
          }, null, 8, ["dirty-count", "saving", "blocked", "error"])
        ]))
      ]);
    };
  }
});

const AppPage = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-8a6fb5cb"]]);

export { AppPage as default };
