import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { S as StatusPanel } from './StatusPanel-DKx-33PN.js';
import { C as CirvelMark, g as CirvelWordmark, _ as _export_sfc } from './layout-CjVcP_H6.js';

const {defineComponent:_defineComponent} = await importShared('vue');

const {createVNode:_createVNode,createElementVNode:_createElementVNode,resolveComponent:_resolveComponent,createTextVNode:_createTextVNode,withCtx:_withCtx,openBlock:_openBlock,createBlock:_createBlock,createCommentVNode:_createCommentVNode,createElementBlock:_createElementBlock} = await importShared('vue');

const _hoisted_1 = { class: "cv-dialog-page" };
const _hoisted_2 = { class: "cv-dialog-head" };
const _hoisted_3 = { class: "cv-dialog-head__inner" };
const _hoisted_4 = { class: "cv-dialog-head__brand" };
const _hoisted_5 = { class: "cv-dialog-head__actions" };
const _hoisted_6 = { class: "cv-dialog-body" };
const {ref} = await importShared('vue');
const _sfc_main = /* @__PURE__ */ _defineComponent({
  __name: "Page",
  props: {
    api: { default: () => ({}) },
    hostSdk: { default: null },
    pluginId: { default: "Cirvel" },
    sourcePluginId: { default: "" },
    nativeSubscribe: { type: [Function, null], default: null },
    show_switch: { type: Boolean, default: true }
  },
  emits: ["action", "switch", "close", "layout"],
  setup(__props, { emit: __emit }) {
    const props = __props;
    const emit = __emit;
    emit("layout", { maxWidth: "58rem" });
    const panelRef = ref(null);
    function handleRefresh() {
      panelRef.value?.refresh();
    }
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent("VIcon");
      const _component_VBtn = _resolveComponent("VBtn");
      return _openBlock(), _createElementBlock("section", _hoisted_1, [
        _createElementVNode("header", _hoisted_2, [
          _createElementVNode("div", _hoisted_3, [
            _createElementVNode("div", _hoisted_4, [
              _createVNode(CirvelMark, { size: 28 }),
              _createVNode(CirvelWordmark, { height: 15 })
            ]),
            _createElementVNode("div", _hoisted_5, [
              _createVNode(_component_VBtn, {
                color: "default",
                href: "https://cirvel.tidewren.com",
                rel: "noopener noreferrer",
                size: "small",
                target: "_blank",
                variant: "text",
                class: "cv-docs-link cv-hide-xs"
              }, {
                default: _withCtx(() => [
                  _createVNode(_component_VIcon, {
                    icon: "mdi-book-open-page-variant-outline",
                    size: "16",
                    start: ""
                  }),
                  _cache[4] || (_cache[4] = _createTextVNode(" 教程 ", -1))
                ]),
                _: 1
              }),
              _createVNode(_component_VBtn, {
                "aria-label": "打开 Cirvel 教程",
                color: "default",
                href: "https://cirvel.tidewren.com",
                rel: "noopener noreferrer",
                icon: "",
                size: "small",
                target: "_blank",
                variant: "text",
                class: "cv-docs-link cv-show-xs"
              }, {
                default: _withCtx(() => [
                  _createVNode(_component_VIcon, {
                    icon: "mdi-book-open-page-variant-outline",
                    size: "18"
                  })
                ]),
                _: 1
              }),
              _createVNode(_component_VBtn, {
                "aria-label": "刷新状态",
                color: "default",
                icon: "",
                size: "small",
                variant: "text",
                loading: panelRef.value?.refreshing,
                onClick: handleRefresh
              }, {
                default: _withCtx(() => [
                  _createVNode(_component_VIcon, {
                    icon: "mdi-refresh",
                    size: "19"
                  })
                ]),
                _: 1
              }, 8, ["loading"]),
              props.show_switch ? (_openBlock(), _createBlock(_component_VBtn, {
                key: 0,
                color: "default",
                size: "small",
                variant: "text",
                onClick: _cache[0] || (_cache[0] = ($event) => emit("switch"))
              }, {
                default: _withCtx(() => [
                  _createVNode(_component_VIcon, {
                    icon: "mdi-cog-outline",
                    size: "18",
                    start: ""
                  }),
                  _cache[5] || (_cache[5] = _createTextVNode(" 设置 ", -1))
                ]),
                _: 1
              })) : _createCommentVNode("", true),
              _createVNode(_component_VBtn, {
                "aria-label": "关闭",
                color: "default",
                icon: "",
                size: "small",
                variant: "text",
                onClick: _cache[1] || (_cache[1] = ($event) => emit("close"))
              }, {
                default: _withCtx(() => [
                  _createVNode(_component_VIcon, {
                    icon: "mdi-close",
                    size: "19"
                  })
                ]),
                _: 1
              })
            ])
          ])
        ]),
        _createElementVNode("div", _hoisted_6, [
          _createVNode(StatusPanel, {
            ref_key: "panelRef",
            ref: panelRef,
            api: props.api,
            "host-sdk": props.hostSdk,
            "plugin-id": props.pluginId,
            "show-settings-entry": props.show_switch,
            "nested-in-dialog": "",
            onOpenSettings: _cache[2] || (_cache[2] = ($event) => emit("switch")),
            onRefreshed: _cache[3] || (_cache[3] = ($event) => emit("action"))
          }, null, 8, ["api", "host-sdk", "plugin-id", "show-settings-entry"])
        ])
      ]);
    };
  }
});

const Page = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-4d05d901"]]);

export { Page as default };
