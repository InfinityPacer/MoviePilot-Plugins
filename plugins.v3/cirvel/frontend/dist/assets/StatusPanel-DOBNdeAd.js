import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { P as PosterCollage, f as fallbackStageStillUrl, b as buildOverviewSummary, u as useCirvelStatus } from './useCirvelState-CF0AKlog.js';
import { d as buildCollageKey, _ as _export_sfc, e as ensureSentencePeriod, b as formatBytes, l as splitBytesValue, m as formatTrimmedNumber, f as formatLastMessageText, C as CirvelMark, a as CirvelWordmark, u as useHostBridge } from './layout-C6pHd3Z8.js';
import { P as PluginKeyBox, g as getPendingRenderSpec, s as splitBreakablePath, c as clampTitleBeforeYear } from './pendingMeta-DkY3lWXy.js';

const {defineComponent:_defineComponent$6} = await importShared('vue');

const {createElementVNode:_createElementVNode$6,toDisplayString:_toDisplayString$6,openBlock:_openBlock$6,createElementBlock:_createElementBlock$6,createCommentVNode:_createCommentVNode$6,resolveComponent:_resolveComponent$6,createVNode:_createVNode$6,Fragment:_Fragment$6,withCtx:_withCtx$5,normalizeClass:_normalizeClass$6,renderList:_renderList$5,createBlock:_createBlock$5,createTextVNode:_createTextVNode$5,resolveDynamicComponent:_resolveDynamicComponent$2} = await importShared('vue');

const _hoisted_1$6 = {
  key: 0,
  class: "cv-solo-bar"
};
const _hoisted_2$6 = { class: "d-flex flex-wrap align-baseline ga-2" };
const _hoisted_3$6 = { class: "text-white text-body-2 font-weight-semibold" };
const _hoisted_4$6 = {
  key: 0,
  class: "cv-solo-muted text-caption cv-num"
};
const _hoisted_5$6 = {
  key: 1,
  class: "cv-card__badge cv-solo-badge cv-num"
};
const _hoisted_6$6 = { class: "d-flex flex-wrap align-baseline ga-2 text-caption" };
const _hoisted_7$5 = { class: "cv-solo-spec" };
const _hoisted_8$5 = { class: "cv-solo-muted cv-num" };
const _hoisted_9$5 = {
  key: 0,
  class: "cv-section-title"
};
const _hoisted_10$4 = {
  key: 1,
  class: "cv-stage-label"
};
const _hoisted_11$4 = ["disabled"];
const _hoisted_12$3 = ["disabled"];
const _hoisted_13$3 = { class: "cv-card__media" };
const _hoisted_14$3 = ["src", "alt", "onError"];
const _hoisted_15$3 = {
  key: 2,
  class: "cv-card__empty",
  "aria-hidden": "true"
};
const _hoisted_16$3 = {
  key: 3,
  class: "cv-card__badge cv-num"
};
const _hoisted_17$2 = { class: "cv-card__overlay" };
const _hoisted_18$2 = ["title"];
const _hoisted_19$2 = {
  key: 0,
  class: "cv-card__year cv-num"
};
const _hoisted_20$2 = { class: "cv-card__spec text-truncate" };
const {computed: computed$5,onBeforeUnmount: onBeforeUnmount$1,onMounted: onMounted$1,ref: ref$3,watch: watch$3} = await importShared('vue');
const _sfc_main$6 = /* @__PURE__ */ _defineComponent$6({
  __name: "NewArrivalsStrip",
  props: {
    items: {},
    variant: { default: "inline" },
    activeId: { default: null },
    interactive: { type: Boolean, default: false }
  },
  emits: ["select"],
  setup(__props, { emit: __emit }) {
    const props = __props;
    const emit = __emit;
    const trackRef = ref$3(null);
    const canScrollLeft = ref$3(false);
    const canScrollRight = ref$3(false);
    const imgState = ref$3({});
    const exhaustedCollages = ref$3({});
    const isSoloStage = computed$5(() => props.variant === "stage" && props.items.length === 1);
    function hasCardCollage(item) {
      return Boolean(item.collagePosters?.length && !exhaustedCollages.value[buildCollageKey(item.id, item.collagePosters)]);
    }
    function markCollageExhausted(item) {
      const key = buildCollageKey(item.id, item.collagePosters);
      if (!exhaustedCollages.value[key]) exhaustedCollages.value = { ...exhaustedCollages.value, [key]: true };
    }
    function resolveCardSrc(item) {
      const st = imgState.value[item.id];
      return st === "broken" ? void 0 : st === "fallback" ? item.cardBackdropFallbackUrl : item.cardBackdropUrl || item.cardBackdropFallbackUrl;
    }
    function handleImgError(item) {
      const st = imgState.value[item.id];
      imgState.value = {
        ...imgState.value,
        [item.id]: !st && item.cardBackdropFallbackUrl && item.cardBackdropFallbackUrl !== item.cardBackdropUrl ? "fallback" : "broken"
      };
    }
    const emptyIcon = (i) => i.itemCount && i.itemCount > 1 ? "mdi-filmstrip-box-multiple" : i.mediaType === "tv" ? "mdi-television-classic" : "mdi-filmstrip";
    const badgeText = (i) => i.itemCount && i.itemCount > 1 ? `${i.itemCount} 部` : i.mediaType === "tv" ? "剧集" : null;
    function updateScrollState() {
      const el = trackRef.value;
      canScrollLeft.value = Boolean(el && el.scrollLeft > 4);
      canScrollRight.value = Boolean(el && el.scrollLeft + el.clientWidth < el.scrollWidth - 4);
    }
    function scrollTrack(dir) {
      const el = trackRef.value;
      if (!el) return;
      const reduced = typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
      el.scrollBy({ left: Math.max(220, Math.round(el.clientWidth * 0.72)) * dir, behavior: reduced ? "auto" : "smooth" });
    }
    watch$3(
      () => props.items,
      () => setTimeout(updateScrollState, 50),
      { flush: "post" }
    );
    onMounted$1(() => {
      setTimeout(updateScrollState, 80);
      if (typeof window !== "undefined") window.addEventListener("resize", updateScrollState, { passive: true });
    });
    onBeforeUnmount$1(() => typeof window !== "undefined" && window.removeEventListener("resize", updateScrollState));
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent$6("VIcon");
      const _component_VBtn = _resolveComponent$6("VBtn");
      return _openBlock$6(), _createElementBlock$6("div", {
        class: _normalizeClass$6(["d-flex flex-column ga-2 cv-arrivals cv-min-0", `cv-arrivals--${__props.variant}`]),
        "aria-label": "最近入库影片"
      }, [
        isSoloStage.value ? (_openBlock$6(), _createElementBlock$6("div", _hoisted_1$6, [
          _createElementVNode$6("div", _hoisted_2$6, [
            _cache[4] || (_cache[4] = _createElementVNode$6("span", { class: "cv-solo-kicker text-caption font-weight-semibold" }, "最近入库", -1)),
            _cache[5] || (_cache[5] = _createElementVNode$6("span", {
              class: "cv-solo-sep",
              "aria-hidden": "true"
            }, "·", -1)),
            _createElementVNode$6("span", _hoisted_3$6, _toDisplayString$6(__props.items[0].title), 1),
            __props.items[0].year ? (_openBlock$6(), _createElementBlock$6("span", _hoisted_4$6, _toDisplayString$6(__props.items[0].year), 1)) : _createCommentVNode$6("", true),
            badgeText(__props.items[0]) ? (_openBlock$6(), _createElementBlock$6("span", _hoisted_5$6, _toDisplayString$6(badgeText(__props.items[0])), 1)) : _createCommentVNode$6("", true)
          ]),
          _createElementVNode$6("div", _hoisted_6$6, [
            _createElementVNode$6("span", _hoisted_7$5, _toDisplayString$6(__props.items[0].specLabel), 1),
            _cache[6] || (_cache[6] = _createElementVNode$6("span", {
              class: "cv-solo-sep",
              "aria-hidden": "true"
            }, "·", -1)),
            _createElementVNode$6("span", _hoisted_8$5, _toDisplayString$6(__props.items[0].timeLabel), 1)
          ])
        ])) : (_openBlock$6(), _createElementBlock$6(_Fragment$6, { key: 1 }, [
          _createElementVNode$6("div", {
            class: _normalizeClass$6(["d-flex align-center justify-space-between ga-3", { "px-1": __props.variant === "inline" }])
          }, [
            __props.variant === "inline" ? (_openBlock$6(), _createElementBlock$6("h2", _hoisted_9$5, "最近入库")) : (_openBlock$6(), _createElementBlock$6("span", _hoisted_10$4, "最近入库")),
            canScrollLeft.value || canScrollRight.value ? (_openBlock$6(), _createElementBlock$6("div", {
              key: 2,
              class: _normalizeClass$6(["d-inline-flex align-center ga-1", { "cv-hide-xs": __props.variant === "stage" }])
            }, [
              __props.variant === "stage" ? (_openBlock$6(), _createElementBlock$6(_Fragment$6, { key: 0 }, [
                _createElementVNode$6("button", {
                  type: "button",
                  "aria-label": "向左浏览新片",
                  class: "cv-stage-nav",
                  disabled: !canScrollLeft.value,
                  onClick: _cache[0] || (_cache[0] = ($event) => scrollTrack(-1))
                }, [
                  _createVNode$6(_component_VIcon, {
                    icon: "mdi-chevron-left",
                    size: "18",
                    "aria-hidden": "true"
                  })
                ], 8, _hoisted_11$4),
                _createElementVNode$6("button", {
                  type: "button",
                  "aria-label": "向右浏览新片",
                  class: "cv-stage-nav",
                  disabled: !canScrollRight.value,
                  onClick: _cache[1] || (_cache[1] = ($event) => scrollTrack(1))
                }, [
                  _createVNode$6(_component_VIcon, {
                    icon: "mdi-chevron-right",
                    size: "18",
                    "aria-hidden": "true"
                  })
                ], 8, _hoisted_12$3)
              ], 64)) : (_openBlock$6(), _createElementBlock$6(_Fragment$6, { key: 1 }, [
                _createVNode$6(_component_VBtn, {
                  "aria-label": "向左浏览新片",
                  color: "default",
                  icon: "",
                  size: "x-small",
                  variant: "tonal",
                  disabled: !canScrollLeft.value,
                  onClick: _cache[2] || (_cache[2] = ($event) => scrollTrack(-1))
                }, {
                  default: _withCtx$5(() => [
                    _createVNode$6(_component_VIcon, {
                      icon: "mdi-chevron-left",
                      size: "18"
                    })
                  ]),
                  _: 1
                }, 8, ["disabled"]),
                _createVNode$6(_component_VBtn, {
                  "aria-label": "向右浏览新片",
                  color: "default",
                  icon: "",
                  size: "x-small",
                  variant: "tonal",
                  disabled: !canScrollRight.value,
                  onClick: _cache[3] || (_cache[3] = ($event) => scrollTrack(1))
                }, {
                  default: _withCtx$5(() => [
                    _createVNode$6(_component_VIcon, {
                      icon: "mdi-chevron-right",
                      size: "18"
                    })
                  ]),
                  _: 1
                }, 8, ["disabled"])
              ], 64))
            ], 2)) : _createCommentVNode$6("", true)
          ], 2),
          _createElementVNode$6("div", {
            class: _normalizeClass$6(["cv-viewport", { "cv-viewport--fade-left": canScrollLeft.value, "cv-viewport--fade-right": canScrollRight.value }])
          }, [
            _createElementVNode$6("div", {
              ref_key: "trackRef",
              ref: trackRef,
              class: _normalizeClass$6(["cv-track", { "cv-track--pair": __props.variant === "stage" && __props.items.length === 2 }]),
              onScrollPassive: updateScrollState
            }, [
              (_openBlock$6(true), _createElementBlock$6(_Fragment$6, null, _renderList$5(__props.items, (item) => {
                return _openBlock$6(), _createBlock$5(_resolveDynamicComponent$2(__props.interactive ? "button" : "div"), {
                  key: item.id,
                  type: __props.interactive ? "button" : void 0,
                  class: _normalizeClass$6(["cv-card", { "cv-card--interactive": __props.interactive, "cv-card--active": __props.interactive && __props.activeId === item.id }]),
                  "aria-pressed": __props.interactive ? __props.activeId === item.id : void 0,
                  onMouseenter: ($event) => __props.interactive && emit("select", item.id),
                  onFocus: ($event) => __props.interactive && emit("select", item.id),
                  onClick: ($event) => __props.interactive && emit("select", item.id)
                }, {
                  default: _withCtx$5(() => [
                    _createElementVNode$6("div", _hoisted_13$3, [
                      hasCardCollage(item) ? (_openBlock$6(), _createBlock$5(PosterCollage, {
                        key: 0,
                        posters: item.collagePosters,
                        loading: "lazy",
                        class: "cv-card__collage",
                        onExhausted: ($event) => markCollageExhausted(item)
                      }, null, 8, ["posters", "onExhausted"])) : resolveCardSrc(item) ? (_openBlock$6(), _createElementBlock$6("img", {
                        key: 1,
                        src: resolveCardSrc(item),
                        alt: item.title,
                        class: "cv-card__img",
                        loading: "lazy",
                        onError: ($event) => handleImgError(item)
                      }, null, 40, _hoisted_14$3)) : (_openBlock$6(), _createElementBlock$6("div", _hoisted_15$3, [
                        _createVNode$6(_component_VIcon, {
                          icon: emptyIcon(item),
                          size: __props.variant === "stage" ? 28 : 22
                        }, null, 8, ["icon", "size"])
                      ])),
                      badgeText(item) ? (_openBlock$6(), _createElementBlock$6("span", _hoisted_16$3, _toDisplayString$6(badgeText(item)), 1)) : _createCommentVNode$6("", true),
                      _cache[7] || (_cache[7] = _createElementVNode$6("div", {
                        class: "cv-card__scrim",
                        "aria-hidden": "true"
                      }, null, -1)),
                      _createElementVNode$6("div", _hoisted_17$2, [
                        _createElementVNode$6("div", {
                          class: "cv-card__title",
                          title: item.title
                        }, [
                          _createTextVNode$5(_toDisplayString$6(item.title), 1),
                          item.year ? (_openBlock$6(), _createElementBlock$6("span", _hoisted_19$2, _toDisplayString$6(item.year), 1)) : _createCommentVNode$6("", true)
                        ], 8, _hoisted_18$2),
                        _createElementVNode$6("div", _hoisted_20$2, _toDisplayString$6(item.specLabel), 1)
                      ])
                    ])
                  ]),
                  _: 2
                }, 1064, ["type", "class", "aria-pressed", "onMouseenter", "onFocus", "onClick"]);
              }), 128))
            ], 34)
          ], 2)
        ], 64))
      ], 2);
    };
  }
});

