import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { S as SettingsPanel, C as CirvelSaveBar } from './SettingsPanel-C_ya4hEZ.js';
import { D as DialogHeader } from './DialogHeader-DR81n6sV.js';
import { _ as _export_sfc } from './layout-Cd7WCD32.js';

const {defineComponent:_defineComponent} = await importShared('vue');

const {createVNode:_createVNode,createElementVNode:_createElementVNode,withModifiers:_withModifiers,openBlock:_openBlock,createElementBlock:_createElementBlock} = await importShared('vue');

const _hoisted_1 = { class: "cv-dialog-config" };
const _hoisted_2 = { class: "cv-dialog-body" };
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
  emits: ["saved", "switch", "close", "layout"],
  setup(__props, { emit: __emit }) {
    const props = __props;
    const emit = __emit;
    emit("layout", { maxWidth: "58rem" });
    const panelRef = ref(null);
    const saveBarState = ref({ dirtyCount: 0, saving: false, blockedReason: null, saveError: null });
    async function handleLeave(action) {
      if (!(await panelRef.value?.confirmLeaveIfDirty() ?? true)) return;
      if (action === "switch") emit("switch");
      else emit("close");
    }
    async function handleSubmit() {
      if (saveBarState.value.dirtyCount > 0 && !saveBarState.value.saving && !saveBarState.value.blockedReason) {
        await panelRef.value?.commitSave();
      }
    }
    return (_ctx, _cache) => {
      return _openBlock(), _createElementBlock("section", _hoisted_1, [
        _createElementVNode("form", {
          onSubmit: _withModifiers(handleSubmit, ["prevent"])
        }, [
          _createVNode(DialogHeader, {
            subtitle: "设置",
            "show-switch": "",
            "switch-label": "状态",
            "switch-icon": "mdi-pulse",
            onSwitch: _cache[0] || (_cache[0] = ($event) => handleLeave("switch")),
            onClose: _cache[1] || (_cache[1] = ($event) => handleLeave("close"))
          }),
          _createElementVNode("div", _hoisted_2, [
            _createVNode(SettingsPanel, {
              ref_key: "panelRef",
              ref: panelRef,
              "initial-config": props.initialConfig,
              api: props.api,
              "host-sdk": props.hostSdk,
              "plugin-id": props.pluginId,
              "nested-in-dialog": "",
              onSaved: _cache[2] || (_cache[2] = ($event) => emit("saved", $event)),
              "onUpdate:saveState": _cache[3] || (_cache[3] = ($event) => saveBarState.value = $event)
            }, null, 8, ["initial-config", "api", "host-sdk", "plugin-id"])
          ]),
          _createVNode(CirvelSaveBar, {
            mode: "dialog",
            "dirty-count": saveBarState.value.dirtyCount,
            saving: saveBarState.value.saving,
            blocked: saveBarState.value.blockedReason,
            error: saveBarState.value.saveError,
            onSave: _cache[4] || (_cache[4] = ($event) => panelRef.value?.commitSave()),
            onDiscard: _cache[5] || (_cache[5] = ($event) => panelRef.value?.discardChanges())
          }, null, 8, ["dirty-count", "saving", "blocked", "error"])
        ], 32)
      ]);
    };
  }
});

const Config = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-4515eabe"]]);

export { Config as default };
