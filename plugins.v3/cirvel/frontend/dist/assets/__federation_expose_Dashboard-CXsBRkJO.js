import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { u as useCirvelStatus, M as MediaPoster } from './useCirvelState-DBQMTUBG.js';
import { u as useHostBridge, C as CirvelMark, a as CirvelWordmark, _ as _export_sfc } from './layout-CqIp_R-v.js';

const {defineComponent:_defineComponent} = await importShared('vue');

const {createVNode:_createVNode,createElementVNode:_createElementVNode,unref:_unref,normalizeClass:_normalizeClass,openBlock:_openBlock,createElementBlock:_createElementBlock,createCommentVNode:_createCommentVNode,resolveComponent:_resolveComponent,createTextVNode:_createTextVNode,withCtx:_withCtx,renderList:_renderList,Fragment:_Fragment,createBlock:_createBlock,toDisplayString:_toDisplayString} = await importShared('vue');

const _hoisted_1 = { class: "cv-dash-brand" };
const _hoisted_2 = { class: "cv-dash-head-right" };
const _hoisted_3 = {
  key: 0,
  class: "cv-dash-status text-caption"
};
const _hoisted_4 = {
  key: 1,
  class: "text-caption text-medium-emphasis"
};
const _hoisted_5 = {
  key: 0,
  "data-layout-size-source": "",
  "aria-busy": "true"
};
const _hoisted_6 = {
  key: 1,
  "data-layout-size-source": "",
  class: "cv-dash-empty",
  role: "alert"
};
const _hoisted_7 = {
  key: 2,
  "data-layout-size-source": "",
  class: "cv-dash-empty"
};
const _hoisted_8 = {
  key: 3,
  "data-layout-size-source": "",
  class: "cv-dash-content"
};
const _hoisted_9 = { class: "cv-dash-pending__left" };
const _hoisted_10 = { class: "cv-dash-pending__title cv-num cv-no-shrink" };
const _hoisted_11 = {
  key: 0,
  class: "text-caption cv-dash-pending__preview"
};
const _hoisted_12 = {
  key: 1,
  class: "cv-dash-list"
};
const _hoisted_13 = { class: "cv-dash-row__copy" };
const _hoisted_14 = { class: "cv-dash-row__title-line" };
const _hoisted_15 = { class: "cv-item-title cv-dash-row__title" };
const _hoisted_16 = { class: "cv-desc cv-dash-row__summary" };
const _hoisted_17 = { class: "cv-meta cv-num cv-dash-row__time" };
const _hoisted_18 = {
  key: 2,
  class: "cv-dash-empty cv-desc"
};
const {computed,onBeforeUnmount,watch} = await importShared('vue');