const NewArrivalsStrip = /* @__PURE__ */ _export_sfc(_sfc_main$6, [["__scopeId", "data-v-07a90a1c"]]);

const {defineComponent:_defineComponent$5} = await importShared('vue');

const {createElementVNode:_createElementVNode$5,renderList:_renderList$4,Fragment:_Fragment$5,openBlock:_openBlock$5,createElementBlock:_createElementBlock$5,toDisplayString:_toDisplayString$5,createVNode:_createVNode$5,createCommentVNode:_createCommentVNode$5,resolveComponent:_resolveComponent$5,withCtx:_withCtx$4,createTextVNode:_createTextVNode$4,createBlock:_createBlock$4,normalizeClass:_normalizeClass$5} = await importShared('vue');

const _hoisted_1$5 = {
  key: 0,
  class: "d-flex flex-column ga-2",
  "aria-label": "连接 Cirvel 三步引导"
};
const _hoisted_2$5 = { class: "cv-onboard-grid" };
const _hoisted_3$5 = { class: "d-flex align-center ga-2" };
const _hoisted_4$5 = { class: "cv-onboard-num cv-num" };
const _hoisted_5$5 = { class: "cv-onboard-title" };
const _hoisted_6$5 = { class: "cv-onboard-desc" };
const _hoisted_7$4 = {
  key: 0,
  class: "mt-auto pt-1"
};
const _hoisted_8$4 = {
  key: 1,
  class: "mt-auto pt-1"
};
const _hoisted_9$4 = { class: "cv-reading-liner pa-5" };
const _hoisted_10$3 = { class: "cv-step-grid mb-5" };
const _hoisted_11$3 = { class: "d-flex flex-column ga-4 ma-0 pa-0 cv-list-reset" };
const _hoisted_12$2 = { class: "min-w-0" };
const _hoisted_13$2 = { class: "cv-item-title" };
const _hoisted_14$2 = { class: "cv-desc mt-1" };
const _hoisted_15$2 = {
  key: 0,
  class: "mt-2"
};
const _hoisted_16$2 = { class: "d-flex flex-wrap align-center justify-space-between ga-2" };
const _sfc_main$5 = /* @__PURE__ */ _defineComponent$5({
  __name: "OnboardingGuide",
  props: {
    pluginKey: {},
    variant: { default: "card" },
    showSettingsEntry: { type: Boolean, default: true },
    cardVariant: { default: "elevated" },
    cardClass: { default: "cv-glass-card" }
  },
  emits: ["openSettings", "copyFailed"],
  setup(__props, { emit: __emit }) {
    const emit = __emit;
    const STEPS = [
      {
        num: 1,
        title: "复制插件密钥",
        stageDesc: "启用插件时已自动生成密钥，复制后填进 Cirvel。",
        cardDesc: "启用插件时已自动生成密钥，点一下即可复制。"
      },
      {
        num: 2,
        title: "在 Cirvel 填写地址与密钥",
        stageDesc: "打开 Cirvel 侧栏的集成，进入 MoviePilot 页面，填入 MoviePilot 的访问地址和上面的密钥。",
        cardDesc: "打开 Cirvel 侧栏的集成，进入 MoviePilot 页面，填入 MoviePilot 的访问地址和上面的密钥。"
      },
      {
        num: 3,
        title: "测试连接并按需开启功能",
        stageDesc: "测试连通后这里会自动更新状态，联动清理、删网盘与释放本地默认关闭，没打开前不会删文件。",
        cardDesc: "测试连通后这里会自动更新状态，再回插件设置打开需要的功能。"
      }
    ];
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent$5("VIcon");
      const _component_VAvatar = _resolveComponent$5("VAvatar");
      const _component_VDivider = _resolveComponent$5("VDivider");
      const _component_VBtn = _resolveComponent$5("VBtn");
      const _component_VCard = _resolveComponent$5("VCard");
      return __props.variant === "stage" ? (_openBlock$5(), _createElementBlock$5("div", _hoisted_1$5, [
        _cache[5] || (_cache[5] = _createElementVNode$5("div", { class: "cv-stage-label" }, "三步完成连接", -1)),
        _createElementVNode$5("div", _hoisted_2$5, [
          (_openBlock$5(), _createElementBlock$5(_Fragment$5, null, _renderList$4(STEPS, (step) => {
            return _createElementVNode$5("div", {
              key: step.num,
              class: "cv-onboard-card"
            }, [
              _createElementVNode$5("div", _hoisted_3$5, [
                _createElementVNode$5("span", _hoisted_4$5, _toDisplayString$5(step.num), 1),
                _createElementVNode$5("span", _hoisted_5$5, _toDisplayString$5(step.title), 1)
              ]),
              _createElementVNode$5("p", _hoisted_6$5, _toDisplayString$5(step.stageDesc), 1),
              step.num === 1 ? (_openBlock$5(), _createElementBlock$5("div", _hoisted_7$4, [
                _createVNode$5(PluginKeyBox, {
                  "plugin-key": __props.pluginKey,
                  tone: "stage",
                  onCopyFailed: _cache[0] || (_cache[0] = ($event) => emit("copyFailed"))
                }, null, 8, ["plugin-key"])
              ])) : step.num === 3 && __props.showSettingsEntry ? (_openBlock$5(), _createElementBlock$5("div", _hoisted_8$4, [
                _createElementVNode$5("button", {
                  type: "button",
                  class: "cv-onboard-btn",
                  onClick: _cache[1] || (_cache[1] = ($event) => emit("openSettings"))
                }, [
                  _cache[4] || (_cache[4] = _createElementVNode$5("span", null, "前往设置", -1)),
                  _createVNode$5(_component_VIcon, {
                    icon: "mdi-chevron-right",
                    size: "16",
                    "aria-hidden": "true"
                  })
                ])
              ])) : _createCommentVNode$5("", true)
            ]);
          }), 64))
        ])
      ])) : (_openBlock$5(), _createBlock$4(_component_VCard, {
        key: 1,
        variant: __props.cardVariant,
        class: _normalizeClass$5(__props.cardClass),
        "aria-label": "连接 Cirvel 引导"
      }, {
        default: _withCtx$4(() => [
          _createElementVNode$5("div", _hoisted_9$4, [
            _createElementVNode$5("div", _hoisted_10$3, [
              _createVNode$5(_component_VAvatar, {
                color: "primary",
                variant: "tonal",
                size: "36",
                rounded: "lg"
              }, {
                default: _withCtx$4(() => [
                  _createVNode$5(_component_VIcon, {
                    icon: "mdi-link-variant",
                    size: "19"
                  })
                ]),
                _: 1
              }),
              _cache[6] || (_cache[6] = _createElementVNode$5("div", null, [
                _createElementVNode$5("div", { class: "cv-section-title" }, "还没收到 Cirvel 的消息"),
                _createElementVNode$5("div", { class: "cv-desc mt-1" }, "完成下面三步，Plex 里的入库与删片就会自动同步到这里。")
              ], -1))
            ]),
            _createElementVNode$5("ol", _hoisted_11$3, [
              (_openBlock$5(), _createElementBlock$5(_Fragment$5, null, _renderList$4(STEPS, (step) => {
                return _createElementVNode$5("li", {
                  key: step.num,
                  class: "cv-step-grid"
                }, [
                  _createVNode$5(_component_VAvatar, {
                    color: "primary",
                    variant: "tonal",
                    size: "26",
                    class: "cv-num text-caption font-weight-bold justify-self-center"
                  }, {
                    default: _withCtx$4(() => [
                      _createTextVNode$4(_toDisplayString$5(step.num), 1)
                    ]),
                    _: 2
                  }, 1024),
                  _createElementVNode$5("div", _hoisted_12$2, [
                    _createElementVNode$5("div", _hoisted_13$2, _toDisplayString$5(step.title), 1),
                    _createElementVNode$5("div", _hoisted_14$2, _toDisplayString$5(step.cardDesc), 1),
                    step.num === 1 ? (_openBlock$5(), _createElementBlock$5("div", _hoisted_15$2, [
                      _createVNode$5(PluginKeyBox, {
                        "plugin-key": __props.pluginKey,
                        tone: "surface",
                        onCopyFailed: _cache[2] || (_cache[2] = ($event) => emit("copyFailed"))
                      }, null, 8, ["plugin-key"])
                    ])) : _createCommentVNode$5("", true)
                  ])
                ]);
              }), 64))
            ]),
            _createVNode$5(_component_VDivider, { class: "my-4" }),
            _createElementVNode$5("div", _hoisted_16$2, [
              _cache[8] || (_cache[8] = _createElementVNode$5("span", { class: "cv-meta cv-pretty" }, "联动清理、删除网盘文件、释放本地和通知默认关闭，没打开前不会删除任何文件。", -1)),
              __props.showSettingsEntry ? (_openBlock$5(), _createBlock$4(_component_VBtn, {
                key: 0,
                color: "primary",
                size: "small",
                variant: "tonal",
                onClick: _cache[3] || (_cache[3] = ($event) => emit("openSettings"))
              }, {
                default: _withCtx$4(() => [..._cache[7] || (_cache[7] = [
                  _createTextVNode$4("前往设置", -1)
                ])]),
                _: 1
              })) : _createCommentVNode$5("", true)
            ])
          ])
        ]),
        _: 1
      }, 8, ["variant", "class"]));
    };
  }
});

