import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { a as formatBytes, i as formatLastMessageText, C as CirvelMark, h as CirvelWordmark, _ as _export_sfc } from './layout-N7zMtpuK.js';

const {defineComponent:_defineComponent} = await importShared('vue');

const {openBlock:_openBlock,createElementBlock:_createElementBlock,createCommentVNode:_createCommentVNode,createElementVNode:_createElementVNode,createVNode:_createVNode,normalizeClass:_normalizeClass,toDisplayString:_toDisplayString,withModifiers:_withModifiers,Fragment:_Fragment,resolveComponent:_resolveComponent,createTextVNode:_createTextVNode,withKeys:_withKeys} = await importShared('vue');

const _hoisted_1 = {
  class: "cv-mini-stage__bg",
  "aria-hidden": "true"
};
const _hoisted_2 = ["src"];
const _hoisted_3 = ["src"];
const _hoisted_4 = {
  key: 2,
  viewBox: "0 0 64 64",
  class: "cv-mini-stage__emblem",
  "aria-hidden": "true"
};
const _hoisted_5 = {
  class: "cv-mini-stage__inner",
  "data-layout-size-source": ""
};
const _hoisted_6 = { class: "cv-mini-stage__head" };
const _hoisted_7 = {
  key: 0,
  class: "cv-mini-stage__brand"
};
const _hoisted_8 = {
  key: 1,
  class: "cv-mini-stage__conn cv-mini-stage__conn--wide"
};
const _hoisted_9 = { class: "cv-mini-stage__conn-state" };
const _hoisted_10 = ["title"];
const _hoisted_11 = { class: "cv-mini-stage__time cv-hide-xs" };
const _hoisted_12 = { class: "cv-mini-stage__head-right" };
const _hoisted_13 = {
  key: 0,
  class: "cv-mini-stage__conn"
};
const _hoisted_14 = {
  key: 0,
  class: "cv-mini-stage__skeleton",
  "aria-busy": "true",
  "aria-label": "正在读取 Cirvel 状态"
};
const _hoisted_15 = {
  key: 1,
  class: "cv-mini-stage__body",
  role: "alert"
};
const _hoisted_16 = { class: "cv-mini-stage__foot" };
const _hoisted_17 = ["disabled"];
const _hoisted_18 = { class: "cv-mini-stage__headline cv-num" };
const _hoisted_19 = { class: "cv-mini-stage__line-1" };
const _hoisted_20 = {
  key: 1,
  class: "cv-mini-stage__accent"
};
const _hoisted_21 = { class: "cv-mini-stage__line-2" };
const _hoisted_22 = {
  key: 1,
  class: "cv-mini-stage__accent"
};
const _hoisted_23 = { class: "cv-mini-stage__sub cv-num" };
const _hoisted_24 = {
  key: 0,
  class: "cv-mini-stage__foot"
};
const _hoisted_25 = { class: "cv-num" };
const _hoisted_26 = {
  key: 2,
  class: "cv-mini-stage__latest"
};
const _hoisted_27 = { class: "cv-mini-stage__latest-title" };
const {computed,ref,watch} = await importShared('vue');
const _sfc_main = /* @__PURE__ */ _defineComponent({
  __name: "CirvelMiniStage",
  props: {
    snapshot: {},
    activeDecisionCount: {},
    loading: { type: Boolean, default: false },
    error: { type: Boolean, default: false },
    refreshing: { type: Boolean, default: false },
    allowRefresh: { type: Boolean, default: true },
    showBrand: { type: Boolean, default: true },
    openLabel: { default: "进入" },
    hidePendingPill: { type: Boolean, default: false },
    showSettingsEntry: { type: Boolean, default: false }
  },
  emits: ["open", "refresh", "openSettings"],
  setup(__props, { emit: __emit }) {
    const props = __props;
    const emit = __emit;
    const backdropState = ref("primary");
    const latestArrival = computed(() => props.snapshot.newArrivals[0] ?? null);
    const stageBackdropSrc = computed(() => {
      if (backdropState.value === "broken" || !props.snapshot.connection.connected || props.error) return void 0;
      const primary = latestArrival.value?.cardBackdropUrl || latestArrival.value?.stageBackdropUrl;
      const fallback = latestArrival.value?.cardBackdropFallbackUrl || latestArrival.value?.stageBackdropFallbackUrl;
      if (backdropState.value === "fallback") return fallback;
      return primary || fallback;
    });
    watch(latestArrival, () => {
      backdropState.value = "primary";
    });
    function handleBackdropError() {
      const fallback = latestArrival.value?.cardBackdropFallbackUrl || latestArrival.value?.stageBackdropFallbackUrl;
      const primary = latestArrival.value?.cardBackdropUrl || latestArrival.value?.stageBackdropUrl;
      if (backdropState.value === "primary" && fallback && fallback !== primary) {
        backdropState.value = "fallback";
      } else {
        backdropState.value = "broken";
      }
    }
    const widgetHeadline = computed(() => {
      if (!props.snapshot.connection.connected) {
        return {
          line1: { prefix: "连上 ", accent: "Cirvel" },
          line2: { prefix: "入库与删片自动同步" }
        };
      }
      const { weekAddedTitles, weekFreedBytes, totalFreedBytes } = props.snapshot.stats;
      if (weekAddedTitles > 0 && weekFreedBytes > 0) {
        return {
          line1: { prefix: "新增 ", accent: String(weekAddedTitles), suffix: " 部影片" },
          line2: { prefix: "腾出 ", accent: formatBytes(weekFreedBytes) }
        };
      }
      if (weekAddedTitles > 0) {
        return {
          line1: { prefix: "新增 ", accent: String(weekAddedTitles), suffix: " 部影片" },
          line2: { prefix: "Plex 里随时能看" }
        };
      }
      if (weekFreedBytes > 0) {
        return {
          line1: { prefix: "本地更轻了" },
          line2: { prefix: "腾出 ", accent: formatBytes(weekFreedBytes) }
        };
      }
      if (totalFreedBytes > 0) {
        return {
          line1: { prefix: "媒体库一切就绪" },
          line2: { prefix: "累计腾出 ", accent: formatBytes(totalFreedBytes) }
        };
      }
      return {
        line1: { prefix: "媒体库一切就绪" },
        line2: { prefix: "有新片会出现在这里" }
      };
    });
    const widgetSubline = computed(() => {
      if (!props.snapshot.connection.connected) {
        return "复制插件密钥并在 Cirvel 完成连接";
      }
      if (props.snapshot.stats.totalFreedBytes > 0) {
        return `近 7 天 · 累计已腾出 ${formatBytes(props.snapshot.stats.totalFreedBytes)}`;
      }
      return props.snapshot.connection.serverName ? `近 7 天 · ${props.snapshot.connection.serverName}` : "近 7 天";
    });
    const lastMsgText = computed(() => formatLastMessageText(props.snapshot.connection.lastMessageRelative));
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent("VIcon");
      return _openBlock(), _createElementBlock("div", {
        class: _normalizeClass(["cv-mini-stage", { "cv-mini-stage--dialog": !__props.showBrand }])
      }, [
        _createElementVNode("div", _hoisted_1, [
          stageBackdropSrc.value ? (_openBlock(), _createElementBlock("img", {
            key: 0,
            src: stageBackdropSrc.value,
            alt: "",
            class: "cv-mini-stage__ambient"
          }, null, 8, _hoisted_2)) : _createCommentVNode("", true),
          stageBackdropSrc.value ? (_openBlock(), _createElementBlock("img", {
            key: 1,
            src: stageBackdropSrc.value,
            alt: "",
            class: "cv-mini-stage__backdrop",
            onError: handleBackdropError
          }, null, 40, _hoisted_3)) : (_openBlock(), _createElementBlock("svg", _hoisted_4, [..._cache[7] || (_cache[7] = [
            _createElementVNode("path", {
              d: "M44 22a14 14 0 1 0 0 20",
              fill: "none",
              stroke: "currentColor",
              "stroke-width": "2.6",
              "stroke-linecap": "round"
            }, null, -1),
            _createElementVNode("circle", {
              cx: "46",
              cy: "32",
              r: "2.2",
              fill: "#7fd6c8"
            }, null, -1)
          ])])),
          _cache[8] || (_cache[8] = _createElementVNode("div", { class: "cv-mini-stage__scrim" }, null, -1))
        ]),
        _createElementVNode("div", _hoisted_5, [
          _createElementVNode("header", _hoisted_6, [
            __props.showBrand ? (_openBlock(), _createElementBlock("div", _hoisted_7, [
              _createVNode(CirvelMark, { size: 24 }),
              _createVNode(CirvelWordmark, {
                height: 13,
                tone: "light"
              })
            ])) : !__props.loading && !__props.error ? (_openBlock(), _createElementBlock("div", _hoisted_8, [
              _createElementVNode("span", {
                class: _normalizeClass(["cv-mini-stage__dot", {
                  "cv-mini-stage__dot--disabled": !__props.snapshot.enabled,
                  "cv-mini-stage__dot--idle": __props.snapshot.enabled && !__props.snapshot.connection.connected
                }]),
                "aria-hidden": "true"
              }, null, 2),
              _createElementVNode("span", _hoisted_9, _toDisplayString(!__props.snapshot.enabled ? "插件未启用" : __props.snapshot.connection.connected ? "已连接" : "未连接"), 1),
              !__props.snapshot.enabled && __props.showSettingsEntry ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                _cache[9] || (_cache[9] = _createElementVNode("span", {
                  class: "cv-mini-stage__sep",
                  "aria-hidden": "true"
                }, "·", -1)),
                _createElementVNode("button", {
                  type: "button",
                  class: "cv-mini-stage__conn-action",
                  onClick: _cache[0] || (_cache[0] = _withModifiers(($event) => emit("openSettings"), ["stop"]))
                }, "去设置")
              ], 64)) : __props.snapshot.enabled && __props.snapshot.connection.connected && __props.snapshot.connection.serverName ? (_openBlock(), _createElementBlock(_Fragment, { key: 1 }, [
                _cache[10] || (_cache[10] = _createElementVNode("span", {
                  class: "cv-mini-stage__sep",
                  "aria-hidden": "true"
                }, "·", -1)),
                _createElementVNode("span", {
                  class: "cv-mini-stage__server",
                  title: __props.snapshot.connection.serverName
                }, _toDisplayString(__props.snapshot.connection.serverName), 9, _hoisted_10)
              ], 64)) : _createCommentVNode("", true),
              __props.snapshot.enabled && __props.snapshot.connection.connected && lastMsgText.value ? (_openBlock(), _createElementBlock(_Fragment, { key: 2 }, [
                _cache[11] || (_cache[11] = _createElementVNode("span", {
                  class: "cv-mini-stage__sep cv-hide-xs",
                  "aria-hidden": "true"
                }, "·", -1)),
                _createElementVNode("span", _hoisted_11, _toDisplayString(lastMsgText.value), 1)
              ], 64)) : _createCommentVNode("", true)
            ])) : _createCommentVNode("", true),
            _createElementVNode("div", _hoisted_12, [
              __props.showBrand && !__props.loading && !__props.error ? (_openBlock(), _createElementBlock("span", _hoisted_13, [
                _createElementVNode("span", {
                  class: _normalizeClass(["cv-mini-stage__dot", {
                    "cv-mini-stage__dot--disabled": !__props.snapshot.enabled,
                    "cv-mini-stage__dot--idle": __props.snapshot.enabled && !__props.snapshot.connection.connected
                  }]),
                  "aria-hidden": "true"
                }, null, 2),
                _createElementVNode("span", null, _toDisplayString(!__props.snapshot.enabled ? "插件未启用" : __props.snapshot.connection.connected ? "已连接" : "未连接"), 1)
              ])) : _createCommentVNode("", true),
              _createElementVNode("button", {
                type: "button",
                class: "cv-mini-stage__open",
                "aria-label": "打开 Cirvel 整页",
                onClick: _cache[1] || (_cache[1] = ($event) => emit("open"))
              }, [
                _createElementVNode("span", null, _toDisplayString(__props.openLabel), 1),
                _createVNode(_component_VIcon, {
                  icon: "mdi-chevron-right",
                  size: "15"
                })
              ])
            ])
          ]),
          __props.loading ? (_openBlock(), _createElementBlock("div", _hoisted_14, [..._cache[12] || (_cache[12] = [
            _createElementVNode("div", { class: "cv-mini-skel cv-mini-skel--h1" }, null, -1),
            _createElementVNode("div", { class: "cv-mini-skel cv-mini-skel--h2" }, null, -1),
            _createElementVNode("div", { class: "cv-mini-skel cv-mini-skel--sub" }, null, -1)
          ])])) : __props.error ? (_openBlock(), _createElementBlock("div", _hoisted_15, [
            _cache[14] || (_cache[14] = _createElementVNode("div", { class: "cv-mini-stage__headline" }, [
              _createElementVNode("span", { class: "cv-mini-stage__line-1" }, "暂时连不上插件")
            ], -1)),
            _cache[15] || (_cache[15] = _createElementVNode("div", { class: "cv-mini-stage__sub" }, "刷新后再试一次", -1)),
            _createElementVNode("div", _hoisted_16, [
              __props.allowRefresh ? (_openBlock(), _createElementBlock("button", {
                key: 0,
                type: "button",
                class: "cv-mini-stage__pill",
                disabled: __props.refreshing,
                onClick: _cache[2] || (_cache[2] = ($event) => emit("refresh"))
              }, [
                _createVNode(_component_VIcon, {
                  icon: "mdi-refresh",
                  size: "15",
                  class: _normalizeClass({ "cv-spin": __props.refreshing })
                }, null, 8, ["class"]),
                _cache[13] || (_cache[13] = _createElementVNode("span", null, "重试", -1))
              ], 8, _hoisted_17)) : _createCommentVNode("", true)
            ])
          ])) : (_openBlock(), _createElementBlock("div", {
            key: 2,
            class: "cv-mini-stage__body",
            role: "button",
            tabindex: "0",
            onClick: _cache[5] || (_cache[5] = ($event) => emit("open")),
            onKeydown: _cache[6] || (_cache[6] = _withKeys(($event) => emit("open"), ["enter"]))
          }, [
            _createElementVNode("div", _hoisted_18, [
              _createElementVNode("span", _hoisted_19, [
                widgetHeadline.value.line1.prefix ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                  _createTextVNode(_toDisplayString(widgetHeadline.value.line1.prefix), 1)
                ], 64)) : _createCommentVNode("", true),
                widgetHeadline.value.line1.accent ? (_openBlock(), _createElementBlock("span", _hoisted_20, _toDisplayString(widgetHeadline.value.line1.accent), 1)) : _createCommentVNode("", true),
                widgetHeadline.value.line1.suffix ? (_openBlock(), _createElementBlock(_Fragment, { key: 2 }, [
                  _createTextVNode(_toDisplayString(widgetHeadline.value.line1.suffix), 1)
                ], 64)) : _createCommentVNode("", true)
              ]),
              _cache[16] || (_cache[16] = _createElementVNode("br", null, null, -1)),
              _createElementVNode("span", _hoisted_21, [
                widgetHeadline.value.line2.prefix ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                  _createTextVNode(_toDisplayString(widgetHeadline.value.line2.prefix), 1)
                ], 64)) : _createCommentVNode("", true),
                widgetHeadline.value.line2.accent ? (_openBlock(), _createElementBlock("span", _hoisted_22, _toDisplayString(widgetHeadline.value.line2.accent), 1)) : _createCommentVNode("", true),
                widgetHeadline.value.line2.suffix ? (_openBlock(), _createElementBlock(_Fragment, { key: 2 }, [
                  _createTextVNode(_toDisplayString(widgetHeadline.value.line2.suffix), 1)
                ], 64)) : _createCommentVNode("", true)
              ])
            ]),
            _createElementVNode("div", _hoisted_23, _toDisplayString(widgetSubline.value), 1),
            !__props.hidePendingPill || !__props.snapshot.connection.connected ? (_openBlock(), _createElementBlock("div", _hoisted_24, [
              !__props.hidePendingPill && __props.snapshot.connection.connected && __props.activeDecisionCount > 0 ? (_openBlock(), _createElementBlock("button", {
                key: 0,
                type: "button",
                class: "cv-mini-stage__pill",
                onClick: _cache[3] || (_cache[3] = _withModifiers(($event) => emit("open"), ["stop"]))
              }, [
                _cache[17] || (_cache[17] = _createElementVNode("span", {
                  class: "cv-mini-stage__pill-dot",
                  "aria-hidden": "true"
                }, null, -1)),
                _createElementVNode("span", _hoisted_25, _toDisplayString(__props.activeDecisionCount) + " 件事等你决定", 1),
                _createVNode(_component_VIcon, {
                  icon: "mdi-chevron-right",
                  size: "15"
                })
              ])) : !__props.snapshot.connection.connected ? (_openBlock(), _createElementBlock("button", {
                key: 1,
                type: "button",
                class: "cv-mini-stage__pill cv-mini-stage__pill--tide",
                onClick: _cache[4] || (_cache[4] = _withModifiers(($event) => emit("open"), ["stop"]))
              }, [
                _cache[18] || (_cache[18] = _createElementVNode("span", null, "查看连接步骤", -1)),
                _createVNode(_component_VIcon, {
                  icon: "mdi-chevron-right",
                  size: "15"
                })
              ])) : latestArrival.value ? (_openBlock(), _createElementBlock("span", _hoisted_26, [
                _createVNode(_component_VIcon, {
                  icon: "mdi-filmstrip",
                  size: "13"
                }),
                _createElementVNode("span", _hoisted_27, "最新入库 · " + _toDisplayString(latestArrival.value.title), 1)
              ])) : _createCommentVNode("", true)
            ])) : _createCommentVNode("", true)
          ], 32))
        ])
      ], 2);
    };
  }
});

const CirvelMiniStage = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-ea650993"]]);

export { CirvelMiniStage as C };
