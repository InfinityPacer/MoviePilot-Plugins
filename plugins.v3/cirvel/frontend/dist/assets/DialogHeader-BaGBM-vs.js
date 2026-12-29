import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { C as CirvelMark, a as CirvelWordmark, _ as _export_sfc } from './layout-DxD7NfLz.js';

const {defineComponent:_defineComponent} = await importShared('vue');

const {createVNode:_createVNode,createElementVNode:_createElementVNode,toDisplayString:_toDisplayString,Fragment:_Fragment,openBlock:_openBlock,createElementBlock:_createElementBlock,createCommentVNode:_createCommentVNode,resolveComponent:_resolveComponent,createTextVNode:_createTextVNode,withCtx:_withCtx,createBlock:_createBlock} = await importShared('vue');

const _hoisted_1 = { class: "cv-dialog-head" };
const _hoisted_2 = { class: "cv-dialog-head__inner" };
const _hoisted_3 = { class: "d-flex align-center ga-2 flex-shrink-0" };
const _hoisted_4 = { class: "text-body-2 text-medium-emphasis cv-hide-xs" };
const _hoisted_5 = { class: "d-flex align-center ga-1 flex-shrink-0" };
const _sfc_main = /* @__PURE__ */ _defineComponent({
  __name: "DialogHeader",
  props: {
    subtitle: { default: "" },
    showRefresh: { type: Boolean, default: false },
    refreshing: { type: Boolean, default: false },
    showSwitch: { type: Boolean, default: false },
    switchLabel: { default: "" },
    switchIcon: { default: "" }
  },
  emits: ["refresh", "switch", "close"],
  setup(__props, { emit: __emit }) {
    const emit = __emit;
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent("VIcon");
      const _component_VBtn = _resolveComponent("VBtn");
      const _component_VDialogCloseBtn = _resolveComponent("VDialogCloseBtn");
      const _component_VToolbar = _resolveComponent("VToolbar");
      const _component_VDivider = _resolveComponent("VDivider");
      return _openBlock(), _createElementBlock("header", _hoisted_1, [
        _createVNode(_component_VToolbar, {
          color: "surface",
          density: "comfortable",
          flat: "",
          class: "px-0"
        }, {
          default: _withCtx(() => [
            _createElementVNode("div", _hoisted_2, [
              _createElementVNode("div", _hoisted_3, [
                _createVNode(CirvelMark, { size: 28 }),
                _createVNode(CirvelWordmark, { height: 15 }),
                __props.subtitle ? (_openBlock(), _createElementBlock(_Fragment, { key: 0 }, [
                  _cache[3] || (_cache[3] = _createElementVNode("span", { class: "text-medium-emphasis cv-hide-xs" }, "·", -1)),
                  _createElementVNode("span", _hoisted_4, _toDisplayString(__props.subtitle), 1)
                ], 64)) : _createCommentVNode("", true)
              ]),
              _createElementVNode("div", _hoisted_5, [
                _createVNode(_component_VBtn, {
                  color: "default",
                  href: "https://cirvel.tidewren.com/guide/integrations/#integrations-moviepilot",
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
                    _cache[4] || (_cache[4] = _createTextVNode("教程 ", -1))
                  ]),
                  _: 1
                }),
                _createVNode(_component_VBtn, {
                  "aria-label": "打开 Cirvel 教程",
                  color: "default",
                  href: "https://cirvel.tidewren.com/guide/integrations/#integrations-moviepilot",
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
                __props.showRefresh ? (_openBlock(), _createBlock(_component_VBtn, {
                  key: 0,
                  "aria-label": "刷新状态",
                  color: "default",
                  icon: "",
                  size: "small",
                  variant: "text",
                  loading: __props.refreshing,
                  onClick: _cache[0] || (_cache[0] = ($event) => emit("refresh"))
                }, {
                  default: _withCtx(() => [
                    _createVNode(_component_VIcon, {
                      icon: "mdi-refresh",
                      size: "19"
                    })
                  ]),
                  _: 1
                }, 8, ["loading"])) : _createCommentVNode("", true),
                __props.showSwitch && __props.switchLabel ? (_openBlock(), _createBlock(_component_VBtn, {
                  key: 1,
                  color: "default",
                  size: "small",
                  variant: "text",
                  class: "cv-compact-btn",
                  onClick: _cache[1] || (_cache[1] = ($event) => emit("switch"))
                }, {
                  default: _withCtx(() => [
                    __props.switchIcon ? (_openBlock(), _createBlock(_component_VIcon, {
                      key: 0,
                      icon: __props.switchIcon,
                      size: "17",
                      start: "",
                      class: "cv-hide-xs"
                    }, null, 8, ["icon"])) : _createCommentVNode("", true),
                    _createTextVNode(_toDisplayString(__props.switchLabel), 1)
                  ]),
                  _: 1
                })) : _createCommentVNode("", true),
                _createVNode(_component_VDialogCloseBtn, {
                  "inner-class": "cv-dialog-close-btn",
                  onClick: _cache[2] || (_cache[2] = ($event) => emit("close"))
                })
              ])
            ])
          ]),
          _: 1
        }),
        _createVNode(_component_VDivider)
      ]);
    };
  }
});

const DialogHeader = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-ed334446"]]);

export { DialogHeader as D };