const OnboardingGuide = /* @__PURE__ */ _export_sfc(_sfc_main$5, [["__scopeId", "data-v-e913402e"]]);

function formatAnimatedBytes(targetBytes, progress) {
  const split = splitBytesValue(targetBytes);
  const current = split.value * progress;
  const formatted = split.decimals === 0 ? Math.round(current).toString() : progress < 1 ? current.toFixed(split.decimals) : formatTrimmedNumber(current, split.decimals);
  return `${formatted} ${split.unit}`;
}
function buildStageHeadline(params) {
  if (params.error) {
    return { eyebrow: "连接中断", lines: [{ prefix: "暂时连不上插件" }, { prefix: "刷新后再试一次" }] };
  }
  if (!params.connected) {
    return { eyebrow: "首次连接", lines: [{ prefix: "连上 ", accent: "Cirvel" }, { prefix: "入库与删片自动同步" }] };
  }
  const progress = params.animProgress ?? 1;
  const fmtInt = (val) => String(Math.round(val * progress));
  const fmtBytes = (val) => progress < 1 ? formatAnimatedBytes(val, progress) : formatBytes(val);
  const { weekAddedTitles, weekFreedBytes, totalFreedBytes } = params.stats;
  if (weekAddedTitles > 0 && weekFreedBytes > 0) {
    return {
      lines: [
        { prefix: "新增 ", accent: fmtInt(weekAddedTitles), suffix: " 部影片" },
        { prefix: "腾出 ", accent: fmtBytes(weekFreedBytes) }
      ]
    };
  }
  if (weekAddedTitles > 0) {
    return {
      lines: [{ prefix: "新增 ", accent: fmtInt(weekAddedTitles), suffix: " 部影片" }, { prefix: "Plex 里随时能看" }]
    };
  }
  if (weekFreedBytes > 0) {
    return { lines: [{ prefix: "本地更轻了" }, { prefix: "腾出 ", accent: fmtBytes(weekFreedBytes) }] };
  }
  if (totalFreedBytes > 0) {
    return { lines: [{ prefix: "媒体库一切就绪" }, { prefix: "累计腾出 ", accent: fmtBytes(totalFreedBytes) }] };
  }
  return { lines: [{ prefix: "媒体库一切就绪" }, { prefix: "入库与删片会自动同步" }] };
}
function buildStageSubline(params) {
  if (params.error) {
    return params.compact ? "刷新后再试一次" : ensureSentencePeriod(params.errorMessage || "插件服务可能正在重启，或者网络连接暂时中断");
  }
  if (!params.connected) {
    return params.compact ? "复制插件密钥并在 Cirvel 完成连接" : "完成下面三步，Plex 里的入库与删片就会自动同步到这里。";
  }
  const { weekAddedTitles, weekFreedBytes, totalFreedBytes } = params.stats;
  const rawServerName = params.serverName?.trim() ?? "";
  const serverName = rawServerName.toLowerCase() === "plex" ? "" : rawServerName;
  if (weekAddedTitles <= 0 && weekFreedBytes <= 0) {
    return params.compact ? serverName : "";
  }
  if (totalFreedBytes > 0 && totalFreedBytes > weekFreedBytes) {
    return `近 7 天 · 累计已腾出 ${formatBytes(totalFreedBytes)}`;
  }
  return params.compact && serverName ? `近 7 天 · ${serverName}` : "近 7 天";
}
function resolveConnectionState(enabled, connected) {
  if (!enabled) return { label: "插件未启用", ariaLabel: "插件未启用", dotTone: "disabled" };
  if (connected) return { label: "已连接", ariaLabel: "已连接 Cirvel", dotTone: "connected" };
  return { label: "未连接", ariaLabel: "等待连接", dotTone: "idle" };
}

const {defineComponent:_defineComponent$4} = await importShared('vue');

const {normalizeClass:_normalizeClass$4,openBlock:_openBlock$4,createElementBlock:_createElementBlock$4,Transition:_Transition,withCtx:_withCtx$3,createVNode:_createVNode$4,createBlock:_createBlock$3,createCommentVNode:_createCommentVNode$4,createElementVNode:_createElementVNode$4,toDisplayString:_toDisplayString$4,withModifiers:_withModifiers,Fragment:_Fragment$4,resolveComponent:_resolveComponent$4,renderList:_renderList$3,createTextVNode:_createTextVNode$3,resolveDynamicComponent:_resolveDynamicComponent$1,withKeys:_withKeys} = await importShared('vue');

