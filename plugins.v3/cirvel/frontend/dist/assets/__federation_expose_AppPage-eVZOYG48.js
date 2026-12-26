import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { b as formatBytes, f as formatLastMessageText, C as CirvelMark, a as CirvelWordmark, j as formatTrimmedNumber, k as splitBytesValue, _ as _export_sfc, u as useHostBridge, n as notifyCirvelStatusChanged, d as createCirvelApi } from './layout-CqIp_R-v.js';
import { S as SettingsPanel } from './SettingsPanel-xcTVqwoK.js';
import { S as StatusPanel } from './StatusPanel-DgEwN3Fp.js';
import { c as createEmptyStatusViewModel } from './useCirvelState-DBQMTUBG.js';

const {defineComponent:_defineComponent$1} = await importShared('vue');

const {openBlock:_openBlock$1,createElementBlock:_createElementBlock$1,createCommentVNode:_createCommentVNode$1,Transition:_Transition,withCtx:_withCtx$1,createVNode:_createVNode$1,createElementVNode:_createElementVNode$1,normalizeClass:_normalizeClass,toDisplayString:_toDisplayString,Fragment:_Fragment,resolveComponent:_resolveComponent$1,createTextVNode:_createTextVNode$1,renderList:_renderList} = await importShared('vue');

