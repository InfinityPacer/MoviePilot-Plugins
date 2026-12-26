import { importShared } from './__federation_fn_import-JrT3xvdd.js';
import { C as CirvelMiniStage } from './CirvelMiniStage-BuasJak1.js';
import { u as useHostBridge, _ as _export_sfc } from './layout-CsNon5Zh.js';
import { u as useCirvelStatus } from './useCirvelState-SvpiZITU.js';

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
      const _component_VCard = _resolveComponent("VCard");
      return _openBlock(), _createBlock(_component_VCard, { class: "cv-dashboard-card dashboard-work-card dashboard-grid-fill" }, {
        default: _withCtx(() => [
          _createVNode(CirvelMiniStage, {
            snapshot: _unref(snapshot),
            "active-decision-count": _unref(activeDecisionCount),
            loading: _unref(isLoading),
            error: _unref(isError),
            refreshing: _unref(refreshing),
            "allow-refresh": props.allowRefresh,
            "show-brand": "",
            "open-label": "进入",
            onOpen: openFullPage,
            onRefresh: _unref(refresh)
          }, null, 8, ["snapshot", "active-decision-count", "loading", "error", "refreshing", "allow-refresh", "onRefresh"])
        ]),
        _: 1
      });
    };
  }
});

const Dashboard = /* @__PURE__ */ _export_sfc(_sfc_main, [["__scopeId", "data-v-2e8dafd4"]]);

export { Dashboard as default };