const _hoisted_1$4 = ["data-layout-size-source"];
const _hoisted_2$4 = {
  class: "cv-stage__bg",
  "aria-hidden": "true"
};
const _hoisted_3$4 = ["src"];
const _hoisted_4$4 = ["src"];
const _hoisted_5$4 = { class: "d-flex align-center justify-space-between ga-3 cv-min-0" };
const _hoisted_6$4 = {
  key: 0,
  class: "d-flex align-center ga-2 flex-shrink-0"
};
const _hoisted_7$3 = ["aria-label"];
const _hoisted_8$3 = { class: "d-inline-flex align-center ga-2 cv-no-shrink" };
const _hoisted_9$3 = { class: "text-white font-weight-medium" };
const _hoisted_10$2 = ["title"];
const _hoisted_11$2 = { class: "cv-conn-time cv-num cv-no-shrink cv-hide-sm" };
const _hoisted_12$1 = { class: "cv-open-label" };
const _hoisted_13$1 = ["role", "tabindex"];
const _hoisted_14$1 = {
  key: 0,
  class: "cv-skel",
  "aria-busy": "true",
  "aria-label": "正在读取插件状态"
};
const _hoisted_15$1 = ["role"];
const _hoisted_16$1 = {
  key: 0,
  class: "cv-eyebrow"
};
const _hoisted_17$1 = { key: 0 };
const _hoisted_18$1 = {
  key: 1,
  class: "cv-accent"
};
const _hoisted_19$1 = {
  key: 1,
  class: "cv-stage__subline cv-num"
};
const _hoisted_20$1 = {
  key: 2,
  class: "d-flex flex-wrap align-center ga-3 cv-meta-row"
};
const _hoisted_21$1 = ["disabled", "aria-busy"];
const _hoisted_22$1 = {
  key: 3,
  class: "d-flex flex-wrap align-center ga-3 cv-meta-row"
};
const _hoisted_23$1 = { class: "cv-num" };
const _hoisted_24$1 = {
  key: 4,
  class: "d-flex flex-wrap align-center ga-2 cv-meta-row"
};
const _hoisted_25$1 = { class: "cv-num" };
const _hoisted_26$1 = {
  key: 1,
  class: "cv-stage-pill cv-pill cv-pill--sm"
};
const _hoisted_27$1 = { class: "cv-num" };
const _hoisted_28$1 = {
  key: 3,
  class: "d-inline-flex align-center ga-1 cv-latest"
};
const _hoisted_29$1 = { class: "text-truncate" };
const _hoisted_30$1 = {
  key: 0,
  class: "cv-stage__lower"
};
const {computed: computed$4,onBeforeUnmount,onMounted,ref: ref$2,watch: watch$2} = await importShared('vue');
const _sfc_main$4 = /* @__PURE__ */ _defineComponent$4({
  __name: "CirvelStage",
  props: {
    compact: { type: Boolean, default: false },
    enabled: { type: Boolean, default: true },
    connected: { type: Boolean },
    lastMessageRelative: { default: void 0 },
    serverName: { default: void 0 },
    pluginKey: { default: "" },
    stats: {},
    newArrivals: {},
    pendingDecisionCount: {},
    showBrand: { type: Boolean, default: true },
    showSettingsEntry: { type: Boolean, default: true },
    openLabel: { default: "进入" },
    hidePendingPill: { type: Boolean, default: false },
    allowRefresh: { type: Boolean, default: true },
    loading: { type: Boolean, default: false },
    error: { type: Boolean, default: false },
    errorMessage: { default: null },
    refreshing: { type: Boolean, default: false }
  },
  emits: ["open", "refresh", "jumpToPending", "openSettings", "copyFailed"],
  setup(__props, { emit: __emit }) {
    const props = __props;
    const emit = __emit;
    const activeArrivalId = ref$2(null);
    const failedUrls = ref$2({});
    const exhaustedCollages = ref$2({});
    const collageLeadSrc = ref$2(void 0);
    const entered = ref$2(props.compact);
    const animProgress = ref$2(1);
    const displayedSrc = ref$2(void 0);
    const displayedKey = ref$2("none:empty");
    let animRaf;
    let hasPlayedIntro = false;
    let loadSeq = 0;
    function runCountUpOnce() {
      if (props.compact || hasPlayedIntro) {
        animProgress.value = 1;
        entered.value = true;
        return;
      }
      hasPlayedIntro = true;
      const reduced = typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
      if (reduced || typeof requestAnimationFrame === "undefined") {
        animProgress.value = 1;
        entered.value = true;
        return;
      }
      entered.value = true;
      animProgress.value = 0;
      const start = performance.now();
      const step = (now) => {
        const t = Math.min(1, (now - start) / 520);
        animProgress.value = 1 - (1 - t) ** 3;
        animRaf = t < 1 ? requestAnimationFrame(step) : void 0;
      };
      animRaf = requestAnimationFrame(step);
    }
    onMounted(() => !props.loading && runCountUpOnce());
    onBeforeUnmount(() => animRaf !== void 0 && cancelAnimationFrame(animRaf));
    watch$2(
      () => props.loading,
      (loading) => !loading && runCountUpOnce()
    );
    const visibleArrivals = computed$4(() => props.newArrivals.slice(0, 12));
    const latestArrival = computed$4(() => visibleArrivals.value[0] ?? null);
    const showArrivalsStrip = computed$4(
      () => !props.compact && props.connected && !props.loading && !props.error && visibleArrivals.value.length > 0
    );
    const showOnboardingStrip = computed$4(() => !props.compact && !props.connected && !props.loading && !props.error);
    const isIdleHeadline = computed$4(
      () => props.connected && !props.loading && !props.error && props.stats.weekAddedTitles <= 0 && props.stats.weekFreedBytes <= 0
    );
    const isIdleStage = computed$4(() => !props.compact && visibleArrivals.value.length === 0 && isIdleHeadline.value);
    const activeArrival = computed$4(
      () => !visibleArrivals.value.length ? null : !props.compact && visibleArrivals.value.find((i) => i.id === activeArrivalId.value) || visibleArrivals.value[0]
    );
    const pickSrc = (item) => !item ? { primary: void 0, fallback: void 0 } : props.compact ? {
      primary: item.cardBackdropUrl || item.stageBackdropUrl,
      fallback: item.cardBackdropFallbackUrl || item.stageBackdropFallbackUrl
    } : { primary: item.stageBackdropUrl, fallback: item.stageBackdropFallbackUrl };
    const activeStageSrc = computed$4(() => {
      const item = activeArrival.value;
      if (!item) return void 0;
      const st = failedUrls.value[item.id];
      if (st === "broken") return void 0;
      const { primary, fallback } = pickSrc(item);
      return st === "fallback" ? fallback : primary || fallback;
    });
    function handleImgError(item) {
      if (!item) return;
      const { primary, fallback } = pickSrc(item);
      const cur = failedUrls.value[item.id];
      failedUrls.value = {
        ...failedUrls.value,
        [item.id]: !cur && fallback && fallback !== primary ? "fallback" : "broken"
      };
    }
    watch$2(
      [() => props.connected, () => props.error, activeStageSrc],
      ([connected, error, src]) => {
        loadSeq += 1;
        const seq = loadSeq;
        if (!connected || error || !src) {
          displayedSrc.value = void 0;
          displayedKey.value = "none:empty";
          return;
        }
        const key = `${activeArrival.value?.id ?? "none"}:${src}`;
        if (src === displayedSrc.value || props.compact || typeof Image === "undefined") {
          displayedSrc.value = src;
          displayedKey.value = key;
          return;
        }
        const loader = new Image();
        const commit = () => {
          if (seq !== loadSeq) return;
          displayedSrc.value = src;
          displayedKey.value = key;
        };
        loader.onload = () => typeof loader.decode === "function" ? loader.decode().then(commit, commit) : commit();
        loader.onerror = () => seq === loadSeq && handleImgError(activeArrival.value);
        loader.src = src;
        if (loader.complete && loader.naturalWidth > 0) commit();
      },
      { immediate: true }
    );
    function markCollageExhausted(item) {
      if (!item) return;
      const key = buildCollageKey(item.id, item.collagePosters);
      if (!exhaustedCollages.value[key]) exhaustedCollages.value = { ...exhaustedCollages.value, [key]: true };
    }
    const isCollageActive = computed$4(() => {
      const item = activeArrival.value;
      if (!props.connected || props.error || !item?.collagePosters?.length) return false;
      return !exhaustedCollages.value[buildCollageKey(item.id, item.collagePosters)];
    });
    const hasRealStageBackdrop = computed$4(
      () => props.connected && !props.error && (isCollageActive.value || Boolean(displayedSrc.value))
    );
    const activeBgSrc = computed$4(() => hasRealStageBackdrop.value ? displayedSrc.value : fallbackStageStillUrl);
    const activeBgKey = computed$4(() => hasRealStageBackdrop.value ? displayedKey.value : "fallback:still");
    const ambientBgSrc = computed$4(() => {
      if (isCollageActive.value) {
        return collageLeadSrc.value || activeArrival.value?.collagePosters?.[0]?.primary || fallbackStageStillUrl;
      }
      return activeBgSrc.value;
    });
    const ambientBgKey = computed$4(
      () => isCollageActive.value ? `collage:${activeArrival.value?.id ?? "none"}:${ambientBgSrc.value}` : activeBgKey.value
    );
    const isFallbackBackdrop = computed$4(() => !hasRealStageBackdrop.value);
    const connState = computed$4(() => resolveConnectionState(props.enabled, props.connected));
    const canOpen = computed$4(() => props.compact && Boolean(props.openLabel));
    const showConnDetails = computed$4(() => !props.compact || !props.showBrand);
    const normalizedServerName = computed$4(() => props.serverName?.trim() || void 0);
    const headerShowsServerName = computed$4(
      () => showConnDetails.value && props.enabled && props.connected && Boolean(normalizedServerName.value)
    );
    const lastMsgText = computed$4(() => formatLastMessageText(props.lastMessageRelative));
    const headline = computed$4(
      () => buildStageHeadline({
        connected: props.connected,
        error: props.error,
        stats: props.stats,
        animProgress: props.compact ? 1 : animProgress.value
      })
    );
    const subline = computed$4(
      () => buildStageSubline({
        connected: props.connected,
        error: props.error,
        errorMessage: props.errorMessage,
        stats: props.stats,
        serverName: headerShowsServerName.value ? void 0 : normalizedServerName.value,
        compact: props.compact
      })
    );
    const visibleLines = computed$4(() => props.error && props.compact ? [headline.value.lines[0]] : headline.value.lines);
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent$4("VIcon");
      const _component_VSkeletonLoader = _resolveComponent$4("VSkeletonLoader");
      return _openBlock$4(), _createElementBlock$4("section", {
        class: _normalizeClass$4(["cv-stage-wrap", { "cv-stage-wrap--entered": entered.value, "cv-stage-wrap--compact": __props.compact }]),
        "aria-label": "Cirvel 影院舞台"
      }, [
        _createElementVNode$4("div", {
          class: _normalizeClass$4(["cv-stage", {
            "cv-stage--full": !__props.compact,
            "cv-stage--idle": isIdleStage.value,
            "cv-stage--idle-headline": isIdleHeadline.value,
            "cv-stage--compact": __props.compact,
            "cv-stage--dialog": __props.compact && !__props.showBrand,
            "cv-stage--fallback-backdrop": isFallbackBackdrop.value,
            "cv-stage--with-strip": showArrivalsStrip.value || showOnboardingStrip.value
          }]),
          "data-layout-size-source": __props.compact ? "" : void 0
        }, [
          _createElementVNode$4("div", _hoisted_2$4, [
            _createVNode$4(_Transition, { name: "cv-fade" }, {
              default: _withCtx$3(() => [
                (_openBlock$4(), _createElementBlock$4("img", {
                  key: `amb:${ambientBgKey.value}`,
                  src: ambientBgSrc.value,
                  alt: "",
                  class: _normalizeClass$4(["cv-stage__ambient", { "cv-stage__ambient--fallback": isFallbackBackdrop.value }])
                }, null, 10, _hoisted_3$4))
              ]),
              _: 1
            }),
            _createVNode$4(_Transition, { name: "cv-fade" }, {
              default: _withCtx$3(() => [
                isCollageActive.value && activeArrival.value ? (_openBlock$4(), _createBlock$3(PosterCollage, {
                  key: `fg:collage:${activeArrival.value.id}`,
                  posters: activeArrival.value.collagePosters,
                  class: "cv-stage__backdrop cv-stage__backdrop--collage",
                  onLeadSrc: _cache[0] || (_cache[0] = ($event) => collageLeadSrc.value = $event),
                  onExhausted: _cache[1] || (_cache[1] = ($event) => markCollageExhausted(activeArrival.value))
                }, null, 8, ["posters"])) : (_openBlock$4(), _createElementBlock$4("img", {
                  key: `fg:${activeBgKey.value}`,
                  src: activeBgSrc.value,
                  alt: "",
                  class: _normalizeClass$4(["cv-stage__backdrop", { "cv-stage__backdrop--fallback": isFallbackBackdrop.value }]),
                  onError: _cache[2] || (_cache[2] = ($event) => !isFallbackBackdrop.value && handleImgError(activeArrival.value))
                }, null, 42, _hoisted_4$4))
              ]),
              _: 1
            }),
            _cache[14] || (_cache[14] = _createElementVNode$4("div", { class: "cv-stage__scrim" }, null, -1))
          ]),
          _createElementVNode$4("header", _hoisted_5$4, [
            __props.showBrand ? (_openBlock$4(), _createElementBlock$4("div", _hoisted_6$4, [
              _createVNode$4(CirvelMark, {
                size: __props.compact ? 24 : 30
              }, null, 8, ["size"]),
              _createVNode$4(CirvelWordmark, {
                height: __props.compact ? 13 : 16,
                tone: "light"
              }, null, 8, ["height"])
            ])) : _createCommentVNode$4("", true),
            _createElementVNode$4("div", {
              class: _normalizeClass$4(["d-flex align-center ga-2 cv-min-0", __props.showBrand ? "justify-end" : "flex-grow-1 justify-space-between"])
            }, [
              !__props.loading && !__props.error ? (_openBlock$4(), _createElementBlock$4("div", {
                key: 0,
                class: "cv-stage__conn",
                "aria-label": connState.value.ariaLabel
              }, [
                _createElementVNode$4("span", _hoisted_8$3, [
                  _createElementVNode$4("span", {
                    class: _normalizeClass$4(["cv-dot", `cv-dot--${connState.value.dotTone}`]),
                    "aria-hidden": "true"
                  }, null, 2),
                  _createElementVNode$4("span", _hoisted_9$3, _toDisplayString$4(connState.value.label), 1)
                ]),
                showConnDetails.value && !__props.enabled && __props.showSettingsEntry ? (_openBlock$4(), _createElementBlock$4(_Fragment$4, { key: 0 }, [
                  _cache[15] || (_cache[15] = _createElementVNode$4("span", {
                    class: "cv-sep",
                    "aria-hidden": "true"
                  }, "·", -1)),
                  _createElementVNode$4("button", {
                    type: "button",
                    class: "cv-conn-btn",
                    onClick: _cache[3] || (_cache[3] = _withModifiers(($event) => emit("openSettings"), ["stop"]))
                  }, "去设置")
                ], 64)) : headerShowsServerName.value ? (_openBlock$4(), _createElementBlock$4(_Fragment$4, { key: 1 }, [
                  _cache[16] || (_cache[16] = _createElementVNode$4("span", {
                    class: "cv-sep",
                    "aria-hidden": "true"
                  }, "·", -1)),
                  _createElementVNode$4("span", {
                    class: "cv-conn-server text-truncate",
                    title: normalizedServerName.value
                  }, _toDisplayString$4(normalizedServerName.value), 9, _hoisted_10$2)
                ], 64)) : _createCommentVNode$4("", true),
                showConnDetails.value && __props.enabled && __props.connected && lastMsgText.value ? (_openBlock$4(), _createElementBlock$4(_Fragment$4, { key: 2 }, [
                  _cache[17] || (_cache[17] = _createElementVNode$4("span", {
                    class: "cv-sep cv-hide-sm",
                    "aria-hidden": "true"
                  }, "·", -1)),
                  _createElementVNode$4("span", _hoisted_11$2, _toDisplayString$4(lastMsgText.value), 1)
                ], 64)) : _createCommentVNode$4("", true)
              ], 8, _hoisted_7$3)) : _createCommentVNode$4("", true),
              canOpen.value ? (_openBlock$4(), _createElementBlock$4("button", {
                key: 1,
                type: "button",
                class: "cv-stage-btn cv-open-btn",
                "aria-label": "打开 Cirvel 整页",
                onClick: _cache[4] || (_cache[4] = ($event) => emit("open"))
              }, [
                _createElementVNode$4("span", _hoisted_12$1, _toDisplayString$4(__props.openLabel), 1),
                _createVNode$4(_component_VIcon, {
                  icon: "mdi-chevron-right",
                  size: "15",
                  "aria-hidden": "true"
                })
              ])) : _createCommentVNode$4("", true)
            ], 2)
          ]),
          _createElementVNode$4("div", {
            class: _normalizeClass$4(["cv-stage__main", { "cv-stage__main--clickable": canOpen.value && !__props.loading && !__props.error }]),
            role: canOpen.value && !__props.loading && !__props.error ? "button" : void 0,
            tabindex: canOpen.value && !__props.loading && !__props.error ? 0 : void 0,
            onClick: _cache[9] || (_cache[9] = ($event) => canOpen.value && !__props.loading && !__props.error && emit("open")),
            onKeydown: _cache[10] || (_cache[10] = _withKeys(($event) => canOpen.value && !__props.loading && !__props.error && emit("open"), ["enter"]))
          }, [
            __props.loading ? (_openBlock$4(), _createElementBlock$4("div", _hoisted_14$1, [
              _createVNode$4(_component_VSkeletonLoader, {
                theme: "dark",
                type: "heading, text",
                class: "bg-transparent"
              })
            ])) : (_openBlock$4(), _createElementBlock$4("div", {
              key: 1,
              class: "cv-stage__copy",
              role: __props.error ? "alert" : void 0
            }, [
              !__props.compact && headline.value.eyebrow ? (_openBlock$4(), _createElementBlock$4("div", _hoisted_16$1, _toDisplayString$4(headline.value.eyebrow), 1)) : _createCommentVNode$4("", true),
              (_openBlock$4(), _createBlock$3(_resolveDynamicComponent$1(__props.compact ? "div" : "h1"), { class: "cv-stage__title cv-num" }, {
                default: _withCtx$3(() => [
                  (_openBlock$4(true), _createElementBlock$4(_Fragment$4, null, _renderList$3(visibleLines.value, (seg, idx) => {
                    return _openBlock$4(), _createElementBlock$4(_Fragment$4, { key: idx }, [
                      idx > 0 ? (_openBlock$4(), _createElementBlock$4("br", _hoisted_17$1)) : _createCommentVNode$4("", true),
                      _createElementVNode$4("span", {
                        class: _normalizeClass$4(idx === 0 ? "text-white" : "cv-line-2")
                      }, [
                        seg.prefix ? (_openBlock$4(), _createElementBlock$4(_Fragment$4, { key: 0 }, [
                          _createTextVNode$3(_toDisplayString$4(seg.prefix), 1)
                        ], 64)) : _createCommentVNode$4("", true),
                        seg.accent ? (_openBlock$4(), _createElementBlock$4("span", _hoisted_18$1, _toDisplayString$4(seg.accent), 1)) : _createCommentVNode$4("", true),
                        seg.suffix ? (_openBlock$4(), _createElementBlock$4(_Fragment$4, { key: 2 }, [
                          _createTextVNode$3(_toDisplayString$4(seg.suffix), 1)
                        ], 64)) : _createCommentVNode$4("", true)
                      ], 2)
                    ], 64);
                  }), 128))
                ]),
                _: 1
              })),
              subline.value ? (_openBlock$4(), _createElementBlock$4("p", _hoisted_19$1, _toDisplayString$4(subline.value), 1)) : _createCommentVNode$4("", true),
              __props.error && __props.allowRefresh ? (_openBlock$4(), _createElementBlock$4("div", _hoisted_20$1, [
                _createElementVNode$4("button", {
                  type: "button",
                  class: _normalizeClass$4(["cv-stage-btn cv-pill cv-pill--tide", { "cv-pill--sm": __props.compact }]),
                  disabled: __props.refreshing,
                  "aria-busy": __props.refreshing || void 0,
                  onClick: _cache[5] || (_cache[5] = _withModifiers(($event) => emit("refresh"), ["stop"]))
                }, [
                  _createVNode$4(_component_VIcon, {
                    icon: "mdi-refresh",
                    size: "15",
                    class: _normalizeClass$4({ "cv-spin": __props.refreshing }),
                    "aria-hidden": "true"
                  }, null, 8, ["class"]),
                  _createElementVNode$4("span", null, _toDisplayString$4(__props.compact ? "重试" : "重新加载"), 1)
                ], 10, _hoisted_21$1)
              ])) : !__props.compact && __props.connected && __props.pendingDecisionCount > 0 ? (_openBlock$4(), _createElementBlock$4("div", _hoisted_22$1, [
                _createElementVNode$4("button", {
                  type: "button",
                  class: "cv-stage-btn cv-pill",
                  onClick: _cache[6] || (_cache[6] = ($event) => emit("jumpToPending"))
                }, [
                  _cache[18] || (_cache[18] = _createElementVNode$4("span", {
                    class: "cv-dot cv-dot--disabled",
                    "aria-hidden": "true"
                  }, null, -1)),
                  _createElementVNode$4("span", _hoisted_23$1, _toDisplayString$4(__props.pendingDecisionCount) + " 件事等你决定", 1),
                  _createVNode$4(_component_VIcon, {
                    icon: "mdi-arrow-down",
                    size: "15",
                    "aria-hidden": "true"
                  })
                ])
              ])) : __props.compact && (!__props.hidePendingPill || !__props.connected && canOpen.value) ? (_openBlock$4(), _createElementBlock$4("div", _hoisted_24$1, [
                !__props.hidePendingPill && __props.connected && __props.pendingDecisionCount > 0 && canOpen.value ? (_openBlock$4(), _createElementBlock$4("button", {
                  key: 0,
                  type: "button",
                  class: "cv-stage-btn cv-pill cv-pill--sm",
                  onClick: _cache[7] || (_cache[7] = _withModifiers(($event) => emit("open"), ["stop"]))
                }, [
                  _cache[19] || (_cache[19] = _createElementVNode$4("span", {
                    class: "cv-dot cv-dot--disabled",
                    "aria-hidden": "true"
                  }, null, -1)),
                  _createElementVNode$4("span", _hoisted_25$1, _toDisplayString$4(__props.pendingDecisionCount) + " 件事等你决定", 1),
                  _createVNode$4(_component_VIcon, {
                    icon: "mdi-chevron-right",
                    size: "15",
                    "aria-hidden": "true"
                  })
                ])) : !__props.hidePendingPill && __props.connected && __props.pendingDecisionCount > 0 ? (_openBlock$4(), _createElementBlock$4("span", _hoisted_26$1, [
                  _cache[20] || (_cache[20] = _createElementVNode$4("span", {
                    class: "cv-dot cv-dot--disabled",
                    "aria-hidden": "true"
                  }, null, -1)),
                  _createElementVNode$4("span", _hoisted_27$1, _toDisplayString$4(__props.pendingDecisionCount) + " 件事等你决定", 1)
                ])) : !__props.connected && canOpen.value ? (_openBlock$4(), _createElementBlock$4("button", {
                  key: 2,
                  type: "button",
                  class: "cv-stage-btn cv-pill cv-pill--sm cv-pill--tide",
                  onClick: _cache[8] || (_cache[8] = _withModifiers(($event) => emit("open"), ["stop"]))
                }, [
                  _cache[21] || (_cache[21] = _createElementVNode$4("span", null, "查看连接步骤", -1)),
                  _createVNode$4(_component_VIcon, {
                    icon: "mdi-chevron-right",
                    size: "15",
                    "aria-hidden": "true"
                  })
                ])) : latestArrival.value ? (_openBlock$4(), _createElementBlock$4("span", _hoisted_28$1, [
                  _createVNode$4(_component_VIcon, {
                    icon: "mdi-filmstrip",
                    size: "13"
                  }),
                  _createElementVNode$4("span", _hoisted_29$1, "最新入库 · " + _toDisplayString$4(latestArrival.value.title), 1)
                ])) : _createCommentVNode$4("", true)
              ])) : _createCommentVNode$4("", true)
            ], 8, _hoisted_15$1))
          ], 42, _hoisted_13$1),
          showArrivalsStrip.value || showOnboardingStrip.value ? (_openBlock$4(), _createElementBlock$4("div", _hoisted_30$1, [
            showArrivalsStrip.value ? (_openBlock$4(), _createBlock$3(NewArrivalsStrip, {
              key: 0,
              items: visibleArrivals.value,
              variant: "stage",
              interactive: "",
              "active-id": activeArrival.value?.id ?? null,
              onSelect: _cache[11] || (_cache[11] = ($event) => activeArrivalId.value = $event)
            }, null, 8, ["items", "active-id"])) : (_openBlock$4(), _createBlock$3(OnboardingGuide, {
              key: 1,
              "plugin-key": __props.pluginKey,
              variant: "stage",
              "show-settings-entry": __props.showSettingsEntry,
              onOpenSettings: _cache[12] || (_cache[12] = ($event) => emit("openSettings")),
              onCopyFailed: _cache[13] || (_cache[13] = ($event) => emit("copyFailed"))
            }, null, 8, ["plugin-key", "show-settings-entry"]))
          ])) : _createCommentVNode$4("", true)
        ], 10, _hoisted_1$4)
      ], 2);
    };
  }
});