const {useTheme} = await importShared('vuetify');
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
    const theme = useTheme();
    const isDark = computed(() => Boolean(theme.current.value.dark));
    const bridge = useHostBridge(props);
    const { snapshot, decisionItems, activeDecisionCount, isLoading, isError, refreshing, refresh, silentPoll } = useCirvelStatus(bridge.getApi, bridge.getPluginId, bridge.getToast);
    const firstDecisionTitle = computed(() => decisionItems.value[0]?.title ?? "");
    const visibleActivities = computed(() => {
      const limit = activeDecisionCount.value > 0 ? 2 : 3;
      return snapshot.value.activities.slice(0, limit);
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
      const _component_VBtn = _resolveComponent("VBtn");
      const _component_VCardItem = _resolveComponent("VCardItem");
      const _component_VSkeletonLoader = _resolveComponent("VSkeletonLoader");
      const _component_VAvatar = _resolveComponent("VAvatar");
      const _component_VDivider = _resolveComponent("VDivider");
      const _component_VChip = _resolveComponent("VChip");
      const _component_VCardText = _resolveComponent("VCardText");
      const _component_VCard = _resolveComponent("VCard");
      return _openBlock(), _createBlock(_component_VCard, { class: "cv-dashboard dashboard-work-card dashboard-grid-fill" }, {
        default: _withCtx(() => [
          _createVNode(_component_VCardItem, { class: "pb-2" }, {
            append: _withCtx(() => [
              _createElementVNode("div", _hoisted_2, [
                !_unref(isLoading) && !_unref(isError) && _unref(snapshot).connection.connected ? (_openBlock(), _createElementBlock("span", _hoisted_3, [
                  _createElementVNode("span", {
                    class: _normalizeClass(["cv-conn-dot", { "cv-conn-dot--dark": isDark.value }]),
                    "aria-hidden": "true"
                  }, null, 2),
                  _cache[0] || (_cache[0] = _createElementVNode("span", { class: "text-medium-emphasis" }, "已连接", -1))
                ])) : !_unref(isLoading) && !_unref(isError) ? (_openBlock(), _createElementBlock("span", _hoisted_4, "未连接")) : _createCommentVNode("", true),
                _createVNode(_component_VBtn, {
                  "aria-label": "打开 Cirvel 页面",
                  color: "default",
                  size: "x-small",
                  variant: "text",
                  class: "px-1",
                  onClick: openFullPage
                }, {
                  default: _withCtx(() => [
                    _cache[1] || (_cache[1] = _createTextVNode(" 查看 ", -1)),
                    _createVNode(_component_VIcon, {
                      icon: "mdi-chevron-right",
                      size: "15"
                    })
                  ]),
                  _: 1
                })
              ])
            ]),
            default: _withCtx(() => [
              _createElementVNode("div", _hoisted_1, [
                _createVNode(CirvelMark, { size: 22 }),
                _createVNode(CirvelWordmark, { height: 12 })
              ])
            ]),
            _: 1
          }),
          _createVNode(_component_VCardText, { class: "cv-dash-body pt-1" }, {
            default: _withCtx(() => [
              _unref(isLoading) ? (_openBlock(), _createElementBlock("div", _hoisted_5, [
                (_openBlock(), _createElementBlock(_Fragment, null, _renderList(3, (idx) => {
                  return _createVNode(_component_VSkeletonLoader, {
                    key: idx,
                    type: "list-item-avatar-two-line"
                  });
                }), 64))
              ])) : _unref(isError) ? (_openBlock(), _createElementBlock("div", _hoisted_6, [
                _createVNode(_component_VIcon, {
                  icon: "mdi-server-network-off",
                  size: "24",
                  color: "error"
                }),
                _cache[3] || (_cache[3] = _createElementVNode("div", { class: "cv-item-title" }, "暂时无法读取状态", -1)),
                props.allowRefresh ? (_openBlock(), _createBlock(_component_VBtn, {
                  key: 0,
                  color: "primary",
                  size: "small",
                  variant: "tonal",
                  loading: _unref(refreshing),
                  onClick: _unref(refresh)
                }, {
                  default: _withCtx(() => [..._cache[2] || (_cache[2] = [
                    _createTextVNode(" 重试 ", -1)
                  ])]),
                  _: 1
                }, 8, ["loading", "onClick"])) : _createCommentVNode("", true)
              ])) : !_unref(snapshot).connection.connected ? (_openBlock(), _createElementBlock("div", _hoisted_7, [
                _createVNode(_component_VAvatar, {
                  color: "primary",
                  variant: "tonal",
                  size: "38",
                  rounded: "lg"
                }, {
                  default: _withCtx(() => [
                    _createVNode(_component_VIcon, {
                      icon: "mdi-link-variant",
                      size: "20"
                    })
                  ]),
                  _: 1
                }),
                _cache[5] || (_cache[5] = _createElementVNode("div", { class: "cv-item-title" }, "还没收到 Cirvel 的消息", -1)),
                _cache[6] || (_cache[6] = _createElementVNode("div", { class: "cv-meta" }, "复制插件密钥并在 Cirvel 完成连接", -1)),
                _createVNode(_component_VBtn, {
                  color: "primary",
                  size: "small",
                  variant: "tonal",
                  onClick: openFullPage
                }, {
                  default: _withCtx(() => [..._cache[4] || (_cache[4] = [
                    _createTextVNode("查看步骤", -1)
                  ])]),
                  _: 1
                })
              ])) : (_openBlock(), _createElementBlock("div", _hoisted_8, [
                _unref(activeDecisionCount) > 0 ? (_openBlock(), _createElementBlock("button", {
                  key: 0,
                  type: "button",
                  class: "cv-dash-pending",
                  onClick: openFullPage
                }, [
                  _createElementVNode("div", _hoisted_9, [
                    _createVNode(_component_VIcon, {
                      icon: "mdi-alert-circle-outline",
                      size: "17",
                      class: "cv-no-shrink"
                    }),
                    _createElementVNode("span", _hoisted_10, "要你决定 " + _toDisplayString(_unref(activeDecisionCount)) + " 项", 1),
                    firstDecisionTitle.value ? (_openBlock(), _createElementBlock("span", _hoisted_11, _toDisplayString(firstDecisionTitle.value) + _toDisplayString(_unref(activeDecisionCount) > 1 ? " 等" : ""), 1)) : _createCommentVNode("", true)
                  ]),
                  _createVNode(_component_VIcon, {
                    icon: "mdi-chevron-right",
                    size: "16",
                    class: "cv-no-shrink"
                  })
                ])) : _createCommentVNode("", true),
                visibleActivities.value.length > 0 ? (_openBlock(), _createElementBlock("div", _hoisted_12, [
                  (_openBlock(true), _createElementBlock(_Fragment, null, _renderList(visibleActivities.value, (item, idx) => {
                    return _openBlock(), _createElementBlock(_Fragment, {
                      key: item.id
                    }, [
                      idx > 0 ? (_openBlock(), _createBlock(_component_VDivider, { key: 0 })) : _createCommentVNode("", true),
                      _createElementVNode("button", {
                        type: "button",
                        class: "cv-dash-row",
                        onClick: openFullPage
                      }, [
                        _createVNode(MediaPoster, {
                          kind: item.visualKind,
                          src: item.posterUrl,
                          alt: item.title,
                          "media-type": item.mediaType,
                          "batch-count": item.batchCount,
                          size: "sm"
                        }, null, 8, ["kind", "src", "alt", "media-type", "batch-count"]),
                        _createElementVNode("div", _hoisted_13, [
                          _createElementVNode("div", _hoisted_14, [
                            _createElementVNode("span", _hoisted_15, _toDisplayString(item.title), 1),
                            item.freedLabel ? (_openBlock(), _createBlock(_component_VChip, {
                              key: 0,
                              size: "x-small",
                              variant: "tonal",
                              color: "primary",
                              class: "cv-num cv-no-shrink"
                            }, {
                              default: _withCtx(() => [
                                _createTextVNode(_toDisplayString(item.freedLabel), 1)
                              ]),
                              _: 2
                            }, 1024)) : _createCommentVNode("", true)
                          ]),
                          _createElementVNode("div", _hoisted_16, _toDisplayString(item.summary), 1)
                        ]),
                        _createElementVNode("span", _hoisted_17, _toDisplayString(item.timeLabel), 1)
                      ])
                    ], 64);
                  }), 128))
                ])) : (_openBlock(), _createElementBlock("div", _hoisted_18, "最近还没有入库、清理或释放记录"))
              ]))
            ]),
            _: 1
          })
        ]),
        _: 1
      });
    };
  }
});

const Dashboard = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-92ee1cef"]]);

export { Dashboard as default };