const _hoisted_1$1 = {
  class: "cv-stage__bg",
  "aria-hidden": "true"
};
const _hoisted_2$1 = ["src"];
const _hoisted_3$1 = { class: "cv-stage__bar" };
const _hoisted_4$1 = { class: "cv-stage__brand-cluster" };
const _hoisted_5$1 = { class: "cv-stage__brand" };
const _hoisted_6$1 = ["aria-label"];
const _hoisted_7$1 = { class: "cv-stage__conn-primary" };
const _hoisted_8$1 = { class: "cv-stage__conn-state" };
const _hoisted_9$1 = ["title"];
const _hoisted_10 = { class: "cv-stage__conn-time cv-hide-sm" };
const _hoisted_11 = { class: "cv-stage__controls" };
const _hoisted_12 = {
  class: "cv-stage__seg",
  role: "tablist",
  "aria-label": "Cirvel 页面视图"
};
const _hoisted_13 = ["aria-selected"];
const _hoisted_14 = ["aria-selected"];
const _hoisted_15 = { class: "cv-stage__actions-right" };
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
const _hoisted_24 = { class: "cv-stage__line-2" };
const _hoisted_25 = { class: "cv-stage__subline cv-num" };
const _hoisted_26 = {
  key: 1,
  class: "cv-stage__meta-row"
};
const _hoisted_27 = { class: "cv-num" };
const _hoisted_28 = {
  key: 0,
  class: "cv-stage__strip-head"
};
const _hoisted_29 = { class: "cv-stage__strip-head-left" };
const _hoisted_30 = { class: "cv-stage__strip-count cv-num" };
const _hoisted_31 = { class: "cv-stage__strip-head-right cv-hide-xs" };
const _hoisted_32 = {
  key: 0,
  class: "cv-stage__now-backdrop"
};
const _hoisted_33 = { class: "cv-stage__now-title" };
const _hoisted_34 = {
  key: 1,
  class: "cv-stage__strip-nav"
};
const _hoisted_35 = ["disabled"];
const _hoisted_36 = ["disabled"];
const _hoisted_37 = {
  key: 0,
  class: "cv-arrivals-shell",
  "aria-label": "最近入库影片"
};
const _hoisted_38 = ["aria-pressed", "onMouseenter", "onFocus", "onClick"];
const _hoisted_39 = { class: "cv-arrival-card__media" };
const _hoisted_40 = ["src", "alt", "onError"];
const _hoisted_41 = {
  key: 1,
  class: "cv-arrival-card__empty",
  "aria-hidden": "true"
};
const _hoisted_42 = {
  key: 2,
  class: "cv-arrival-card__count cv-num"
};
const _hoisted_43 = { class: "cv-arrival-card__overlay" };
const _hoisted_44 = { class: "cv-arrival-card__title" };
const _hoisted_45 = { class: "cv-arrival-card__name" };
const _hoisted_46 = {
  key: 0,
  class: "cv-arrival-card__year cv-num"
};
const _hoisted_47 = { class: "cv-arrival-card__spec" };
const {computed: computed$1,onBeforeUnmount,onMounted: onMounted$1,ref: ref$1,watch} = await importShared('vue');
const _sfc_main$1 = /* @__PURE__ */ _defineComponent$1({
  __name: "CirvelHeroStage",
  props: {
    activeTab: {},
    connected: { type: Boolean },
    lastMessageRelative: { default: void 0 },
    serverName: { default: void 0 },
    stats: {},
    newArrivals: {},
    pendingDecisionCount: {},
    loading: { type: Boolean, default: false },
    error: { type: Boolean, default: false },
    refreshing: { type: Boolean, default: false }
  },
  emits: ["update:activeTab", "refresh", "jumpToPending"],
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
    });
    onBeforeUnmount(() => {
      if (animRaf !== void 0) cancelAnimationFrame(animRaf);
    });
    watch(
      () => props.loading,
      (loading) => {
        if (!loading) runCountUpOnce();
      }
    );
    const visibleArrivals = computed$1(() => props.newArrivals.slice(0, 12));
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
          line1: "暂时连不上插件",
          line2: "刷新后再试一次"
        };
      }
      if (!props.connected) {
        return {
          eyebrow: "首次连接",
          line1: "连上 Cirvel",
          line2: "入库与删片自动同步"
        };
      }
      const { weekAddedTitles, weekFreedBytes, totalFreedBytes } = props.stats;
      const hasAdded = weekAddedTitles > 0;
      const hasWeekFreed = weekFreedBytes > 0;
      const hasTotalFreed = totalFreedBytes > 0;
      if (hasAdded && hasWeekFreed) {
        return {
          line1: `新增 ${formatAnimatedInt(weekAddedTitles)} 部影片`,
          line2: `腾出 ${formatAnimatedBytes(weekFreedBytes)}`
        };
      }
      if (hasAdded) {
        return {
          line1: `新增 ${formatAnimatedInt(weekAddedTitles)} 部影片`,
          line2: "Plex 里随时能看"
        };
      }
      if (hasWeekFreed) {
        return {
          line1: "本地更轻了",
          line2: `腾出 ${formatAnimatedBytes(weekFreedBytes)}`
        };
      }
      if (hasTotalFreed) {
        return {
          line1: "媒体库一切就绪",
          line2: `累计腾出 ${formatAnimatedBytes(totalFreedBytes)}`
        };
      }
      return {
        line1: "媒体库一切就绪",
        line2: "有新片会出现在这里"
      };
    });
    const statsSubline = computed$1(() => {
      if (!props.connected || props.error) {
        return "复制下方密钥填进 Cirvel，Plex 里的入库与删片就会自动同步到这里";
      }
      const parts = ["近 7 天"];
      if (props.stats.totalFreedBytes > 0) {
        parts.push(`累计腾出 ${formatBytes(props.stats.totalFreedBytes)}`);
      }
      if (props.stats.totalCleanedCount > 0) {
        parts.push(`清理 ${props.stats.totalCleanedCount} 次`);
      }
      if (parts.length === 1 && props.lastMessageRelative) {
        parts.push(formatLastMessageText(props.lastMessageRelative));
      }
      return parts.join(" · ");
    });
    const connectionHintText = computed$1(() => formatLastMessageText(props.lastMessageRelative));
    function selectArrival(id) {
      activeArrivalId.value = id;
    }
    function updateTrackScrollState() {
      const el = arrivalTrackRef.value;
      if (!el) return;
      canScrollLeft.value = el.scrollLeft > 4;
      canScrollRight.value = el.scrollLeft + el.clientWidth < el.scrollWidth - 4;
    }
    function scrollArrivals(direction) {
      const el = arrivalTrackRef.value;
      if (!el) return;
      const delta = Math.max(260, Math.round(el.clientWidth * 0.72)) * direction;
      el.scrollBy({ left: delta, behavior: prefersReducedMotion.value ? "auto" : "smooth" });
    }
    watch(
      visibleArrivals,
      () => {
        setTimeout(updateTrackScrollState, 50);
      },
      { flush: "post" }
    );
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent$1("VIcon");
      return _openBlock$1(), _createElementBlock$1("section", {
        class: _normalizeClass(["cv-hero-wrap", { "cv-hero-wrap--entered": entered.value }]),
        "aria-label": "Cirvel 首屏舞台"
      }, [
        _createElementVNode$1("div", {
          class: _normalizeClass(["cv-stage", { "cv-stage--with-strip": __props.connected && visibleArrivals.value.length > 0 }])
        }, [
          _createElementVNode$1("div", _hoisted_1$1, [
            _createVNode$1(_Transition, { name: "cv-backdrop-fade" }, {
              default: _withCtx$1(() => [
                __props.connected && activeStageSrc.value ? (_openBlock$1(), _createElementBlock$1("img", {
                  key: activeStageKey.value,
                  src: activeStageSrc.value,
                  alt: "",
                  class: "cv-stage__backdrop",
                  onError: _cache[0] || (_cache[0] = ($event) => handleStageImgError(activeArrival.value))
                }, null, 40, _hoisted_2$1)) : _createCommentVNode$1("", true)
              ]),
              _: 1
            }),
            _cache[7] || (_cache[7] = _createElementVNode$1("div", { class: "cv-stage__scrim" }, null, -1)),
            _cache[8] || (_cache[8] = _createElementVNode$1("div", { class: "cv-stage__grid" }, null, -1)),
            _cache[9] || (_cache[9] = _createElementVNode$1("div", { class: "cv-stage__glow-primary" }, null, -1)),
            _cache[10] || (_cache[10] = _createElementVNode$1("div", { class: "cv-stage__glow-secondary" }, null, -1))
          ]),
          _createElementVNode$1("header", _hoisted_3$1, [
            _createElementVNode$1("div", _hoisted_4$1, [
              _createElementVNode$1("div", _hoisted_5$1, [
                _createVNode$1(CirvelMark, { size: 34 }),
                _createVNode$1(CirvelWordmark, {
                  height: 18,
                  tone: "light"
                })
              ]),
              !__props.loading && !__props.error ? (_openBlock$1(), _createElementBlock$1("div", {
                key: 0,
                class: "cv-stage__conn",
                "aria-label": __props.connected ? "已连接 Cirvel" : "等待连接"
              }, [
                _createElementVNode$1("span", _hoisted_7$1, [
                  _createElementVNode$1("span", {
                    class: _normalizeClass(["cv-stage__conn-dot", { "cv-stage__conn-dot--idle": !__props.connected }]),
                    "aria-hidden": "true"
                  }, null, 2),
                  _createElementVNode$1("span", _hoisted_8$1, _toDisplayString(__props.connected ? "已连接" : "未连接"), 1)
                ]),
                __props.connected && __props.serverName ? (_openBlock$1(), _createElementBlock$1(_Fragment, { key: 0 }, [
                  _cache[11] || (_cache[11] = _createElementVNode$1("span", {
                    class: "cv-stage__conn-sep",
                    "aria-hidden": "true"
                  }, "·", -1)),
                  _createElementVNode$1("span", {
                    class: "cv-stage__conn-server",
                    title: __props.serverName
                  }, _toDisplayString(__props.serverName), 9, _hoisted_9$1)
                ], 64)) : _createCommentVNode$1("", true),
                __props.connected && connectionHintText.value ? (_openBlock$1(), _createElementBlock$1(_Fragment, { key: 1 }, [
                  _cache[12] || (_cache[12] = _createElementVNode$1("span", {
                    class: "cv-stage__conn-sep cv-hide-sm",
                    "aria-hidden": "true"
                  }, "·", -1)),
                  _createElementVNode$1("span", _hoisted_10, _toDisplayString(connectionHintText.value), 1)
                ], 64)) : _createCommentVNode$1("", true)
              ], 8, _hoisted_6$1)) : _createCommentVNode$1("", true)
            ]),
            _createElementVNode$1("div", _hoisted_11, [
              _createElementVNode$1("div", _hoisted_12, [
                _createElementVNode$1("button", {
                  type: "button",
                  role: "tab",
                  class: _normalizeClass(["cv-stage__seg-btn", { "cv-stage__seg-btn--active": __props.activeTab === "status" }]),
                  "aria-selected": __props.activeTab === "status",
                  onClick: _cache[1] || (_cache[1] = ($event) => emit("update:activeTab", "status"))
                }, " 状态 ", 10, _hoisted_13),
                _createElementVNode$1("button", {
                  type: "button",
                  role: "tab",
                  class: _normalizeClass(["cv-stage__seg-btn", { "cv-stage__seg-btn--active": __props.activeTab === "settings" }]),
                  "aria-selected": __props.activeTab === "settings",
                  onClick: _cache[2] || (_cache[2] = ($event) => emit("update:activeTab", "settings"))
                }, " 设置 ", 10, _hoisted_14)
              ]),
              _createElementVNode$1("div", _hoisted_15, [
                _createElementVNode$1("a", _hoisted_16, [
                  _createVNode$1(_component_VIcon, {
                    icon: "mdi-book-open-page-variant-outline",
                    size: "16"
                  }),
                  _cache[13] || (_cache[13] = _createElementVNode$1("span", { class: "cv-hide-xs" }, "教程", -1))
                ]),
                _createElementVNode$1("button", {
                  type: "button",
                  class: "cv-stage__icon-btn",
                  "aria-label": "刷新状态",
                  disabled: __props.refreshing,
                  onClick: _cache[3] || (_cache[3] = ($event) => emit("refresh"))
                }, [
                  _createVNode$1(_component_VIcon, {
                    icon: "mdi-refresh",
                    size: "18",
                    class: _normalizeClass({ "cv-spin": __props.refreshing })
                  }, null, 8, ["class"])
                ], 8, _hoisted_17)
              ])
            ])
          ]),
          _createElementVNode$1("div", _hoisted_18, [
            __props.loading ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_19, [..._cache[14] || (_cache[14] = [
              _createElementVNode$1("div", { class: "cv-skel-bar cv-skel-bar--h1" }, null, -1),
              _createElementVNode$1("div", { class: "cv-skel-bar cv-skel-bar--h2" }, null, -1),
              _createElementVNode$1("div", { class: "cv-skel-bar cv-skel-bar--sub" }, null, -1)
            ])])) : (_openBlock$1(), _createElementBlock$1("div", _hoisted_20, [
              headline.value.eyebrow ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_21, _toDisplayString(headline.value.eyebrow), 1)) : _createCommentVNode$1("", true),
              _createElementVNode$1("h1", _hoisted_22, [
                _createElementVNode$1("span", _hoisted_23, _toDisplayString(headline.value.line1), 1),
                _cache[15] || (_cache[15] = _createElementVNode$1("br", null, null, -1)),
                _createElementVNode$1("span", _hoisted_24, _toDisplayString(headline.value.line2), 1)
              ]),
              _createElementVNode$1("p", _hoisted_25, _toDisplayString(statsSubline.value), 1),
              __props.connected && !__props.error && __props.pendingDecisionCount > 0 ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_26, [
                _createElementVNode$1("button", {
                  type: "button",
                  class: "cv-stage__pending-pill",
                  onClick: _cache[4] || (_cache[4] = ($event) => emit("jumpToPending"))
                }, [
                  _cache[16] || (_cache[16] = _createElementVNode$1("span", {
                    class: "cv-stage__pending-dot",
                    "aria-hidden": "true"
                  }, null, -1)),
                  _createElementVNode$1("span", _hoisted_27, _toDisplayString(__props.pendingDecisionCount) + " 件事等你决定", 1),
                  _createVNode$1(_component_VIcon, {
                    icon: "mdi-arrow-down",
                    size: "15"
                  })
                ])
              ])) : _createCommentVNode$1("", true)
            ]))
          ]),
          __props.connected && !__props.loading && !__props.error && visibleArrivals.value.length > 0 ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_28, [
            _createElementVNode$1("div", _hoisted_29, [
              _cache[17] || (_cache[17] = _createElementVNode$1("span", { class: "cv-stage__strip-label" }, "最近入库", -1)),
              _createElementVNode$1("span", _hoisted_30, _toDisplayString(visibleArrivals.value.length), 1)
            ]),
            _createElementVNode$1("div", _hoisted_31, [
              activeArrival.value && activeStageSrc.value ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_32, [
                _createVNode$1(_component_VIcon, {
                  icon: "mdi-filmstrip",
                  size: "13"
                }),
                _createElementVNode$1("span", _hoisted_33, [
                  _createTextVNode$1(_toDisplayString(activeArrival.value.title), 1),
                  activeArrival.value.year ? (_openBlock$1(), _createElementBlock$1(_Fragment, { key: 0 }, [
                    _createTextVNode$1(" · " + _toDisplayString(activeArrival.value.year), 1)
                  ], 64)) : _createCommentVNode$1("", true)
                ])
              ])) : _createCommentVNode$1("", true),
              canScrollLeft.value || canScrollRight.value ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_34, [
                _createElementVNode$1("button", {
                  type: "button",
                  class: "cv-stage__nav-btn",
                  "aria-label": "向左浏览新片",
                  disabled: !canScrollLeft.value,
                  onClick: _cache[5] || (_cache[5] = ($event) => scrollArrivals(-1))
                }, [
                  _createVNode$1(_component_VIcon, {
                    icon: "mdi-chevron-left",
                    size: "18"
                  })
                ], 8, _hoisted_35),
                _createElementVNode$1("button", {
                  type: "button",
                  class: "cv-stage__nav-btn",
                  "aria-label": "向右浏览新片",
                  disabled: !canScrollRight.value,
                  onClick: _cache[6] || (_cache[6] = ($event) => scrollArrivals(1))
                }, [
                  _createVNode$1(_component_VIcon, {
                    icon: "mdi-chevron-right",
                    size: "18"
                  })
                ], 8, _hoisted_36)
              ])) : _createCommentVNode$1("", true)
            ])
          ])) : _createCommentVNode$1("", true)
        ], 2),
        __props.connected && !__props.loading && !__props.error && visibleArrivals.value.length > 0 ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_37, [
          _createElementVNode$1("div", {
            ref_key: "arrivalTrackRef",
            ref: arrivalTrackRef,
            class: _normalizeClass(["cv-arrivals-track", {
              "cv-arrivals-track--fade-left": canScrollLeft.value,
              "cv-arrivals-track--fade-right": canScrollRight.value
            }]),
            onScrollPassive: updateTrackScrollState
          }, [
            (_openBlock$1(true), _createElementBlock$1(_Fragment, null, _renderList(visibleArrivals.value, (item) => {
              return _openBlock$1(), _createElementBlock$1("button", {
                key: item.id,
                type: "button",
                class: _normalizeClass(["cv-arrival-card", { "cv-arrival-card--active": activeArrival.value?.id === item.id }]),
                "aria-pressed": activeArrival.value?.id === item.id,
                onMouseenter: ($event) => selectArrival(item.id),
                onFocus: ($event) => selectArrival(item.id),
                onClick: ($event) => selectArrival(item.id)
              }, [
                _createElementVNode$1("div", _hoisted_39, [
                  resolveCardSrc(item) ? (_openBlock$1(), _createElementBlock$1("img", {
                    key: 0,
                    src: resolveCardSrc(item),
                    alt: item.title,
                    class: "cv-arrival-card__img",
                    loading: "lazy",
                    onError: ($event) => handleCardImgError(item)
                  }, null, 40, _hoisted_40)) : (_openBlock$1(), _createElementBlock$1("div", _hoisted_41, [
                    _cache[18] || (_cache[18] = _createElementVNode$1("div", { class: "cv-arrival-card__empty-grid" }, null, -1)),
                    _createVNode$1(_component_VIcon, {
                      icon: item.mediaType === "tv" ? "mdi-television-classic" : "mdi-filmstrip",
                      size: "28"
                    }, null, 8, ["icon"])
                  ])),
                  item.itemCount ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_42, _toDisplayString(item.itemCount) + " 部", 1)) : _createCommentVNode$1("", true),
                  _cache[19] || (_cache[19] = _createElementVNode$1("div", {
                    class: "cv-arrival-card__scrim",
                    "aria-hidden": "true"
                  }, null, -1)),
                  _createElementVNode$1("div", _hoisted_43, [
                    _createElementVNode$1("div", _hoisted_44, [
                      _createElementVNode$1("span", _hoisted_45, _toDisplayString(item.title), 1),
                      item.year ? (_openBlock$1(), _createElementBlock$1("span", _hoisted_46, _toDisplayString(item.year), 1)) : _createCommentVNode$1("", true)
                    ]),
                    _createElementVNode$1("div", _hoisted_47, _toDisplayString(item.specLabel), 1)
                  ])
                ])
              ], 42, _hoisted_38);
            }), 128))
          ], 34)
        ])) : _createCommentVNode$1("", true)
      ], 2);
    };
  }
});