const CirvelStage = /* @__PURE__ */ _export_sfc(_sfc_main$4, [["__scopeId", "data-v-ca9a880c"]]);

const {defineComponent:_defineComponent$3} = await importShared('vue');

const {resolveComponent:_resolveComponent$3,createVNode:_createVNode$3,openBlock:_openBlock$3,createElementBlock:_createElementBlock$3,createCommentVNode:_createCommentVNode$3,normalizeClass:_normalizeClass$3,toDisplayString:_toDisplayString$3,createElementVNode:_createElementVNode$3,Fragment:_Fragment$3} = await importShared('vue');

const _hoisted_1$3 = ["aria-label"];
const _hoisted_2$3 = {
  key: 0,
  class: "cv-poster-back",
  "aria-hidden": "true"
};
const _hoisted_3$3 = ["aria-label"];
const _hoisted_4$3 = ["src", "alt"];
const _hoisted_5$3 = {
  key: 1,
  class: "cv-poster__placeholder",
  "aria-hidden": "true"
};
const _hoisted_6$3 = {
  key: 2,
  class: "cv-poster__badge cv-num"
};
const {computed: computed$3,ref: ref$1,watch: watch$1} = await importShared('vue');

const _sfc_main$3 = /* @__PURE__ */ _defineComponent$3({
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
    const activeSrc = computed$3(
      () => imageState.value === "broken" ? void 0 : imageState.value === "fallback" ? props.fallbackSrc : props.src || props.fallbackSrc
    );
    function handleError() {
      imageState.value = imageState.value === "primary" && props.fallbackSrc && props.fallbackSrc !== props.src ? "fallback" : "broken";
    }
    function handleLoad(event) {
      const img = event.target;
      if (img?.naturalHeight) isLandscape.value = img.naturalWidth > img.naturalHeight * 1.15;
    }
    const showRealPoster = computed$3(
      () => Boolean(activeSrc.value) && imageState.value !== "broken" && props.kind !== "missing" && props.kind !== "alert"
    );
    const isStacked = computed$3(() => Boolean(props.batchCount && props.batchCount > 1));
    const fallbackIcon = computed$3(
      () => props.kind === "alert" ? "mdi-alert-circle-outline" : props.kind === "batch" ? "mdi-filmstrip-box-multiple" : props.kind === "release" ? "mdi-harddisk" : props.mediaType === "tv" ? "mdi-television-classic" : "mdi-filmstrip"
    );
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent$3("VIcon");
      return _openBlock$3(), _createElementBlock$3("div", {
        class: _normalizeClass$3(["cv-poster-wrap", [`cv-poster-wrap--${__props.size}`, { "cv-poster-wrap--icon-tile": __props.kind === "alert" }]])
      }, [
        __props.kind === "alert" ? (_openBlock$3(), _createElementBlock$3("div", {
          key: 0,
          class: "cv-alert-tile",
          "aria-label": __props.alt
        }, [
          _createVNode$3(_component_VIcon, {
            icon: fallbackIcon.value,
            size: __props.size === "sm" ? 16 : 19
          }, null, 8, ["icon", "size"])
        ], 8, _hoisted_1$3)) : (_openBlock$3(), _createElementBlock$3(_Fragment$3, { key: 1 }, [
          isStacked.value ? (_openBlock$3(), _createElementBlock$3("div", _hoisted_2$3)) : _createCommentVNode$3("", true),
          _createElementVNode$3("div", {
            class: "cv-poster",
            "aria-label": __props.alt
          }, [
            showRealPoster.value ? (_openBlock$3(), _createElementBlock$3("img", {
              key: 0,
              src: activeSrc.value,
              alt: __props.alt,
              class: _normalizeClass$3(["cv-poster__img", { "cv-poster__img--landscape": isLandscape.value }]),
              loading: "lazy",
              onLoad: handleLoad,
              onError: handleError
            }, null, 42, _hoisted_4$3)) : (_openBlock$3(), _createElementBlock$3("div", _hoisted_5$3, [
              _createVNode$3(_component_VIcon, {
                icon: fallbackIcon.value,
                size: __props.size === "sm" ? 15 : __props.size === "lg" ? 20 : 18
              }, null, 8, ["icon", "size"])
            ])),
            isStacked.value && __props.batchCount ? (_openBlock$3(), _createElementBlock$3("span", _hoisted_6$3, _toDisplayString$3(__props.batchCount), 1)) : _createCommentVNode$3("", true)
          ], 8, _hoisted_3$3)
        ], 64))
      ], 2);
    };
  }
});

const MediaPoster = /* @__PURE__ */ _export_sfc(_sfc_main$3, [["__scopeId", "data-v-01cf297a"]]);

const {defineComponent:_defineComponent$2} = await importShared('vue');

const {createElementVNode:_createElementVNode$2,normalizeClass:_normalizeClass$2,toDisplayString:_toDisplayString$2,resolveComponent:_resolveComponent$2,createVNode:_createVNode$2,withCtx:_withCtx$2,createTextVNode:_createTextVNode$2,openBlock:_openBlock$2,createBlock:_createBlock$2,createCommentVNode:_createCommentVNode$2,renderList:_renderList$2,Fragment:_Fragment$2,createElementBlock:_createElementBlock$2} = await importShared('vue');

