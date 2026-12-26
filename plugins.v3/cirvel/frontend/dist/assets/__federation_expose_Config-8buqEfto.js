import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { S as SettingsPanel, C as CirvelSaveBar } from './SettingsPanel-C4IN8TJ9.js';
import { C as CirvelMark, h as CirvelWordmark, _ as _export_sfc } from './layout-N7zMtpuK.js';

const {defineComponent:_defineComponent} = await importShared('vue');

const {createVNode:_createVNode,createElementVNode:_createElementVNode,resolveComponent:_resolveComponent,createTextVNode:_createTextVNode,withCtx:_withCtx,withModifiers:_withModifiers,openBlock:_openBlock,createElementBlock:_createElementBlock} = await importShared('vue');

const _hoisted_1 = { class: "cv-dialog-config" };
const _hoisted_2 = { class: "cv-dialog-head" };
const _hoisted_3 = { class: "cv-dialog-head__inner" };
const _hoisted_4 = { class: "cv-dialog-head__brand" };
const _hoisted_5 = { class: "cv-dialog-head__actions" };
const _hoisted_6 = { class: "cv-dialog-body" };
const {ref} = await importShared('vue');
const _sfc_main = /* @__PURE__ */ _defineComponent({
  __name: "Config",
  props: {
    initialConfig: { default: null },
    api: { default: () => ({}) },
    hostSdk: { default: null },
    pluginId: { default: "Cirvel" },
    sourcePluginId: { default: "" },
    nativeSubscribe: { type: [Function, null], default: null }
  },
  emits: ["switch", "close", "layout"],
  setup(__props, { emit: __emit }) {
    const props = __props;
    const emit = __emit;
    emit("layout", { maxWidth: "58rem" });
    const panelRef = ref(null);
    const saveBarState = ref({
      dirtyCount: 0,
      saving: false,
      blockedReason: null,
      saveError: null
    });
    async function handleLeave(action) {
      const canLeave = await panelRef.value?.confirmLeaveIfDirty() ?? true;
      if (!canLeave) return;
      if (action === "switch") emit("switch");
      else emit("close");
    }
    async function handleSubmit() {
      if (saveBarState.value.dirtyCount === 0 || saveBarState.value.saving || saveBarState.value.blockedReason) return;
      await panelRef.value?.commitSave();
    }
    return (_ctx, _cache) => {
      const _component_VIcon = _resolveComponent("VIcon");
      const _component_VBtn = _resolveComponent("VBtn");
      return _openBlock(), _createElementBlock("section", _hoisted_1, [
        _createElementVNode("form", {
          onSubmit: _withModifiers(handleSubmit, ["prevent"])
        }, [
          _createElementVNode("header", _hoisted_2, [
            _createElementVNode("div", _hoisted_3, [
              _createElementVNode("div", _hoisted_4, [
                _createVNode(CirvelMark, { size: 28 }),
                _createVNode(CirvelWordmark, { height: 15 }),
                _cache[5] || (_cache[5] = _createElementVNode("span", { class: "text-medium-emphasis cv-hide-xs" }, "·", -1)),
                _cache[6] || (_cache[6] = _createElementVNode("span", { class: "text-body-2 text-medium-emphasis cv-hide-xs" }, "设置", -1))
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
                    _cache[7] || (_cache[7] = _createTextVNode(" 教程 ", -1))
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
                  color: "default",
                  size: "small",
                  variant: "text",
                  class: "cv-compact-btn",
                  onClick: _cache[0] || (_cache[0] = ($event) => handleLeave("switch"))
                }, {
                  default: _withCtx(() => [
                    _createVNode(_component_VIcon, {
                      icon: "mdi-pulse",
                      size: "17",
                      start: "",
                      class: "cv-hide-xs"
                    }),
                    _cache[8] || (_cache[8] = _createTextVNode(" 状态 ", -1))
                  ]),
                  _: 1
                }),
                _createVNode(_component_VBtn, {
                  "aria-label": "关闭",
                  color: "default",
                  icon: "",
                  size: "small",
                  variant: "text",
                  onClick: _cache[1] || (_cache[1] = ($event) => handleLeave("close"))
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
            _createVNode(SettingsPanel, {
              ref_key: "panelRef",
              ref: panelRef,
              "initial-config": props.initialConfig,
              api: props.api,
              "host-sdk": props.hostSdk,
              "plugin-id": props.pluginId,
              "nested-in-dialog": "",
              "onUpdate:saveState": _cache[2] || (_cache[2] = ($event) => saveBarState.value = $event)
            }, null, 8, ["initial-config", "api", "host-sdk", "plugin-id"])
          ]),
          _createVNode(CirvelSaveBar, {
            mode: "dialog",
            "dirty-count": saveBarState.value.dirtyCount,
            saving: saveBarState.value.saving,
            blocked: saveBarState.value.blockedReason,
            error: saveBarState.value.saveError,
            onSave: _cache[3] || (_cache[3] = ($event) => panelRef.value?.commitSave()),
            onDiscard: _cache[4] || (_cache[4] = ($event) => panelRef.value?.discardChanges())
          }, null, 8, ["dirty-count", "saving", "blocked", "error"])
        ], 32)
      ]);
    };
  }
});

const Config = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-00d21162"]]);

export { Config as default };
