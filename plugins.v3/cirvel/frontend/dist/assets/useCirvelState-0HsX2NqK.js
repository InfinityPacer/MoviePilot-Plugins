import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { _ as _export_sfc, P as PluginKeyBox, e as ensureSentencePeriod, f as formatBytes, d as splitBytesValue, h as formatTrimmedNumber, i as formatLastMessageText, C as CirvelMark, a as CirvelWordmark, j as formatProxiedMediaUrl, k as formatRelativeTime, l as isReleasePhase2Item, m as formatClockTime, n as formatDayGroup, o as subscribeCirvelStatusChanged, r as resolveHostGlobalImageCache, p as notifyCirvelStatusChanged, c as createCirvelApi } from './layout-BKIS7Bkp.js';

const {defineComponent:_defineComponent$2} = await importShared('vue');

const {createElementVNode:_createElementVNode$2,toDisplayString:_toDisplayString$2,openBlock:_openBlock$2,createElementBlock:_createElementBlock$2,createCommentVNode:_createCommentVNode$2,resolveComponent:_resolveComponent$2,createVNode:_createVNode$2,normalizeClass:_normalizeClass$2,withCtx:_withCtx$2,renderList:_renderList$2,Fragment:_Fragment$2,createTextVNode:_createTextVNode$2,resolveDynamicComponent:_resolveDynamicComponent$1,createBlock:_createBlock$2} = await importShared('vue');

const _hoisted_1$2 = {
  key: 0,
  class: "cv-solo-bar"
};
const _hoisted_2$2 = { class: "d-flex flex-wrap align-baseline ga-2" };
const _hoisted_3$2 = { class: "text-white text-body-2 font-weight-semibold" };
const _hoisted_4$2 = {
  key: 0,
  class: "cv-solo-muted text-caption cv-num"
};
const _hoisted_5$2 = {
  key: 1,
  class: "cv-card__badge cv-solo-badge cv-num"
};
const _hoisted_6$2 = { class: "d-flex flex-wrap align-baseline ga-2 text-caption" };
const _hoisted_7$2 = { class: "cv-solo-spec" };
const _hoisted_8$2 = { class: "cv-solo-muted cv-num" };
const _hoisted_9$2 = {
  key: 0,
  class: "cv-section-title"
};
const _hoisted_10$2 = {
  key: 1,
  class: "cv-stage-label"
};
const _hoisted_11$2 = { class: "cv-card__media" };
const _hoisted_12$2 = ["src", "alt", "onError"];
const _hoisted_13$2 = {
  key: 1,
  class: "cv-card__empty",
  "aria-hidden": "true"
};
const _hoisted_14$2 = {
  key: 2,
  class: "cv-card__badge cv-num"
};
const _hoisted_15$2 = { class: "cv-card__overlay" };
const _hoisted_16$2 = ["title"];
const _hoisted_17$1 = {
  key: 0,
  class: "cv-card__year cv-num"
};
const _hoisted_18$1 = { class: "cv-card__spec text-truncate" };
const {computed: computed$2,onBeforeUnmount: onBeforeUnmount$2,onMounted: onMounted$2,ref: ref$2,watch: watch$1} = await importShared('vue');

