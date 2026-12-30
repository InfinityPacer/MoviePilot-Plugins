import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { u as useCirvelStatus, C as CirvelStage } from './useCirvelState-Cwf8Me-3.js';
import { u as useHostBridge, _ as _export_sfc } from './layout-BTpiuOfD.js';

const {defineComponent:_defineComponent} = await importShared('vue');

const {unref:_unref,createVNode:_createVNode,resolveComponent:_resolveComponent,withCtx:_withCtx,openBlock:_openBlock,createBlock:_createBlock} = await importShared('vue');

const {onBeforeUnmount,watch} = await importShared('vue');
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
    let refreshTimer;
    const stopTimer = () => {
      if (refreshTimer) {
        clearInterval(refreshTimer);
        refreshTimer = void 0;
      }
    };
    watch(
      [() => props.allowRefresh, () => props.config?.attrs?.refresh],
      ([allowed, seconds]) => {
        stopTimer();
        const sec = typeof seconds === "number" && Number.isFinite(seconds) ? seconds : 0;
        if (allowed && sec > 0) refreshTimer = setInterval(() => void silentPoll(), sec * 1e3);
      },
      { immediate: true }
    );
    onBeforeUnmount(stopTimer);
    return (_ctx, _cache) => {
      const _component_VCard = _resolveComponent("VCard");
      return _openBlock(), _createBlock(_component_VCard, { class: "cv-dashboard-card dashboard-work-card dashboard-grid-fill" }, {
        default: _withCtx(() => [
          _createVNode(CirvelStage, {
            compact: "",
            "show-brand": "",
            enabled: _unref(snapshot).enabled,
            connected: _unref(snapshot).connection.connected,
            "last-message-relative": _unref(snapshot).connection.lastMessageRelative,
            "server-name": _unref(snapshot).connection.serverName,
            stats: _unref(snapshot).stats,
            "new-arrivals": _unref(snapshot).newArrivals,
            "pending-decision-count": _unref(activeDecisionCount),
            loading: _unref(isLoading),
            error: _unref(isError),
            refreshing: _unref(refreshing),
            "allow-refresh": props.allowRefresh,
            "open-label": _unref(snapshot).sidebarNavEnabled ? "进入" : "",
            onOpen: _cache[0] || (_cache[0] = ($event) => _unref(snapshot).sidebarNavEnabled && _unref(bridge).openAppPage("main")),
            onRefresh: _unref(refresh)
          }, null, 8, ["enabled", "connected", "last-message-relative", "server-name", "stats", "new-arrivals", "pending-decision-count", "loading", "error", "refreshing", "allow-refresh", "open-label", "onRefresh"])
        ]),
        _: 1
      });
    };
  }
});

const Dashboard = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-db5534c5"]]);

export { Dashboard as default };
