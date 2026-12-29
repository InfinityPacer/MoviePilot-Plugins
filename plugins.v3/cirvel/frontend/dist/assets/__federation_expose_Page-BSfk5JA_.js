import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { c as createEmptyStatusViewModel, C as CirvelStage } from './useCirvelState-BUYnP-tL.js';
import { D as DialogHeader } from './DialogHeader-5AsfP5Jj.js';
import { S as StatusPanel } from './StatusPanel-Cfq5Ee26.js';
import { u as useHostBridge, _ as _export_sfc } from './layout-CQin94hf.js';

const {defineComponent:_defineComponent} = await importShared('vue');

const {createVNode:_createVNode,createElementVNode:_createElementVNode,openBlock:_openBlock,createElementBlock:_createElementBlock} = await importShared('vue');

const _hoisted_1 = { class: "cv-dialog-page" };
const _hoisted_2 = { class: "cv-dialog-body" };
const {computed,ref} = await importShared('vue');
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
    const bridge = useHostBridge(props);
    const panelRef = ref(null);
    const miniSnapshot = computed(() => panelRef.value?.snapshot ?? createEmptyStatusViewModel());
    async function handleOpenFullPage() {
      if (await bridge.openAppPage("main")) emit("close");
    }
    return (_ctx, _cache) => {
      return _openBlock(), _createElementBlock("section", _hoisted_1, [
        _createVNode(DialogHeader, {
          "show-refresh": "",
          refreshing: Boolean(panelRef.value?.refreshing),
          "show-switch": props.show_switch,
          "switch-label": "设置",
          "switch-icon": "mdi-cog-outline",
          onRefresh: _cache[0] || (_cache[0] = ($event) => panelRef.value?.refresh()),
          onSwitch: _cache[1] || (_cache[1] = ($event) => emit("switch")),
          onClose: _cache[2] || (_cache[2] = ($event) => emit("close"))
        }, null, 8, ["refreshing", "show-switch"]),
        _createElementVNode("div", _hoisted_2, [
          _createVNode(CirvelStage, {
            compact: "",
            "show-brand": false,
            enabled: miniSnapshot.value.enabled,
            connected: miniSnapshot.value.connection.connected,
            "last-message-relative": miniSnapshot.value.connection.lastMessageRelative,
            "server-name": miniSnapshot.value.connection.serverName,
            stats: miniSnapshot.value.stats,
            "new-arrivals": miniSnapshot.value.newArrivals,
            "pending-decision-count": panelRef.value?.activeDecisionCount ?? 0,
            "show-settings-entry": props.show_switch,
            loading: panelRef.value?.isLoading ?? true,
            error: panelRef.value?.isError ?? false,
            refreshing: Boolean(panelRef.value?.refreshing),
            "open-label": "打开整页",
            "hide-pending-pill": "",
            onOpen: handleOpenFullPage,
            onRefresh: _cache[3] || (_cache[3] = ($event) => panelRef.value?.refresh()),
            onOpenSettings: _cache[4] || (_cache[4] = ($event) => emit("switch"))
          }, null, 8, ["enabled", "connected", "last-message-relative", "server-name", "stats", "new-arrivals", "pending-decision-count", "show-settings-entry", "loading", "error", "refreshing"]),
          _createVNode(StatusPanel, {
            ref_key: "panelRef",
            ref: panelRef,
            api: props.api,
            "host-sdk": props.hostSdk,
            "plugin-id": props.pluginId,
            "show-settings-entry": props.show_switch,
            "nested-in-dialog": "",
            "hide-error-state": "",
            onOpenSettings: _cache[5] || (_cache[5] = ($event) => emit("switch")),
            onRefreshed: _cache[6] || (_cache[6] = ($event) => emit("action"))
          }, null, 8, ["api", "host-sdk", "plugin-id", "show-settings-entry"])
        ])
      ]);
    };
  }
});

const Page = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-1acb5a32"]]);

export { Page as default };