const _hoisted_1$2 = {
  class: "d-flex flex-column ga-3 cv-min-0",
  "aria-label": "联动概况"
};
const _hoisted_2$2 = { class: "cv-reading-liner" };
const _hoisted_3$2 = { class: "cv-overview-head" };
const _hoisted_4$2 = { class: "d-flex align-center ga-2 cv-min-0" };
const _hoisted_5$2 = ["title"];
const _hoisted_6$2 = { class: "d-flex align-center ga-1 flex-shrink-0" };
const _hoisted_7$2 = { class: "cv-overview-metric__value cv-num" };
const _hoisted_8$2 = { class: "cv-meta cv-overview-metric__label" };
const _hoisted_9$2 = {
  class: "cv-list-reset cv-overview-caps",
  "aria-label": "能力状态"
};
const _hoisted_10$1 = { class: "d-flex align-center ga-2 cv-no-shrink" };
const _hoisted_11$1 = { class: "cv-overview-cap__label" };
const {computed: computed$2} = await importShared('vue');
const _sfc_main$2 = /* @__PURE__ */ _defineComponent$2({
  __name: "OverviewCard",
  props: {
    snapshot: {},
    cardVariant: { default: "elevated" },
    cardClass: { default: "cv-glass-card" },
    showSettingsEntry: { type: Boolean, default: true },
    refreshing: { type: Boolean, default: false }
  },
  emits: ["openSettings", "refresh"],
  setup(__props, { emit: __emit }) {
    const props = __props;
    const emit = __emit;
    const summary = computed$2(() => buildOverviewSummary(props.snapshot));
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent$2("VIcon");
      const _component_VBtn = _resolveComponent$2("VBtn");
      const _component_VDivider = _resolveComponent$2("VDivider");
      const _component_VCard = _resolveComponent$2("VCard");
      return _openBlock$2(), _createElementBlock$2("section", _hoisted_1$2, [
        _cache[4] || (_cache[4] = _createElementVNode$2("div", { class: "cv-overview-section-head" }, [
          _createElementVNode$2("h2", { class: "cv-section-title cv-canvas-pill" }, "联动概况")
        ], -1)),
        _createVNode$2(_component_VCard, {
          variant: __props.cardVariant,
          class: _normalizeClass$2(__props.cardClass)
        }, {
          default: _withCtx$2(() => [
            _createElementVNode$2("div", _hoisted_2$2, [
              _createElementVNode$2("div", _hoisted_3$2, [
                _createElementVNode$2("div", _hoisted_4$2, [
                  _createElementVNode$2("span", {
                    class: _normalizeClass$2(["cv-status-dot", `cv-status-dot--${summary.value.serverTone}`]),
                    "aria-hidden": "true"
                  }, null, 2),
                  _createElementVNode$2("span", {
                    class: "cv-overview-server cv-num text-truncate",
                    title: summary.value.serverLabel
                  }, _toDisplayString$2(summary.value.serverLabel), 9, _hoisted_5$2)
                ]),
                _createElementVNode$2("div", _hoisted_6$2, [
                  _createVNode$2(_component_VBtn, {
                    color: "default",
                    icon: "",
                    size: "x-small",
                    variant: "text",
                    "aria-label": "刷新联动概况",
                    title: "刷新状态",
                    loading: __props.refreshing,
                    disabled: __props.refreshing,
                    onClick: _cache[0] || (_cache[0] = ($event) => emit("refresh"))
                  }, {
                    default: _withCtx$2(() => [
                      _createVNode$2(_component_VIcon, {
                        icon: "mdi-refresh",
                        size: "16"
                      })
                    ]),
                    _: 1
                  }, 8, ["loading", "disabled"]),
                  __props.showSettingsEntry ? (_openBlock$2(), _createBlock$2(_component_VBtn, {
                    key: 0,
                    color: "default",
                    size: "small",
                    variant: "text",
                    class: "cv-overview-settings-btn",
                    onClick: _cache[1] || (_cache[1] = ($event) => emit("openSettings"))
                  }, {
                    default: _withCtx$2(() => [..._cache[3] || (_cache[3] = [
                      _createTextVNode$2(" 设置 ", -1)
                    ])]),
                    _: 1
                  })) : _createCommentVNode$2("", true)
                ])
              ]),
              summary.value.showMetrics ? (_openBlock$2(), _createElementBlock$2(_Fragment$2, { key: 0 }, [
                _createVNode$2(_component_VDivider),
                _createElementVNode$2("div", {
                  class: _normalizeClass$2(["cv-overview-metrics", { "cv-overview-metrics--triple": summary.value.metrics.length >= 3 }]),
                  "aria-label": "累计统计"
                }, [
                  (_openBlock$2(true), _createElementBlock$2(_Fragment$2, null, _renderList$2(summary.value.metrics, (cell, idx) => {
                    return _openBlock$2(), _createElementBlock$2("div", {
                      key: cell.id,
                      class: "cv-overview-metric"
                    }, [
                      _createElementVNode$2("div", {
                        class: _normalizeClass$2(["cv-overview-metric__inner", { "cv-overview-metric__inner--bordered": idx > 0 }])
                      }, [
                        _createElementVNode$2("div", _hoisted_7$2, _toDisplayString$2(cell.value), 1),
                        _createElementVNode$2("div", _hoisted_8$2, _toDisplayString$2(cell.label), 1)
                      ], 2)
                    ]);
                  }), 128))
                ], 2)
              ], 64)) : _createCommentVNode$2("", true),
              _createVNode$2(_component_VDivider),
              _createElementVNode$2("ul", _hoisted_9$2, [
                (_openBlock$2(true), _createElementBlock$2(_Fragment$2, null, _renderList$2(summary.value.capabilities, (cap, idx) => {
                  return _openBlock$2(), _createElementBlock$2("li", {
                    key: cap.id,
                    class: _normalizeClass$2(["cv-overview-cap", { "cv-overview-cap--bordered": idx > 0 }])
                  }, [
                    _createElementVNode$2("div", _hoisted_10$1, [
                      _createElementVNode$2("span", {
                        class: _normalizeClass$2(["cv-cap-dot", `cv-cap-dot--${cap.tone}`]),
                        "aria-hidden": "true"
                      }, null, 2),
                      _createElementVNode$2("span", _hoisted_11$1, _toDisplayString$2(cap.label), 1)
                    ]),
                    cap.clickable && __props.showSettingsEntry ? (_openBlock$2(), _createElementBlock$2("button", {
                      key: 0,
                      type: "button",
                      class: "cv-cap-pill cv-cap-pill--warning",
                      onClick: _cache[2] || (_cache[2] = ($event) => emit("openSettings"))
                    }, [
                      _createElementVNode$2("span", null, _toDisplayString$2(cap.statusText), 1),
                      _createVNode$2(_component_VIcon, {
                        icon: "mdi-chevron-right",
                        size: "14",
                        "aria-hidden": "true"
                      })
                    ])) : (_openBlock$2(), _createElementBlock$2("span", {
                      key: 1,
                      class: _normalizeClass$2(["cv-overview-cap__status cv-num", `cv-overview-cap__status--${cap.tone}`])
                    }, _toDisplayString$2(cap.statusText), 3))
                  ], 2);
                }), 128))
              ])
            ])
          ]),
          _: 1
        }, 8, ["variant", "class"])
      ]);
    };
  }
});

const OverviewCard = /* @__PURE__ */ _export_sfc(_sfc_main$2, [["__scopeId", "data-v-297fdf6a"]]);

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
        spec.value.actions.length > 0 ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_9$1, [
          (_openBlock$1(true), _createElementBlock$1(_Fragment$1, null, _renderList$1(spec.value.actions, (action) => {
            return _openBlock$1(), _createBlock$1(_component_VBtn, {
              key: action.id,
              color: action.variant === "tonal" ? "primary" : "default",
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
          }), 128))
        ])) : _createCommentVNode$1("", true)
      ], 2);
    };
  }
});

const PendingRow = /* @__PURE__ */ _export_sfc(_sfc_main$1, [["__scopeId", "data-v-ff7b783f"]]);

