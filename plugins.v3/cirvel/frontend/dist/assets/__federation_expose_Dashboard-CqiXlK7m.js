import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { u as useHostBridge, a as formatBytes, C as CirvelMark, g as CirvelWordmark, _ as _export_sfc } from './layout-CjVcP_H6.js';
import { u as useCirvelStatus } from './useCirvelState-BA5Dq3G0.js';

const {defineComponent:_defineComponent} = await importShared('vue');

const {openBlock:_openBlock,createElementBlock:_createElementBlock,createCommentVNode:_createCommentVNode,createElementVNode:_createElementVNode,createVNode:_createVNode,unref:_unref,normalizeClass:_normalizeClass,toDisplayString:_toDisplayString,resolveComponent:_resolveComponent,createTextVNode:_createTextVNode,Fragment:_Fragment,withModifiers:_withModifiers,withKeys:_withKeys,withCtx:_withCtx,createBlock:_createBlock} = await importShared('vue');

const _hoisted_1 = {
  class: "cv-dash-stage__bg",
  "aria-hidden": "true"
};
const _hoisted_2 = ["src"];
const _hoisted_3 = ["src"];
const _hoisted_4 = {
  key: 2,
  viewBox: "0 0 64 64",
  class: "cv-dash-stage__emblem",
  "aria-hidden": "true"
};
const _hoisted_5 = {
  class: "cv-dash-stage__inner",
  "data-layout-size-source": ""
};
const _hoisted_6 = { class: "cv-dash-stage__head" };
const _hoisted_7 = { class: "cv-dash-stage__brand" };
const _hoisted_8 = { class: "cv-dash-stage__head-right" };
const _hoisted_9 = {
  key: 0,
  class: "cv-dash-stage__conn"
};
const _hoisted_10 = {
  key: 0,
  class: "cv-dash-stage__skeleton",
  "aria-busy": "true",
  "aria-label": "正在读取 Cirvel 状态"
};
const _hoisted_11 = {
  key: 1,
  class: "cv-dash-stage__body",
  role: "alert"
};
const _hoisted_12 = { class: "cv-dash-stage__foot" };
const _hoisted_13 = ["disabled"];
const _hoisted_14 = { class: "cv-dash-stage__headline cv-num" };
const _hoisted_15 = { class: "cv-dash-stage__line-1" };
const _hoisted_16 = {
  key: 1,
  class: "cv-dash-stage__accent"
};
const _hoisted_17 = { class: "cv-dash-stage__line-2" };
const _hoisted_18 = {
  key: 1,
  class: "cv-dash-stage__accent"
};
const _hoisted_19 = { class: "cv-dash-stage__sub cv-num" };
const _hoisted_20 = { class: "cv-dash-stage__foot" };
const _hoisted_21 = { class: "cv-num" };
const _hoisted_22 = {
  key: 2,
  class: "cv-dash-stage__latest"
};
const _hoisted_23 = { class: "cv-dash-stage__latest-title" };
const {computed,onBeforeUnmount,ref,watch} = await importShared('vue');
const _sfc_main = /* @__PURE__ */ _defineComponent({
  __name: "Dashboard",
  props: {
    config: { default: () => ({}) },
    allowRefresh: { type: Boolean, default: true },
    api: { default: () => ({}) },
    hostSdk: { default: null },
    pluginId: { default: "Cirvel" },
    sourcePluginId: { default: "" },
    nativeSubscribe: { type: [Function, null], default: null }
  },
  setup(__props) {
    const props = __props;
    const bridge = useHostBridge(props);
    const { snapshot, activeDecisionCount, isLoading, isError, refreshing, refresh, silentPoll } = useCirvelStatus(
      bridge.getApi,
      bridge.getPluginId,
      bridge.getToast
    );
    const backdropFailed = ref(false);
    const latestArrival = computed(() => snapshot.value.newArrivals[0] ?? null);
    const stageBackdropSrc = computed(() => {
      if (backdropFailed.value || !snapshot.value.connection.connected || isError.value) return void 0;
      return latestArrival.value?.cardBackdropUrl || latestArrival.value?.stageBackdropUrl;
    });
    watch(latestArrival, () => {
      backdropFailed.value = false;
    });
    const widgetHeadline = computed(() => {
      if (!snapshot.value.connection.connected) {
        return {
          line1: { prefix: "连上 ", accent: "Cirvel" },
          line2: { prefix: "入库与删片自动同步" }
        };
      }
      const { weekAddedTitles, weekFreedBytes, totalFreedBytes } = snapshot.value.stats;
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
      if (!snapshot.value.connection.connected) {
        return "复制插件密钥并在 Cirvel 完成连接";
      }
      if (snapshot.value.stats.totalFreedBytes > 0) {
        return `近 7 天 · 累计已腾出 ${formatBytes(snapshot.value.stats.totalFreedBytes)}`;
      }
      return snapshot.value.connection.serverName ? `近 7 天 · ${snapshot.value.connection.serverName}` : "近 7 天";
    });
    let refreshTimer;
    function stopRefreshTimer() {
      if (refreshTimer) {
        clearInterval(refreshTimer);
        refreshTimer = void 0;
      }
    }
    watch(
      [() => props.allowRefresh, () => props.config?.attrs?.refresh],
      ([allowed, seconds]) => {
        stopRefreshTimer();
        const intervalSec = typeof seconds === "number" && Number.isFinite(seconds) ? seconds : 0;
        if (!allowed || intervalSec <= 0) return;
        refreshTimer = setInterval(() => {
          void silentPoll();
        }, intervalSec * 1e3);
      },
      { immediate: true }
    );
    onBeforeUnmount(stopRefreshTimer);
    function openFullPage() {
      void bridge.openAppPage("main");
    }
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent("VIcon");
      const _component_VCard = _resolveComponent("VCard");
      return _openBlock(), _createBlock(_component_VCard, { class: "cv-dash-stage dashboard-work-card dashboard-grid-fill" }, {
        default: _withCtx(() => [
          _createElementVNode("div", _hoisted_1, [
            stageBackdropSrc.value ? (_openBlock(), _createElementBlock("img", {
              key: 0,
              src: stageBackdropSrc.value,
              alt: "",
              class: "cv-dash-stage__ambient"
            }, null, 8, _hoisted_2)) : _createCommentVNode("", true),
            stageBackdropSrc.value ? (_openBlock(), _createElementBlock("img", {
              key: 1,
              src: stageBackdropSrc.value,
              alt: "",
              class: "cv-dash-stage__backdrop",
              onError: _cache[0] || (_cache[0] = ($event) => backdropFailed.value = true)
            }, null, 40, _hoisted_3)) : (_openBlock(), _createElementBlock("svg", _hoisted_4, [..._cache[2] || (_cache[2] = [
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
            _cache[3] || (_cache[3] = _createElementVNode("div", { class: "cv-dash-stage__scrim" }, null, -1))
          ]),
          _createElementVNode("div", _hoisted_5, [
            _createElementVNode("header", _hoisted_6, [
              _createElementVNode("div", _hoisted_7, [
                _createVNode(CirvelMark, { size: 24 }),
                _createVNode(CirvelWordmark, {
                  height: 13,
                  tone: "light"
                })
              ]),
              _createElementVNode("div", _hoisted_8, [
                !_unref(isLoading) && !_unref(isError) ? (_openBlock(), _createElementBlock("span", _hoisted_9, [
                  _createElementVNode("span", {
                    class: _normalizeClass(["cv-dash-stage__dot", { "cv-dash-stage__dot--idle": !_unref(snapshot).connection.connected }]),
                    "aria-hidden": "true"
                  }, null, 2),
                  _createElementVNode("span", null, _toDisplayString(_unref(snapshot).connection.connected ? "已连接" : "未连接"), 1)
                ])) : _createCommentVNode("", true),
                _createElementVNode("button", {
                  type: "button",
                  class: "cv-dash-stage__open",
                  "aria-label": "打开 Cirvel 页面",
                  onClick: openFullPage
                }, [
                  _cache[4] || (_cache[4] = _createElementVNode("span", null, "进入", -1)),
                  _createVNode(_component_VIcon, {
                    icon: "mdi-chevron-right",
                    size: "15"
                  })
                ])
              ])
            ]),
            _unref(isLoading) ? (_openBlock(), _createElementBlock("div", _hoisted_10, [..._cache[5] || (_cache[5] = [
              _createElementVNode("div", { class: "cv-dash-skel cv-dash-skel--h1" }, null, -1),
              _createElementVNode("div", { class: "cv-dash-skel cv-dash-skel--h2" }, null, -1),
              _createElementVNode("div", { class: "cv-dash-skel cv-dash-skel--sub" }, null, -1)
            ])])) : _unref(isError) ? (_openBlock(), _createElementBlock("div", _hoisted_11, [
              _cache[7] || (_cache[7] = _createElementVNode("div", { class: "cv-dash-stage__headline" }, [
                _createElementVNode("span", { class: "cv-dash-stage__line-1" }, "暂时连不上插件")
              ], -1)),
              _cache[8] || (_cache[8] = _createElementVNode("div", { class: "cv-dash-stage__sub" }, "刷新后再试一次", -1)),
              _createElementVNode("div", _hoisted_12, [
                props.allowRefresh ? (_openBlock(), _createElementBlock("button", {
                  key: 0,
                  type: "button",
                  class: "cv-dash-stage__pill",
                  disabled: _unref(refreshing),
                  onClick: _cache[1] || (_cache[1] = //@ts-ignore
                  (...args) => _unref(refresh) && _unref(refresh)(...args))
                }, [
                  _createVNode(_component_VIcon, {
                    icon: "mdi-refresh",
                    size: "15",
                    class: _normalizeClass({ "cv-spin": _unref(refreshing) })
                  }, null, 8, ["class"]),
                  _cache[6] || (_cache[6] = _createElementVNode("span", null, "重试", -1))
                ], 8, _hoisted_13)) : _createCommentVNode("", true)
              ])
            ])) : (_openBlock(), _createElementBlock("div", {
              key: 2,
              class: "cv-dash-stage__body",
              role: "button",
              tabindex: "0",
              onClick: openFullPage,
              onKeydown: _withKeys(openFullPage, ["enter"])
            }, [
              _createElementVNode("div", _hoisted_14, [
                _createElementVNode("span", _hoisted_15, [
                  widgetHeadline.value.line1.prefix ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                    _createTextVNode(_toDisplayString(widgetHeadline.value.line1.prefix), 1)
                  ], 64)) : _createCommentVNode("", true),
                  widgetHeadline.value.line1.accent ? (_openBlock(), _createElementBlock("span", _hoisted_16, _toDisplayString(widgetHeadline.value.line1.accent), 1)) : _createCommentVNode("", true),
                  widgetHeadline.value.line1.suffix ? (_openBlock(), _createElementBlock(_Fragment, { key: 2 }, [
                    _createTextVNode(_toDisplayString(widgetHeadline.value.line1.suffix), 1)
                  ], 64)) : _createCommentVNode("", true)
                ]),
                _cache[9] || (_cache[9] = _createElementVNode("br", null, null, -1)),
                _createElementVNode("span", _hoisted_17, [
                  widgetHeadline.value.line2.prefix ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                    _createTextVNode(_toDisplayString(widgetHeadline.value.line2.prefix), 1)
                  ], 64)) : _createCommentVNode("", true),
                  widgetHeadline.value.line2.accent ? (_openBlock(), _createElementBlock("span", _hoisted_18, _toDisplayString(widgetHeadline.value.line2.accent), 1)) : _createCommentVNode("", true),
                  widgetHeadline.value.line2.suffix ? (_openBlock(), _createElementBlock(_Fragment, { key: 2 }, [
                    _createTextVNode(_toDisplayString(widgetHeadline.value.line2.suffix), 1)
                  ], 64)) : _createCommentVNode("", true)
                ])
              ]),
              _createElementVNode("div", _hoisted_19, _toDisplayString(widgetSubline.value), 1),
              _createElementVNode("div", _hoisted_20, [
                _unref(snapshot).connection.connected && _unref(activeDecisionCount) > 0 ? (_openBlock(), _createElementBlock("button", {
                  key: 0,
                  type: "button",
                  class: "cv-dash-stage__pill",
                  onClick: _withModifiers(openFullPage, ["stop"])
                }, [
                  _cache[10] || (_cache[10] = _createElementVNode("span", {
                    class: "cv-dash-stage__pill-dot",
                    "aria-hidden": "true"
                  }, null, -1)),
                  _createElementVNode("span", _hoisted_21, _toDisplayString(_unref(activeDecisionCount)) + " 件事等你决定", 1),
                  _createVNode(_component_VIcon, {
                    icon: "mdi-chevron-right",
                    size: "15"
                  })
                ])) : !_unref(snapshot).connection.connected ? (_openBlock(), _createElementBlock("button", {
                  key: 1,
                  type: "button",
                  class: "cv-dash-stage__pill cv-dash-stage__pill--tide",
                  onClick: _withModifiers(openFullPage, ["stop"])
                }, [
                  _cache[11] || (_cache[11] = _createElementVNode("span", null, "查看连接步骤", -1)),
                  _createVNode(_component_VIcon, {
                    icon: "mdi-chevron-right",
                    size: "15"
                  })
                ])) : latestArrival.value ? (_openBlock(), _createElementBlock("span", _hoisted_22, [
                  _createVNode(_component_VIcon, {
                    icon: "mdi-filmstrip",
                    size: "13"
                  }),
                  _createElementVNode("span", _hoisted_23, "最新入库 · " + _toDisplayString(latestArrival.value.title), 1)
                ])) : _createCommentVNode("", true)
              ])
            ], 32))
          ])
        ]),
        _: 1
      });
    };
  }
});

const Dashboard = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-694ad303"]]);

export { Dashboard as default };