const CirvelHeroStage = /* @__PURE__ */ _export_sfc(_sfc_main$1, [["__scopeId", "data-v-981c6454"]]);

const {defineComponent:_defineComponent} = await importShared('vue');

const {createVNode:_createVNode,createElementVNode:_createElementVNode,openBlock:_openBlock,createElementBlock:_createElementBlock,createCommentVNode:_createCommentVNode,resolveComponent:_resolveComponent,createTextVNode:_createTextVNode,withCtx:_withCtx,createBlock:_createBlock} = await importShared('vue');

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
const _hoisted_5 = { class: "cv-app-head" };
const _hoisted_6 = { class: "cv-app-head__row" };
const _hoisted_7 = { class: "cv-app-head__brand" };
const _hoisted_8 = { class: "cv-app-head__actions" };
const _hoisted_9 = { class: "cv-app-body" };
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
    const savingConfig = ref(false);
    const settingsDirty = ref(false);
    const heroSnapshot = computed(() => statusRef.value?.snapshot ?? createEmptyStatusViewModel());
    const heroPendingCount = computed(() => statusRef.value?.activeDecisionCount ?? 0);
    const heroLoading = computed(() => statusRef.value?.isLoading ?? true);
    const heroError = computed(() => statusRef.value?.isError ?? false);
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
      if (activeTab.value === "settings" && settingsDirty.value) {
        const canLeave = await settingsRef.value?.confirmLeaveIfDirty() ?? true;
        if (!canLeave) return;
      }
      activeTab.value = next;
      if (next === "settings") {
        void loadPluginConfig();
      }
    }
    async function handleSaveConfig(payload) {
      savingConfig.value = true;
      try {
        const res = await cirvelApi.savePluginConfig(payload);
        if (!res.ok) {
          bridge.getToast()?.error?.(res.message);
          return;
        }
        loadedConfig.value = { ...payload };
        bridge.getToast()?.success?.("Cirvel 设置已保存");
        notifyCirvelStatusChanged();
        emit("action");
      } finally {
        savingConfig.value = false;
      }
    }
    async function handleSaveClick() {
      if (!settingsDirty.value || savingConfig.value) return;
      savingConfig.value = true;
      try {
        await settingsRef.value?.commitSave();
      } finally {
        savingConfig.value = false;
      }
    }
    function scrollToPendingSection() {
      if (typeof document === "undefined" || typeof window === "undefined") return;
      const target = document.getElementById("cv-pending-anchor");
      if (!target) return;
      const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
      const top = Math.max(0, window.scrollY + target.getBoundingClientRect().top - 84);
      window.scrollTo({ top, behavior: reduced ? "auto" : "smooth" });
    }
    onMounted(() => {
      void loadPluginConfig();
    });
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent("VIcon");
      const _component_VBtn = _resolveComponent("VBtn");
      const _component_VChip = _resolveComponent("VChip");
      const _component_VTab = _resolveComponent("VTab");
      const _component_VTabs = _resolveComponent("VTabs");
      return _openBlock(), _createElementBlock("section", _hoisted_1, [
        activeTab.value === "status" ? (_openBlock(), _createElementBlock("div", _hoisted_2, [
          _createVNode(CirvelHeroStage, {
            "active-tab": activeTab.value,
            connected: heroSnapshot.value.connection.connected,
            "last-message-relative": heroSnapshot.value.connection.lastMessageRelative,
            "server-name": heroSnapshot.value.connection.serverName,
            stats: heroSnapshot.value.stats,
            "new-arrivals": heroSnapshot.value.newArrivals,
            "pending-decision-count": heroPendingCount.value,
            loading: heroLoading.value,
            error: heroError.value,
            refreshing: Boolean(statusRef.value?.refreshing),
            "onUpdate:activeTab": switchTab,
            onRefresh: _cache[0] || (_cache[0] = ($event) => statusRef.value?.refresh()),
            onJumpToPending: scrollToPendingSection
          }, null, 8, ["active-tab", "connected", "last-message-relative", "server-name", "stats", "new-arrivals", "pending-decision-count", "loading", "error", "refreshing"]),
          _createElementVNode("div", _hoisted_3, [
            _createVNode(StatusPanel, {
              ref_key: "statusRef",
              ref: statusRef,
              api: props.api,
              "host-sdk": props.hostSdk,
              "plugin-id": props.pluginId,
              "show-settings-entry": true,
              "hide-connection-bar": "",
              "hide-new-arrivals": "",
              onOpenSettings: _cache[1] || (_cache[1] = ($event) => switchTab("settings")),
              onRefreshed: _cache[2] || (_cache[2] = ($event) => emit("action"))
            }, null, 8, ["api", "host-sdk", "plugin-id"])
          ])
        ])) : (_openBlock(), _createElementBlock("div", _hoisted_4, [
          _createElementVNode("header", _hoisted_5, [
            _createElementVNode("div", _hoisted_6, [
              _createElementVNode("div", _hoisted_7, [
                _createVNode(CirvelMark, { size: 30 }),
                _createVNode(CirvelWordmark, { height: 16 })
              ]),
              _createElementVNode("div", _hoisted_8, [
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
                    _cache[5] || (_cache[5] = _createTextVNode(" 教程 ", -1))
                  ]),
                  _: 1
                }),
                settingsDirty.value ? (_openBlock(), _createBlock(_component_VChip, {
                  key: 0,
                  color: "primary",
                  size: "x-small",
                  variant: "tonal"
                }, {
                  default: _withCtx(() => [..._cache[6] || (_cache[6] = [
                    _createTextVNode("未保存", -1)
                  ])]),
                  _: 1
                })) : _createCommentVNode("", true),
                _createVNode(_component_VBtn, {
                  color: settingsDirty.value ? "primary" : "default",
                  disabled: !settingsDirty.value,
                  loading: savingConfig.value,
                  size: "small",
                  variant: settingsDirty.value ? "flat" : "tonal",
                  onClick: handleSaveClick
                }, {
                  default: _withCtx(() => [..._cache[7] || (_cache[7] = [
                    _createTextVNode(" 保存 ", -1)
                  ])]),
                  _: 1
                }, 8, ["color", "disabled", "loading", "variant"])
              ])
            ]),
            _createVNode(_component_VTabs, {
              "model-value": activeTab.value,
              color: "primary",
              density: "comfortable",
              "show-arrows": false,
              class: "cv-app-tabs mt-2",
              "onUpdate:modelValue": _cache[3] || (_cache[3] = (value) => switchTab(value))
            }, {
              default: _withCtx(() => [
                _createVNode(_component_VTab, { value: "status" }, {
                  default: _withCtx(() => [..._cache[8] || (_cache[8] = [
                    _createTextVNode("状态", -1)
                  ])]),
                  _: 1
                }),
                _createVNode(_component_VTab, { value: "settings" }, {
                  default: _withCtx(() => [..._cache[9] || (_cache[9] = [
                    _createTextVNode("设置", -1)
                  ])]),
                  _: 1
                })
              ]),
              _: 1
            }, 8, ["model-value"])
          ]),
          _createElementVNode("div", _hoisted_9, [
            _createVNode(SettingsPanel, {
              ref_key: "settingsRef",
              ref: settingsRef,
              "initial-config": loadedConfig.value,
              api: props.api,
              "host-sdk": props.hostSdk,
              "plugin-id": props.pluginId,
              loading: loadingConfig.value,
              onSave: handleSaveConfig,
              "onUpdate:dirty": _cache[4] || (_cache[4] = ($event) => settingsDirty.value = $event)
            }, null, 8, ["initial-config", "api", "host-sdk", "plugin-id", "loading"])
          ])
        ]))
      ]);
    };
  }
});

const AppPage = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-0575fd1e"]]);

export { AppPage as default };