const CLEANUP_KINDS = /* @__PURE__ */ new Set([
  "plex_delete",
  "history_source_cleanup",
  "cloud_delete",
  "release_local"
]);
function filterActivitiesByCategory(items, filter) {
  if (filter === "all") return [...items];
  if (filter === "cleanup") return items.filter((i) => CLEANUP_KINDS.has(i.kind));
  if (filter === "subscribe") return items.filter((i) => i.kind === "subscribe_backfill");
  return items.filter((i) => i.kind === "library_new");
}
function countActivityCategories(items) {
  let cleanup = 0;
  let subscribe = 0;
  let arrivals = 0;
  for (const item of items) {
    if (CLEANUP_KINDS.has(item.kind)) cleanup += 1;
    else if (item.kind === "subscribe_backfill") subscribe += 1;
    else if (item.kind === "library_new") arrivals += 1;
  }
  return { all: items.length, cleanup, subscribe, arrivals };
}
function foldActivitiesByDay(items, windowSeconds = 300) {
  const byDay = [];
  const map = /* @__PURE__ */ new Map();
  for (const item of items) {
    let list = map.get(item.dayGroup);
    if (!list) {
      list = [];
      map.set(item.dayGroup, list);
      byDay.push({ day: item.dayGroup, items: list });
    }
    list.push(item);
  }
  return byDay.map(({ day, items: dayItems }) => {
    const entries = [];
    let idx = 0;
    while (idx < dayItems.length) {
      const current = dayItems[idx];
      if (current.kind === "subscribe_backfill") {
        const batch = [current];
        let cursor = idx + 1;
        while (cursor < dayItems.length && dayItems[cursor].kind === "subscribe_backfill" && Math.abs(current.completedAt - dayItems[cursor].completedAt) <= windowSeconds) {
          batch.push(dayItems[cursor]);
          cursor += 1;
        }
        if (batch.length >= 2) {
          entries.push({
            id: `batch:${current.id}`,
            isBatch: true,
            dayGroup: day,
            timeLabel: current.timeLabel,
            completedAt: current.completedAt,
            title: `${current.title} 等 ${batch.length} 部剧集`,
            posterUrl: current.posterUrl,
            posterFallbackUrl: current.posterFallbackUrl,
            visualKind: current.posterUrl ? "poster" : "batch",
            batchCount: batch.length,
            outcomeTag: { label: "同步订阅进度", tone: "info" },
            summary: "已将 Plex 在库剧集补标为订阅已下载，避免重复下载",
            lead: current,
            items: batch
          });
          idx = cursor;
          continue;
        }
      }
      entries.push({ id: current.id, isBatch: false, dayGroup: day, item: current });
      idx += 1;
    }
    return { day, entries };
  });
}
function sliceFeedGroups(groups, limit) {
  const totalEntries = groups.reduce((sum, g) => sum + g.entries.length, 0);
  const sliced = [];
  let remaining = Math.max(0, limit);
  for (const group of groups) {
    if (remaining <= 0) break;
    const take = group.entries.slice(0, remaining);
    if (take.length > 0) {
      sliced.push({ day: group.day, entries: take });
      remaining -= take.length;
    }
  }
  const shownEntries = sliced.reduce((sum, g) => sum + g.entries.length, 0);
  return {
    groups: sliced,
    totalEntries,
    shownEntries,
    hiddenEntries: Math.max(0, totalEntries - shownEntries)
  };
}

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
const _hoisted_28 = {
  key: 0,
  class: "cv-filter-bar",
  role: "group",
  "aria-label": "筛选活动类型"
};
const _hoisted_29 = ["aria-pressed", "onClick"];
const _hoisted_30 = {
  key: 0,
  class: "cv-filter-pill__count cv-num"
};
const _hoisted_31 = { class: "cv-reading-liner pa-8 text-center text-medium-emphasis" };
const _hoisted_32 = { class: "cv-desc" };
const _hoisted_33 = {
  key: 1,
  class: "d-flex flex-column ga-4"
};
const _hoisted_34 = { class: "cv-reading-liner" };
const _hoisted_35 = { class: "cv-day-header" };
const _hoisted_36 = { class: "cv-day-header__label cv-num" };
const _hoisted_37 = { class: "cv-meta cv-num" };
const _hoisted_38 = { key: 1 };
const _hoisted_39 = ["aria-expanded", "onClick"];
const _hoisted_40 = { class: "cv-min-0" };
const _hoisted_41 = { class: "cv-activity-head cv-break-word" };
const _hoisted_42 = { class: "cv-item-title" };
const _hoisted_43 = { class: "cv-outcome-meta" };
const _hoisted_44 = { class: "cv-desc mt-1" };
const _hoisted_45 = { class: "d-flex align-center ga-2 flex-shrink-0" };
const _hoisted_46 = { class: "d-flex flex-column align-end cv-no-shrink" };
const _hoisted_47 = { class: "cv-meta cv-num" };
const _hoisted_48 = {
  class: "cv-chevron-slot",
  "aria-hidden": "true"
};
const _hoisted_49 = { class: "cv-activity-detail" };
const _hoisted_50 = { class: "cv-group-title cv-num" };
const _hoisted_51 = { class: "d-flex flex-column ga-2 cv-list-reset" };
const _hoisted_52 = { class: "flex-grow-1 cv-min-0 cv-break-word" };
const _hoisted_53 = { class: "cv-desc" };
const _hoisted_54 = { class: "cv-batch-child-title" };
const _hoisted_55 = { class: "cv-meta cv-num" };
const _hoisted_56 = {
  key: 0,
  class: "cv-meta cv-num cv-no-shrink cv-batch-child-time"
};
const _hoisted_57 = { key: 2 };
const _hoisted_58 = { class: "cv-min-0" };
const _hoisted_59 = { class: "cv-activity-head cv-break-word" };
const _hoisted_60 = { class: "cv-item-title" };
const _hoisted_61 = {
  key: 0,
  class: "cv-meta cv-num cv-no-shrink"
};
const _hoisted_62 = { class: "cv-desc mt-1" };
const _hoisted_63 = { class: "d-flex align-center ga-2 flex-shrink-0" };
const _hoisted_64 = { class: "d-flex flex-column align-end cv-no-shrink" };
const _hoisted_65 = {
  key: 0,
  class: "cv-activity-freed cv-num"
};
const _hoisted_66 = { class: "cv-meta cv-num" };
const _hoisted_67 = {
  class: "cv-chevron-slot",
  "aria-hidden": "true"
};
const _hoisted_68 = { class: "cv-activity-detail" };
const _hoisted_69 = { class: "cv-group-title" };
const _hoisted_70 = { class: "d-flex flex-column ga-2 cv-list-reset" };
const _hoisted_71 = { class: "flex-grow-1 cv-min-0 cv-break-word" };
const _hoisted_72 = {
  key: 0,
  class: "cv-meta mt-1"
};
const _hoisted_73 = {
  key: 0,
  class: "cv-meta cv-num cv-no-shrink"
};
const _hoisted_74 = {
  key: 0,
  class: "d-flex flex-wrap align-center justify-center ga-2 pt-1"
};
const _hoisted_75 = { class: "cv-area-overview cv-min-0" };
const {computed,ref,watch} = await importShared('vue');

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
      kept: "mdi-shield-check-outline",
      note: "mdi-information-outline"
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
      ignorePendingItem
    } = useCirvelStatus(bridge.getApi, bridge.getPluginId, bridge.getToast);
    const showAllDecisions = ref(false);
    const waitingExpanded = ref(false);
    const showAllWaiting = ref(false);
    const activeFilter = ref("all");
    const activityLimit = ref(ACTIVITY_INIT);
    const expandedIds = ref([]);
    const cardVariant = computed(() => props.nestedInDialog ? "flat" : "elevated");
    const cardClass = computed(() => props.nestedInDialog ? "border cv-glass-card" : "cv-glass-card");
    const decisionLimit = computed(() => props.twoColumn ? 3 : 6);
    const visibleDecisions = computed(
      () => showAllDecisions.value || decisionItems.value.length <= decisionLimit.value ? decisionItems.value : decisionItems.value.slice(0, decisionLimit.value)
    );
    const hiddenDecisions = computed(() => Math.max(0, decisionItems.value.length - visibleDecisions.value.length));
    const hasUnconfirmedRelease = computed(() => decisionItems.value.some((i) => i.category === "release_unconfirmed"));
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
    const baseActivities = computed(
      () => props.hideNewArrivals ? snapshot.value.activities.filter((i) => i.kind !== "library_new") : snapshot.value.activities
    );
    const categoryCounts = computed(() => countActivityCategories(baseActivities.value));
    const filterOptions = computed(() => {
      const opts = [
        { id: "all", label: "全部", count: categoryCounts.value.all },
        { id: "cleanup", label: "清理与释放", count: categoryCounts.value.cleanup },
        { id: "subscribe", label: "订阅进度", count: categoryCounts.value.subscribe }
      ];
      if (!props.hideNewArrivals && categoryCounts.value.arrivals > 0) {
        opts.push({ id: "arrivals", label: "最近入库", count: categoryCounts.value.arrivals });
      }
      return opts;
    });
    watch(filterOptions, (opts) => {
      if (!opts.some((o) => o.id === activeFilter.value)) activeFilter.value = "all";
    });
    const filteredActivities = computed(() => filterActivitiesByCategory(baseActivities.value, activeFilter.value));
    const foldedAllGroups = computed(() => foldActivitiesByDay(filteredActivities.value));
    const slicedFeed = computed(() => sliceFeedGroups(foldedAllGroups.value, activityLimit.value));
    const groupedFeed = computed(() => slicedFeed.value.groups);
    const hiddenActivities = computed(() => slicedFeed.value.hiddenEntries);
    const totalFoldedEntries = computed(() => slicedFeed.value.totalEntries);
    const isActivitiesExpanded = computed(() => activityLimit.value > ACTIVITY_INIT);
    const emptyActivityMessage = computed(() => {
      if (activeFilter.value === "cleanup") return "最近还没有清理或释放记录。";
      if (activeFilter.value === "subscribe") return "最近还没有同步订阅进度记录。";
      if (activeFilter.value === "arrivals") return "最近还没有新入库记录。";
      return props.hideNewArrivals ? "最近还没有联动清理、释放本地或同步订阅进度记录。" : "最近还没有入库、清理或释放记录。";
    });
    const showWorkspaceGrid = computed(
      () => hasAnyPending.value || snapshot.value.connection.connected || baseActivities.value.length > 0
    );
    const posterSize = computed(() => props.twoColumn && !isNarrow.value ? "lg" : "md");
    const formatTitle = (item) => item.year ? clampTitleBeforeYear(item.title, isNarrow.value ? 34 : 72) : item.title;
    const hasSingleDetail = (item) => item.removed.length > 0 || item.kept.length > 0;
    const isEntryExpandable = (entry) => entry.isBatch || hasSingleDetail(entry.item);
    const isExpanded = (id) => expandedIds.value.includes(id);
    const isPathDetail = (kind) => kind === "file" || kind === "cloud" || kind === "dir";
    function selectFilter(next) {
      if (activeFilter.value === next) return;
      activeFilter.value = next;
      activityLimit.value = ACTIVITY_INIT;
    }
    function detailBlocks(item) {
      const out = [];
      if (item.removed.length) out.push({ heading: item.detailHeading || "已清理", entries: item.removed, kept: false });
      if (item.kept.length) {
        const heading = item.removed.length === 0 ? "未清理原因" : item.kept.some((e) => e.kind === "kept") ? "已保留与原因" : "其他说明";
        out.push({ heading, entries: item.kept, kept: true });
      }
      return out;
    }
    function toggleEntry(entry) {
      if (!isEntryExpandable(entry)) return;
      expandedIds.value = isExpanded(entry.id) ? expandedIds.value.filter((e) => e !== entry.id) : [...expandedIds.value, entry.id];
    }
    function dayEntryItemCount(entries) {
      return entries.reduce((sum, entry) => sum + (entry.isBatch ? entry.items.length : 1), 0);
    }
    function batchShowsChildTimes(batch) {
      return batch.items.some((child) => child.timeLabel !== batch.timeLabel);
    }
    async function handlePendingAction(item, actionId) {
      if (actionId === "open_settings") return emit("openSettings");
      if (actionId === "retry" || actionId === "recheck") return retryPendingItem(item);
      if (actionId === "ignore") return ignorePendingItem(item);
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
              _cache[9] || (_cache[9] = _createElementVNode("div", { class: "cv-section-title mb-1" }, "暂时无法读取插件状态", -1)),
              _createElementVNode("div", _hoisted_4, _toDisplayString(_unref(ensureSentencePeriod)(_unref(errorMessage) || "插件服务可能正在重启，或者网络连接暂时中断")), 1),
              _createVNode(_component_VBtn, {
                color: "primary",
                variant: "flat",
                loading: _unref(refreshing),
                onClick: triggerRefresh
              }, {
                default: _withCtx(() => [..._cache[8] || (_cache[8] = [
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
                        default: _withCtx(() => [..._cache[10] || (_cache[10] = [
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
          showWorkspaceGrid.value ? (_openBlock(), _createElementBlock("div", {
            key: 3,
            class: _normalizeClass(["cv-main-grid cv-min-0", {
              "cv-main-grid--two-col": props.twoColumn,
              "cv-main-grid--has-pending": hasAnyPending.value
            }])
          }, [
            hasAnyPending.value ? (_openBlock(), _createElementBlock("section", _hoisted_11, [
              _unref(decisionItems).length > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_12, [
                _createElementVNode("div", _hoisted_13, [
                  _createElementVNode("div", _hoisted_14, [
                    _cache[11] || (_cache[11] = _createElementVNode("h2", { class: "cv-section-title" }, "等你决定", -1)),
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
                  hasUnconfirmedRelease.value ? (_openBlock(), _createElementBlock("span", _hoisted_15, "确认前不会自动删除文件")) : _createCommentVNode("", true)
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
                    _cache[12] || (_cache[12] = _createElementVNode("h2", { class: "cv-section-title" }, "待继续", -1)),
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
            _unref(snapshot).connection.connected || baseActivities.value.length > 0 ? (_openBlock(), _createElementBlock("section", _hoisted_26, [
              _createElementVNode("div", _hoisted_27, [
                _cache[13] || (_cache[13] = _createElementVNode("h2", { class: "cv-section-title cv-canvas-pill" }, "替你做的", -1)),
                baseActivities.value.length > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_28, [
                  (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(filterOptions.value, (opt) => {
                    return _openBlock(), _createElementBlock("button", {
                      key: opt.id,
                      type: "button",
                      class: _normalizeClass(["cv-filter-pill", { "cv-filter-pill--active": activeFilter.value === opt.id }]),
                      "aria-pressed": activeFilter.value === opt.id,
                      onClick: ($event) => selectFilter(opt.id)
                    }, [
                      _createElementVNode("span", null, _toDisplayString(opt.label), 1),
                      opt.count > 0 ? (_openBlock(), _createElementBlock("span", _hoisted_30, _toDisplayString(opt.count), 1)) : _createCommentVNode("", true)
                    ], 10, _hoisted_29);
                  }), 128))
                ])) : _createCommentVNode("", true)
              ]),
              groupedFeed.value.length === 0 ? (_openBlock(), _createBlock(_component_VCard, {
                key: 0,
                variant: cardVariant.value,
                class: _normalizeClass(cardClass.value)
              }, {
                default: _withCtx(() => [
                  _createElementVNode("div", _hoisted_31, [
                    _createVNode(_component_VIcon, {
                      icon: "mdi-history",
                      size: "24",
                      class: "mb-2"
                    }),
                    _createElementVNode("div", _hoisted_32, _toDisplayString(emptyActivityMessage.value), 1)
                  ])
                ]),
                _: 1
              }, 8, ["variant", "class"])) : (_openBlock(), _createElementBlock("div", _hoisted_33, [
                (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(groupedFeed.value, (group) => {
                  return _openBlock(), _createElementBlock("div", {
                    key: group.day,
                    class: "cv-day-group"
                  }, [
                    _createVNode(_component_VCard, {
                      variant: cardVariant.value,
                      class: _normalizeClass(cardClass.value)
                    }, {
                      default: _withCtx(() => [
                        _createElementVNode("div", _hoisted_34, [
                          _createElementVNode("div", _hoisted_35, [
                            _createElementVNode("span", _hoisted_36, _toDisplayString(group.day), 1),
                            _createElementVNode("span", _hoisted_37, _toDisplayString(dayEntryItemCount(group.entries)) + " 条", 1)
                          ]),
                          _createVNode(_component_VDivider),
                          (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(group.entries, (entry, idx) => {
                            return _openBlock(), _createElementBlock(_Fragment, {
                              key: entry.id
                            }, [
                              idx > 0 ? (_openBlock(), _createBlock(_component_VDivider, { key: 0 })) : _createCommentVNode("", true),
                              entry.isBatch ? (_openBlock(), _createElementBlock("div", _hoisted_38, [
                                _createElementVNode("button", {
                                  type: "button",
                                  class: "cv-row-btn cv-activity-grid",
                                  "aria-expanded": isExpanded(entry.id),
                                  onClick: ($event) => toggleEntry(entry)
                                }, [
                                  _createVNode(MediaPoster, {
                                    kind: entry.visualKind,
                                    src: entry.posterUrl,
                                    "fallback-src": entry.posterFallbackUrl,
                                    alt: entry.title,
                                    "media-type": "tv",
                                    "batch-count": entry.batchCount,
                                    size: posterSize.value
                                  }, null, 8, ["kind", "src", "fallback-src", "alt", "batch-count", "size"]),
                                  _createElementVNode("div", _hoisted_40, [
                                    _createElementVNode("div", _hoisted_41, [
                                      _createElementVNode("span", _hoisted_42, _toDisplayString(entry.title), 1),
                                      _createElementVNode("span", _hoisted_43, _toDisplayString(entry.outcomeTag.label), 1)
                                    ]),
                                    _createElementVNode("div", _hoisted_44, _toDisplayString(entry.summary), 1)
                                  ]),
                                  _createElementVNode("div", _hoisted_45, [
                                    _createElementVNode("div", _hoisted_46, [
                                      _createElementVNode("span", _hoisted_47, _toDisplayString(entry.timeLabel), 1)
                                    ]),
                                    _createElementVNode("span", _hoisted_48, [
                                      _createVNode(_component_VIcon, {
                                        icon: "mdi-chevron-down",
                                        size: "18",
                                        class: _normalizeClass(["cv-chevron text-medium-emphasis", { "cv-chevron--open": isExpanded(entry.id) }])
                                      }, null, 8, ["class"])
                                    ])
                                  ])
                                ], 8, _hoisted_39),
                                _createVNode(_component_VExpandTransition, null, {
                                  default: _withCtx(() => [
                                    _withDirectives(_createElementVNode("div", _hoisted_49, [
                                      _createVNode(_component_VDivider),
                                      _createElementVNode("div", {
                                        class: _normalizeClass(["cv-activity-detail__inner", { "cv-activity-detail__inner--lg": posterSize.value === "lg" }])
                                      }, [
                                        _createElementVNode("div", _hoisted_50, "本次同步的剧集（" + _toDisplayString(entry.items.length) + " 部）", 1),
                                        _createElementVNode("ul", _hoisted_51, [
                                          (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(entry.items, (child) => {
                                            return _openBlock(), _createElementBlock("li", {
                                              key: child.id,
                                              class: "d-flex align-start ga-2"
                                            }, [
                                              _createVNode(_component_VIcon, {
                                                icon: "mdi-playlist-check",
                                                size: "15",
                                                class: "mt-1 flex-shrink-0 text-medium-emphasis"
                                              }),
                                              _createElementVNode("div", _hoisted_52, [
                                                _createElementVNode("div", _hoisted_53, [
                                                  _createElementVNode("span", _hoisted_54, _toDisplayString(child.title), 1),
                                                  child.year ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                                                    _cache[14] || (_cache[14] = _createTextVNode(_toDisplayString(" "), -1)),
                                                    _createElementVNode("span", _hoisted_55, _toDisplayString(child.year), 1)
                                                  ], 64)) : _createCommentVNode("", true),
                                                  _cache[15] || (_cache[15] = _createElementVNode("span", {
                                                    class: "cv-batch-child-sep",
                                                    "aria-hidden": "true"
                                                  }, " · ", -1)),
                                                  _createElementVNode("span", null, _toDisplayString(child.summary), 1)
                                                ])
                                              ]),
                                              batchShowsChildTimes(entry) ? (_openBlock(), _createElementBlock("span", _hoisted_56, _toDisplayString(child.timeLabel), 1)) : _createCommentVNode("", true)
                                            ]);
                                          }), 128))
                                        ])
                                      ], 2)
                                    ], 512), [
                                      [_vShow, isExpanded(entry.id)]
                                    ])
                                  ]),
                                  _: 2
                                }, 1024)
                              ])) : (_openBlock(), _createElementBlock("div", _hoisted_57, [
                                (_openBlock(), _createBlock(_resolveDynamicComponent(hasSingleDetail(entry.item) ? "button" : "div"), {
                                  type: hasSingleDetail(entry.item) ? "button" : void 0,
                                  class: _normalizeClass(["cv-row-btn cv-activity-grid", { "cv-row-btn--static": !hasSingleDetail(entry.item) }]),
                                  "aria-expanded": hasSingleDetail(entry.item) ? isExpanded(entry.id) : void 0,
                                  onClick: ($event) => toggleEntry(entry)
                                }, {
                                  default: _withCtx(() => [
                                    _createVNode(MediaPoster, {
                                      kind: entry.item.visualKind,
                                      src: entry.item.posterUrl,
                                      "fallback-src": entry.item.posterFallbackUrl,
                                      alt: entry.item.title,
                                      "media-type": entry.item.mediaType,
                                      "batch-count": entry.item.batchCount,
                                      size: posterSize.value
                                    }, null, 8, ["kind", "src", "fallback-src", "alt", "media-type", "batch-count", "size"]),
                                    _createElementVNode("div", _hoisted_58, [
                                      _createElementVNode("div", _hoisted_59, [
                                        _createElementVNode("span", _hoisted_60, _toDisplayString(formatTitle(entry.item)), 1),
                                        entry.item.year ? (_openBlock(), _createElementBlock("span", _hoisted_61, _toDisplayString(entry.item.year), 1)) : _createCommentVNode("", true),
                                        _createElementVNode("span", {
                                          class: _normalizeClass(["cv-outcome-meta", { "cv-outcome-meta--warning": entry.item.outcomeTag.tone === "warning" }])
                                        }, _toDisplayString(entry.item.outcomeTag.label), 3)
                                      ]),
                                      _createElementVNode("div", _hoisted_62, _toDisplayString(entry.item.summary), 1)
                                    ]),
                                    _createElementVNode("div", _hoisted_63, [
                                      _createElementVNode("div", _hoisted_64, [
                                        entry.item.freedLabel ? (_openBlock(), _createElementBlock("span", _hoisted_65, _toDisplayString(entry.item.freedLabel), 1)) : _createCommentVNode("", true),
                                        _createElementVNode("span", _hoisted_66, _toDisplayString(entry.item.timeLabel), 1)
                                      ]),
                                      _createElementVNode("span", _hoisted_67, [
                                        hasSingleDetail(entry.item) ? (_openBlock(), _createBlock(_component_VIcon, {
                                          key: 0,
                                          icon: "mdi-chevron-down",
                                          size: "18",
                                          class: _normalizeClass(["cv-chevron text-medium-emphasis", { "cv-chevron--open": isExpanded(entry.id) }])
                                        }, null, 8, ["class"])) : _createCommentVNode("", true)
                                      ])
                                    ])
                                  ]),
                                  _: 2
                                }, 1032, ["type", "class", "aria-expanded", "onClick"])),
                                hasSingleDetail(entry.item) ? (_openBlock(), _createBlock(_component_VExpandTransition, { key: 0 }, {
                                  default: _withCtx(() => [
                                    _withDirectives(_createElementVNode("div", _hoisted_68, [
                                      _createVNode(_component_VDivider),
                                      _createElementVNode("div", {
                                        class: _normalizeClass(["cv-activity-detail__inner", { "cv-activity-detail__inner--lg": posterSize.value === "lg" }])
                                      }, [
                                        (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(detailBlocks(entry.item), (block) => {
                                          return _openBlock(), _createElementBlock("div", {
                                            key: block.heading,
                                            class: "d-flex flex-column ga-2"
                                          }, [
                                            _createElementVNode("div", _hoisted_69, _toDisplayString(block.heading), 1),
                                            _createElementVNode("ul", _hoisted_70, [
                                              (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(block.entries, (detail, eIdx) => {
                                                return _openBlock(), _createElementBlock("li", {
                                                  key: eIdx,
                                                  class: "d-flex align-start ga-2"
                                                }, [
                                                  _createVNode(_component_VIcon, {
                                                    icon: DETAIL_ICONS[detail.kind],
                                                    size: "15",
                                                    class: "mt-1 flex-shrink-0 text-medium-emphasis"
                                                  }, null, 8, ["icon"]),
                                                  _createElementVNode("div", _hoisted_71, [
                                                    _createElementVNode("div", {
                                                      class: _normalizeClass(!block.kept && isPathDetail(detail.kind) ? "cv-mono cv-meta" : "cv-desc")
                                                    }, [
                                                      detail.kind === "note" || detail.kind === "kept" || isPathDetail(detail.kind) || detail.kind === "torrent" ? (_openBlock(true), _createElementBlock(_Fragment, { key: 0 }, _renderList(_unref(splitBreakablePath)(detail.label), (part, pIdx) => {
                                                        return _openBlock(), _createElementBlock(_Fragment, { key: pIdx }, [
                                                          _createTextVNode(_toDisplayString(part), 1),
                                                          _cache[16] || (_cache[16] = _createElementVNode("wbr", null, null, -1))
                                                        ], 64);
                                                      }), 128)) : (_openBlock(), _createElementBlock(_Fragment, { key: 1 }, [
                                                        _createTextVNode(_toDisplayString(detail.label), 1)
                                                      ], 64))
                                                    ], 2),
                                                    detail.reason ? (_openBlock(), _createElementBlock("div", _hoisted_72, _toDisplayString(detail.reason), 1)) : _createCommentVNode("", true)
                                                  ]),
                                                  detail.meta ? (_openBlock(), _createElementBlock("span", _hoisted_73, _toDisplayString(detail.meta), 1)) : _createCommentVNode("", true)
                                                ]);
                                              }), 128))
                                            ])
                                          ]);
                                        }), 128))
                                      ], 2)
                                    ], 512), [
                                      [_vShow, isExpanded(entry.id)]
                                    ])
                                  ]),
                                  _: 2
                                }, 1024)) : _createCommentVNode("", true)
                              ]))
                            ], 64);
                          }), 128))
                        ])
                      ]),
                      _: 2
                    }, 1032, ["variant", "class"])
                  ]);
                }), 128)),
                hiddenActivities.value > 0 || isActivitiesExpanded.value ? (_openBlock(), _createElementBlock("div", _hoisted_74, [
                  hiddenActivities.value > 0 ? (_openBlock(), _createBlock(_component_VBtn, {
                    key: 0,
                    color: "default",
                    variant: "tonal",
                    size: "small",
                    onClick: _cache[5] || (_cache[5] = ($event) => activityLimit.value = hiddenActivities.value <= ACTIVITY_STEP ? totalFoldedEntries.value : activityLimit.value + ACTIVITY_STEP)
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
            ])) : _createCommentVNode("", true),
            _createElementVNode("div", _hoisted_75, [
              _createVNode(OverviewCard, {
                snapshot: _unref(snapshot),
                "card-variant": cardVariant.value,
                "card-class": cardClass.value,
                "show-settings-entry": props.showSettingsEntry,
                refreshing: _unref(refreshing),
                onOpenSettings: _cache[7] || (_cache[7] = ($event) => emit("openSettings")),
                onRefresh: triggerRefresh
              }, null, 8, ["snapshot", "card-variant", "card-class", "show-settings-entry", "refreshing"])
            ])
          ], 2)) : _createCommentVNode("", true)
        ])) : _createCommentVNode("", true)
      ]);
    };
  }
});

const StatusPanel = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-a197ed84"]]);

export { CirvelStage as C, StatusPanel as S };
