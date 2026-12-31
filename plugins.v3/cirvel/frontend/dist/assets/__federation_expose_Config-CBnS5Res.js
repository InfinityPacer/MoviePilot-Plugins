import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { S as SettingsPanel, C as CirvelSaveBar } from './SettingsPanel-BNyJZ7a-.js';
import { D as DialogHeader } from './DialogHeader-DifNvzZa.js';
import { u as useHostBridge, c as createCirvelApi, _ as _export_sfc } from './layout-BSkPcjfi.js';

const {defineComponent:_defineComponent} = await importShared('vue');

const {createVNode:_createVNode,createElementVNode:_createElementVNode,withModifiers:_withModifiers,openBlock:_openBlock,createElementBlock:_createElementBlock} = await importShared('vue');

const _hoisted_1 = { class: "cv-dialog-config" };
const _hoisted_2 = { class: "cv-dialog-body" };
const {computed,onMounted,ref,watch} = await importShared('vue');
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
    emit("layout", { maxWidth: "72rem" });
    function hasNonEmptyConfig(val) {
      return Boolean(val && typeof val === "object" && Object.keys(val).length > 0);
    }
    const bridge = useHostBridge(props);
    const cirvelApi = createCirvelApi(bridge.getApi, bridge.getPluginId);
    const panelRef = ref(null);
    const fetchedConfig = ref(null);
    const loadingConfig = ref(!hasNonEmptyConfig(props.initialConfig));
    const saveBarState = ref({ dirtyCount: 0, saving: false, blockedReason: null, saveError: null });
    const effectiveInitialConfig = computed(
      () => hasNonEmptyConfig(props.initialConfig) ? props.initialConfig : fetchedConfig.value
    );
    watch(
      () => props.initialConfig,
      (next) => {
        if (hasNonEmptyConfig(next)) {
          fetchedConfig.value = { ...next };
          loadingConfig.value = false;
        }
      },
      { deep: true }
    );
    onMounted(async () => {
      if (hasNonEmptyConfig(props.initialConfig)) {
        loadingConfig.value = false;
        return;
      }
      loadingConfig.value = true;
      try {
        const res = await cirvelApi.getPluginConfig();
        if (res.ok && res.data) fetchedConfig.value = res.data;
      } finally {
        loadingConfig.value = false;
      }
    });
    function handleSaved(payload) {
      fetchedConfig.value = { ...payload };
      emit("saved", payload);
    }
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
              "initial-config": effectiveInitialConfig.value,
              api: props.api,
              "host-sdk": props.hostSdk,
              "plugin-id": props.pluginId,
              loading: loadingConfig.value,
              "nested-in-dialog": "",
              onSaved: handleSaved,
              "onUpdate:saveState": _cache[2] || (_cache[2] = ($event) => saveBarState.value = $event)
            }, null, 8, ["initial-config", "api", "host-sdk", "plugin-id", "loading"])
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

const Config = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-db8ba9b9"]]);

export { Config as default };