const _sfc_main$2 = /* @__PURE__ */ _defineComponent$2({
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
    const trackRef = ref$2(null);
    const canScrollLeft = ref$2(false);
    const canScrollRight = ref$2(false);
    const imgState = ref$2({});
    const isSoloStage = computed$2(() => props.variant === "stage" && props.items.length === 1);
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
    watch$1(
      () => props.items,
      () => setTimeout(updateScrollState, 50),
      { flush: "post" }
    );
    onMounted$2(() => {
      setTimeout(updateScrollState, 80);
      if (typeof window !== "undefined") window.addEventListener("resize", updateScrollState, { passive: true });
    });
    onBeforeUnmount$2(() => typeof window !== "undefined" && window.removeEventListener("resize", updateScrollState));
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent$2("VIcon");
      const _component_VBtn = _resolveComponent$2("VBtn");
      return _openBlock$2(), _createElementBlock$2("div", {
        class: _normalizeClass$2(["d-flex flex-column ga-2 cv-arrivals cv-min-0", `cv-arrivals--${__props.variant}`]),
        "aria-label": "最近入库影片"
      }, [
        isSoloStage.value ? (_openBlock$2(), _createElementBlock$2("div", _hoisted_1$2, [
          _createElementVNode$2("div", _hoisted_2$2, [
            _cache[2] || (_cache[2] = _createElementVNode$2("span", { class: "cv-solo-kicker text-caption font-weight-semibold" }, "最近入库", -1)),
            _cache[3] || (_cache[3] = _createElementVNode$2("span", {
              class: "cv-solo-sep",
              "aria-hidden": "true"
            }, "·", -1)),
            _createElementVNode$2("span", _hoisted_3$2, _toDisplayString$2(__props.items[0].title), 1),
            __props.items[0].year ? (_openBlock$2(), _createElementBlock$2("span", _hoisted_4$2, _toDisplayString$2(__props.items[0].year), 1)) : _createCommentVNode$2("", true),
            badgeText(__props.items[0]) ? (_openBlock$2(), _createElementBlock$2("span", _hoisted_5$2, _toDisplayString$2(badgeText(__props.items[0])), 1)) : _createCommentVNode$2("", true)
          ]),
          _createElementVNode$2("div", _hoisted_6$2, [
            _createElementVNode$2("span", _hoisted_7$2, _toDisplayString$2(__props.items[0].specLabel), 1),
            _cache[4] || (_cache[4] = _createElementVNode$2("span", {
              class: "cv-solo-sep",
              "aria-hidden": "true"
            }, "·", -1)),
            _createElementVNode$2("span", _hoisted_8$2, _toDisplayString$2(__props.items[0].timeLabel), 1)
          ])
        ])) : (_openBlock$2(), _createElementBlock$2(_Fragment$2, { key: 1 }, [
          _createElementVNode$2("div", {
            class: _normalizeClass$2(["d-flex align-center justify-space-between ga-3", { "px-1": __props.variant === "inline" }])
          }, [
            __props.variant === "inline" ? (_openBlock$2(), _createElementBlock$2("h2", _hoisted_9$2, "最近入库")) : (_openBlock$2(), _createElementBlock$2("span", _hoisted_10$2, "最近入库")),
            canScrollLeft.value || canScrollRight.value ? (_openBlock$2(), _createElementBlock$2("div", {
              key: 2,
              class: _normalizeClass$2(["d-inline-flex align-center ga-1", { "cv-hide-xs": __props.variant === "stage" }])
            }, [
              _createVNode$2(_component_VBtn, {
                "aria-label": "向左浏览新片",
                color: __props.variant === "inline" ? "default" : void 0,
                icon: "",
                size: "x-small",
                variant: __props.variant === "inline" ? "tonal" : "outlined",
                class: _normalizeClass$2({ "cv-stage-nav": __props.variant === "stage" }),
                disabled: !canScrollLeft.value,
                onClick: _cache[0] || (_cache[0] = ($event) => scrollTrack(-1))
              }, {
                default: _withCtx$2(() => [
                  _createVNode$2(_component_VIcon, {
                    icon: "mdi-chevron-left",
                    size: "18"
                  })
                ]),
                _: 1
              }, 8, ["color", "variant", "class", "disabled"]),
              _createVNode$2(_component_VBtn, {
                "aria-label": "向右浏览新片",
                color: __props.variant === "inline" ? "default" : void 0,
                icon: "",
                size: "x-small",
                variant: __props.variant === "inline" ? "tonal" : "outlined",
                class: _normalizeClass$2({ "cv-stage-nav": __props.variant === "stage" }),
                disabled: !canScrollRight.value,
                onClick: _cache[1] || (_cache[1] = ($event) => scrollTrack(1))
              }, {
                default: _withCtx$2(() => [
                  _createVNode$2(_component_VIcon, {
                    icon: "mdi-chevron-right",
                    size: "18"
                  })
                ]),
                _: 1
              }, 8, ["color", "variant", "class", "disabled"])
            ], 2)) : _createCommentVNode$2("", true)
          ], 2),
          _createElementVNode$2("div", {
            class: _normalizeClass$2(["cv-viewport", { "cv-viewport--fade-left": canScrollLeft.value, "cv-viewport--fade-right": canScrollRight.value }])
          }, [
            _createElementVNode$2("div", {
              ref_key: "trackRef",
              ref: trackRef,
              class: _normalizeClass$2(["cv-track", { "cv-track--pair": __props.variant === "stage" && __props.items.length === 2 }]),
              onScrollPassive: updateScrollState
            }, [
              (_openBlock$2(true), _createElementBlock$2(_Fragment$2, null, _renderList$2(__props.items, (item) => {
                return _openBlock$2(), _createBlock$2(_resolveDynamicComponent$1(__props.interactive ? "button" : "div"), {
                  key: item.id,
                  type: __props.interactive ? "button" : void 0,
                  class: _normalizeClass$2(["cv-card", { "cv-card--interactive": __props.interactive, "cv-card--active": __props.interactive && __props.activeId === item.id }]),
                  "aria-pressed": __props.interactive ? __props.activeId === item.id : void 0,
                  onMouseenter: ($event) => __props.interactive && emit("select", item.id),
                  onFocus: ($event) => __props.interactive && emit("select", item.id),
                  onClick: ($event) => __props.interactive && emit("select", item.id)
                }, {
                  default: _withCtx$2(() => [
                    _createElementVNode$2("div", _hoisted_11$2, [
                      resolveCardSrc(item) ? (_openBlock$2(), _createElementBlock$2("img", {
                        key: 0,
                        src: resolveCardSrc(item),
                        alt: item.title,
                        class: "cv-card__img",
                        loading: "lazy",
                        onError: ($event) => handleImgError(item)
                      }, null, 40, _hoisted_12$2)) : (_openBlock$2(), _createElementBlock$2("div", _hoisted_13$2, [
                        _createVNode$2(_component_VIcon, {
                          icon: emptyIcon(item),
                          size: __props.variant === "stage" ? 28 : 22
                        }, null, 8, ["icon", "size"])
                      ])),
                      badgeText(item) ? (_openBlock$2(), _createElementBlock$2("span", _hoisted_14$2, _toDisplayString$2(badgeText(item)), 1)) : _createCommentVNode$2("", true),
                      _cache[5] || (_cache[5] = _createElementVNode$2("div", {
                        class: "cv-card__scrim",
                        "aria-hidden": "true"
                      }, null, -1)),
                      _createElementVNode$2("div", _hoisted_15$2, [
                        _createElementVNode$2("div", {
                          class: "cv-card__title",
                          title: item.title
                        }, [
                          _createTextVNode$2(_toDisplayString$2(item.title), 1),
                          item.year ? (_openBlock$2(), _createElementBlock$2("span", _hoisted_17$1, _toDisplayString$2(item.year), 1)) : _createCommentVNode$2("", true)
                        ], 8, _hoisted_16$2),
                        _createElementVNode$2("div", _hoisted_18$1, _toDisplayString$2(item.specLabel), 1)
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

const NewArrivalsStrip = /* @__PURE__ */ _export_sfc(_sfc_main$2, [["__scopeId", "data-v-0a5d4cfe"]]);

const {defineComponent:_defineComponent$1} = await importShared('vue');

const {createElementVNode:_createElementVNode$1,renderList:_renderList$1,Fragment:_Fragment$1,openBlock:_openBlock$1,createElementBlock:_createElementBlock$1,toDisplayString:_toDisplayString$1,createVNode:_createVNode$1,createCommentVNode:_createCommentVNode$1,resolveComponent:_resolveComponent$1,createTextVNode:_createTextVNode$1,withCtx:_withCtx$1,createBlock:_createBlock$1,normalizeClass:_normalizeClass$1} = await importShared('vue');

const _hoisted_1$1 = {
  key: 0,
  class: "d-flex flex-column ga-2",
  "aria-label": "连接 Cirvel 三步引导"
};
const _hoisted_2$1 = { class: "cv-onboard-grid" };
const _hoisted_3$1 = { class: "d-flex align-center ga-2" };
const _hoisted_4$1 = { class: "cv-onboard-num cv-num" };
const _hoisted_5$1 = { class: "cv-onboard-title" };
const _hoisted_6$1 = { class: "cv-onboard-desc" };
const _hoisted_7$1 = {
  key: 0,
  class: "mt-auto pt-1"
};
const _hoisted_8$1 = {
  key: 1,
  class: "mt-auto pt-1"
};
const _hoisted_9$1 = { class: "cv-reading-liner pa-5" };
const _hoisted_10$1 = { class: "cv-step-grid mb-5" };
const _hoisted_11$1 = { class: "d-flex flex-column ga-4 ma-0 pa-0 cv-list-reset" };
const _hoisted_12$1 = { class: "min-w-0" };
const _hoisted_13$1 = { class: "cv-item-title" };
const _hoisted_14$1 = { class: "cv-desc mt-1" };
const _hoisted_15$1 = {
  key: 0,
  class: "mt-2"
};
const _hoisted_16$1 = { class: "d-flex flex-wrap align-center justify-space-between ga-2" };
const _sfc_main$1 = /* @__PURE__ */ _defineComponent$1({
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
      const _component_VIcon = _resolveComponent$1("VIcon");
      const _component_VBtn = _resolveComponent$1("VBtn");
      const _component_VAvatar = _resolveComponent$1("VAvatar");
      const _component_VDivider = _resolveComponent$1("VDivider");
      const _component_VCard = _resolveComponent$1("VCard");
      return __props.variant === "stage" ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_1$1, [
        _cache[5] || (_cache[5] = _createElementVNode$1("div", { class: "cv-stage-label" }, "三步完成连接", -1)),
        _createElementVNode$1("div", _hoisted_2$1, [
          (_openBlock$1(), _createElementBlock$1(_Fragment$1, null, _renderList$1(STEPS, (step) => {
            return _createElementVNode$1("div", {
              key: step.num,
              class: "cv-onboard-card"
            }, [
              _createElementVNode$1("div", _hoisted_3$1, [
                _createElementVNode$1("span", _hoisted_4$1, _toDisplayString$1(step.num), 1),
                _createElementVNode$1("span", _hoisted_5$1, _toDisplayString$1(step.title), 1)
              ]),
              _createElementVNode$1("p", _hoisted_6$1, _toDisplayString$1(step.stageDesc), 1),
              step.num === 1 ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_7$1, [
                _createVNode$1(PluginKeyBox, {
                  "plugin-key": __props.pluginKey,
                  tone: "stage",
                  onCopyFailed: _cache[0] || (_cache[0] = ($event) => emit("copyFailed"))
                }, null, 8, ["plugin-key"])
              ])) : step.num === 3 && __props.showSettingsEntry ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_8$1, [
                _createVNode$1(_component_VBtn, {
                  size: "small",
                  variant: "outlined",
                  class: "cv-onboard-btn",
                  onClick: _cache[1] || (_cache[1] = ($event) => emit("openSettings"))
                }, {
                  default: _withCtx$1(() => [
                    _cache[4] || (_cache[4] = _createTextVNode$1(" 前往设置", -1)),
                    _createVNode$1(_component_VIcon, {
                      icon: "mdi-chevron-right",
                      size: "16",
                      end: ""
                    })
                  ]),
                  _: 1
                })
              ])) : _createCommentVNode$1("", true)
            ]);
          }), 64))
        ])
      ])) : (_openBlock$1(), _createBlock$1(_component_VCard, {
        key: 1,
        variant: __props.cardVariant,
        class: _normalizeClass$1(__props.cardClass),
        "aria-label": "连接 Cirvel 引导"
      }, {
        default: _withCtx$1(() => [
          _createElementVNode$1("div", _hoisted_9$1, [
            _createElementVNode$1("div", _hoisted_10$1, [
              _createVNode$1(_component_VAvatar, {
                color: "primary",
                variant: "tonal",
                size: "36",
                rounded: "lg"
              }, {
                default: _withCtx$1(() => [
                  _createVNode$1(_component_VIcon, {
                    icon: "mdi-link-variant",
                    size: "19"
                  })
                ]),
                _: 1
              }),
              _cache[6] || (_cache[6] = _createElementVNode$1("div", null, [
                _createElementVNode$1("div", { class: "cv-section-title" }, "还没收到 Cirvel 的消息"),
                _createElementVNode$1("div", { class: "cv-desc mt-1" }, "完成下面三步，Plex 里的入库与删片就会自动同步到这里。")
              ], -1))
            ]),
            _createElementVNode$1("ol", _hoisted_11$1, [
              (_openBlock$1(), _createElementBlock$1(_Fragment$1, null, _renderList$1(STEPS, (step) => {
                return _createElementVNode$1("li", {
                  key: step.num,
                  class: "cv-step-grid"
                }, [
                  _createVNode$1(_component_VAvatar, {
                    color: "primary",
                    variant: "tonal",
                    size: "26",
                    class: "cv-num text-caption font-weight-bold justify-self-center"
                  }, {
                    default: _withCtx$1(() => [
                      _createTextVNode$1(_toDisplayString$1(step.num), 1)
                    ]),
                    _: 2
                  }, 1024),
                  _createElementVNode$1("div", _hoisted_12$1, [
                    _createElementVNode$1("div", _hoisted_13$1, _toDisplayString$1(step.title), 1),
                    _createElementVNode$1("div", _hoisted_14$1, _toDisplayString$1(step.cardDesc), 1),
                    step.num === 1 ? (_openBlock$1(), _createElementBlock$1("div", _hoisted_15$1, [
                      _createVNode$1(PluginKeyBox, {
                        "plugin-key": __props.pluginKey,
                        tone: "surface",
                        onCopyFailed: _cache[2] || (_cache[2] = ($event) => emit("copyFailed"))
                      }, null, 8, ["plugin-key"])
                    ])) : _createCommentVNode$1("", true)
                  ])
                ]);
              }), 64))
            ]),
            _createVNode$1(_component_VDivider, { class: "my-4" }),
            _createElementVNode$1("div", _hoisted_16$1, [
              _cache[8] || (_cache[8] = _createElementVNode$1("span", { class: "cv-meta cv-pretty" }, "联动清理、删除网盘文件、释放本地和通知默认关闭，没打开前不会删除任何文件。", -1)),
              __props.showSettingsEntry ? (_openBlock$1(), _createBlock$1(_component_VBtn, {
                key: 0,
                color: "primary",
                size: "small",
                variant: "tonal",
                onClick: _cache[3] || (_cache[3] = ($event) => emit("openSettings"))
              }, {
                default: _withCtx$1(() => [..._cache[7] || (_cache[7] = [
                  _createTextVNode$1("前往设置", -1)
                ])]),
                _: 1
              })) : _createCommentVNode$1("", true)
            ])
          ])
        ]),
        _: 1
      }, 8, ["variant", "class"]));
    };
  }
});

const OnboardingGuide = /* @__PURE__ */ _export_sfc(_sfc_main$1, [["__scopeId", "data-v-08ab0208"]]);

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
  return { lines: [{ prefix: "媒体库一切就绪" }, { prefix: "有新片会出现在这里" }] };
}
function buildStageSubline(params) {
  if (params.error) {
    return params.compact ? "刷新后再试一次" : ensureSentencePeriod(params.errorMessage || "插件服务可能正在重启，或者网络连接暂时中断");
  }
  if (!params.connected) {
    return params.compact ? "复制插件密钥并在 Cirvel 完成连接" : "完成下面三步，Plex 里的入库与删片就会自动同步到这里。";
  }
  if (params.stats.totalFreedBytes > 0) return `近 7 天 · 累计已腾出 ${formatBytes(params.stats.totalFreedBytes)}`;
  return params.compact && params.serverName ? `近 7 天 · ${params.serverName}` : "近 7 天";
}
function resolveConnectionState(enabled, connected) {
  if (!enabled) return { label: "插件未启用", ariaLabel: "插件未启用", dotTone: "disabled" };
  if (connected) return { label: "已连接", ariaLabel: "已连接 Cirvel", dotTone: "connected" };
  return { label: "未连接", ariaLabel: "等待连接", dotTone: "idle" };
}

const {defineComponent:_defineComponent} = await importShared('vue');

const {openBlock:_openBlock,createElementBlock:_createElementBlock,createCommentVNode:_createCommentVNode,Transition:_Transition,withCtx:_withCtx,createVNode:_createVNode,createElementVNode:_createElementVNode,normalizeClass:_normalizeClass,toDisplayString:_toDisplayString,createTextVNode:_createTextVNode,resolveComponent:_resolveComponent,withModifiers:_withModifiers,Fragment:_Fragment,createBlock:_createBlock,renderList:_renderList,resolveDynamicComponent:_resolveDynamicComponent,withKeys:_withKeys} = await importShared('vue');

const _hoisted_1 = ["data-layout-size-source"];
const _hoisted_2 = {
  class: "cv-stage__bg",
  "aria-hidden": "true"
};
const _hoisted_3 = ["src"];
const _hoisted_4 = ["src"];
const _hoisted_5 = {
  key: 0,
  viewBox: "0 0 64 64",
  class: "cv-stage__emblem",
  "aria-hidden": "true"
};
const _hoisted_6 = { class: "d-flex align-center justify-space-between ga-3 cv-min-0" };
const _hoisted_7 = {
  key: 0,
  class: "d-flex align-center ga-2 flex-shrink-0"
};
const _hoisted_8 = ["aria-label"];
const _hoisted_9 = { class: "d-inline-flex align-center ga-2 cv-no-shrink" };
const _hoisted_10 = { class: "text-white font-weight-medium" };
const _hoisted_11 = ["title"];
const _hoisted_12 = { class: "cv-conn-time cv-no-shrink cv-hide-sm" };
const _hoisted_13 = { class: "cv-open-label" };
const _hoisted_14 = ["role", "tabindex"];
const _hoisted_15 = {
  key: 0,
  class: "cv-skel",
  "aria-busy": "true",
  "aria-label": "正在读取插件状态"
};
const _hoisted_16 = ["role"];
const _hoisted_17 = {
  key: 0,
  class: "cv-eyebrow"
};
const _hoisted_18 = { key: 0 };
const _hoisted_19 = {
  key: 1,
  class: "cv-accent"
};
const _hoisted_20 = { class: "cv-stage__subline cv-num" };
const _hoisted_21 = {
  key: 1,
  class: "d-flex flex-wrap align-center ga-3 cv-meta-row"
};
const _hoisted_22 = {
  key: 2,
  class: "d-flex flex-wrap align-center ga-3 cv-meta-row"
};
const _hoisted_23 = { class: "cv-num" };
const _hoisted_24 = {
  key: 3,
  class: "d-flex flex-wrap align-center ga-2 cv-meta-row"
};
const _hoisted_25 = { class: "cv-num" };
const _hoisted_26 = {
  key: 2,
  class: "d-inline-flex align-center ga-1 cv-latest"
};
const _hoisted_27 = { class: "text-truncate" };
const _hoisted_28 = {
  key: 0,
  class: "cv-stage__lower"
};
const {computed: computed$1,onBeforeUnmount: onBeforeUnmount$1,onMounted: onMounted$1,ref: ref$1,watch} = await importShared('vue');
const _sfc_main = /* @__PURE__ */ _defineComponent({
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
    const activeArrivalId = ref$1(null);
    const failedUrls = ref$1({});
    const entered = ref$1(props.compact);
    const animProgress = ref$1(1);
    const displayedSrc = ref$1(void 0);
    const displayedKey = ref$1("none:empty");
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
    onMounted$1(() => !props.loading && runCountUpOnce());
    onBeforeUnmount$1(() => animRaf !== void 0 && cancelAnimationFrame(animRaf));
    watch(
      () => props.loading,
      (loading) => !loading && runCountUpOnce()
    );
    const visibleArrivals = computed$1(() => props.newArrivals.slice(0, 12));
    const latestArrival = computed$1(() => visibleArrivals.value[0] ?? null);
    const showArrivalsStrip = computed$1(
      () => !props.compact && props.connected && !props.loading && !props.error && visibleArrivals.value.length > 0
    );
    const showOnboardingStrip = computed$1(() => !props.compact && !props.connected && !props.loading && !props.error);
    const activeArrival = computed$1(
      () => !visibleArrivals.value.length ? null : !props.compact && visibleArrivals.value.find((i) => i.id === activeArrivalId.value) || visibleArrivals.value[0]
    );
    const pickSrc = (item) => !item ? { primary: void 0, fallback: void 0 } : props.compact ? {
      primary: item.cardBackdropUrl || item.stageBackdropUrl,
      fallback: item.cardBackdropFallbackUrl || item.stageBackdropFallbackUrl
    } : { primary: item.stageBackdropUrl, fallback: item.stageBackdropFallbackUrl };
    const activeStageSrc = computed$1(() => {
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
    watch(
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
    const hasStageBackdrop = computed$1(() => props.connected && !props.error && Boolean(displayedSrc.value));
    const connState = computed$1(() => resolveConnectionState(props.enabled, props.connected));
    const showConnDetails = computed$1(() => !props.compact || !props.showBrand);
    const lastMsgText = computed$1(() => formatLastMessageText(props.lastMessageRelative));
    const headline = computed$1(
      () => buildStageHeadline({
        connected: props.connected,
        error: props.error,
        stats: props.stats,
        animProgress: props.compact ? 1 : animProgress.value
      })
    );
    const subline = computed$1(
      () => buildStageSubline({
        connected: props.connected,
        error: props.error,
        errorMessage: props.errorMessage,
        stats: props.stats,
        serverName: props.serverName,
        compact: props.compact
      })
    );
    const visibleLines = computed$1(() => props.error && props.compact ? [headline.value.lines[0]] : headline.value.lines);
    return (_ctx, _cache) => {
      const _component_VBtn = _resolveComponent("VBtn");
      const _component_VIcon = _resolveComponent("VIcon");
      const _component_VSkeletonLoader = _resolveComponent("VSkeletonLoader");
      return _openBlock(), _createElementBlock("section", {
        class: _normalizeClass(["cv-stage-wrap", { "cv-stage-wrap--entered": entered.value, "cv-stage-wrap--compact": __props.compact }]),
        "aria-label": "Cirvel 影院舞台"
      }, [
        _createElementVNode("div", {
          class: _normalizeClass(["cv-stage", {
            "cv-stage--full": !__props.compact,
            "cv-stage--compact": __props.compact,
            "cv-stage--dialog": __props.compact && !__props.showBrand,
            "cv-stage--has-backdrop": hasStageBackdrop.value,
            "cv-stage--with-strip": showArrivalsStrip.value || showOnboardingStrip.value
          }]),
          "data-layout-size-source": __props.compact ? "" : void 0
        }, [
          _createElementVNode("div", _hoisted_2, [
            _createVNode(_Transition, { name: "cv-fade" }, {
              default: _withCtx(() => [
                hasStageBackdrop.value ? (_openBlock(), _createElementBlock("img", {
                  key: `amb:${displayedKey.value}`,
                  src: displayedSrc.value,
                  alt: "",
                  class: "cv-stage__ambient"
                }, null, 8, _hoisted_3)) : _createCommentVNode("", true)
              ]),
              _: 1
            }),
            _createVNode(_Transition, { name: "cv-fade" }, {
              default: _withCtx(() => [
                hasStageBackdrop.value ? (_openBlock(), _createElementBlock("img", {
                  key: `fg:${displayedKey.value}`,
                  src: displayedSrc.value,
                  alt: "",
                  class: "cv-stage__backdrop",
                  onError: _cache[0] || (_cache[0] = ($event) => handleImgError(activeArrival.value))
                }, null, 40, _hoisted_4)) : _createCommentVNode("", true)
              ]),
              _: 1
            }),
            !hasStageBackdrop.value ? (_openBlock(), _createElementBlock("svg", _hoisted_5, [..._cache[12] || (_cache[12] = [
              _createElementVNode("path", {
                d: "M44 22a14 14 0 1 0 0 20",
                fill: "none",
                stroke: "currentColor",
                "stroke-width": "2.5",
                "stroke-linecap": "round"
              }, null, -1),
              _createElementVNode("circle", {
                cx: "46",
                cy: "32",
                r: "2.2",
                fill: "#7fd6c8"
              }, null, -1)
            ])])) : _createCommentVNode("", true),
            _cache[13] || (_cache[13] = _createElementVNode("div", { class: "cv-stage__scrim" }, null, -1))
          ]),
          _createElementVNode("header", _hoisted_6, [
            __props.showBrand ? (_openBlock(), _createElementBlock("div", _hoisted_7, [
              _createVNode(CirvelMark, {
                size: __props.compact ? 24 : 30
              }, null, 8, ["size"]),
              _createVNode(CirvelWordmark, {
                height: __props.compact ? 13 : 16,
                tone: "light"
              }, null, 8, ["height"])
            ])) : _createCommentVNode("", true),
            _createElementVNode("div", {
              class: _normalizeClass(["d-flex align-center ga-2 cv-min-0", __props.showBrand ? "justify-end" : "flex-grow-1 justify-space-between"])
            }, [
              !__props.loading && !__props.error ? (_openBlock(), _createElementBlock("div", {
                key: 0,
                class: "cv-stage__conn",
                "aria-label": connState.value.ariaLabel
              }, [
                _createElementVNode("span", _hoisted_9, [
                  _createElementVNode("span", {
                    class: _normalizeClass(["cv-dot", `cv-dot--${connState.value.dotTone}`]),
                    "aria-hidden": "true"
                  }, null, 2),
                  _createElementVNode("span", _hoisted_10, _toDisplayString(connState.value.label), 1)
                ]),
                showConnDetails.value && !__props.enabled && __props.showSettingsEntry ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                  _cache[15] || (_cache[15] = _createElementVNode("span", {
                    class: "cv-sep",
                    "aria-hidden": "true"
                  }, "·", -1)),
                  _createVNode(_component_VBtn, {
                    size: "x-small",
                    variant: "text",
                    class: "cv-conn-btn",
                    onClick: _cache[1] || (_cache[1] = _withModifiers(($event) => emit("openSettings"), ["stop"]))
                  }, {
                    default: _withCtx(() => [..._cache[14] || (_cache[14] = [
                      _createTextVNode("去设置", -1)
                    ])]),
                    _: 1
                  })
                ], 64)) : showConnDetails.value && __props.enabled && __props.connected && __props.serverName ? (_openBlock(), _createElementBlock(_Fragment, { key: 1 }, [
                  _cache[16] || (_cache[16] = _createElementVNode("span", {
                    class: "cv-sep",
                    "aria-hidden": "true"
                  }, "·", -1)),
                  _createElementVNode("span", {
                    class: "cv-conn-server text-truncate",
                    title: __props.serverName
                  }, _toDisplayString(__props.serverName), 9, _hoisted_11)
                ], 64)) : _createCommentVNode("", true),
                showConnDetails.value && __props.enabled && __props.connected && lastMsgText.value ? (_openBlock(), _createElementBlock(_Fragment, { key: 2 }, [
                  _cache[17] || (_cache[17] = _createElementVNode("span", {
                    class: "cv-sep cv-hide-sm",
                    "aria-hidden": "true"
                  }, "·", -1)),
                  _createElementVNode("span", _hoisted_12, _toDisplayString(lastMsgText.value), 1)
                ], 64)) : _createCommentVNode("", true)
              ], 8, _hoisted_8)) : _createCommentVNode("", true),
              __props.compact ? (_openBlock(), _createBlock(_component_VBtn, {
                key: 1,
                size: "x-small",
                variant: "outlined",
                class: "cv-open-btn",
                "aria-label": "打开 Cirvel 整页",
                onClick: _cache[2] || (_cache[2] = ($event) => emit("open"))
              }, {
                default: _withCtx(() => [
                  _createElementVNode("span", _hoisted_13, _toDisplayString(__props.openLabel), 1),
                  _createVNode(_component_VIcon, {
                    icon: "mdi-chevron-right",
                    size: "15",
                    end: ""
                  })
                ]),
                _: 1
              })) : _createCommentVNode("", true)
            ], 2)
          ]),
          _createElementVNode("div", {
            class: _normalizeClass(["cv-stage__main", { "cv-stage__main--clickable": __props.compact && !__props.loading && !__props.error }]),
            role: __props.compact && !__props.loading && !__props.error ? "button" : void 0,
            tabindex: __props.compact && !__props.loading && !__props.error ? 0 : void 0,
            onClick: _cache[7] || (_cache[7] = ($event) => __props.compact && !__props.loading && !__props.error && emit("open")),
            onKeydown: _cache[8] || (_cache[8] = _withKeys(($event) => __props.compact && !__props.loading && !__props.error && emit("open"), ["enter"]))
          }, [
            __props.loading ? (_openBlock(), _createElementBlock("div", _hoisted_15, [
              _createVNode(_component_VSkeletonLoader, {
                theme: "dark",
                type: "heading, text",
                class: "bg-transparent"
              })
            ])) : (_openBlock(), _createElementBlock("div", {
              key: 1,
              class: "cv-stage__copy",
              role: __props.error ? "alert" : void 0
            }, [
              !__props.compact && headline.value.eyebrow ? (_openBlock(), _createElementBlock("div", _hoisted_17, _toDisplayString(headline.value.eyebrow), 1)) : _createCommentVNode("", true),
              (_openBlock(), _createBlock(_resolveDynamicComponent(__props.compact ? "div" : "h1"), { class: "cv-stage__title cv-num" }, {
                default: _withCtx(() => [
                  (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(visibleLines.value, (seg, idx) => {
                    return _openBlock(), _createElementBlock(_Fragment, { key: idx }, [
                      idx > 0 ? (_openBlock(), _createElementBlock("br", _hoisted_18)) : _createCommentVNode("", true),
                      _createElementVNode("span", {
                        class: _normalizeClass(idx === 0 ? "text-white" : "cv-line-2")
                      }, [
                        seg.prefix ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                          _createTextVNode(_toDisplayString(seg.prefix), 1)
                        ], 64)) : _createCommentVNode("", true),
                        seg.accent ? (_openBlock(), _createElementBlock("span", _hoisted_19, _toDisplayString(seg.accent), 1)) : _createCommentVNode("", true),
                        seg.suffix ? (_openBlock(), _createElementBlock(_Fragment, { key: 2 }, [
                          _createTextVNode(_toDisplayString(seg.suffix), 1)
                        ], 64)) : _createCommentVNode("", true)
                      ], 2)
                    ], 64);
                  }), 128))
                ]),
                _: 1
              })),
              _createElementVNode("p", _hoisted_20, _toDisplayString(subline.value), 1),
              __props.error && __props.allowRefresh ? (_openBlock(), _createElementBlock("div", _hoisted_21, [
                _createVNode(_component_VBtn, {
                  rounded: "pill",
                  size: __props.compact ? "x-small" : "small",
                  variant: "outlined",
                  class: "cv-pill cv-pill--tide",
                  loading: __props.refreshing,
                  onClick: _cache[3] || (_cache[3] = _withModifiers(($event) => emit("refresh"), ["stop"]))
                }, {
                  default: _withCtx(() => [
                    _createVNode(_component_VIcon, {
                      icon: "mdi-refresh",
                      size: "15",
                      start: ""
                    }),
                    _createTextVNode(_toDisplayString(__props.compact ? "重试" : "重新加载"), 1)
                  ]),
                  _: 1
                }, 8, ["size", "loading"])
              ])) : !__props.compact && __props.connected && __props.pendingDecisionCount > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_22, [
                _createVNode(_component_VBtn, {
                  rounded: "pill",
                  size: "small",
                  variant: "outlined",
                  class: "cv-pill",
                  onClick: _cache[4] || (_cache[4] = ($event) => emit("jumpToPending"))
                }, {
                  default: _withCtx(() => [
                    _cache[18] || (_cache[18] = _createElementVNode("span", {
                      class: "cv-dot cv-dot--disabled me-2",
                      "aria-hidden": "true"
                    }, null, -1)),
                    _createElementVNode("span", _hoisted_23, _toDisplayString(__props.pendingDecisionCount) + " 件事等你决定", 1),
                    _createVNode(_component_VIcon, {
                      icon: "mdi-arrow-down",
                      size: "15",
                      end: ""
                    })
                  ]),
                  _: 1
                })
              ])) : __props.compact && (!__props.hidePendingPill || !__props.connected) ? (_openBlock(), _createElementBlock("div", _hoisted_24, [
                !__props.hidePendingPill && __props.connected && __props.pendingDecisionCount > 0 ? (_openBlock(), _createBlock(_component_VBtn, {
                  key: 0,
                  rounded: "pill",
                  size: "x-small",
                  variant: "outlined",
                  class: "cv-pill",
                  onClick: _cache[5] || (_cache[5] = _withModifiers(($event) => emit("open"), ["stop"]))
                }, {
                  default: _withCtx(() => [
                    _cache[19] || (_cache[19] = _createElementVNode("span", {
                      class: "cv-dot cv-dot--disabled me-1",
                      "aria-hidden": "true"
                    }, null, -1)),
                    _createElementVNode("span", _hoisted_25, _toDisplayString(__props.pendingDecisionCount) + " 件事等你决定", 1),
                    _createVNode(_component_VIcon, {
                      icon: "mdi-chevron-right",
                      size: "15",
                      end: ""
                    })
                  ]),
                  _: 1
                })) : !__props.connected ? (_openBlock(), _createBlock(_component_VBtn, {
                  key: 1,
                  rounded: "pill",
                  size: "x-small",
                  variant: "outlined",
                  class: "cv-pill cv-pill--tide",
                  onClick: _cache[6] || (_cache[6] = _withModifiers(($event) => emit("open"), ["stop"]))
                }, {
                  default: _withCtx(() => [
                    _cache[20] || (_cache[20] = _createTextVNode(" 查看连接步骤", -1)),
                    _createVNode(_component_VIcon, {
                      icon: "mdi-chevron-right",
                      size: "15",
                      end: ""
                    })
                  ]),
                  _: 1
                })) : latestArrival.value ? (_openBlock(), _createElementBlock("span", _hoisted_26, [
                  _createVNode(_component_VIcon, {
                    icon: "mdi-filmstrip",
                    size: "13"
                  }),
                  _createElementVNode("span", _hoisted_27, "最新入库 · " + _toDisplayString(latestArrival.value.title), 1)
                ])) : _createCommentVNode("", true)
              ])) : _createCommentVNode("", true)
            ], 8, _hoisted_16))
          ], 42, _hoisted_14),
          showArrivalsStrip.value || showOnboardingStrip.value ? (_openBlock(), _createElementBlock("div", _hoisted_28, [
            showArrivalsStrip.value ? (_openBlock(), _createBlock(NewArrivalsStrip, {
              key: 0,
              items: visibleArrivals.value,
              variant: "stage",
              interactive: "",
              "active-id": activeArrival.value?.id ?? null,
              onSelect: _cache[9] || (_cache[9] = ($event) => activeArrivalId.value = $event)
            }, null, 8, ["items", "active-id"])) : (_openBlock(), _createBlock(OnboardingGuide, {
              key: 1,
              "plugin-key": __props.pluginKey,
              variant: "stage",
              "show-settings-entry": __props.showSettingsEntry,
              onOpenSettings: _cache[10] || (_cache[10] = ($event) => emit("openSettings")),
              onCopyFailed: _cache[11] || (_cache[11] = ($event) => emit("copyFailed"))
            }, null, 8, ["plugin-key", "show-settings-entry"]))
          ])) : _createCommentVNode("", true)
        ], 10, _hoisted_1)
      ], 2);
    };
  }
});

const CirvelStage = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-1accd655"]]);

const WAITING_CATS = /* @__PURE__ */ new Set([
  "downloader_offline",
  "disk_offline",
  "cloud_rate_limit",
  "torrent_active"
]);
const RELEASE_PHASE2_DECISION_CATS = /* @__PURE__ */ new Set([
  "protected_tag",
  "admin_required",
  "unsafe"
]);
const DETAIL_HEADINGS = {
  library_new: "入库详情",
  cloud_delete: "已删除网盘文件",
  release_local: "已释放本地",
  server_alert: "故障说明"
};
const ADMIN_FALLBACK = "MoviePilot 里的 Plex 令牌不是服务器管理员令牌，请更换管理员令牌后再试。";
const isAdminSignal = (text) => text.toLowerCase().includes("admin_required") || text.includes("401") || text.includes("管理员令牌");
function resolveCategory(item) {
  if (item.category === "release_unconfirmed" || item.item_id.includes("release_unconfirmed") || item.item_id.includes("confirm_pending") || item.title.includes("待确认释放清单")) {
    return "release_unconfirmed";
  }
  if (item.category === "admin_required" || item.item_id.includes("admin_required") || isAdminSignal(item.reason)) {
    return "admin_required";
  }
  return item.category;
}
function normalizeTitle(rawTitle, existingYear) {
  let clean = rawTitle.trim().replace(/[（(]\.plexmatch[）)]$/i, "").trim() || rawTitle.trim();
  let year = existingYear ?? void 0;
  if (!year && clean.length > 7 && clean.endsWith(")")) {
    const open = clean.lastIndexOf("(");
    const candidate = open > 0 ? clean.slice(open + 1, -1).trim() : "";
    if (/^(19|20)\d{2}$/.test(candidate)) {
      clean = clean.slice(0, open).trim() || clean;
      year = Number(candidate);
    }
  }
  const idx = clean.lastIndexOf(" 第 ");
  if (idx > 0 && clean.endsWith(" 季")) {
    const left = clean.slice(0, idx).trimEnd();
    if (left && !left.endsWith("·")) clean = `${left} · ${clean.slice(idx + 1)}`;
  }
  return { title: clean, year };
}
const normalizeBytePrecision = (text) => text.replace(/\b(\d{1,6})\.(\d)0 (KB|MB|GB)\b/g, "$1.$2 $3").replace(/\b(\d{1,6})\.00 (KB|MB|GB)\b/g, "$1 $2");
function extractArrivalSpec(summary, mediaType) {
  const trimmed = summary.trim();
  if (!trimmed) return mediaType === "tv" ? "已入库剧集" : "已入库";
  const open = trimmed.lastIndexOf("（");
  const close = trimmed.lastIndexOf("）");
  const main = open > 0 && close > open ? trimmed.slice(0, open).trim() : trimmed;
  const quality = open > 0 && close > open ? trimmed.slice(open + 1, close).trim() : "";
  if (mediaType === "tv" || main.includes("集")) {
    const ep = main.replace(/^新增/, "").trim();
    return ep && quality ? `${ep} · ${quality.split("·")[0]?.trim() || quality}` : ep || quality || trimmed;
  }
  return quality || main.replace(/^新增/, "").trim() || trimmed;
}
function hasSizeInText(text, sizeLabel) {
  if (!sizeLabel) return false;
  if (text.includes(sizeLabel)) return true;
  const m = /^(\d+(?:\.\d+)?)\s*([KMGTP]?B)$/i.exec(sizeLabel);
  if (!m) return false;
  const n = Number(m[1]);
  return Number.isFinite(n) && (text.includes(`${n.toFixed(2)} ${m[2]}`) || text.includes(`${n.toFixed(1)} ${m[2]}`));
}
function mapAttentionItem(item, source, smallMap, nowMs) {
  let effSource = source;
  let releaseGroupId;
  let small;
  const releasePhase2 = isReleasePhase2Item(item);
  if (releasePhase2) {
    effSource = "release_local";
  } else if (item.item_id.startsWith("release_small:")) {
    effSource = "release_local";
    releaseGroupId = item.item_id.slice("release_small:".length);
    small = smallMap.get(releaseGroupId);
  } else if (item.item_id.startsWith("release_")) effSource = "release_local";
  else if (item.item_id.startsWith("refresh_")) effSource = "transfer_refresh";
  else if (item.item_id.startsWith("plexmatch")) effSource = "plexmatch";
  const category = resolveCategory(item);
  const group = releasePhase2 ? RELEASE_PHASE2_DECISION_CATS.has(category) ? "decision" : "waiting" : effSource === "transfer_refresh" || effSource === "plexmatch" || !WAITING_CATS.has(category) ? "decision" : "waiting";
  let meta;
  let metaIsPath = false;
  if (small) {
    const l = formatBytes(small.local_size);
    const c = formatBytes(small.cloud_size);
    if (!hasSizeInText(item.reason, l) || !hasSizeInText(item.reason, c)) meta = `本地 ${l} · 网盘 ${c}`;
  } else {
    const parts = [];
    if (item.location && !item.reason.includes(item.location)) {
      parts.push(item.location);
      metaIsPath = item.location.startsWith("/");
    }
    if (item.size && item.size > 0) {
      const sz = formatBytes(item.size);
      if (sz && !hasSizeInText(item.reason, sz)) parts.push(sz);
    }
    if (parts.length) meta = parts.join(" · ");
  }
  const { title, year } = normalizeTitle(item.title, item.year ?? small?.year);
  const rawReason = category === "admin_required" && item.reason.trim().toLowerCase() === "admin_required" ? ADMIN_FALLBACK : item.reason;
  return {
    id: item.item_id,
    source: effSource,
    category,
    group,
    title,
    subtitle: year ? String(year) : void 0,
    reason: ensureSentencePeriod(normalizeBytePrecision(rawReason)),
    meta,
    metaIsPath,
    timeLabel: item.created_at > 0 ? formatRelativeTime(item.created_at, nowMs) : "",
    retryable: item.retryable,
    preventIgnore: releasePhase2 || void 0,
    createdAt: item.created_at,
    releaseGroupId,
    localSizeLabel: small ? formatBytes(small.local_size) : void 0,
    cloudSizeLabel: small ? formatBytes(small.cloud_size) : void 0
  };
}
function mapCleanupActivity(act, nowMs, useCache) {
  const removed = [
    ...act.deleted_files.map((file) => {
      const sz = formatBytes(file.size ?? (file.freed_size > 0 ? file.freed_size : null)) || void 0;
      const isCloud = Boolean(file.storage && file.storage !== "local");
      return {
        kind: isCloud ? "cloud" : "file",
        label: file.path || file.name,
        meta: isCloud ? [file.storage, sz].filter(Boolean).join(" · ") : sz
      };
    }),
    ...act.removed_torrents.map((t) => ({
      kind: "torrent",
      label: t.name || t.hash,
      meta: t.downloader || void 0
    })),
    ...act.deleted_history_count > 0 ? [{ kind: "history", label: `${act.deleted_history_count} 条整理记录` }] : [],
    ...act.removed_dirs.length ? [
      {
        kind: "dir",
        label: act.removed_dirs.length === 1 ? `已移走空文件夹 ${act.removed_dirs[0]}` : `已移走 ${act.removed_dirs.length} 个空文件夹`
      }
    ] : []
  ];
  const summary = normalizeBytePrecision(act.summary);
  const kept = [
    ...act.kept_torrents.map((t) => ({
      kind: "kept",
      label: t.downloader ? `${t.name}（${t.downloader}）` : t.name,
      reason: t.reason ?? void 0
    })),
    ...act.kept_notes.map((n) => n.trim()).filter(
      (n) => n && (act.kept_torrents.length > 0 || !summary.includes(n) && !(act.kind === "release_local" && n.includes("保持原样") && summary.includes("播放记录")))
    ).map((label) => ({ kind: "kept", label }))
  ];
  const { title, year } = normalizeTitle(act.title, act.year);
  const poster = formatProxiedMediaUrl(act.poster, "poster", useCache);
  const visualKind = act.kind === "server_alert" ? "alert" : act.poster ? "poster" : act.item_count > 1 ? "batch" : act.kind === "release_local" ? "release" : "missing";
  return {
    id: act.activity_id,
    kind: act.kind,
    dayGroup: formatDayGroup(act.completed_at, nowMs),
    timeLabel: formatClockTime(act.completed_at),
    completedAt: act.completed_at,
    title,
    year,
    mediaType: act.media_type ?? void 0,
    visualKind,
    posterUrl: poster.primary,
    posterFallbackUrl: poster.fallback,
    batchCount: act.item_count > 1 && (act.kind === "library_new" || act.media_type === "tv" || !act.poster) ? act.item_count : void 0,
    freedLabel: act.freed_bytes > 0 ? formatBytes(act.freed_bytes) : void 0,
    summary,
    removed,
    kept,
    detailHeading: DETAIL_HEADINGS[act.kind]
  };
}
function mapSubscribeActivity(act, nowMs, useCache) {
  const { title, year } = normalizeTitle(act.title, act.year);
  const poster = formatProxiedMediaUrl(act.poster, "poster", useCache);
  return {
    id: act.activity_id,
    kind: "subscribe_backfill",
    dayGroup: formatDayGroup(act.completed_at, nowMs),
    timeLabel: formatClockTime(act.completed_at),
    completedAt: act.completed_at,
    title,
    year,
    mediaType: "tv",
    visualKind: poster.primary ? "poster" : "missing",
    posterUrl: poster.primary,
    posterFallbackUrl: poster.fallback,
    summary: act.summary,
    removed: act.episodes.length ? [{ kind: "subscribe", label: `本次补进第 ${act.episodes.join("、")} 集`, meta: `共 ${act.episodes.length} 集` }] : [],
    kept: [],
    detailHeading: "订阅集数补齐"
  };
}
function buildServerNotices(status) {
  const servers = status.servers ?? [];
  if (!servers.length) {
    return [
      {
        id: "plex-not-configured",
        tone: "warning",
        title: "还没有配置 Plex",
        message: "请先到 MoviePilot 系统设置添加 Plex 媒体服务器，再配合 Cirvel 同步与清理。"
      }
    ];
  }
  const notices = [];
  for (const srv of servers) {
    if (srv.error) {
      notices.push(
        isAdminSignal(srv.error) ? {
          id: `plex-admin:${srv.name}`,
          tone: "error",
          title: `「${srv.name}」不是管理员令牌`,
          message: "MoviePilot 里的 Plex 令牌不是服务器管理员令牌，请在系统设置更换管理员令牌后再试。",
          canRetry: true
        } : {
          id: `plex-err:${srv.name}`,
          tone: "error",
          title: `无法连接「${srv.name}」`,
          message: `${ensureSentencePeriod(srv.error)}请在 MoviePilot 系统设置检查 Plex 地址与令牌。`,
          canRetry: true
        }
      );
    } else if (srv.libraries_error) {
      notices.push({
        id: `plex-lib:${srv.name}`,
        tone: "error",
        title: `读不到「${srv.name}」的媒体库`,
        message: `${ensureSentencePeriod(srv.libraries_error)}请确认 Plex 在线并有权限访问媒体库。`,
        canRetry: true
      });
    }
  }
  return notices;
}
function mapCirvelStatusToViewModel(status, nowMs = Date.now(), useCache = false) {
  const smallMap = /* @__PURE__ */ new Map();
  for (const s of [...status.small_confirm_items ?? [], ...status.release_local?.small_confirm_items ?? []])
    smallMap.set(s.group_id, s);
  const seenPending = /* @__PURE__ */ new Set();
  const pendingItems = [];
  const sources = [
    ["system", status.attention_items ?? []],
    ["linked_cleanup", status.linked_cleanup?.attention_items ?? []],
    ["transfer_refresh", status.transfer_refresh?.attention_items ?? []],
    ["plexmatch", status.plexmatch?.attention_items ?? []]
  ];
  for (const [src, list] of sources) {
    for (const item of list) {
      if (seenPending.has(item.item_id)) continue;
      seenPending.add(item.item_id);
      pendingItems.push(mapAttentionItem(item, src, smallMap, nowMs));
    }
  }
  const rl = status.release_local;
  if (rl?.enabled && !rl.confirmed && !pendingItems.some((i) => i.category === "release_unconfirmed")) {
    pendingItems.unshift({
      id: "release_unconfirmed",
      source: "release_local",
      category: "release_unconfirmed",
      group: "decision",
      title: "待确认释放清单",
      reason: "释放本地已打开但尚未确认清单，确认前不会自动删除本地文件。",
      timeLabel: "",
      retryable: false,
      createdAt: Math.floor(nowMs / 1e3)
    });
  }
  pendingItems.sort((a, b) => b.createdAt - a.createdAt);
  const seenAct = /* @__PURE__ */ new Set();
  const cleanupRaw = [];
  const subRaw = [];
  for (const entry of [
    ...status.recent_activities ?? [],
    ...status.linked_cleanup?.recent_activities ?? [],
    ...status.subscribe_backfill?.recent_activities ?? []
  ]) {
    if (seenAct.has(entry.activity_id)) continue;
    seenAct.add(entry.activity_id);
    if (entry.kind === "subscribe_backfill") subRaw.push(entry);
    else cleanupRaw.push(entry);
  }
  const newArrivals = cleanupRaw.filter((a) => a.kind === "library_new").map((a) => {
    const { title, year } = normalizeTitle(a.title, a.year);
    const stageMedia = formatProxiedMediaUrl(a.backdrop, "stage", useCache);
    const cardMedia = formatProxiedMediaUrl(a.backdrop, "card", useCache);
    return {
      id: a.activity_id,
      title,
      year,
      mediaType: a.media_type ?? void 0,
      specLabel: extractArrivalSpec(a.summary, a.media_type),
      timeLabel: formatRelativeTime(a.completed_at, nowMs),
      completedAt: a.completed_at,
      stageBackdropUrl: stageMedia.primary,
      stageBackdropFallbackUrl: stageMedia.fallback,
      cardBackdropUrl: cardMedia.primary,
      cardBackdropFallbackUrl: cardMedia.fallback,
      itemCount: a.item_count > 1 ? a.item_count : void 0
    };
  }).sort((a, b) => b.completedAt - a.completedAt);
  return {
    enabled: status.enabled,
    hostCompatWarning: status.host_compat && !status.host_compat.history_deleted_supported && status.host_compat.message ? ensureSentencePeriod(status.host_compat.message) : void 0,
    serverNotices: buildServerNotices(status),
    connection: {
      connected: status.connection.connected,
      lastMessageRelative: status.connection.last_message_at !== null ? formatRelativeTime(status.connection.last_message_at, nowMs) : void 0,
      serverName: status.connection.last_server_name || status.servers?.[0]?.name || void 0,
      pluginKey: status.connection.plugin_key
    },
    stats: {
      weekAddedTitles: Math.max(0, status.stats?.week_added_titles ?? 0),
      weekFreedBytes: Math.max(0, status.stats?.week_freed_bytes ?? 0),
      totalFreedBytes: Math.max(0, status.stats?.total_freed_bytes ?? 0)
    },
    keptLocalCount: Math.max(0, status.kept_local_count ?? rl?.kept_local_count ?? 0),
    releaseLocal: {
      enabled: Boolean(rl?.enabled),
      confirmed: Boolean(rl?.confirmed),
      confirmedMinDays: rl?.confirmed_min_days ?? null,
      minSeedingDays: rl?.min_seeding_days ?? 7
    },
    newArrivals,
    pendingItems,
    activities: [
      ...cleanupRaw.map((a) => mapCleanupActivity(a, nowMs, useCache)),
      ...subRaw.map((a) => mapSubscribeActivity(a, nowMs, useCache))
    ].sort((a, b) => b.completedAt - a.completedAt)
  };
}
const createEmptyStatusViewModel = () => ({
  enabled: true,
  serverNotices: [],
  connection: { connected: false, pluginKey: "" },
  stats: { weekAddedTitles: 0, weekFreedBytes: 0, totalFreedBytes: 0 },
  keptLocalCount: 0,
  releaseLocal: { enabled: false, confirmed: false, confirmedMinDays: null, minSeedingDays: 7 },
  newArrivals: [],
  pendingItems: [],
  activities: []
});

const {computed,onBeforeUnmount,onMounted,ref} = await importShared('vue');
function useCirvelStatus(getApi, getPluginId, getToast) {
  const api = createCirvelApi(getApi, getPluginId);
  const rawStatus = ref(null);
  const snapshot = ref(createEmptyStatusViewModel());
  const isLoading = ref(true);
  const errorMessage = ref(null);
  const refreshing = ref(false);
  const busyIds = ref([]);
  let useGlobalImageCache = false;
  let unsubscribe = null;
  function applyStatus(data) {
    rawStatus.value = data;
    snapshot.value = mapCirvelStatusToViewModel(data, Date.now(), useGlobalImageCache);
    errorMessage.value = null;
  }
  async function fetchStatus(options) {
    const force = Boolean(options?.forceRefresh);
    if (!options?.silent && !rawStatus.value) isLoading.value = true;
    if (force) refreshing.value = true;
    try {
      const [globalCache, res] = await Promise.all([
        resolveHostGlobalImageCache(getApi()),
        force ? api.refreshStatus() : api.getStatus()
      ]);
      useGlobalImageCache = globalCache;
      if (res.ok && res.data) {
        applyStatus(res.data);
        if (force) getToast()?.success?.(res.message || "状态已更新");
      } else {
        errorMessage.value = res.message;
        if (force) getToast()?.error?.(res.message);
      }
    } finally {
      isLoading.value = false;
      refreshing.value = false;
    }
  }
  async function runBusy(id, fn) {
    if (busyIds.value.includes(id)) return;
    busyIds.value = [...busyIds.value, id];
    try {
      await fn();
    } finally {
      busyIds.value = busyIds.value.filter((entry) => entry !== id);
    }
  }
  const runTaskAction = (item, kind) => runBusy(item.id, async () => {
    const res = kind === "retry" ? await api.retryTask(item.id) : await api.ignoreTask(item.id);
    if (res.data) applyStatus(res.data);
    if (res.ok) {
      getToast()?.success?.(res.message || (kind === "retry" ? "已安排立即重试" : "已忽略该项"));
      notifyCirvelStatusChanged();
    } else {
      getToast()?.error?.(res.message);
    }
  });
  onMounted(() => {
    unsubscribe = subscribeCirvelStatusChanged(() => void fetchStatus({ silent: true }));
    void fetchStatus();
  });
  onBeforeUnmount(() => unsubscribe?.());
  const decisionItems = computed(() => snapshot.value.pendingItems.filter((i) => i.group === "decision"));
  const waitingItems = computed(() => snapshot.value.pendingItems.filter((i) => i.group === "waiting"));
  return {
    rawStatus,
    snapshot,
    decisionItems,
    waitingItems,
    activeDecisionCount: computed(() => decisionItems.value.length),
    activeWaitingCount: computed(() => waitingItems.value.length),
    isLoading,
    isError: computed(() => Boolean(errorMessage.value)),
    errorMessage,
    refreshing,
    busyIds,
    refresh: () => refreshing.value ? Promise.resolve() : fetchStatus({ forceRefresh: true }),
    silentPoll: () => refreshing.value || isLoading.value ? Promise.resolve() : fetchStatus({ silent: true }),
    retryPendingItem: (item) => runTaskAction(item, "retry"),
    ignorePendingItem: (item) => runTaskAction(item, "ignore"),
    decideReleaseSmall: (item, action) => runBusy(item.id, async () => {
      const res = await api.decideReleaseSmall(item.releaseGroupId || item.id.replace(/^release_small:/, ""), action);
      if (res.ok) {
        getToast()?.success?.(
          res.message || (action === "force_release" ? "已开始释放本地文件" : "已保留本地，不再自动释放")
        );
        await fetchStatus({ silent: true });
        notifyCirvelStatusChanged();
      } else {
        getToast()?.error?.(res.message);
      }
    })
  };
}

export { CirvelStage as C, NewArrivalsStrip as N, OnboardingGuide as O, createEmptyStatusViewModel as c, useCirvelStatus as u };
